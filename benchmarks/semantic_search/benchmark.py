"""Benchmark Semantic Text Search (GET /search/text?mode=semantic) on the live catalog."""

import argparse
import csv
import hashlib
import io
import json
import math
import random
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_qdrant_metadata(qdrant_url: str, collection: str, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    req = Request(
        f"{qdrant_url.rstrip('/')}/collections/{collection}/points",
        data=json.dumps({"ids": ids, "with_payload": True, "with_vector": False}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=15) as r:
        pts = json.load(r).get("result", [])
    out: dict[int, dict] = {}
    for p in pts:
        payload = p.get("payload") or {}
        meta = payload.get("metadata_ai") if isinstance(payload.get("metadata_ai"), dict) else payload
        out[int(p["id"])] = meta
    return out


def matches_expected(meta: dict, expected: dict[str, list[str]]) -> bool:
    for key, allowed in expected.items():
        val = meta.get(key)
        if not val or val not in allowed:
            return False
    return True


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(p * len(s) / 100.0) - 1))
    return round(float(s[idx]), 2)


def summarize_index(rows: list[dict]) -> dict:
    groups: dict[str, list[dict]] = {"all": rows}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    summary = {}
    for g, items in groups.items():
        n = len(items)
        top1 = sum(1 for r in items if r["matches_index"] and r["matches_index"][0])
        hit5 = sum(1 for r in items if any(r["matches_index"]))
        p5_num = sum(sum(1 for x in r["matches_index"] if x) for r in items)
        p5_den = sum(len(r["matches_index"]) for r in items) or 1
        mrr5 = sum(
            (1.0 / (r["matches_index"].index(True) + 1)) if any(r["matches_index"]) else 0.0
            for r in items
        ) / max(n, 1)
        lats = [r["elapsed_ms"] for r in items]
        summary[g] = {
            "queries": n,
            "responded": sum(1 for r in items if r["ids"]),
            "top1_index_hits": top1,
            "top1_index_rate": round(top1 / max(n, 1), 4),
            "top5_index_hits": p5_num,
            "top5_slots": p5_den,
            "precision_at_5_index": round(p5_num / p5_den, 4),
            "hit_at_5_index": hit5,
            "hit_at_5_index_rate": round(hit5 / max(n, 1), 4),
            "mrr_at_5_index": round(mrr5, 4),
            "latency_p50_ms": percentile(lats, 50),
            "latency_p95_ms": percentile(lats, 95),
            "latency_mean_ms": round(sum(lats) / max(len(lats), 1), 2),
        }
    return summary


def capture(args) -> None:
    with args.queries.open(encoding="utf-8", newline="") as f:
        cases = list(csv.DictReader(f, delimiter="\t"))

    def call_api(query: str) -> tuple[dict, float]:
        qs = urlencode({"q": query, "mode": "semantic", "page": 1, "pageSize": 5, "limit": 100})
        url = f"{args.api.rstrip('/')}/search/text?{qs}"
        t0 = time.perf_counter()
        with urlopen(url, timeout=30) as r:
            data = json.load(r)["data"]
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return data, elapsed

    # Warmup 2 queries
    for w_case in cases[:2]:
        call_api(w_case["query"])

    rows = []
    for case in cases:
        data, elapsed = call_api(case["query"])
        items = data.get("results") or []
        ids = [int(it["imageId"]) for it in items]
        scores = [round(float(it.get("similarityScore") or 0.0), 6) for it in items]
        meta_by_id = fetch_qdrant_metadata(args.qdrant, args.collection, ids)
        expected = json.loads(case["expected_attributes"])
        matches = [matches_expected(meta_by_id.get(i, {}), expected) for i in ids]
        rows.append({
            "case_id": case["case_id"],
            "group": case["group"],
            "query": case["query"],
            "expected_attributes": expected,
            "total_elements": int(data.get("totalElements") or 0),
            "ids": ids,
            "scores": scores,
            "matches_index": matches,
            "metadata": {str(i): meta_by_id.get(i, {}) for i in ids},
            "elapsed_ms": elapsed,
        })
        print(
            f"{case['case_id']} ({case['group']}) | top1_idx={matches[0] if matches else False} "
            f"| p5={sum(matches)}/{len(matches)} | total={rows[-1]['total_elements']:3d} | {elapsed:6.1f}ms | {case['query']}",
            flush=True,
        )

    payload = {
        "label": args.label,
        "api": args.api,
        "query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "index_summary": summarize_index(rows),
        "rows": rows,
    }
    write_json(args.output, payload)
    print("\nSummary:", json.dumps(payload["index_summary"]["all"], ensure_ascii=False, indent=2))


