"""Collect and score a blind top-five comparison on the running catalog."""

import argparse
import csv
import hashlib
import io
import json
import random
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TOP_K = 5
POOL_SIZE = 20
PALETTE_SHARE = 0.20


def palette(image, box):
    import numpy as np

    width, height = image.size
    region = tuple(round(value * scale) for value, scale in zip(box, (width, height, width, height)))
    hsv = np.asarray(image.crop(region).resize((128, 128)).convert("HSV"), dtype=np.float32) / 255
    hue, saturation, value = hsv.reshape(-1, 3).T
    hue = hue * 360
    groups = np.zeros(len(hue), dtype=np.uint8)
    groups[value <= 0.27] = 1
    groups[(value >= 0.76) & (saturation <= 0.22)] = 2
    chromatic = (value >= 0.30) & (saturation >= 0.32)
    groups[chromatic & ((hue < 49) | (hue >= 328))] = 3
    groups[chromatic & (hue >= 49) & (hue < 166)] = 4
    groups[chromatic & (hue >= 166) & (hue < 285)] = 5
    groups[chromatic & (hue >= 285) & (hue < 328)] = 6
    return np.bincount(groups, minlength=7)[1:] / len(groups)


def collect(args):
    import numpy as np
    from PIL import Image, ImageDraw, ImageOps
    from app.detector.garment_detector import GarmentDetector, GarmentLabel

    detector = GarmentDetector(str(args.detector))
    if detector.is_stub:
        raise RuntimeError("Garment detection is required for the candidate.")
    with args.queries.open(encoding="utf-8-sig", newline="") as source:
        queries = list(csv.DictReader(source, delimiter="\t"))

    cache = {}
    warned = {}

    def image(image_id):
        if image_id not in cache:
            with urlopen(f"{args.api}/images/{image_id}", timeout=12) as response:
                data = response.read()
            with Image.open(io.BytesIO(data)) as source:
                cache[image_id] = ImageOps.exif_transpose(source).convert("RGB")
        return cache[image_id]

    def possible_multicolor(image_id):
        if image_id not in warned:
            garment = detector.detect_target(image(image_id), GarmentLabel.UPPER)
            if garment.label != GarmentLabel.UPPER:
                warned[image_id] = False
            else:
                wide = palette(garment.crop, (0.16, 0.23, 0.84, 0.82))
                tight = palette(garment.crop, (0.30, 0.30, 0.70, 0.71))
                warned[image_id] = int(np.count_nonzero(np.minimum(wide, tight) >= PALETTE_SHARE)) >= 2
        return warned[image_id]

    def search(case):
        data = urlencode({
            "imageId": case["reference_id"], "text": case["text"], "page": 1,
            "limit": 100, "pageSize": POOL_SIZE, "imageWeight": 0.6,
        }).encode()
        request = Request(f"{args.api}/search/composed", data=data)
        with urlopen(request, timeout=25) as response:
            data = json.load(response)["data"]
        composition = data["composition"]
        if composition["matchMode"] != "verified" or composition["change"].get("color") != [case["target_color"]]:
            raise ValueError(f"Unexpected intent for {case['case_id']}: {composition}")
        return [item["imageId"] for item in data["results"]]

    rows = []
    for case in queries:
        ranked = search(case)
        baseline = ranked[:TOP_K]
        candidate, warnings = [], []
        for image_id in ranked:
            if possible_multicolor(image_id):
                warnings.append(image_id)
            else:
                candidate.append(image_id)
                if len(candidate) == TOP_K:
                    break
        union = set(baseline + candidate)
        blind = sorted(union, key=lambda image_id: hashlib.sha256(f"review-v1/{case['case_id']}/{image_id}".encode()).digest())
        rows.append({
            **case, "reference_id": int(case["reference_id"]), "baseline": baseline, "candidate": candidate,
            "warnings": warnings, "blind": {chr(65 + index): image_id for index, image_id in enumerate(blind)},
        })
        print(case["case_id"], len(baseline), len(candidate), flush=True)

    args.out.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(rows), 4):
        sheet = Image.new("RGB", (1650, 960), "white")
        draw = ImageDraw.Draw(sheet)
        for index, row in enumerate(rows[start:start+4]):
            top = index * 240
            draw.text((10, top + 6), f"{row['case_id']} | {row['target_category']} | {row['target_color']}", fill="black")
            photos = [("REF", row["reference_id"]), *row["blind"].items()]
            for column, (label, image_id) in enumerate(photos):
                left = 150 * column
                draw.text((left + 8, top + 29), label, fill="black")
                thumb = ImageOps.contain(image(image_id), (144, 188))
                sheet.paste(thumb, (left + (150 - thumb.width) // 2, top + 45))
        sheet.save(args.out / f"blind-{start//4+1}.png")

    payload = {
        "query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "detector_sha256": hashlib.sha256(args.detector.read_bytes()).hexdigest(),
        "palette_share": PALETTE_SHARE, "pool_size": POOL_SIZE, "top_k": TOP_K, "rows": rows,
    }
    (args.out / "runs.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def evaluate(args):
    payload = json.loads(args.runs.read_text(encoding="utf-8"))
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    metrics = {
        version: {"slots": 0, "shown": 0, "correct": 0, "wrong_color": 0, "wrong_category": 0,
                  "uncertain": 0, "queries_with_match": 0, "hits_at_1": 0, "reciprocal_rank_sum": 0.0}
        for version in ("baseline", "candidate")
    }
    differences = {"removed_correct": 0, "removed_wrong_color": 0, "gained_correct": 0}
    per_case = []
    if labels.keys() != {row["case_id"] for row in payload["rows"]}:
        raise ValueError("Every query requires a blind judgement.")
    for row in payload["rows"]:
        case_labels = labels[row["case_id"]]
        codes = row["blind"]
        if codes.keys() != case_labels.keys() or any(
            value not in {"YY", "YN", "YU", "NY", "NN", "NU", "UY", "UN", "UU"} for value in case_labels.values()
        ):
            raise ValueError(f"Incomplete judgement for {row['case_id']}")
        by_id = {image_id: case_labels[code] for code, image_id in codes.items()}
        case = {"case_id": row["case_id"], "judge": case_labels}
        for version, totals in metrics.items():
            judged = [by_id[image_id] for image_id in row[version]]
            correct = judged.count("YY")
            wrong_color = sum(label[0] == "N" for label in judged)
            wrong_category = sum(label[1] == "N" for label in judged)
            case[version] = {"correct": correct, "wrong_color": wrong_color}
            totals["slots"] += TOP_K
            totals["shown"] += len(judged)
            totals["correct"] += correct
            totals["wrong_color"] += wrong_color
            totals["wrong_category"] += wrong_category
            totals["uncertain"] += sum("U" in label for label in judged)
            totals["queries_with_match"] += bool(correct)
            totals["hits_at_1"] += bool(judged and judged[0] == "YY")
            if correct:
                totals["reciprocal_rank_sum"] += 1 / (judged.index("YY") + 1)
        removed = set(row["baseline"]) - set(row["candidate"])
        gained = set(row["candidate"]) - set(row["baseline"])
        differences["removed_correct"] += sum(by_id[image_id] == "YY" for image_id in removed)
        differences["removed_wrong_color"] += sum(by_id[image_id][0] == "N" for image_id in removed)
        differences["gained_correct"] += sum(by_id[image_id] == "YY" for image_id in gained)
        per_case.append(case)
    for totals in metrics.values():
        totals["precision_at_1"] = totals["hits_at_1"] / len(per_case)
        totals["precision_at_5"] = totals["correct"] / totals["slots"]
        totals["mrr_at_5"] = totals.pop("reciprocal_rank_sum") / len(per_case)
        totals["wrong_color_rate_when_shown"] = totals["wrong_color"] / totals["shown"] if totals["shown"] else None
    deltas = [(case["candidate"]["correct"] - case["baseline"]["correct"]) / TOP_K for case in per_case]
    rng = random.Random(27)
    draws = sorted(sum(rng.choices(deltas, k=len(deltas))) / len(deltas) for _ in range(10000))
    differences["precision_at_5_paired_bootstrap_interval"] = [draws[250], draws[9749]]
    report = {"metrics": metrics, "paired_changes": differences}
    output = {**payload, **report, "judgements": per_case}
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="method", required=True)
    run = commands.add_parser("collect")
    run.add_argument("--queries", type=Path, required=True)
    run.add_argument("--detector", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--api", default="http://backend-java:8080/visual-search/v1")
    score = commands.add_parser("score")
    score.add_argument("--runs", type=Path, required=True)
    score.add_argument("--labels", type=Path, required=True)
    score.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (collect if args.method == "collect" else evaluate)(args)
