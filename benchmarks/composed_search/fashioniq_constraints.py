"""Check paired-attribute ranking on a labeled FashionIQ subset."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

from PIL import Image, ImageOps


def read_assets(labels, photos):
    with labels.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    if len({row["image_id"] for row in rows}) != len(rows):
        raise ValueError("Image IDs must be unique.")
    descriptors = {}
    for index, row in enumerate(rows):
        filename = photos / f"{row['image_id']}.jpg"
        with Image.open(filename) as image:
            view = ImageOps.pad(ImageOps.grayscale(image), (24, 24), color=255)
            descriptors[index] = view.tobytes()
    return rows, descriptors


def run(args):
    from app.services.composed_intent import ATTRIBUTES, ComposedIntentParser, rank_candidates

    rows, descriptors = read_assets(args.labels, args.photos)
    cases = json.loads(args.queries.read_text(encoding="utf-8"))
    labels = {field: {} for field in ATTRIBUTES}
    # The queries use only the broad Vietnamese word "áo". FashionIQ collection
    # names are kept separate because Shirt also contains T-shirts.
    labels["category"] = {"áo": "áo"}
    for row in rows:
        row["category"] = "áo"
        for field in ("color", "sleeve"):
            labels[field][row[field]] = row[field]
    aliases = {"sleeve": {"tay dài": "dài tay", "tay ngắn": "ngắn tay"}}
    parser = ComposedIntentParser(labels, aliases)
    by_id = {row["image_id"]: index for index, row in enumerate(rows)}
    summary = {version: Counter() for version in ("independent", "bound")}
    details = []
    for case in cases:
        reference_index = by_id[case["reference_id"]]
        reference = rows[reference_index]
        ref_vector = descriptors[reference_index]
        pool = {
            index: row for index, row in enumerate(rows)
            if index != reference_index and row["fashioniq_category"] == reference["fashioniq_category"]
        }
        scores = {
            index: -sum(abs(a - b) for a, b in zip(ref_vector, descriptors[index]))
            for index in pool
        }
        truth = {tuple(option) for option in case["accepted"]}
        if not truth.issubset({(row["color"], row["sleeve"]) for row in pool.values()}):
            raise ValueError(f"Incomplete positive set for {case['id']}.")
        parsed = parser.parse(case["query"], reference)
        parsed_pairs = {
            (option["color"][0], option["sleeve"][0])
            for option in parsed.alternatives
            if {"color", "sleeve"} <= option.keys()
        }
        bound = parsed
        independent = replace(parsed, change=parsed.requested_attributes(), keep={}, alternatives=[])
        outputs = {}
        for version, intent in (("independent", independent), ("bound", bound)):
            target = intent.target_attributes({})
            ranked = rank_candidates(scores, pool, target, intent)
            top_five = [pool[index] for index, _, issues in ranked if not issues][:5]
            matches = [(row["color"], row["sleeve"]) in truth for row in top_five]
            measures = summary[version]
            measures["queries"] += 1
            measures["parsed_expected_pairs"] += parsed_pairs == truth
            measures["queries_with_results"] += bool(matches)
            measures["correct_at_1"] += bool(matches and matches[0])
            measures["correct_in_top_5"] += sum(matches)
            measures["returned_in_top_5"] += len(matches)
            measures["crossed_in_top_5"] += sum(
                (row["color"] in {color for color, _ in truth})
                and (row["sleeve"] in {sleeve for _, sleeve in truth})
                and not valid for row, valid in zip(top_five, matches)
            )
            outputs[version] = [dict(image_id=row["image_id"], correct=valid)
                                for row, valid in zip(top_five, matches)]
        details.append({**case, "parsed_alternatives": parsed.alternatives, **outputs})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "protocol": "Offline ranking check on manually labeled external images. Both variants use the same grayscale thumbnail scores. No FashionCLIP or live API.",
        "image_source": "royokong/fashioniq_val, Shirt and Toptee, first 40 rows per category",
        "labels_sha256": hashlib.sha256(args.labels.read_bytes()).hexdigest(),
        "queries_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "labeled_images": len(rows), "metrics": summary, "cases": details,
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--photos", required=True, type=Path)
    parser.add_argument("--queries", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    run(parser.parse_args())
