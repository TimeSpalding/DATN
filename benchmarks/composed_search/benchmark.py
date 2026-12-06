"""Compare two Composed Search API deployments using caption judgments."""

import argparse
import csv
import hashlib
import json
import math
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = Path(__file__).with_name("cases.tsv")
DEFAULT_CATALOG = ROOT / "scripts/import_datacard.sql"
TOP_K = (1, 5, 10)
REQUEST_PARAMETERS = {"page": 1, "pageSize": 10, "limit": 100}
IMAGE_WEIGHT = 0.6
CASE_FIELDS = ("case_id", "group", "reference_filename", "query", "known_target_filenames", "judgment")


@dataclass(frozen=True)
class Case:
    case_id: str
    group: str
    reference_filename: str
    query: str
    target_filenames: tuple[str, ...]
    judgment: str


def load_cases(path, catalog):
    catalog_filenames = set(re.findall(r"^-- Item \d+: (\S+)$", catalog, re.MULTILINE))
    if not catalog_filenames:
        raise ValueError("Catalog SQL is missing the Datacard item headers")

    cases = []
    case_ids = set()
    seen_queries = set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if not set(CASE_FIELDS).issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: missing case columns")
        for line, row in enumerate(reader, start=2):
            if not all(row[field] and row[field].strip() for field in CASE_FIELDS):
                raise ValueError(f"{path}:{line}: empty required value")
            targets = tuple(target.strip() for target in row["known_target_filenames"].split("|"))
            case = Case(row["case_id"], row["group"], row["reference_filename"], row["query"], targets, row["judgment"])
            if not all(targets):
                raise ValueError(f"{case.case_id}: empty target filename")
            if case.case_id in case_ids or (case.reference_filename, case.query) in seen_queries:
                raise ValueError(f"{path}:{line}: duplicate case or reference/query pair")
            if len(set(targets)) != len(targets) or case.reference_filename in targets:
                raise ValueError(f"{case.case_id}: duplicate target or reference used as a target")
            missing = {case.reference_filename, *targets} - catalog_filenames
            if missing:
                raise ValueError(f"{case.case_id}: missing from catalog: {', '.join(sorted(missing))}")
            cases.append(case)
            case_ids.add(case.case_id)
            seen_queries.add((case.reference_filename, case.query))
    if not cases:
        raise ValueError("No benchmark cases found")
    return cases


def load_image_ids(path, cases):
    required = {name for case in cases for name in (case.reference_filename, *case.target_filenames)}
    image_ids = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"original_filename", "image_id"}.issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: expected original_filename and image_id columns")
        for row in reader:
            name = row["original_filename"]
            if name not in required:
                continue
            image_id = int(row["image_id"] or "0")
            if image_id <= 0 or name in image_ids:
                raise ValueError(f"Invalid or ambiguous indexed image ID for {name}")
            image_ids[name] = image_id

    missing = required - image_ids.keys()
    if missing:
        examples = ", ".join(sorted(missing)[:5])
        raise ValueError(f"{len(missing)} benchmark images are missing from the indexed image export, including {examples}")
    if len(set(image_ids.values())) != len(image_ids):
        raise ValueError("Different benchmark filenames share one image ID")
    return image_ids


def endpoint(base_url):
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment or parts.username:
        raise ValueError("Use a Java API base URL such as http://localhost:8080/visual-search/v1")
    return f"{base_url.rstrip('/')}/search/composed?{urlencode(REQUEST_PARAMETERS)}"


def request_case(url, case, image_ids, timeout):
    fields = urlencode({
        "imageId": image_ids[case.reference_filename],
        "text": case.query,
        "imageWeight": IMAGE_WEIGHT,
    }).encode("ascii")
    request = Request(url, data=fields, headers={"Content-Type": "application/x-www-form-urlencoded"})
    started = time.perf_counter()
    ranked = []
    error = None
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.load(response)
            results = body["data"]["results"]
            if not isinstance(results, list):
                raise ValueError("data.results is not a list")
            ranked = [item["imageId"] for item in results[:max(TOP_K)]]
            if any(type(image_id) is not int or image_id <= 0 for image_id in ranked):
                raise ValueError("Invalid result imageId")
            if len(set(ranked)) != len(ranked):
                raise ValueError("Duplicate result imageId")
            if image_ids[case.reference_filename] in ranked:
                raise ValueError("The reference image appeared in its own results")
    except HTTPError as exc:
        error = f"HTTP {exc.code}"
        exc.close()
    except (URLError, TimeoutError, OSError, KeyError, TypeError, ValueError) as exc:
        error = str(exc)

    elapsed = (time.perf_counter() - started) * 1000
    targets = {image_ids[name] for name in case.target_filenames}
    first_hit = next((rank for rank, image_id in enumerate(ranked, start=1) if image_id in targets), None) if error is None else None
    return {"image_ids": ranked, "first_known_hit_rank": first_hit, "latency_ms": round(elapsed, 3), "error": error}


