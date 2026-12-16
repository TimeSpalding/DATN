"""Compare FashionCLIP attributes on catalog photos and garment crops."""

import argparse
import csv
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen


SPLITS = ("calibration", "test", "diagnostic", "challenge")
MARGINS = (0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06)
MIN_CALIBRATION_COVERAGE = 0.5
MIN_CALIBRATION_ACCURACY = 0.9


def relative_crop(image, box):
    width, height = image.size
    left, top, right, bottom = box
    return image.crop((round(left * width), round(top * height), round(right * width), round(bottom * height)))


def color_with_abstention(row, margin):
    automatic = row["predictions"]["automatic"]
    center = row["predictions"].get("automatic_center")
    if center is None or center["color"] != automatic["color"] or automatic["color_margin"] < margin:
        return None
    return automatic["color"]


def score_colors(rows, predict):
    correct, wrong, withheld, withheld_ambiguous = 0, 0, 0, 0
    for row in rows:
        prediction = predict(row)
        if prediction is None:
            withheld += 1
            withheld_ambiguous += row["color"] in ("MULTI", "AMBIGUOUS")
        elif prediction in row["color"].split("|"):
            correct += 1
        else:
            wrong += 1
    return {
        "correct": correct,
        "wrong": wrong,
        "withheld": withheld,
        "withheld_multicolor_or_ambiguous": withheld_ambiguous,
        "accuracy_when_returned": correct / (correct + wrong) if correct + wrong else None,
        "coverage": (correct + wrong) / len(rows),
    }


def choose_margin(calibration):
    scores = [
        (margin, score_colors(calibration, lambda row: color_with_abstention(row, margin)))
        for margin in MARGINS
    ]
    eligible = [
        (margin, score) for margin, score in scores
        if score["coverage"] >= MIN_CALIBRATION_COVERAGE
        and (score["accuracy_when_returned"] or 0) >= MIN_CALIBRATION_ACCURACY
    ]
    if eligible:
        return max(eligible, key=lambda item: (item[1]["coverage"], -item[0]))[0], True, scores

    # Keep meaningful coverage even if the pilot cannot meet the calibration target.
    covered = [item for item in scores if item[1]["coverage"] >= MIN_CALIBRATION_COVERAGE]
    ranked = covered or scores
    return max(ranked, key=lambda item: (item[1]["accuracy_when_returned"] or 0, item[1]["coverage"], -item[0]))[0], False, scores


def summarize(rows, margin):
    output = {}
    for variant in ("whole", "manual", "automatic"):
        color = score_colors(rows, lambda row: row["predictions"][variant]["color"])
        pattern = sum(row["predictions"][variant]["pattern"] in row["pattern"].split("|") for row in rows)
        output[variant] = {"color": color, "pattern_correct": pattern, "pattern_total": len(rows)}
    output["automatic_with_abstention"] = score_colors(rows, lambda row: color_with_abstention(row, margin))
    output["automatic_crop_count"] = sum(row["detected"] for row in rows)
    output["automatic_box_iou_at_least_0_5"] = sum((row["detected_box_iou"] or 0.0) >= 0.5 for row in rows)
    return output


def box_iou(a, b):
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    return intersection / (area_a + area_b - intersection)


def evaluate(args):
    import torch
    from PIL import Image, ImageOps
    from app.detector.garment_detector import GarmentDetector, GarmentLabel
    from app.embedding.clip_model import _ATTRIBUTE_VOCAB, clip_model

    with args.labels.open(newline="", encoding="utf-8-sig") as source:
        labels = list(csv.DictReader(source))

    detector = GarmentDetector(str(args.detector))
    if detector.is_stub:
        raise RuntimeError("The pilot needs a working ONNX detector.")

    def read_image(label):
        address = f"{args.image_base.rstrip('/')}/{int(label['image_id'])}"
        with urlopen(address, timeout=15) as response:
            data = response.read()
        with Image.open(io.BytesIO(data)) as image:
            return ImageOps.exif_transpose(image).convert("RGB"), hashlib.sha256(data).hexdigest()

    def infer(items):
        predictions = []
        for start in range(0, len(items), 12):
            batch = items[start:start + 12]
            vectors = torch.tensor(clip_model.get_image_embeddings(batch), device=clip_model.device)
            color_scores, color_ids = (vectors @ clip_model._attribute_vectors["color"].T).topk(2, dim=1)
            patterns = (vectors @ clip_model._attribute_vectors["pattern"].T).argmax(dim=1)
            for scores, colors, pattern in zip(color_scores.tolist(), color_ids.tolist(), patterns.tolist(), strict=True):
                predictions.append({
                    "color": _ATTRIBUTE_VOCAB["color"][colors[0]],
                    "color_runner_up": _ATTRIBUTE_VOCAB["color"][colors[1]],
                    "color_margin": scores[0] - scores[1],
                    "pattern": _ATTRIBUTE_VOCAB["pattern"][pattern],
                })
        return predictions

    images_for_inference = []
    jobs = []
    rows = []
    with ThreadPoolExecutor(max_workers=5) as executor:
        for label, (image, digest) in zip(labels, executor.map(read_image, labels), strict=True):
            box = tuple(float(label[key]) for key in ("x1", "y1", "x2", "y2"))
            garment = detector.detect_target(image, GarmentLabel.UPPER)
            detected = garment.label == GarmentLabel.UPPER
            width, height = image.size
            detected_box = tuple(value / scale for value, scale in zip(garment.bbox, (width, height, width, height)))
            variants = {"whole": image, "manual": relative_crop(image, box)}
            if detected:
                variants["automatic"] = garment.crop
                variants["automatic_center"] = relative_crop(garment.crop, (0.18, 0.18, 0.82, 0.82))
            row = {
                "image_id": int(label["image_id"]),
                "split": label["split"],
                "color": label["color"],
                "pattern": label["pattern"],
                "image_sha256": digest,
                "detected": detected,
                "detected_box_iou": box_iou(box, detected_box) if detected else None,
                "predictions": {},
            }
            for variant, view in variants.items():
                images_for_inference.append(view)
                jobs.append((row, variant))
            rows.append(row)

    print(f"Scoring {len(images_for_inference)} views from {len(rows)} catalog images.", flush=True)
    for (row, variant), prediction in zip(jobs, infer(images_for_inference), strict=True):
        row["predictions"][variant] = prediction
    for row in rows:
        if not row["detected"]:
            row["predictions"]["automatic"] = row["predictions"]["whole"]

    splits = {split: [row for row in rows if row["split"] == split] for split in SPLITS}
    margin, met_goal, calibration_scores = choose_margin(splits["calibration"])
    for row in rows:
        row["automatic_color_with_abstention"] = color_with_abstention(row, margin)
    metrics = {
        "labels_sha256": hashlib.sha256(args.labels.read_bytes()).hexdigest(),
        "detector_sha256": hashlib.sha256(args.detector.read_bytes()).hexdigest(),
        "color_margin": margin,
        "met_calibration_goal": met_goal,
        "calibration_scores": calibration_scores,
        "splits": {split: summarize(items, margin) for split, items in splits.items()},
    }
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    args.output.write_text(json.dumps({"metrics": metrics, "rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--detector", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image-base", default="http://backend-java:8080/visual-search/v1/images")
    evaluate(parser.parse_args())
