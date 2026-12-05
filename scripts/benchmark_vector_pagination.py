#!/usr/bin/env python3
"""
Scale & Memory Benchmark: Legacy Full-Load + In-Memory Pagination vs DB-Side Offset/Limit Pagination.

Benchmarks 1,000 and 10,000 synthetic vector records across pages 0, 10, and 49 (pageSize=20),
recording tracemalloc peak memory (bytes), serialized JSON payload size (bytes), and latency (ms).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import statistics
import sys
import time
import tracemalloc
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class BenchmarkRow:
    dataset_size: int
    page: int
    page_size: int
    offset: int
    mode: str
    items_returned: int
    total_elements: int
    payload_bytes: int
    peak_memory_bytes: int
    mean_latency_ms: float
    p95_latency_ms: float


def build_synthetic_dataset(num_records: int) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    """Build deterministic synthetic Qdrant hit records and PostgreSQL metadata rows."""
    categories = ("áo thun", "áo sơ mi", "quần jean", "váy", "áo khoác")
    colors = ("đen", "trắng", "xanh dương", "be", "đỏ")
    patterns = ("trơn", "kẻ sọc", "hoa", "carô")
    styles = ("casual", "office", "streetwear")

    qdrant_points: list[dict[str, Any]] = []
    pg_rows: dict[int, dict[str, Any]] = {}
    for idx in range(1, num_records + 1):
        score = round(0.99 - (idx / (num_records * 1.2)) * 0.5, 6)
        meta = {
            "category": categories[idx % len(categories)],
            "color": colors[idx % len(colors)],
            "pattern": patterns[idx % len(patterns)],
            "style": styles[idx % len(styles)],
            "gender": "nữ" if idx % 2 == 0 else "nam",
        }
        qdrant_points.append({"id": idx, "score": score})
        pg_rows[idx] = {
            "imageId": idx,
            "originalFilename": f"item_{idx:05d}.jpg",
            "imageUrl": f"/visual-search/v1/images/{idx}",
            "thumbnailUrl": f"/visual-search/v1/images/{idx}",
            "width": 800,
            "height": 1000,
            "mimeType": "image/jpeg",
            "metadataAi": meta,
        }
    return qdrant_points, pg_rows


def simulate_legacy_full_load(
    qdrant_points: list[dict[str, Any]],
    pg_rows: dict[int, dict[str, Any]],
    page: int,
    page_size: int,
) -> tuple[dict[str, Any], int]:
    """
    Legacy pattern:
      1. Fetch all N ranked points from Vector DB (Python -> Java HTTP/JSON)
      2. Hydrate all N ImageEntity rows from PostgreSQL
      3. Construct full SearchResultItem list in memory
      4. Slice in-memory via subList(fromIndex, toIndex)
    Returns (paginated_response_dict, python_to_java_wire_bytes).
    """
    # Step 1: Python serializes all N ranked items
    ai_payload = json.dumps(
        {
            "results": [{"imageId": p["id"], "score": p["score"]} for p in qdrant_points],
        },
        separators=(",", ":"),
    ).encode("utf-8")

    # Step 2: Java deserializes full ranked list and hydrates all N DB rows
    decoded = json.loads(ai_payload)
    ranked_items = decoded["results"]
    all_ids = [item["imageId"] for item in ranked_items]
    hydrated_by_id = {img_id: dict(pg_rows[img_id]) for img_id in all_ids if img_id in pg_rows}

    full_results = []
    for rank, item in enumerate(ranked_items, start=1):
        row = hydrated_by_id.get(item["imageId"])
        if row is not None:
            full_results.append(
                {
                    "imageId": row["imageId"],
                    "originalFilename": row["originalFilename"],
                    "imageUrl": row["imageUrl"],
                    "thumbnailUrl": row["thumbnailUrl"],
                    "similarityScore": item["score"],
                    "rankPosition": rank,
                    "width": row["width"],
                    "height": row["height"],
                    "mimeType": row["mimeType"],
                }
            )

    # Step 3: In-memory subList slicing
    total_elements = len(full_results)
    total_pages = 0 if total_elements == 0 else math.ceil(total_elements / page_size)
    from_idx = min(page * page_size, total_elements)
    to_idx = min(from_idx + page_size, total_elements)
    page_slice = full_results[from_idx:to_idx]

    response = {
        "results": page_slice,
        "page": page,
        "size": page_size,
        "totalElements": total_elements,
        "totalPages": total_pages,
        "first": page == 0,
        "last": total_pages == 0 or page >= total_pages - 1,
    }
    return response, len(ai_payload)


def simulate_db_side_pagination(
    qdrant_points: list[dict[str, Any]],
    pg_rows: dict[int, dict[str, Any]],
    page: int,
    page_size: int,
) -> tuple[dict[str, Any], int]:
    """
    Scalable DB-side pagination pattern (Issue #29):
      1. Qdrant executes native offset + limit + count (returns <= pageSize hits + totalElements)
      2. Python serializes ONLY <= pageSize items + totalElements + offset
      3. Java hydrates ONLY <= pageSize ImageEntity rows from PostgreSQL
      4. Java attaches DB-paged metadata without in-memory subList
    Returns (paginated_response_dict, python_to_java_wire_bytes).
    """
    offset = page * page_size
    total_elements = len(qdrant_points)
    qdrant_slice = qdrant_points[offset : offset + page_size]

    # Step 1 & 2: Python serializes ONLY the requested page slice
    ai_payload = json.dumps(
        {
            "results": [{"imageId": p["id"], "score": p["score"]} for p in qdrant_slice],
            "totalElements": total_elements,
            "offset": offset,
        },
        separators=(",", ":"),
    ).encode("utf-8")

    # Step 3: Java deserializes <= pageSize items and hydrates ONLY those DB rows
    decoded = json.loads(ai_payload)
    ranked_items = decoded["results"]
    page_ids = [item["imageId"] for item in ranked_items]
    hydrated_by_id = {img_id: dict(pg_rows[img_id]) for img_id in page_ids if img_id in pg_rows}

    page_results = []
    for idx, item in enumerate(ranked_items):
        row = hydrated_by_id.get(item["imageId"])
        if row is not None:
            page_results.append(
                {
                    "imageId": row["imageId"],
                    "originalFilename": row["originalFilename"],
                    "imageUrl": row["imageUrl"],
                    "thumbnailUrl": row["thumbnailUrl"],
                    "similarityScore": item["score"],
                    "rankPosition": offset + idx + 1,
                    "width": row["width"],
                    "height": row["height"],
                    "mimeType": row["mimeType"],
                }
            )

    total_pages = 0 if total_elements == 0 else math.ceil(total_elements / page_size)
    response = {
        "results": page_results,
        "page": page,
        "size": page_size,
        "totalElements": total_elements,
        "totalPages": total_pages,
        "first": page == 0,
        "last": total_pages == 0 or page >= total_pages - 1,
    }
    return response, len(ai_payload)


def measure_case(
    fn,
    qdrant_points: list[dict[str, Any]],
    pg_rows: dict[int, dict[str, Any]],
    dataset_size: int,
    page: int,
    page_size: int,
    mode: str,
    iterations: int,
) -> BenchmarkRow:
    latencies_ms: list[float] = []
    peak_memories: list[int] = []
    last_resp: dict[str, Any] = {}
    last_wire_bytes = 0

    # Warmup
    fn(qdrant_points, pg_rows, page, page_size)

    for _ in range(iterations):
        tracemalloc.start()
        t0 = time.perf_counter()
        resp, wire_bytes = fn(qdrant_points, pg_rows, page, page_size)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        latencies_ms.append(elapsed_ms)
        peak_memories.append(peak)
        last_resp = resp
        last_wire_bytes = wire_bytes

    sorted_lat = sorted(latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, max(0, math.ceil(0.95 * len(sorted_lat)) - 1))

    return BenchmarkRow(
        dataset_size=dataset_size,
        page=page,
        page_size=page_size,
        offset=page * page_size,
        mode=mode,
        items_returned=len(last_resp["results"]),
        total_elements=last_resp["totalElements"],
        payload_bytes=last_wire_bytes,
        peak_memory_bytes=max(peak_memories),
        mean_latency_ms=round(statistics.mean(latencies_ms), 4),
        p95_latency_ms=round(sorted_lat[p95_idx], 4),
    )


def run_benchmark(
    sizes: list[int],
    pages: list[int],
    page_size: int,
    iterations: int,
) -> list[BenchmarkRow]:
    rows: list[BenchmarkRow] = []
    for n in sizes:
        qdrant_points, pg_rows = build_synthetic_dataset(n)
        for page in pages:
            rows.append(
                measure_case(
                    simulate_legacy_full_load,
                    qdrant_points,
                    pg_rows,
                    n,
                    page,
                    page_size,
                    "legacy_full_load",
                    iterations,
                )
            )
            rows.append(
                measure_case(
                    simulate_db_side_pagination,
                    qdrant_points,
                    pg_rows,
                    n,
                    page,
                    page_size,
                    "db_side_pagination",
                    iterations,
                )
            )
    return rows


def format_table(rows: list[BenchmarkRow]) -> str:
    header = (
        f"{'N':>7} | {'Page':>4} | {'Mode':<18} | {'Items':>5} | "
        f"{'Payload (B)':>11} | {'Peak Mem (KiB)':>14} | {'Mean (ms)':>9} | {'p95 (ms)':>9}"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for r in rows:
        lines.append(
            f"{r.dataset_size:>7} | {r.page:>4} | {r.mode:<18} | {r.items_returned:>5} | "
            f"{r.payload_bytes:>11,} | {r.peak_memory_bytes / 1024.0:>14.2f} | "
            f"{r.mean_latency_ms:>9.4f} | {r.p95_latency_ms:>9.4f}"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark legacy full-load vs DB-side vector pagination."
    )
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000])
    parser.add_argument("--pages", type=int, nargs="+", default=[0, 10, 49])
    parser.add_argument("--page-size", type=int, default=20)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--format", choices=["table", "json", "csv"], default="table")
    parser.add_argument("--json-out", type=str, default=None, help="Optional file path to write JSON summary")
    parser.add_argument("--csv-out", type=str, default=None, help="Optional file path to write CSV summary")
    args = parser.parse_args()

    rows = run_benchmark(args.sizes, args.pages, args.page_size, args.iterations)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump([asdict(r) for r in rows], f, indent=2)

    if args.csv_out:
        with open(args.csv_out, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(asdict(rows[0]).keys()))
            writer.writeheader()
            for r in rows:
                writer.writerow(asdict(r))

    if args.format == "json":
        print(json.dumps([asdict(r) for r in rows], indent=2))
    elif args.format == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(asdict(rows[0]).keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow(asdict(r))
        print(buf.getvalue().strip())
    else:
        print(format_table(rows))
        print()
        for n in args.sizes:
            leg = [r for r in rows if r.dataset_size == n and r.mode == "legacy_full_load"]
            pag = [r for r in rows if r.dataset_size == n and r.mode == "db_side_pagination"]
            if leg and pag:
                avg_leg_mem = statistics.mean(r.peak_memory_bytes for r in leg)
                avg_pag_mem = statistics.mean(r.peak_memory_bytes for r in pag)
                avg_leg_wire = statistics.mean(r.payload_bytes for r in leg)
                avg_pag_wire = statistics.mean(r.payload_bytes for r in pag)
                avg_leg_lat = statistics.mean(r.mean_latency_ms for r in leg)
                avg_pag_lat = statistics.mean(r.mean_latency_ms for r in pag)
                print(
                    f"Summary N={n}: "
                    f"peak_mem {avg_leg_mem/1024:.1f} KiB -> {avg_pag_mem/1024:.1f} KiB "
                    f"({avg_leg_mem/max(avg_pag_mem,1):.1f}x reduction), "
                    f"wire {avg_leg_wire:,.0f} B -> {avg_pag_wire:,.0f} B "
                    f"({avg_leg_wire/max(avg_pag_wire,1):.1f}x reduction), "
                    f"latency {avg_leg_lat:.3f} ms -> {avg_pag_lat:.3f} ms "
                    f"({avg_leg_lat/max(avg_pag_lat,1e-6):.1f}x speedup)"
                )

    return 0


if __name__ == "__main__":
    sys.exit(main())
