"""Run the independent H&M Ground-Truth 300-query benchmark against the live Java API.

Grades returned Top-10 image IDs strictly against official H&M `articles.csv` human labels
(`hm_ground_truth.csv`), NEVER against the system's own `metadata_ai`.

For every returned image:
  - True  : H&M human ground truth definitively satisfies the query clause(s)
  - False : H&M human ground truth definitively violates the query clause(s)
  - None  : Returned image is not in H&M (26.9% VN shop catalog) or lacks explicit sleeve in H&M detail_desc

Reports BOTH:
  1. Strict H&M-verified metrics (`hit@k`, `precision@k`, `mrr@10` treating `None` conservatively as False)
  2. Judged-slot accuracy (`verified_precision@k`, `verified_top1_acc` over slots that have H&M ground truth)
  3. Exact H&M coverage rate (`hm_judged_top1_rate`, `hm_judged_top5_rate`) for 100% transparency.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from prepare_hm_300 import HERE, GT_CSV, clause_eval, load_hm_gt, sha256_file, write_json

K = (1, 5, 10)
MODES = ("semantic", "composed")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[max(0, math.ceil(p * len(s)) - 1)], 2)


def request_json(url: str, timeout: float, body: bytes | None = None, content_type: str | None = None) -> dict:
    headers = {"Content-Type": content_type} if content_type else {}
    req = Request(url, data=body, headers=headers)
    started = time.perf_counter()
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.load(resp)
            status = resp.status
        data = payload["data"]
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ValueError("Missing list at data.results")
        ids = [int(row["imageId"]) for row in data["results"][:max(K)]]
        if min(ids, default=1) < 1 or len(set(ids)) != len(ids):
            raise ValueError("Invalid or duplicate result image IDs")
        details = data.get("composedDetails") or {}
        return {
            "ids": ids,
            "http": status,
            "error": None,
            "total_elements": data.get("totalElements"),
            "match_mode": details.get("matchMode") or data.get("matchMode"),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except HTTPError as exc:
        with exc:
            problem = f"HTTP {exc.code}"
        status = exc.code
    except (URLError, OSError, KeyError, ValueError, TypeError) as exc:
        problem = f"{type(exc).__name__}: {str(exc)[:180]}"
        status = None
    return {
        "ids": [],
        "http": status,
        "error": problem,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def exercise(api: str, module: str, case: dict, timeout: float) -> dict:
    query = {"limit": 100, "page": 1, "pageSize": max(K)}
    if module == "semantic":
        query.update(q=case["query"], mode="semantic")
        return request_json(f"{api}/search/text?{urlencode(query)}", timeout)
    fields = urlencode({"imageId": case["reference_id"], "text": case["query"], "imageWeight": "0.6"})
    return request_json(
        f"{api}/search/composed?{urlencode(query)}",
        timeout,
        fields.encode("ascii"),
        "application/x-www-form-urlencoded",
    )


def grade_row(row: dict, case: dict, module: str, gt_by_id: dict[int, dict]) -> None:
    ids = row["ids"]
    verdicts: list[bool | None] = []
    sources: list[str] = []
    ref_id = case.get("reference_id")

    for img_id in ids:
        if ref_id is not None and img_id == ref_id:
            verdicts.append(False)
            sources.append("self_ref")
            continue
        item = gt_by_id.get(img_id)
        if item is None:
            verdicts.append(None)
            sources.append("non_hm")
            continue
        v = clause_eval(item["gt"], case["clauses"])
        verdicts.append(v)
        sources.append("hm_gt" if v is not None else "hm_missing_field")

    row["hm_verdicts"] = verdicts
    row["hm_sources"] = sources
    if module == "composed":
        row["self_reference_leak"] = ref_id in ids


def compute_metrics(rows: list[dict], module: str) -> dict:
    n = len(rows)
    good_lat = [r["elapsed_ms"] for r in rows if not r["error"]]
    out: dict = {
        "queries": n,
        "api_success": len(good_lat),
        "nonempty": sum(bool(r["ids"]) for r in rows),
        "errors": dict(Counter(r["error"] for r in rows if r["error"])),
        "latency_p50_ms": percentile(good_lat, 0.5),
        "latency_p95_ms": percentile(good_lat, 0.95),
        "latency_mean_ms": round(statistics.mean(good_lat), 2) if good_lat else None,
    }
    if not n:
        return out

    # 1. Conservative H&M-verified metrics (None treated as False)
    for k in K:
        hits = sum(any(v is True for v in r["hm_verdicts"][:k]) for r in rows)
        strict_prec = sum(sum(v is True for v in r["hm_verdicts"][:k]) for r in rows) / (k * n)
        out[f"strict_hit@{k}"] = round(hits / n, 4)
        out[f"strict_hits@{k}"] = hits
        out[f"strict_precision@{k}"] = round(strict_prec, 4)

    out["strict_mrr@10"] = round(
        sum(next((1.0 / rank for rank, v in enumerate(r["hm_verdicts"], 1) if v is True), 0.0) for r in rows) / n,
        4,
    )

    # 2. Conditional accuracy over H&M-judged slots (excludes non-H&M / missing-field slots fairly)
    for k in K:
        judged_slots = sum(sum(v is not None for v in r["hm_verdicts"][:k]) for r in rows)
        true_slots = sum(sum(v is True for v in r["hm_verdicts"][:k]) for r in rows)
        total_returned = sum(len(r["hm_verdicts"][:k]) for r in rows)
        out[f"hm_judged_slots@{k}"] = judged_slots
        out[f"hm_returned_slots@{k}"] = total_returned
        out[f"hm_coverage@{k}"] = round(judged_slots / total_returned, 4) if total_returned else 0.0
        out[f"verified_precision@{k}"] = round(true_slots / judged_slots, 4) if judged_slots else None

    # Queries where at least top-1 has H&M GT
    judged_top1_rows = [r for r in rows if r["hm_verdicts"] and r["hm_verdicts"][0] is not None]
    out["verified_top1_queries"] = len(judged_top1_rows)
    out["verified_top1_hits"] = sum(r["hm_verdicts"][0] is True for r in judged_top1_rows)
    out["verified_top1_acc"] = (
        round(out["verified_top1_hits"] / len(judged_top1_rows), 4) if judged_top1_rows else None
    )

    # Queries where at least one of top-5 has H&M GT (for fair hit@5 on H&M-covered queries)
    judged_top5_rows = [r for r in rows if any(v is not None for v in r["hm_verdicts"][:5])]
    out["verified_hit@5_queries"] = len(judged_top5_rows)
    out["verified_hit@5_hits"] = sum(any(v is True for v in r["hm_verdicts"][:5]) for r in judged_top5_rows)
    out["verified_hit@5"] = (
        round(out["verified_hit@5_hits"] / len(judged_top5_rows), 4) if judged_top5_rows else None
    )

    if module == "composed":
        out["self_reference_leaks"] = sum(bool(r.get("self_reference_leak")) for r in rows)

    return out


def run_module(args, module: str, gt_by_id: dict[int, dict]) -> None:
    manifest_path = HERE / module / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gt_sha = sha256_file(GT_CSV)
    if gt_sha != manifest["hm_ground_truth_sha256"]:
        raise ValueError("hm_ground_truth.csv changed after manifest creation")

    cases = manifest["cases"]
    out_dir = HERE / module / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    protocol = {
        "module": module,
        "label": args.label,
        "api": args.api,
        "manifest_sha256": sha256_file(manifest_path),
        "hm_ground_truth_sha256": gt_sha,
        "runner_sha256": sha256_file(Path(__file__)),
        "top_k": list(K),
        "timeout_s": args.timeout,
    }
    state_path = out_dir / "run.json"
    if state_path.exists():
        prior = json.loads(state_path.read_text(encoding="utf-8"))
        if prior["protocol"] != protocol:
            raise ValueError(f"Protocol mismatch for existing label {args.label}")
    else:
        prior = {"protocol": protocol, "started_at_utc": utc_now()}
        write_json(state_path, prior)

    journal = out_dir / "rows.jsonl"
    rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
    if len(rows) > len(cases) or any(r["case_id"] != c["id"] for r, c in zip(rows, cases)):
        raise ValueError("Journal does not match manifest")

    if len(rows) < len(cases):
        for c in cases[:3]:
            warm = exercise(args.api, module, c, args.timeout)
            if warm["error"]:
                raise RuntimeError(f"{module} warmup failed: {warm['error']}")

    consec_errors = 0
    with journal.open("a", encoding="utf-8") as fh:
        for case in cases[len(rows):]:
            row = {
                "case_id": case["id"],
                "group": case["group"],
                "query": case["query"],
                **exercise(args.api, module, case, args.timeout),
            }
            if "reference_id" in case:
                row["reference_id"] = case["reference_id"]
            grade_row(row, case, module, gt_by_id)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            rows.append(row)
            consec_errors = consec_errors + 1 if row["error"] else 0
            if len(rows) % 50 == 0 or row["error"]:
                print(f"{module} {len(rows)}/{len(cases)} {row['case_id']} {row['error'] or 'OK'}", flush=True)
            if consec_errors >= 5:
                raise RuntimeError(f"{module}: 5 consecutive errors")

    by_group = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)

    summary = {
        **prior,
        "finished_at_utc": utc_now(),
        "complete": True,
        "all": compute_metrics(rows, module),
        "by_group": {g: compute_metrics(g_rows, module) for g, g_rows in sorted(by_group.items())},
    }
    write_json(out_dir / "summary.json", summary)
    print(f"{module} DONE:", json.dumps(summary["all"], ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", choices=(*MODES, "all"))
    parser.add_argument("--api", default="http://127.0.0.1:8080/visual-search/v1")
    parser.add_argument("--label", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    args.api = args.api.rstrip("/")
    gt_by_id = load_hm_gt()
    for mod in MODES if args.module == "all" else (args.module,):
        run_module(args, mod, gt_by_id)


if __name__ == "__main__":
    main()
