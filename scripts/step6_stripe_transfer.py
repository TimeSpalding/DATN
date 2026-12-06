"""Experimental two-color transfer for existing stripe patterns in CatVTON outputs."""

import argparse
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from step6_color_guard import cached_image_prefix, srgb_to_lab


def masked_blur(array, mask, sigma):
    weight = ndimage.gaussian_filter(mask.astype(np.float32), sigma)
    return ndimage.gaussian_filter(array * mask, sigma) / np.maximum(weight, 1e-5)


def stripe_evidence(lightness, mask):
    """Find alternating, predominantly horizontal detail inside the garment."""
    soft = masked_blur(lightness, mask, 1.15)
    vertical = soft - masked_blur(soft, mask, (8, 1))
    horizontal = soft - masked_blur(soft, mask, (1, 8))
    core = ndimage.binary_erosion(mask, iterations=5)

    def window(values):
        return ndimage.uniform_filter(np.where(core, values, 0).astype(np.float32), (49, 19))

    coverage = window(1)
    vertical_energy = window(np.abs(vertical))
    horizontal_energy = window(np.abs(horizontal))
    polarity = np.minimum(window(vertical >= 3.0), window(vertical <= -3.0))
    confidence = (
        np.clip((vertical_energy - 2.25) / 2.75, 0, 1)
        * np.clip((vertical_energy / np.maximum(horizontal_energy, 0.25) - 1.25) / 1.25, 0, 1)
        * np.clip((polarity - 0.13) / 0.12, 0, 1)
        * (coverage >= 0.75)
        * core
    )
    return vertical, confidence


