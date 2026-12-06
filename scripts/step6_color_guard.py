"""Evaluate a confidence guard for CatVTON V3 on the cached development set."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
from PIL import Image


def color_guard(cloth_lab, cloth_fg, base_lab, worn_fg):
    """Return all guard decisions and the statistics behind them."""
    cloth_y, cloth_x = np.where(cloth_fg)
    worn_y = np.where(worn_fg)[0]
    if cloth_y.size < 200 or worn_y.size < 250:
        raise ValueError("The color guard requires the same valid masks as V3.")

    cloth_l = cloth_lab[..., 0]
    near_white = (cloth_l > 88) & (np.hypot(cloth_lab[..., 1], cloth_lab[..., 2]) < 14)
    white_in_mask = float(near_white[cloth_fg].mean())
    white_in_box = float(near_white[cloth_y.min():cloth_y.max() + 1, cloth_x.min():cloth_x.max() + 1].mean())
    low_l, high_l = np.percentile(cloth_l[cloth_fg], (10, 90))
    reference_l_range = float(high_l - low_l)

    # Split the worn foreground at the midpoint of its bounding box.
    split_y = (int(worn_y.min()) + int(worn_y.max()) + 1) // 2
    upper = base_lab[:split_y][worn_fg[:split_y]]
    lower = base_lab[split_y:][worn_fg[split_y:]]
    minimum_band = max(100, int(0.10 * worn_y.size))
    worn_band_distance = None
    if min(len(upper), len(lower)) >= minimum_band:
        worn_band_distance = float(np.linalg.norm(np.median(upper, axis=0) - np.median(lower, axis=0)))

    reasons = []
    if white_in_mask < 0.40 and white_in_box - white_in_mask >= 0.35:
        reasons.append("reference_white_excluded")
    if reference_l_range >= 45.0:
        reasons.append("reference_broad_lightness")
    if worn_band_distance is not None and worn_band_distance >= 28.0:
        reasons.append("worn_top_bottom_disagreement")
    return {
        "guard_reasons": reasons,
        "guard_white_fraction_mask": white_in_mask,
        "guard_white_fraction_box": white_in_box,
        "guard_reference_l_range": reference_l_range,
        "guard_worn_band_deltae76": worn_band_distance,
    }


def paired_stats(pairs, *, seed=2026, resamples=10000):
    values = np.asarray(list(pairs), dtype=float).reshape(-1, 2)
    if not len(values):
        return {"count": 0}
    diffs = values[:, 1] - values[:, 0]
    rng = np.random.default_rng(seed)
    samples = rng.choice(diffs, size=(resamples, len(diffs)), replace=True).mean(axis=1)
    return {
        "count": len(values),
        "baseline_mean": float(values[:, 0].mean()),
        "variant_mean": float(values[:, 1].mean()),
        "paired_mean_change": float(diffs.mean()),
        "paired_mean_change_ci95": np.percentile(samples, (2.5, 97.5)).tolist(),
    }


def srgb_to_lab(rgb):
    # Same D65 conversion as the V3 worker. Float32 matches the worker precision.
    x = rgb.astype(np.float32) / 255.0
    x = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
    fx, fy, fz = [np.where(v > eps, np.cbrt(v), (kap * v + 16.0) / 116.0) for v in (x, y, z)]
    return np.stack([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)], axis=-1)


def cached_image_prefix(archive, first_id):
    suffix = f"/clip_cloth_fg/{first_id}.png"
    prefix, = (name.removesuffix(suffix) for name in archive.namelist() if name.endswith(suffix))
    return prefix


def inspect_cached(zip_path):
    def csv_rows(archive, name):
        return list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"))))

    with ZipFile(zip_path) as archive:
        summary = json.loads(archive.read("step6_v3_benchmark_summary.json"))
        raw_manifest = archive.read("step6_v3_benchmark_pairs.csv").decode("utf-8-sig").encode()
        settings = summary["settings"]
        if hashlib.sha256(raw_manifest).hexdigest() != settings["manifest_sha256"]:
            raise ValueError("The cached manifest does not match the V3 summary hash.")
        manifest = csv_rows(archive, "step6_v3_benchmark_pairs.csv")
        metrics = csv_rows(archive, "step6_v3_benchmark_per_pair.csv")
        identity = ("pair_id", "person_file", "cloth_file")
        if len(metrics) != settings["sample_count"] or [tuple(r[k] for k in identity) for r in manifest] != [
            tuple(r[k] for k in identity) for r in metrics
        ] or any(len({r[k] for r in metrics}) != len(metrics) for k in identity):
            raise ValueError("The cached manifest and metrics have different or repeated sample IDs.")
        prefix = cached_image_prefix(archive, manifest[0]["pair_id"])

        def image(group, pair, *, mask=False):
            with Image.open(io.BytesIO(archive.read(f"{prefix}/{group}/{pair}.png"))) as source:
                if mask:
                    return np.asarray(source.convert("L")) > 127
                return np.asarray(source.convert("RGB"))

        rows = []
        for record in metrics:
            pair = record["pair_id"]
            original = image("BL", pair)
            edited = image("V3_post", pair)
            inpaint = image("mask", pair, mask=True)
            pixels_changed = np.any(edited != original, axis=-1)
            is_active = record["v3_changed"].casefold() == "true"
            if bool(pixels_changed.any()) != is_active or (pixels_changed & ~inpaint).any():
                raise ValueError(f"Inconsistent V3 artifact for {pair}.")
            guard = {"guard_reasons": []}
            if is_active:
                cloth = image("clip_cloth", pair)
                cloth_fg = image("clip_cloth_fg", pair, mask=True)
                worn_fg = image("clip_worn_fg", pair, mask=True) & inpaint
                guard = color_guard(srgb_to_lab(cloth), cloth_fg, srgb_to_lab(original), worn_fg)
            use_v3 = is_active and not guard["guard_reasons"]
            row = {"pair_id": pair, "v3_active": is_active, "v4_active": use_v3, **guard}
            for metric in ("deltae00", "clip_i_fg", "outside_lpips"):
                for tag in ("bl", "v3"):
                    val = record[f"{metric}_{tag}"]
                    row[f"{metric}_{tag}"] = float(val) if val else None
                row[f"{metric}_v4"] = row[f"{metric}_{'v3' if use_v3 else 'bl'}"]
            rows.append(row)

    def compare(chosen):
        return {
            variant: {
                metric: paired_stats(
                    (row[f"{metric}_bl"], row[f"{metric}_{variant}"])
                    for row in chosen
                    if row[f"{metric}_bl"] is not None and row[f"{metric}_{variant}"] is not None
                )
                for metric in ("deltae00", "clip_i_fg", "outside_lpips")
            }
            for variant in ("v3", "v4")
        }

    def ablation(use_reason):
        selected = [r for r in rows if use_reason in r["guard_reasons"]]
        return {
            "reverted_pairs": [r["pair_id"] for r in selected],
            **{
                metric: paired_stats(
                    (r[f"{metric}_bl"], r[f"{metric}_bl" if use_reason in r["guard_reasons"] else f"{metric}_v3"])
                    for r in rows
                    if r[f"{metric}_bl"] is not None and r[f"{metric}_v3"] is not None
                )
                for metric in ("deltae00", "clip_i_fg")
            },
        }

    return {
        "protocol": "Exploratory check on the development set. V4 selects exact cached BL or V3 images, so paired scores are reused.",
        "manifest_sha256": settings["manifest_sha256"],
        "v3_active": sum(row["v3_active"] for row in rows),
        "v4_active": sum(row["v4_active"] for row in rows),
        "outside_mask_changed_pixels": 0,
        "all_pairs": compare(rows),
        "same_v3_active_pairs": compare([row for row in rows if row["v3_active"]]),
        "guard_ablations": {
            reason: ablation(reason)
            for reason in ("reference_white_excluded", "reference_broad_lightness", "worn_top_bottom_disagreement")
        },
        "per_pair": rows,
    }


def write_cached_bundle(source_path, bundle_path, report):
    if source_path.resolve() == bundle_path.resolve():
        raise ValueError("Choose a separate path for the V4 bundle.")
    rows = report["per_pair"]
    table = io.StringIO(newline="")
    fields = ("pair_id", "image_source", "guard_reasons", "v3_active", "v4_active",
              "deltae00_bl", "deltae00_v3", "deltae00_v4", "clip_i_fg_bl", "clip_i_fg_v3", "clip_i_fg_v4",
              "outside_lpips_bl", "outside_lpips_v3", "outside_lpips_v4")
    writer = csv.DictWriter(table, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    with TemporaryDirectory(dir=bundle_path.parent) as tmp:
        pending = Path(tmp) / bundle_path.name
        with ZipFile(source_path) as source, ZipFile(pending, "w") as result:
            prefix = cached_image_prefix(source, rows[0]["pair_id"])
            for row in rows:
                pair = row["pair_id"]
                tag = "V3_post" if row["v4_active"] else "BL"
                result.writestr(f"images/V4_guard/{pair}.png", source.read(f"{prefix}/{tag}/{pair}.png"))
                writer.writerow({**row, "image_source": tag, "guard_reasons": "|".join(row["guard_reasons"])})
            result.writestr("step6_color_guard_diagnostic.json", json.dumps(report, indent=2, allow_nan=False) + "\n")
            result.writestr("step6_v4_cached_per_pair.csv", table.getvalue().encode("utf-8-sig"))
            result.writestr("step6_v3_benchmark_pairs.csv", source.read("step6_v3_benchmark_pairs.csv"))
        pending.replace(bundle_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, help="Also save exact V4 PNGs and paired scores to a ZIP.")
    args = parser.parse_args()
    paths = [args.artifact, args.out] if args.bundle is None else [args.artifact, args.out, args.bundle]
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error("Use separate paths for the source archive, report and bundle.")
    report = inspect_cached(args.artifact)
    if args.bundle is not None:
        write_cached_bundle(args.artifact, args.bundle, report)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "per_pair"}, indent=2, allow_nan=False))
