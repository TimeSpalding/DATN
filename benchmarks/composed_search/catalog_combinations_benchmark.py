"""Measure paired outfit requirements against the live Composed Search API."""

import argparse
import csv
import hashlib
import io
import json
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def matches(metadata, category, choices, exclusions):
    return (
        metadata.get("category") == category
        and all(metadata.get(key) and metadata[key] != value for key, value in exclusions.items())
        and any(all(metadata.get(key) == value for key, value in choice.items()) for choice in choices)
    )


def capture(args):
    from app.services.search_pipeline import fetch_active_metadata_by_id

    with args.queries.open(encoding="utf-8", newline="") as source:
        cases = list(csv.DictReader(source, delimiter="\t"))
    if len(cases) != len({case["reference_id"] for case in cases}):
        raise ValueError("Reference IDs must be unique.")

    def search(case):
        data = urlencode({
            "imageId": case["reference_id"], "text": case["query"], "page": 1,
            "limit": 100, "pageSize": 5, "imageWeight": 0.6,
        }).encode()
        started = time.monotonic()
        with urlopen(Request(f"{args.api}/search/composed", data=data), timeout=25) as response:
            result = json.load(response)["data"]
        return result, round((time.monotonic() - started) * 1000)

    search(cases[0])
    rows = []
    for case in cases:
        result, elapsed = search(case)
        ids = [item["imageId"] for item in result["results"]]
        _, metadata = fetch_active_metadata_by_id(ids)
        choices = json.loads(case["options"])
        exclusions = json.loads(case["exclude"])
        correct = [matches(metadata.get(image_id, {}), case["category"], choices, exclusions) for image_id in ids]
        rows.append({
            "case_id": case["case_id"], "reference_id": int(case["reference_id"]),
            "query": case["query"], "category": case["category"], "options": choices, "exclude": exclusions,
            "ids": ids, "matches_index": correct, "mode": result["composition"]["matchMode"],
            "parsed_alternatives": result["composition"].get("alternatives", []),
            "metadata": metadata, "elapsed_ms": elapsed,
        })
        print(case["case_id"], rows[-1]["mode"], len(ids), flush=True)
    write_json(args.output, {
        "query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "rows": rows,
    })


def compare(args):
    from PIL import Image, ImageDraw, ImageOps

    before, after = read_json(args.before), read_json(args.after)
    if before["query_sha256"] != after["query_sha256"]:
        raise ValueError("The two captures must use the same manifest.")
    images = {}

    def image(image_id):
        if image_id not in images:
            with urlopen(f"{args.api}/images/{image_id}", timeout=12) as response:
                data = response.read()
            with Image.open(io.BytesIO(data)) as source:
                images[image_id] = ImageOps.exif_transpose(source).convert("RGB")
        return images[image_id]

    rows = []
    for previous, updated in zip(before["rows"], after["rows"], strict=True):
        case_id = previous["case_id"]
        if updated["case_id"] != case_id:
            raise ValueError("Mismatched query order.")
        firsts = set(previous["ids"][:1] + updated["ids"][:1])
        blind = sorted(firsts, key=lambda value: hashlib.sha256(f"grouped/{case_id}/{value}".encode()).digest())
        rows.append({"case_id": case_id, "before": previous, "after": updated,
                     "blind": {chr(65 + index): value for index, value in enumerate(blind)}})
    args.out.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(rows), 8):
        page = Image.new("RGB", (1088, 800), "white")
        draw = ImageDraw.Draw(page)
        for index, row in enumerate(rows[start:start + 8]):
            x, y = index % 2 * 544, index // 2 * 200
            draw.text((x + 6, y + 5), row["case_id"], fill="black")
            for col, (code, image_id) in enumerate([("REF", row["before"]["reference_id"]), *row["blind"].items()]):
                left = x + col * 177
                draw.text((left + 6, y + 25), code, fill="black")
                thumb = ImageOps.contain(image(image_id), (172, 154))
                page.paste(thumb, (left + (177 - thumb.width) // 2, y + 40))
        page.save(args.out / f"blind-{start//8+1}.png")
    write_json(args.out / "comparison.json", {"query_sha256": before["query_sha256"], "rows": rows})


def score(args):
    data, grades = read_json(args.comparison), read_json(args.labels)
    metrics = {}
    for row in data["rows"]:
        key = row["case_id"]
        judged = grades[key]
        if row["blind"].keys() != judged.keys() or any(value not in ("Y", "N", "U") for value in judged.values()):
            raise ValueError(f"Missing or invalid judgments for {key}.")
        by_id = {image_id: judged[code] for code, image_id in row["blind"].items()}
        row["visual_judgment"] = judged
        for group in ("all", key[0]):
            versions = metrics.setdefault(group, {})
            for version in ("before", "after"):
                result = row[version]
                index_match = result["matches_index"]
                first = by_id[result["ids"][0]] if result["ids"] else None
                entry = versions.setdefault(version, {
                    "queries": 0, "responded": 0, "top1_index": 0, "top1_visual": 0,
                    "top1_visual_uncertain": 0, "top5_index_correct": 0, "top5_returned": 0,
                })
                entry["queries"] += 1
                entry["responded"] += bool(result["ids"])
                entry["top1_index"] += bool(index_match and index_match[0])
                entry["top1_visual"] += first == "Y"
                entry["top1_visual_uncertain"] += first == "U"
                entry["top5_index_correct"] += sum(index_match)
                entry["top5_returned"] += len(index_match)
    data["metrics"] = metrics
    write_json(args.output, data)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    run = modes.add_parser("capture")
    run.add_argument("--queries", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    review = modes.add_parser("compare")
    review.add_argument("--before", type=Path, required=True)
    review.add_argument("--after", type=Path, required=True)
    review.add_argument("--out", type=Path, required=True)
    for command in (run, review):
        command.add_argument("--api", default="http://backend-java:8080/visual-search/v1")
    evaluate = modes.add_parser("score")
    evaluate.add_argument("--comparison", type=Path, required=True)
    evaluate.add_argument("--labels", type=Path, required=True)
    evaluate.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    {"capture": capture, "compare": compare, "score": score}[arguments.mode](arguments)