def stripe_samples(lab, residual, confidence, mask, *, minimum_pixels=1500):
    """Keep high-confidence dark and light phases separated into fit and evaluation rows."""
    if mask.sum() < 250:
        return None
    support = confidence >= 0.36
    if support.sum() < max(minimum_pixels, 0.10 * mask.sum()):
        return None
    eval_rows = ((np.arange(len(mask))[:, None] // 32) % 3) == 2
    phases = [support & (residual <= -4), support & (residual >= 4)]
    fit = [phase & ~eval_rows for phase in phases]
    evaluation = [phase & eval_rows for phase in phases]
    if min(m.sum() for m in (*fit, *evaluation)) < 100:
        return None
    return np.array([np.median(lab[m], axis=0) for m in fit]), evaluation


def reference_stripe_palette(lab, mask):
    residual, confidence = stripe_evidence(lab[..., 0], mask)
    samples = stripe_samples(lab, residual, confidence, mask)
    if samples is None:
        return None
    dark, light = samples[0]
    if light[0] - dark[0] < 20 or light[0] < 72 or np.linalg.norm(light[1:]) > 14:
        return None
    return samples


def lab_to_rgb(lab):
    """Map Lab colors to sRGB, reducing chroma where the target exceeds the gamut."""
    lightness = np.clip(lab[:, 0], 0, 100)
    a, b = lab[:, 1], lab[:, 2]
    y = (lightness + 16) / 116
    eps, kappa = 216 / 24389, 24389 / 27

    def linear(chroma):
        axes = np.stack((y + a * chroma / 500, y, y - b * chroma / 200), axis=-1)
        xyz = np.where(axes ** 3 > eps, axes ** 3, (116 * axes - 16) / kappa)
        xyz *= np.array([0.95047, 1.0, 1.08883], dtype=np.float32)
        matrix = np.array(
            [[3.2404542, -1.5371385, -0.4985314],
             [-0.9692660, 1.8760108, 0.0415560],
             [0.0556434, -0.2040259, 1.0572252]], dtype=np.float32
        )
        return xyz @ matrix.T

    rgb = linear(1)
    outside = np.any((rgb < -1e-5) | (rgb > 1.00001), axis=1)
    if outside.any():
        lo = np.zeros(len(rgb), dtype=np.float32)
        hi = np.ones_like(lo)
        for _ in range(7):
            mid = (lo + hi) * 0.5
            trial = linear(mid)
            valid = np.all((trial >= -1e-5) & (trial <= 1.00001), axis=1)
            lo = np.where(valid, mid, lo)
            hi = np.where(valid, hi, mid)
        rgb = linear(np.where(outside, lo, 1))
    rgb = np.clip(rgb, 0, 1)
    srgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return np.clip(np.rint(srgb * 255), 0, 255).astype(np.uint8)


def apply_stripe_transfer(base, cloth, cloth_fg, worn_fg, inpaint):
    work = worn_fg & inpaint
    if cloth_fg.sum() < 1500 or work.sum() < 1500:
        return None
    ref_lab = srgb_to_lab(cloth)
    ref = reference_stripe_palette(ref_lab, cloth_fg)
    if ref is None:
        return None
    base_lab = srgb_to_lab(base)
    dy_base, base_confidence = stripe_evidence(base_lab[..., 0], work)
    initial = stripe_samples(base_lab, dy_base, base_confidence, work)
    if initial is None:
        return None

    target, reference_eval = ref
    source, worn_eval = initial
    if float(np.linalg.norm(target - source, axis=1).mean()) < 8:
        return None
    shifts = np.clip(target - source, (-22, -18, -28), (22, 18, 28))
    ab = base_lab[..., 1:]
    dark_ab, light_ab = source[:, 1:]
    line = dark_ab - light_ab
    projection = np.clip(np.sum((ab - light_ab) * line, axis=-1) / max(float(line @ line), 1e-5), 0, 1)
    palette_distance = np.linalg.norm(ab - (light_ab + projection[..., None] * line), axis=-1)
    # Pixels well outside the observed stripe palette can belong to adjacent skin or trims.
    palette_weight = np.clip((18 - palette_distance) / 10, 0, 1)
    weight = masked_blur(base_confidence, work, 4) * palette_weight * work
    active = weight >= 0.12
    phase = np.clip((dy_base[active] + 5) / 10, 0, 1)[:, None]
    local_shifts = (1 - phase) * shifts[0] + phase * shifts[1]
    v5 = base.copy()
    shared = base.copy()
    strength = 0.72 * weight[active, None]
    v5[active] = lab_to_rgb(base_lab[active] + strength * local_shifts)
    shared[active] = lab_to_rgb(base_lab[active] + strength * shifts.mean(axis=0))
    eval_reference = np.array([np.median(ref_lab[m], axis=0) for m in reference_eval])

    def score(image):
        lab = srgb_to_lab(image)
        colors = np.array([np.median(lab[m], axis=0) for m in worn_eval])
        return np.linalg.norm(colors - eval_reference, axis=1).tolist()

    return v5, shared, score, active


def review_grid(examples, path):
    labels = ("ID", "Ao mau", "CatVTON goc", "V3", "Chuyen mau theo soc", "Vung V5 thay doi")
    tile_w, tile_h, gutter = 188, 200, 8
    grid = Image.new("RGB", (78 + (len(labels) - 1) * tile_w, 34 + tile_h * len(examples)), "white")
    title = ImageDraw.Draw(grid)
    for index, label in enumerate(labels):
        title.text((gutter if index == 0 else 78 + (index - 1) * tile_w, 10), label, fill="#172b40")
    for row, (pair, images) in enumerate(examples):
        y = 34 + row * tile_h
        title.text((gutter, y + 8), pair, fill="#172b40")
        for index, rgb in enumerate(images):
            photo = Image.fromarray(rgb).crop((52, 120, 716, 866))
            photo.thumbnail((tile_w - gutter, tile_h - gutter), Image.Resampling.LANCZOS)
            grid.paste(photo, (78 + index * tile_w, y))
    grid.save(path)


def run(artifact, output):
    results = []
    examples = []
    pngs = {}
    with ZipFile(artifact) as archive:
        manifest = list(csv.DictReader(io.StringIO(archive.read("step6_v3_benchmark_pairs.csv").decode("utf-8-sig"))))
        prefix = cached_image_prefix(archive, manifest[0]["pair_id"])

        def load(pair, tag, *, mask=False):
            with Image.open(io.BytesIO(archive.read(f"{prefix}/{tag}/{pair}.png"))) as image:
                if mask:
                    return np.asarray(image.convert("L")) > 127
                return np.asarray(image.convert("RGB"))

        for pair_row in manifest:
            pair = pair_row["pair_id"]
            cloth = load(pair, "clip_cloth")
            base = load(pair, "BL")
            inpaint = load(pair, "mask", mask=True)
            worn = load(pair, "clip_worn_fg", mask=True)
            cloth_fg = load(pair, "clip_cloth_fg", mask=True)
            candidate = apply_stripe_transfer(base, cloth, cloth_fg, worn, inpaint)
            if candidate is None:
                continue
            image, shared, score, active = candidate
            v3 = load(pair, "V3_post")
            changed = np.any(image != base, axis=2)
            if (changed & ~(worn & inpaint)).any():
                raise RuntimeError(f"Unexpected change outside the allowed garment region in {pair}.")
            if not changed.any() or np.array_equal(image, v3):
                continue
            png = io.BytesIO()
            Image.fromarray(image).save(png, format="PNG")
            pngs[f"images/{pair}.png"] = png.getvalue()
            results.append({
                **pair_row, "changed_pixels": int(changed.sum()),
                "changed_outside_work_area": int((changed & ~active).sum()),
                "stripe_phase_deltae76_bl": score(base),
                "stripe_phase_deltae76_v3": score(v3),
                "stripe_phase_deltae76_shared_shift": score(shared),
                "stripe_phase_deltae76_candidate": score(image),
            })
            overlay = base.copy()
            overlay[changed] = np.rint(0.52 * overlay[changed] + 0.48 * np.array([128, 36, 213])).astype(np.uint8)
            examples.append((pair, (cloth, base, v3, image, overlay)))

    phase_error = {}
    for method in ("bl", "v3", "shared_shift", "candidate"):
        scores = np.array([row[f"stripe_phase_deltae76_{method}"] for row in results])
        phase_error[method] = scores.mean(axis=0).tolist() if len(scores) else None
    report = {
        "protocol": "Exploratory comparison on the cached development set. Stripe-phase Lab medians are evaluated on spatial rows not used to fit the shift; phase masks come from the baseline and are fixed across methods.",
        "total_pairs": len(manifest),
        "stripe_candidate_pairs": len(results),
        "mean_deltae76_for_dark_and_light_stripes": phase_error,
        "pairs": results,
    }
    report_text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    report_path = output / "step6_v5_soc_diagnostic.json"
    report_path.write_text(report_text, encoding="utf-8")
    if examples:
        preview = output / "step6_v5_soc_doi_chieu.png"
        review_grid(examples, preview)
        bundle = output / "step6_v5_soc_anh_thu.zip"
        with TemporaryDirectory(dir=output) as tmp:
            pending = Path(tmp) / bundle.name
            with ZipFile(pending, "w") as archive:
                for name, data in pngs.items():
                    archive.writestr(name, data)
                archive.writestr(report_path.name, report_text)
                archive.write(preview, arcname=preview.name)
            pending.replace(bundle)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.artifact, args.output)
