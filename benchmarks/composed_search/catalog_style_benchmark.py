"""Evaluate whether garment crop embeddings improve the first Composed result."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


WINDOW = 8
CROP_WEIGHT = 0.65
VARIANTS = ("baseline", "crop_rgb", "crop_gray")


def collect(args):
    import torch
    import torch.nn.functional as F
    from PIL import Image, ImageDraw, ImageOps
    from app.detector.garment_detector import GarmentDetector, GarmentLabel
    from app.embedding.clip_model import clip_model

    detector = GarmentDetector(str(args.detector))
    if detector.is_stub:
        raise RuntimeError("The benchmark requires a working garment detector.")
    with args.queries.open(encoding="utf-8-sig", newline="") as source:
        queries = list(csv.DictReader(source, delimiter="\t"))

    images, crops = {}, {}

    def garment(image_id):
        if image_id not in images:
            with urlopen(f"{args.api}/images/{image_id}", timeout=15) as response:
                data = response.read()
            with Image.open(io.BytesIO(data)) as source:
                images[image_id] = ImageOps.exif_transpose(source).convert("RGB")
            detected = detector.detect_target(images[image_id], GarmentLabel.UPPER)
            if detected.label == GarmentLabel.UPPER:
                crops[image_id] = detected.crop

    rows = []
    for query in queries:
        reference = int(query["reference_id"])
        request_data = urlencode({
            "imageId": reference, "text": query["text"], "page": 1,
            "limit": 100, "pageSize": WINDOW, "imageWeight": 0.6,
        }).encode()
        with urlopen(Request(f"{args.api}/search/composed", data=request_data), timeout=20) as response:
            results = json.load(response)["data"]
        composition = results["composition"]
        if composition["matchMode"] != "verified" or composition["change"].get("color") != [query["target_color"]]:
            raise ValueError(f"Unexpected intent for {query['case_id']}: {composition}")
        ranked = [result["imageId"] for result in results["results"]]
        for image_id in [reference, *ranked]:
            garment(image_id)
        rows.append({**query, "reference_id": reference, "baseline": ranked})
        print(query["case_id"], "retrieved", len(ranked), flush=True)

    def feature_bank(gray):
        bank = {}
        ids = list(crops)
        for start in range(0, len(ids), 12):
            batch = ids[start:start+12]
            views = [ImageOps.grayscale(crops[key]).convert("RGB") if gray else crops[key] for key in batch]
            features = F.normalize(torch.tensor(clip_model.get_image_embeddings(views)), dim=-1)
            bank.update(zip(batch, features, strict=True))
        return bank

    print("Encoding RGB and grayscale crops for", len(crops), "images", flush=True)
    banks = {"crop_rgb": feature_bank(False), "crop_gray": feature_bank(True)}
    for row in rows:
        reference = row["reference_id"]
        baseline = row["baseline"]
        for variant, bank in banks.items():
            available = [image_id for image_id in baseline if image_id in bank]
            if reference not in bank or len(available) < 2:
                row[variant] = baseline.copy()
                continue
            scores = {image_id: float(bank[reference] @ bank[image_id]) for image_id in available}
            base_positions = {image_id: index for index, image_id in enumerate(available)}
            crop_order = sorted(available, key=lambda image_id: (-scores[image_id], base_positions[image_id]))
            crop_positions = {image_id: index for index, image_id in enumerate(crop_order)}
            order = sorted(available, key=lambda image_id: (
                (1-CROP_WEIGHT)*base_positions[image_id] + CROP_WEIGHT*crop_positions[image_id],
                base_positions[image_id],
            ))
            # Keep the slots of candidates for which no reliable crop is available.
            replacements = iter(order)
            row[variant] = [next(replacements) if image_id in scores else image_id for image_id in baseline]
        candidates = {row[name][0] for name in VARIANTS if row[name]}
        blind = sorted(candidates, key=lambda image_id: hashlib.sha256(
            f"style-top-one-v1/{row['case_id']}/{image_id}".encode()).digest())
        row["blind"] = {chr(65+index): image_id for index, image_id in enumerate(blind)}

    args.out.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(rows), 4):
        page = Image.new("RGB", (1456, 940), "white")
        draw = ImageDraw.Draw(page)
        for index, row in enumerate(rows[start:start+4]):
            y = index*235
            draw.text((8, y+7), row["case_id"], fill="black")
            items = [("REF", row["reference_id"]), *row["blind"].items()]
            for col, (label, image_id) in enumerate(items):
                x = col*364
                draw.text((x+8, y+28), label, fill="black")
                thumb = ImageOps.contain(images[image_id], (171, 188))
                page.paste(thumb, (x+(182-thumb.width)//2,y+42))
                if image_id in crops:
                    gray = ImageOps.contain(ImageOps.grayscale(crops[image_id]).convert("RGB"), (171, 188))
                    page.paste(gray, (x+182+(182-gray.width)//2,y+42))
        page.save(args.out/f"blind-{start//4+1}.png")
    payload = {
        "query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "detector_sha256": hashlib.sha256(args.detector.read_bytes()).hexdigest(),
        "window": WINDOW, "crop_weight": CROP_WEIGHT, "rows": rows,
    }
    (args.out/"runs.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def score(args):
    data = json.loads(args.runs.read_text(encoding="utf-8"))
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    metrics = {
        variant: {"color_category_correct_at_1": 0, "style_grade_sum_at_1": 0, "joint_success_at_1": 0}
        for variant in VARIANTS
    }
    outcomes = []
    for row in data["rows"]:
        marked = labels[row["case_id"]]
        if marked.keys() != row["blind"].keys() or any(
            quality not in ("Y", "N", "U") or style not in (0, 1, 2)
            for quality, style in marked.values()
        ):
            raise ValueError(f"Incomplete labels for {row['case_id']}")
        by_id = {image_id: marked[code] for code, image_id in row["blind"].items()}
        outcome = {"case_id": row["case_id"], "labels": marked}
        for variant in VARIANTS:
            ids = row[variant]
            quality, style = by_id[ids[0]] if ids else ("N", 0)
            metrics[variant]["color_category_correct_at_1"] += quality == "Y"
            metrics[variant]["style_grade_sum_at_1"] += style
            metrics[variant]["joint_success_at_1"] += quality == "Y" and style == 2
            outcome[variant] = [quality, style]
        outcomes.append(outcome)
    total = len(outcomes)
    for variant, result in metrics.items():
        result["queries"] = total
        result["mean_style_grade_at_1"] = result["style_grade_sum_at_1"]/total
        if variant != "baseline":
            result["top1_changed"] = sum(row[variant][:1] != row["baseline"][:1] for row in data["rows"])
    data.update(metrics=metrics, judgements=outcomes)
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    print(json.dumps(metrics,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    run = modes.add_parser("collect")
    run.add_argument("--queries", type=Path, required=True)
    run.add_argument("--detector", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--api", default="http://backend-java:8080/visual-search/v1")
    evaluate = modes.add_parser("score")
    evaluate.add_argument("--runs", type=Path, required=True)
    evaluate.add_argument("--labels", type=Path, required=True)
    evaluate.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (collect if args.mode == "collect" else score)(args)
