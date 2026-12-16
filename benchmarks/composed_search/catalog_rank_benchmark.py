"""Compare structural retrieval and crop color evidence for the first Composed result."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


METHODS = ("baseline", "structure", "color", "combined")
STRUCTURE_WEIGHTS = {"sleeve": 2, "neckline": 1, "pattern": 2}
WINDOW = 8


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def color_evidence(image):
    """Count strong color families in each of two central regions of a garment crop."""
    import numpy as np

    counts = []
    width, height = image.size
    for left, top, right, bottom in ((0.16, 0.23, 0.84, 0.82), (0.30, 0.30, 0.70, 0.71)):
        region = image.crop((round(left * width), round(top * height), round(right * width), round(bottom * height)))
        pixels = np.asarray(region.resize((128, 128)).convert("HSV"), dtype=np.float32)
        hue, sat, value = (pixels / 255).reshape(-1, 3).T
        chromatic = (sat >= 0.30) & (value >= 0.22)
        counts.append({
            "đen": float(((value < 0.28) & (sat < 0.38)).mean()),
            "trắng": float(((value > 0.73) & (sat < 0.19)).mean()),
            "đỏ": float((chromatic & ((hue < 0.07) | (hue >= 0.92))).mean()),
            "xanh dương": float((chromatic & (hue >= 0.48) & (hue < 0.74)).mean()),
        })
    return counts


def conflicts_with_color(views, target):
    return bool(views) and all(
        view[target] <= 0.27 and max(value for key, value in view.items() if key != target) >= 0.50
        for view in views
    )


def strong_color(views, target):
    return bool(views) and all(view[target] >= 0.50 for view in views)


def structure_agreement(actual, reference):
    return sum(weight for key, weight in STRUCTURE_WEIGHTS.items() if actual.get(key) == reference.get(key) and key in reference)


def collect(args):
    from PIL import Image, ImageDraw, ImageOps
    from app.detector.garment_detector import GarmentDetector, GarmentLabel
    from app.services.search_pipeline import fetch_active_metadata_by_id

    detector = GarmentDetector(str(args.detector))
    if detector.is_stub:
        raise RuntimeError("A garment detector is needed to test the color methods.")
    with args.queries.open(encoding="utf-8", newline="") as source:
        cases = list(csv.DictReader(source, delimiter="\t"))
    references = [int(case["reference_id"]) for case in cases]
    _, metadata = fetch_active_metadata_by_id(references)
    images, evidence = {}, {}

    def image(image_id):
        if image_id not in images:
            with urlopen(f"{args.api}/images/{image_id}", timeout=15) as response:
                data = response.read()
            with Image.open(io.BytesIO(data)) as decoded:
                images[image_id] = ImageOps.exif_transpose(decoded).convert("RGB")
        return images[image_id]

    def get_evidence(image_id):
        if image_id not in evidence:
            garment = detector.detect_target(image(image_id), GarmentLabel.UPPER)
            evidence[image_id] = color_evidence(garment.crop) if garment.label == GarmentLabel.UPPER else None
        return evidence[image_id]

    def query(reference, text, size):
        payload = urlencode(dict(imageId=reference, text=text, page=1, limit=100, pageSize=size, imageWeight=0.6)).encode()
        with urlopen(Request(f"{args.api}/search/composed", data=payload), timeout=20) as response:
            result = json.load(response)["data"]
        if result["composition"]["matchMode"] != "verified":
            raise RuntimeError(f"The benchmark expected verified search for {text!r}")
        return [item["imageId"] for item in result["results"]]

    def get_metadata(ids):
        missing = [image_id for image_id in ids if image_id not in metadata]
        if missing:
            _, found = fetch_active_metadata_by_id(missing)
            metadata.update({image_id: found.get(image_id, {}) for image_id in missing})

    rows = []
    for case in cases:
        ref = int(case["reference_id"])
        target = case["target_color"]
        original = query(ref, case["text"], WINDOW)
        if not original:
            raise RuntimeError(f"Empty original pool for {case['case_id']}")
        head = original[0]
        get_metadata(original)
        reference = {key: metadata.get(ref, {}).get(key) for key in STRUCTURE_WEIGHTS}
        reference = {key: value for key, value in reference.items() if value}
        agreement = {image_id: structure_agreement(metadata[image_id], reference) for image_id in original}
        structural = head
        if agreement[head] < sum(STRUCTURE_WEIGHTS[key] for key in reference):
            for keys in (("sleeve", "neckline", "pattern"), ("sleeve", "neckline"), ("sleeve",)):
                required = {key: reference[key] for key in keys if key in reference}
                if not required:
                    continue
                extra = ", ".join("giữ " + ("họa tiết " if key == "pattern" else "") + value
                                  for key, value in required.items())
                expanded = query(ref, case["text"].rstrip(".") + ", " + extra, 1)
                get_metadata(expanded)
                if expanded and structure_agreement(metadata[expanded[0]], reference) > agreement[head]:
                    structural = expanded[0]
                    break

        corrected = head
        if conflicts_with_color(get_evidence(head), target):
            corrected = next((image_id for image_id in original[1:] if strong_color(get_evidence(image_id), target)), head)
        combined = structural if structural != head and not conflicts_with_color(get_evidence(structural), target) else corrected
        first = dict(zip(METHODS, (head, structural, corrected, combined), strict=True))
        unique = sorted(set(first.values()), key=lambda key: hashlib.sha256(f"rank-v2/{case['case_id']}/{key}".encode()).digest())
        rows.append({
            **case, "reference_id": ref, "split": "development" if int(case["case_id"][1:]) <= 3 else "holdout",
            "reference_structure": reference, "head": first, "baseline_pool": original, "baseline_structure_agreement": agreement,
            "head_conflicts_with_color": conflicts_with_color(get_evidence(head), target),
            "blind": {chr(65 + index): image_id for index, image_id in enumerate(unique)},
        })
        print(case["case_id"], "changed", len(unique) - 1, flush=True)

    args.out.mkdir(parents=True, exist_ok=True)
    for split in ("development", "holdout"):
        subset = [row for row in rows if row["split"] == split]
        for start in range(0, len(subset), 6):
            page = Image.new("RGB", (1130, 220 * min(6, len(subset) - start)), "white")
            draw = ImageDraw.Draw(page)
            for index, row in enumerate(subset[start:start + 6]):
                y = index * 220
                draw.text((8, y + 5), row["case_id"], fill="black")
                photos = [("REF", row["reference_id"]), *row["blind"].items()]
                for col, (code, image_id) in enumerate(photos):
                    x = col * 225
                    draw.text((x + 6, y + 23), code, fill="black")
                    thumb = ImageOps.contain(image(image_id), (216, 179))
                    page.paste(thumb, (x + (225 - thumb.width) // 2, y + 37))
            page.save(args.out / f"{split}-{start // 6 + 1}.png")
    write_json(args.out / "runs.json", {"query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(), "rows": rows})


def score(args):
    data, labels = read_json(args.runs), read_json(args.labels)
    runs = [row for row in data["rows"] if row["split"] == args.split]
    metrics = {name: {"queries": len(runs), "color_category": 0, "joint": 0} for name in METHODS}
    for row in runs:
        marks = labels[row["case_id"]]
        if marks.keys() != row["blind"].keys():
            raise ValueError(f"Missing marks for {row['case_id']}")
        by_id = {image_id: marks[code] for code, image_id in row["blind"].items()}
        row["judgment"] = marks
        for method, image_id in row["head"].items():
            color, style = by_id[image_id]
            metrics[method]["color_category"] += color == "Y"
            metrics[method]["joint"] += color == "Y" and style == 2
    write_json(args.output, {"query_sha256": data["query_sha256"], "metrics": metrics, "rows": runs})
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    run = commands.add_parser("collect")
    run.add_argument("--queries", type=Path, required=True)
    run.add_argument("--detector", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--api", default="http://backend-java:8080/visual-search/v1")
    grade = commands.add_parser("score")
    grade.add_argument("--runs", type=Path, required=True)
    grade.add_argument("--labels", type=Path, required=True)
    grade.add_argument("--split", choices=("development", "holdout"), required=True)
    grade.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (collect if args.mode == "collect" else score)(args)
