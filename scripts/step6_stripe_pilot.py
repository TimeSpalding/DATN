"""Test stripe-phase correction on saved CatVTON images after regional correction."""

import argparse
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from step6_lab_distribution import ciede2000
from step6_regional_color_pilot import correct_regions, load_v3
from step6_stripe_transfer import masked_blur, reference_stripe_palette, stripe_evidence, stripe_samples


def tilted_stripe_evidence(lightness, work, residual, confidence):
    """Extend an already detected stripe field to nearby tilted segments."""
    nearby = (ndimage.distance_transform_edt(confidence < 0.36) <= 48) & work
    best_residual, best_confidence = residual.copy(), confidence.copy()
    for angle in (-25, -12, 12, 25):
        rotated_light = ndimage.rotate(lightness, angle, reshape=False, order=1)
        rotated_mask = ndimage.rotate(work, angle, reshape=False, order=0)
        phase, evidence = stripe_evidence(rotated_light, rotated_mask)
        phase = ndimage.rotate(phase, -angle, reshape=False, order=1)
        evidence = ndimage.rotate(evidence, -angle, reshape=False, order=1)
        use_tilt = nearby & (evidence > best_confidence + 0.06)
        best_residual[use_tilt] = phase[use_tilt]
        best_confidence[use_tilt] = evidence[use_tilt]
    return best_residual, best_confidence


def correct_stripes(image, lab, raw_lab, target, raw_colors, source_colors, residual, confidence, work, convert):
    errors = ciede2000(source_colors, target)
    shifts = np.clip(target - source_colors, (-45, -27, -27), (45, 27, 27))
    dark, light = raw_colors[:, 1:]
    chroma = raw_lab[..., 1:]
    axis = dark - light
    t = np.clip(np.sum((chroma - light) * axis, axis=-1) / max(float(axis @ axis), 1e-5), 0, 1)
    distance = np.linalg.norm(chroma - (light + t[..., None] * axis), axis=-1)
    stripe_weight = masked_blur(confidence, work, 3) * np.clip((18 - distance) / 10, 0, 1)
    output = image.copy()
    edited = np.zeros_like(work)
    for phase, direction in enumerate((-1, 1)):
        if errors[phase] < 5:
            continue
        phase_weight = np.clip((direction * residual - 1.5) / 3.5, 0, 1)
        weight = np.clip(stripe_weight * 1.3, 0, 1) * phase_weight
        active = (confidence >= 0.20) & (weight >= 0.12) & work
        output[active] = convert((lab[active] + 0.9 * weight[active, None] * shifts[phase])[None])[0]
        edited |= active
    return output, edited