def compare(args) -> None:
    from PIL import Image, ImageDraw, ImageOps

    before, after = read_json(args.before), read_json(args.after)
    if before["query_sha256"] != after["query_sha256"]:
        raise ValueError("Mismatched query_sha256 between before and after.")

    img_cache: dict[int, Image.Image] = {}

    def get_image(image_id: int) -> Image.Image:
        if image_id not in img_cache:
            with urlopen(f"{args.api.rstrip('/')}/images/{image_id}", timeout=15) as r:
                raw = r.read()
            with Image.open(io.BytesIO(raw)) as src:
                img_cache[image_id] = ImageOps.exif_transpose(src).convert("RGB")
        return img_cache[image_id]

    rows = []
    for prev, upd in zip(before["rows"], after["rows"], strict=True):
        cid = prev["case_id"]
        if upd["case_id"] != cid:
            raise ValueError(f"Mismatched case_id order at {cid}")
        top1_union = set(prev["ids"][:1] + upd["ids"][:1])
        blind_ids = sorted(
            top1_union,
            key=lambda iid: hashlib.sha256(f"semantic-blind-v1/{cid}/{iid}".encode()).digest(),
        )
        rows.append({
            "case_id": cid,
            "group": prev["group"],
            "query": prev["query"],
            "expected_attributes": prev["expected_attributes"],
            "before": prev,
            "after": upd,
            "blind": {chr(65 + idx): iid for idx, iid in enumerate(blind_ids)},
        })

    args.out.mkdir(parents=True, exist_ok=True)
    # Render 8 cases per sheet (2 columns x 4 rows)
    for start in range(0, len(rows), 8):
        sheet = Image.new("RGB", (1120, 880), "white")
        draw = ImageDraw.Draw(sheet)
        for idx, row in enumerate(rows[start:start + 8]):
            x = (idx % 2) * 560
            y = (idx // 2) * 220
            draw.rectangle([x + 2, y + 2, x + 556, y + 216], outline="#cccccc")
            draw.text((x + 10, y + 6), f"{row['case_id']} | {row['query']}", fill="black")
            for col, (code, iid) in enumerate(row["blind"].items()):
                left = x + 15 + col * 260
                draw.text((left, y + 26), f"[{code}]", fill="#003399")
                thumb = ImageOps.contain(get_image(iid), (240, 165))
                sheet.paste(thumb, (left + (240 - thumb.width) // 2, y + 44))
        sheet_path = args.out / f"blind-{start // 8 + 1}.png"
        sheet.save(sheet_path)
        print(f"Saved {sheet_path}", flush=True)

    write_json(
        args.out / "comparison.json",
        {
            "query_sha256": before["query_sha256"],
            "before_label": before.get("label", "before"),
            "after_label": after.get("label", "after"),
            "before_index_summary": before["index_summary"],
            "after_index_summary": after["index_summary"],
            "rows": rows,
        },
    )


def score(args) -> None:
    data = read_json(args.comparison)
    labels = read_json(args.labels)
    metrics: dict[str, dict] = {}
    deltas: list[int] = []

    for row in data["rows"]:
        cid = row["case_id"]
        judged = labels[cid]
        if set(judged.keys()) != set(row["blind"].keys()) or any(v not in ("Y", "N", "U") for v in judged.values()):
            raise ValueError(f"Invalid blind judgments for {cid}")
        by_id = {iid: judged[code] for code, iid in row["blind"].items()}
        row["visual_judgment"] = judged

        b_first = by_id[row["before"]["ids"][0]] if row["before"]["ids"] else "N"
        a_first = by_id[row["after"]["ids"][0]] if row["after"]["ids"] else "N"
        deltas.append((1 if a_first == "Y" else 0) - (1 if b_first == "Y" else 0))

        for grp in ("all", row["group"]):
            g_dict = metrics.setdefault(grp, {})
            for ver in ("before", "after"):
                res = row[ver]
                m_idx = res["matches_index"]
                v_top1 = by_id[res["ids"][0]] if res["ids"] else "N"
                entry = g_dict.setdefault(ver, {
                    "queries": 0,
                    "top1_visual_Y": 0,
                    "top1_visual_U": 0,
                    "top1_visual_N": 0,
                    "top1_index_hits": 0,
                    "top5_index_hits": 0,
                    "top5_slots": 0,
                    "hit_at_5_index": 0,
                    "mrr_at_5_index_sum": 0.0,
                    "latencies": [],
                })
                entry["queries"] += 1
                entry[f"top1_visual_{v_top1}"] += 1
                entry["top1_index_hits"] += int(bool(m_idx and m_idx[0]))
                entry["top5_index_hits"] += sum(1 for x in m_idx if x)
                entry["top5_slots"] += len(m_idx)
                entry["hit_at_5_index"] += int(any(m_idx))
                if any(m_idx):
                    entry["mrr_at_5_index_sum"] += 1.0 / (m_idx.index(True) + 1)
                entry["latencies"].append(res["elapsed_ms"])

    for g_dict in metrics.values():
        for entry in g_dict.values():
            n = entry["queries"]
            entry["top1_visual_rate"] = round(entry["top1_visual_Y"] / n, 4)
            entry["top1_index_rate"] = round(entry["top1_index_hits"] / n, 4)
            entry["precision_at_5_index"] = round(entry["top5_index_hits"] / max(entry["top5_slots"], 1), 4)
            entry["hit_at_5_index_rate"] = round(entry["hit_at_5_index"] / n, 4)
            entry["mrr_at_5_index"] = round(entry.pop("mrr_at_5_index_sum") / n, 4)
            lats = entry.pop("latencies")
            entry["latency_p50_ms"] = percentile(lats, 50)
            entry["latency_p95_ms"] = percentile(lats, 95)
            entry["latency_mean_ms"] = round(sum(lats) / n, 2)

    rng = random.Random(2026)
    draws = sorted(sum(rng.choices(deltas, k=len(deltas))) / len(deltas) for _ in range(10000))
    paired = {
        "gains_top1_visual": sum(1 for d in deltas if d > 0),
        "losses_top1_visual": sum(1 for d in deltas if d < 0),
        "ties_top1_visual": sum(1 for d in deltas if d == 0),
        "delta_top1_visual_rate": round(sum(deltas) / len(deltas), 4),
        "bootstrap_95_ci": [round(draws[250], 4), round(draws[9749], 4)],
    }

    data["metrics"] = metrics
    data["paired_top1_visual"] = paired
    write_json(args.output, data)
    print(json.dumps({"all": metrics["all"], "paired_top1_visual": paired}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)

    c = sub.add_parser("capture")
    c.add_argument("--queries", type=Path, required=True)
    c.add_argument("--output", type=Path, required=True)
    c.add_argument("--label", default="run")
    c.add_argument("--api", default="http://127.0.0.1:8080/visual-search/v1")
    c.add_argument("--qdrant", default="http://127.0.0.1:6333")
    c.add_argument("--collection", default="images")

    cmp_p = sub.add_parser("compare")
    cmp_p.add_argument("--before", type=Path, required=True)
    cmp_p.add_argument("--after", type=Path, required=True)
    cmp_p.add_argument("--out", type=Path, required=True)
    cmp_p.add_argument("--api", default="http://127.0.0.1:8080/visual-search/v1")

    sc = sub.add_parser("score")
    sc.add_argument("--comparison", type=Path, required=True)
    sc.add_argument("--labels", type=Path, required=True)
    sc.add_argument("--output", type=Path, required=True)

    args = p.parse_args()
    {"capture": capture, "compare": compare, "score": score}[args.mode](args)