def hit(run, k):
    rank = run["first_known_hit_rank"]
    return rank is not None and rank <= k


def summarize(runs):
    count = len(runs)
    latency = sorted(run["latency_ms"] for run in runs if run["error"] is None)
    hits = {str(k): sum(hit(run, k) for run in runs) for k in TOP_K}
    return {
        "cases": count,
        "errors": count - len(latency),
        "empty_successful_results": sum(not run["image_ids"] and run["error"] is None for run in runs),
        "known_hit_counts": hits,
        "known_hit_rates": {k: round(value / count, 4) for k, value in hits.items()},
        "known_mrr_at_10": round(sum(1 / (run["first_known_hit_rank"] or math.inf) for run in runs) / count, 4),
        "successful_latency_ms": {
            f"p{percentile}": latency[math.ceil(percentile * len(latency) / 100) - 1] if latency else None
            for percentile in (50, 95)
        },
    }


def paired_summary(rows):
    sections = {version: summarize([row[version] for row in rows]) for version in ("baseline", "candidate")}
    baseline, candidate = sections["baseline"], sections["candidate"]
    comparison = Counter()
    for row in rows:
        before, after = hit(row["baseline"], 5), hit(row["candidate"], 5)
        comparison["gains" if after and not before else "losses" if before and not after else "ties"] += 1
    sections["known_hit_at_5_comparison"] = {
        **{key: comparison[key] for key in ("gains", "losses", "ties")},
        "delta_percentage_points": round(100 * (candidate["known_hit_counts"]["5"] - baseline["known_hit_counts"]["5"]) / len(rows), 2),
    }
    return sections


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_benchmark(args, cases):
    if args.output.exists():
        raise ValueError(f"Output already exists: {args.output}")
    if args.warmup < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("Warmup must be at least 1 and timeout must be positive")
    urls = {"baseline": endpoint(args.baseline_url), "candidate": endpoint(args.candidate_url)}
    if urls["baseline"] == urls["candidate"]:
        raise ValueError("Baseline and candidate must have different API URLs")
    image_ids = load_image_ids(args.image_map, cases)
    for index in range(args.warmup):
        case = cases[index % len(cases)]
        for version, url in urls.items():
            warmup = request_case(url, case, image_ids, args.timeout)
            if warmup["error"] is not None or not warmup["image_ids"]:
                detail = warmup["error"] or "empty results"
                raise ValueError(f"Warmup failed for {version} on {case.case_id}: {detail}")

    rows = []
    for index, case in enumerate(cases):
        row = {
            **asdict(case),
            "reference_image_id": image_ids[case.reference_filename],
            "known_target_image_ids": [image_ids[name] for name in case.target_filenames],
        }
        order = tuple(urls) if index % 2 == 0 else tuple(reversed(urls))
        for version in order:
            row[version] = request_case(urls[version], case, image_ids, args.timeout)
        rows.append(row)

    overall = paired_summary(rows)
    failed = any(overall[version]["errors"] for version in urls)
    report = {
        "status": "partial" if failed else "complete",
        "versions": {"baseline": args.baseline_label, "candidate": args.candidate_label},
        "request_parameters": REQUEST_PARAMETERS | {"imageWeight": IMAGE_WEIGHT, "warmup": args.warmup, "timeout_seconds": args.timeout},
        "cases_sha256": sha256(args.cases),
        "catalog_sql_sha256": sha256(args.catalog_sql),
        "image_map_sha256": sha256(args.image_map),
        "overall": overall,
        "by_group": {group: paired_summary([row for row in rows if row["group"] == group]) for group in sorted({case.group for case in cases})},
        "cases": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps(overall, indent=2))
    print(f"Report saved to {args.output}")
    return 2 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--catalog-sql", type=Path, default=DEFAULT_CATALOG)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Validate the frozen case manifest against the catalog SQL")
    run = commands.add_parser("run", help="Run the same cases against two Java API deployments")
    run.add_argument("--baseline-url", required=True)
    run.add_argument("--candidate-url", required=True)
    run.add_argument("--baseline-label", default="baseline")
    run.add_argument("--candidate-label", default="candidate")
    run.add_argument("--image-map", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--timeout", type=float, default=60)
    run.add_argument("--warmup", type=int, default=2)
    args = parser.parse_args()
    try:
        cases = load_cases(args.cases, args.catalog_sql.read_text(encoding="utf-8-sig"))
        if args.command == "run":
            return run_benchmark(args, cases)
        groups = dict(sorted(Counter(case.group for case in cases).items()))
        print(json.dumps({"cases": len(cases), "groups": groups, "cases_sha256": sha256(args.cases)}, indent=2))
        return 0
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(1, f"Benchmark error: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