def evaluate(archive, v3, check_tilted):
    manifest = next(name for name in archive.namelist() if name.endswith("_pairs.csv"))
    pairs = list(csv.DictReader(io.StringIO(archive.read(manifest).decode("utf-8-sig"))))
    first = pairs[0]["pair_id"] + ".png"
    prefix = next(name.rsplit("/BL/", 1)[0] for name in archive.namelist() if name.endswith("/BL/" + first))

    def read(pair_id, tag, mode="RGB"):
        with Image.open(io.BytesIO(archive.read(f"{prefix}/{tag}/{pair_id}.png"))) as image:
            return np.asarray(image.convert(mode))

    to_lab = v3["srgb_to_lab"]
    rows, previews, reference_hits = [], {}, 0
    for pair in pairs:
        key = pair["pair_id"]
        ref = read(key, "clip_cloth")
        ref_mask = read(key, "clip_cloth_fg", "L") > 127
        ref_mask, _, _ = v3["limited_recovery"](ref, ref_mask, 0.05)
        ref_lab = to_lab(ref)
        reference = reference_stripe_palette(ref_lab, ref_mask)
        if reference is None:
            continue
        reference_hits += 1
        raw = read(key, "BL")
        raw_lab = to_lab(raw)
        allowed = read(key, "mask", "L") > 127
        work = (read(key, "clip_worn_fg", "L") > 127) & allowed
        residual, confidence = stripe_evidence(raw_lab[..., 0], work)
        raw_samples = stripe_samples(raw_lab, residual, confidence, work)
        if raw_samples is None:
            continue
        base, _, _ = v3["apply_v3_color_restoration"](raw, ref, ref_mask, work, allowed)
        base = np.where(work[..., None], base, raw)
        regional, _, lab, _ = correct_regions(base, ref_lab, ref_mask, work, v3)
        target, target_eval = reference
        raw_colors, eval_masks = raw_samples
        source_colors, _ = stripe_samples(lab, residual, confidence, work)
        candidate, edit_mask = correct_stripes(regional, lab, raw_lab, target, raw_colors, source_colors,
                                                residual, confidence, work, v3["lab_to_srgb_gamut_safe"])
        changed = np.any(candidate != regional, axis=2)
        if (changed & ~(work & edit_mask)).any():
            raise RuntimeError(f"Unexpected change outside the stripe support for {key}.")

        def measure(colors):
            src = np.array([np.median(colors[mask], axis=0) for mask in eval_masks])
            tgt = np.array([np.median(ref_lab[mask], axis=0) for mask in target_eval])
            return ciede2000(src, tgt).tolist()

        rows.append({"pair_id": key, "white_recovery": measure(to_lab(base)), "regional": measure(lab),
                     "regional_and_stripes": measure(to_lab(candidate)), "changed_pixels": int(changed.sum())})
        previews[key] = ref, regional, candidate
        if check_tilted:
            tilted_phase, tilted_conf = tilted_stripe_evidence(raw_lab[..., 0], work, residual, confidence)
            variant, support = correct_stripes(regional, lab, raw_lab, target, raw_colors, source_colors, tilted_phase,
                                               tilted_conf, work, v3["lab_to_srgb_gamut_safe"])
            tilted_changed = np.any(variant != regional, axis=2)
            if (tilted_changed & ~(work & support)).any():
                raise RuntimeError(f"Tilted stripe correction altered a pixel outside stripe support for {key}.")
            rows[-1]["tilted_stripes"] = measure(to_lab(variant))
            rows[-1]["tilted_changed_pixels"] = int(tilted_changed.sum())
            rows[-1]["added_pixels_vs_horizontal"] = int((tilted_changed & ~changed).sum())
            rows[-1]["extra_confident_pixels"] = int(((tilted_conf >= 0.36) & (confidence < 0.36)).sum())
            previews[key] += (variant,)
        else:
            previews[key] = ref, base, regional, candidate
        print(key, rows[-1], flush=True)
    return len(pairs), reference_hits, rows, previews


def save_examples(previews, path, check_tilted):
    if not previews:
        return
    grid = Image.new("RGB", (920, 316 * len(previews)), "white")
    draw = ImageDraw.Draw(grid)
    labels = "Reference", "V3 + white recovery", "Regional", "Regional + stripe phases"
    if check_tilted:
        labels = "Reference", "Regional", "Horizontal stripes", "Local stripe angles"
    for y, (pair_id, images) in enumerate(previews.items()):
        for x, (label, rgb) in enumerate(zip(labels, images)):
            photo = Image.fromarray(rgb)
            photo.thumbnail((220, 286), Image.Resampling.LANCZOS)
            draw.text((230 * x + 5, 316 * y + 4), f"{pair_id} {label}", fill="black")
            grid.paste(photo, (230 * x + 5, 316 * y + 22))
    grid.save(path, quality=94)


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=root / "results  step6_benchmark.zip")
    parser.add_argument("--notebook", type=Path, default=root / "step6_kiem_chung_doc_lap_vai_trang.ipynb")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tilted-stripes", action="store_true", help="Compare the original stripe pilot with local stripe angles.")
    args = parser.parse_args()
    with ZipFile(args.archive) as archive:
        size, reference_hits, rows, previews = evaluate(archive, load_v3(args.notebook), args.tilted_stripes)
    methods = "white_recovery", "regional", "regional_and_stripes"
    if args.tilted_stripes:
        methods += ("tilted_stripes",)
    means = {method: np.mean([row[method] for row in rows], axis=0).tolist() for method in methods} if rows else {}
    changes = [np.array(row["regional_and_stripes"]) - row["regional"] for row in rows]
    summary = {"development_pairs_screened": size, "reference_stripes_detected": reference_hits,
               "matched_stripe_pairs": len(rows), "edited_pairs": sum(row["changed_pixels"] > 0 for row in rows),
               "mean_deltae00_dark_then_light": means, "improved_phases_gt_1": sum(int((v < -1).sum()) for v in changes),
               "worsened_phases_gt_1": sum(int((v > 1).sum()) for v in changes), "per_pair": rows}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    save_examples(previews, args.output / "examples.jpg", args.tilted_stripes)
    print(json.dumps({key: val for key, val in summary.items() if key != "per_pair"}, indent=2))


if __name__ == "__main__":
    main()
