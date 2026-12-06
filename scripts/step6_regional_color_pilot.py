"""Evaluate per-color Lab correction on the cached VITON-HD development set."""

import argparse
import ast
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from step6_lab_distribution import ciede2000, palette_distance, region_split


def load_v3(notebook):
    """Load the benchmark's CPU functions without running its Kaggle cells."""
    cells = json.loads(notebook.read_text(encoding="utf-8-sig"))["cells"]
    names = {
        "srgb_to_lab", "lab_to_srgb_gamut_safe", "normalized_gaussian_in_mask",
        "apply_v3_color_restoration", "recover_white_fabric", "limited_recovery",
    }
    source = next(''.join(cell["source"]) for cell in cells
                  if "def limited_recovery(" in ''.join(cell["source"]))
    functions = [node for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef) and node.name in names]
    if {function.name for function in functions} != names:
        raise ValueError("The V3 and recovery functions could not be located in the notebook.")
    env = {"np": np, "ndimage": ndimage, "Image": Image, "deltaE_ciede2000": ciede2000}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(notebook), "exec"), env)
    return env


def hue_regions(lab, mask):
    """Return eight Lab hue sectors and leave neutral and deep-shadow pixels unassigned."""
    light, a, b = np.moveaxis(lab, -1, 0)
    hue = np.degrees(np.arctan2(b, a))
    sector = (np.floor((hue + 22.5) / 45).astype(np.int8) % 8) + 1
    return np.where(mask & (light >= 22) & (np.hypot(a, b) >= 14), sector, 0)


def color_error(source, target):
    return float(ciede2000(np.median(source, axis=0), np.median(target, axis=0)))


def correct_regions(image, reference_lab, cloth_mask, work, v3):
    original = v3["srgb_to_lab"](image)
    source_regions = hue_regions(original, work)
    target_regions = hue_regions(reference_lab, cloth_mask)
    output = image.copy()
    measured = []
    for sector in range(1, 9):
        source = source_regions == sector
        target = target_regions == sector
        source_fit, source_eval = region_split(ndimage.binary_erosion(source, iterations=2))
        target_fit, target_eval = region_split(ndimage.binary_erosion(target, iterations=2))
        if min(source_fit.sum(), source_eval.sum(), target_fit.sum(), target_eval.sum()) < 150:
            continue
        source_fraction = source.sum() / work.sum()
        target_fraction = target.sum() / cloth_mask.sum()
        ratio = source_fraction / target_fraction
        fit_source, fit_target = original[source_fit], reference_lab[target_fit]
        fit_delta = color_error(fit_source, fit_target)
        edit = bool(1 / 3 <= ratio <= 3 and min(source_fraction, target_fraction) >= 0.02 and fit_delta >= 6)
        if edit:
            shift = np.median(fit_target, axis=0) - np.median(fit_source, axis=0)
            shift = np.clip(shift, (-16, -14, -14), (16, 14, 14))
            weights = ndimage.gaussian_filter(ndimage.binary_erosion(source, iterations=2).astype(np.float32), 2)
            adjusted = original[source] + 0.75 * weights[source, None] * shift
            output[source] = v3["lab_to_srgb_gamut_safe"](adjusted[None])[0]
        measured.append((sector, edit, source_eval, target_eval))

    result = v3["srgb_to_lab"](output)
    audits = []
    for sector, edit, source_eval, target_eval in measured:
        target = reference_lab[target_eval]
        audits.append({
            "hue_sector": sector,
            "edited": edit,
            "evaluated_pixels": int(source_eval.sum()),
            "before": color_error(original[source_eval], target),
            "after": color_error(result[source_eval], target),
        })
    return output, original, result, audits


