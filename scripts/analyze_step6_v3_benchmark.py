"""Summarize paired CatVTON benchmark differences from the Kaggle CSV and JSON."""

import argparse
import csv
import hashlib
import io
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from statistics import fmean


METRICS = {
    "deltae00": ("deltae00_bl", "deltae00_v3", -1),
    "clip_i_foreground": ("clip_i_fg_bl", "clip_i_fg_v3", 1),
    "lpips_outside": ("outside_lpips_bl", "outside_lpips_v3", -1),
}
MANIFEST_COLUMNS = ("pair_id", "person_file", "cloth_file")


def load_run(summary_path, pairs_path):
    summary = json.loads(summary_path.read_text(encoding="utf-8-sig"))
    with pairs_path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    settings = summary["settings"]
    if not rows or len(rows) != settings["sample_count"]:
        raise ValueError("Số dòng CSV không khớp cỡ mẫu trong JSON.")
    if len({row["pair_id"] for row in rows}) != len(rows):
        raise ValueError("CSV chứa mã cặp bị trùng.")
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=MANIFEST_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    if hashlib.sha256(buffer.getvalue().encode()).hexdigest() != settings["manifest_sha256"]:
        raise ValueError("Danh sách cặp trong CSV không khớp mã băm của lượt benchmark.")

    active = []
    for row in rows:
        flag = row["v3_changed"].casefold()
        if flag not in {"true", "false"}:
            raise ValueError(f"Cờ v3_changed không hợp lệ ở {row['pair_id']}.")
        if flag == "true":
            active.append(row)
    outside = sum(int(row["outside_rgb_changed_pixels"]) for row in rows)
    if len(active) != summary["activated_pairs"] or outside != summary["changed_pixels_outside_mask"]:
        raise ValueError("Số ca kích hoạt hoặc số pixel ngoài mask không khớp JSON.")
    return summary, rows, active


def percentile(sorted_values, q):
    index = q * (len(sorted_values) - 1)
    low = int(index)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (index - low) * (sorted_values[high] - sorted_values[low])


def bootstrap_interval(by_cloth):
    clusters = [(sum(values), len(values)) for values in by_cloth.values()]
    if len(clusters) < 2:
        return None
    rng = random.Random(2026)
    estimates = []
    for _ in range(10_000):
        sample = rng.choices(clusters, k=len(clusters))
        estimates.append(sum(total for total, _ in sample) / sum(n for _, n in sample))
    estimates.sort()
    return [percentile(estimates, q) for q in (0.025, 0.975)]


def paired_metric(rows, before_column, after_column, direction):
    changes = []
    by_cloth = defaultdict(list)
    before_values, after_values = [], []
    for row in rows:
        before, after = row[before_column], row[after_column]
        if before == "" and after == "":
            continue
        if before == "" or after == "":
            raise ValueError(f"Thiếu một vế của metric {before_column} ở {row['pair_id']}.")
        before, after = float(before), float(after)
        if not (math.isfinite(before) and math.isfinite(after)):
            raise ValueError(f"Giá trị metric không hữu hạn ở {row['pair_id']}.")
        improvement = direction * (after - before)
        changes.append(improvement)
        before_values.append(before)
        after_values.append(after)
        by_cloth[row["cloth_file"]].append(improvement)
    improved = sum(value > 0 for value in changes)
    worsened = sum(value < 0 for value in changes)
    return {
        "pairs_measured": len(changes),
        "pairs_missing": len(rows) - len(changes),
        "distinct_garments": len(by_cloth),
        "mean_bl": fmean(before_values) if changes else None,
        "mean_v3": fmean(after_values) if changes else None,
        "mean_improvement": fmean(changes) if changes else None,
        "improvement_ci95_bootstrap_by_cloth": bootstrap_interval(by_cloth),
        "improved": improved,
        "worsened": worsened,
        "unchanged": len(changes) - improved - worsened,
    }


def analyze(summary_path, pairs_path):
    summary, rows, active = load_run(summary_path, pairs_path)
    kid = summary["kid"]
    return {
        "pairs": len(rows),
        "activated_pairs": len(active),
        "outside_pixels_changed": summary["changed_pixels_outside_mask"],
        "paired_metrics_positive_is_improvement": {
            group: {name: paired_metric(data, *spec) for name, spec in METRICS.items()}
            for group, data in (("all", rows), ("activated", active))
        },
        "kid_distribution_metric": {
            "BL": kid["BL"],
            "V3_post": kid["V3_post"],
            "improvement": kid["BL"]["mean"] - kid["V3_post"]["mean"],
            "subset_size": kid["subset_size"],
            "subsets": kid["subsets"],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="step6_v3_benchmark_summary.json")
    parser.add_argument("per_pair", type=Path, help="step6_v3_benchmark_per_pair.csv")
    args = parser.parse_args()
    print(json.dumps(analyze(args.summary, args.per_pair), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