def evaluate(archive, v3):
    manifest = next(name for name in archive.namelist() if name.endswith("_pairs.csv"))
    pairs = list(csv.DictReader(io.StringIO(archive.read(manifest).decode("utf-8-sig"))))
    first = pairs[0]["pair_id"] + ".png"
    prefix = next(name.rsplit("/BL/", 1)[0] for name in archive.namelist() if name.endswith("/BL/" + first))

    def read(pair_id, tag, mode="RGB"):
        with Image.open(io.BytesIO(archive.read(f"{prefix}/{tag}/{pair_id}.png"))) as image:
            return np.asarray(image.convert(mode))

    rows, previews = [], {}
    for pair in pairs:
        key = pair["pair_id"]
        ref, base = (read(key, tag) for tag in ("clip_cloth", "BL"))
        ref_old, worn, allowed = (read(key, tag, "L") > 127 for tag in ("clip_cloth_fg", "clip_worn_fg", "mask"))
        cloth_mask, _, _ = v3["limited_recovery"](ref, ref_old, 0.05)
        work = worn & allowed
        restored, _, _ = v3["apply_v3_color_restoration"](base, ref, cloth_mask, work, allowed)
        restored = np.where(work[..., None], restored, base)
        reference = v3["srgb_to_lab"](ref)
        output, before, after, regions = correct_regions(restored, reference, cloth_mask, work, v3)
        changed = np.any(output != restored, axis=2)
        if np.any(changed & ~work):
            raise RuntimeError(f"Region correction altered pixels outside the garment mask for {key}.")
        score_mask = region_split(ndimage.binary_erosion(work, iterations=2))[1]
        target_mask = region_split(ndimage.binary_erosion(cloth_mask, iterations=2))[1]
        if min(score_mask.sum(), target_mask.sum()) < 50:
            raise ValueError(f"Insufficient evaluation area for {key}.")
        target = reference[target_mask]
        row = {
            "pair_id": key,
            "pixels_changed": int(changed.sum()),
            "deltae_before": color_error(before[score_mask], target),
            "deltae_after": color_error(after[score_mask], target),
            "palette_before": palette_distance(before[score_mask], target),
            "palette_after": palette_distance(after[score_mask], target),
            "regions": regions,
        }
        rows.append(row)
        if changed.any():
            photos = [Image.fromarray(array) for array in (ref, restored, output)]
            for photo in photos:
                photo.thumbnail((210, 280), Image.Resampling.LANCZOS)
            previews[key] = photos
        if len(rows) % 25 == 0:
            print(f"{len(rows)}/{len(pairs)} pairs", flush=True)
    return rows, previews


def write_contact_sheet(rows, previews, path):
    edited = [row for row in rows if row["pixels_changed"]]
    ranked = sorted(edited, key=lambda row: row["palette_after"] - row["palette_before"])
    examples = [*ranked[:3], *ranked[max(3, len(ranked) - 3):]]
    if not examples:
        return
    sheet = Image.new("RGB", (654, 308 * len(examples)), "white")
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(examples):
        pair = row["pair_id"]
        for j, (label, photo) in enumerate(zip(("Reference", "V3 + white recovery", "Regional pilot"), previews[pair])):
            x, y = 218 * j, 308 * i
            draw.text((x + 4, y + 4), f"{pair}  {label}", fill="black")
            sheet.paste(photo, (x + 4, y + 22))
    sheet.save(path, quality=94)


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=root / "results  step6_benchmark.zip")
    parser.add_argument("--notebook", type=Path, default=root / "step6_kiem_chung_doc_lap_vai_trang.ipynb")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as archive:
        rows, previews = evaluate(archive, load_v3(args.notebook))
    regions = [region for row in rows for region in row["regions"]]
    summary = {
        "protocol": "Exploratory evaluation on the cached 100-pair VITON-HD development set. Fixed hue sectors and thresholds. Separate spatial tiles for fitting and scoring. Recovered reference masks and cached output masks are estimates.",
        "pairs": len(rows),
        "edited_pairs": len(previews),
        "mean_deltae_before": float(np.mean([row["deltae_before"] for row in rows])),
        "mean_deltae_after": float(np.mean([row["deltae_after"] for row in rows])),
        "mean_palette_before": float(np.mean([row["palette_before"] for row in rows])),
        "mean_palette_after": float(np.mean([row["palette_after"] for row in rows])),
        "measurable_regions": len(regions),
        "edited_regions": sum(region["edited"] for region in regions),
        "regions_improved_gt_1": sum(region["before"] - region["after"] > 1 for region in regions),
        "regions_worsened_gt_1": sum(region["after"] - region["before"] > 1 for region in regions),
        "regions_initially_within_4": sum(region["before"] <= 4 for region in regions),
        "initially_within_4_worsened_gt_1": sum(region["before"] <= 4 and region["after"] - region["before"] > 1 for region in regions),
        "pixels_changed_outside_work_mask": 0,
    }
    (args.output / "summary.json").write_text(json.dumps({**summary, "per_pair": rows}, indent=2), encoding="utf-8")
    write_contact_sheet(rows, previews, args.output / "examples.jpg")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
