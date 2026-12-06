"""Compare V3 with masked Lab distribution transfer on cached VITON-HD images."""

import argparse
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from step6_color_guard import cached_image_prefix, color_guard, paired_stats, srgb_to_lab
from step6_stripe_transfer import lab_to_rgb


def ciede2000(left, right):
    """CIEDE2000 with kL=kC=kH=1, following Sharma, Wu and Dalal (2005)."""
    left, right = np.broadcast_arrays(np.asarray(left, dtype=float), np.asarray(right, dtype=float))
    l1, a1, b1 = np.moveaxis(left, -1, 0)
    l2, a2, b2 = np.moveaxis(right, -1, 0)
    c_avg = (np.hypot(a1, b1) + np.hypot(a2, b2)) / 2
    g = (1 - np.sqrt(c_avg**7 / (c_avg**7 + 25**7))) / 2
    a1, a2 = a1 * (1 + g), a2 * (1 + g)
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, a1)) % 360, np.degrees(np.arctan2(b2, a2)) % 360
    h1, h2 = np.where(c1 == 0, 0, h1), np.where(c2 == 0, 0, h2)
    h_diff = h2 - h1
    h_sum = h2 + h1
    zero = c1 * c2 == 0
    dh = np.where(zero, 0, (h_diff + 180) % 360 - 180)
    dh = np.where((h_diff == 180) & ~zero, 180, dh)
    dl, dc = l2 - l1, c2 - c1
    d_h = 2 * np.sqrt(c1 * c2) * np.sin(np.radians(dh / 2))
    l_avg, c_avg = (l1 + l2) / 2, (c1 + c2) / 2
    h_avg = np.where(zero, h_sum, np.where(np.abs(h_diff) <= 180, h_sum / 2, ((h_sum + 360) % 720) / 2))
    h_avg = np.where(~zero & (np.abs(h_diff) > 180) & (h_sum >= 360), (h_sum - 360) / 2, h_avg)
    h = np.radians(h_avg)
    t = 1 - 0.17 * np.cos(h - np.pi / 6) + 0.24 * np.cos(2 * h)
    t += 0.32 * np.cos(3 * h + np.pi / 30) - 0.20 * np.cos(4 * h - 63 * np.pi / 180)
    l_offset = (l_avg - 50) ** 2
    sl = 1 + 0.015 * l_offset / np.sqrt(20 + l_offset)
    sc, sh = 1 + 0.045 * c_avg, 1 + 0.015 * c_avg * t
    theta = 30 * np.exp(-((h_avg - 275) / 25) ** 2)
    rt = -2 * np.sqrt(c_avg**7 / (c_avg**7 + 25**7)) * np.sin(np.radians(2 * theta))
    x, y, z = dl / sl, dc / sc, d_h / sh
    return np.sqrt(np.maximum(0, x * x + y * y + z * z + rt * y * z))


def region_split(mask):
    """Use separate spatial tiles for fitting and scoring within each garment."""
    y, x = np.ogrid[: mask.shape[0], : mask.shape[1]]
    evaluate = ((y // 32 + 2 * (x // 32)) % 3) == 0
    return mask & ~evaluate, mask & evaluate


def evenly_sample(array, maximum):
    if len(array) <= maximum:
        return array
    return array[np.linspace(0, len(array) - 1, maximum, dtype=int)]


def transfer_distribution(base, lab, ref_lab, work, source_fit, reference_fit):
    """Relaxed 1-D quantile transport over several directions in Lab space."""
    background = base.copy()
    source = evenly_sample(lab[source_fit], 6000).copy()
    reference = evenly_sample(ref_lab[reference_fit], 6000)
    pixels = lab[work].copy()
    levels = np.linspace(0.015, 0.985, 129)
    # The first sweep handles the channels separately. Later sweeps also align their joint distribution.
    rng = np.random.default_rng(17)
    directions = np.concatenate([np.eye(3), *(np.linalg.qr(rng.normal(size=(3, 3)))[0].T for _ in range(2))])
    for axis in directions.astype(np.float32):
        x = np.sum(source * axis, axis=1)
        xq = np.quantile(x, levels)
        ref_projection = np.sum(reference * axis, axis=1)
        yq = np.quantile(ref_projection, levels)
        # A flat source range has one stable displacement. The endpoints carry the extreme shadows/highlights.
        within, ids = np.unique(np.round(xq, 4), return_index=True)
        offset = np.clip(yq - xq, -58, 58)[ids]
        if len(within) == 1:
            source += 0.78 * np.median(yq - xq) * axis
            pixels += 0.78 * np.median(yq - xq) * axis
            continue
        source += 0.78 * np.interp(x, within, offset)[:, None] * axis
        projected = np.sum(pixels * axis, axis=1)
        pixels += 0.78 * np.interp(projected, within, offset)[:, None] * axis
    displacement = np.clip(pixels - lab[work], (-58, -49, -49), (58, 49, 49))
    # Smooth the lightness correction, not the image. Re-add the unmodified fine luminance detail.
    shift_l = np.zeros(work.shape, dtype=np.float32)
    shift_l[work] = displacement[:, 0]
    support = ndimage.gaussian_filter(work.astype(np.float32), 1.4)
    displacement[:, 0] = ndimage.gaussian_filter(shift_l, 1.4)[work] / np.maximum(support[work], 1e-5)
    alpha = ndimage.gaussian_filter(ndimage.binary_erosion(work).astype(np.float32), 1.6)
    background[work] = lab_to_rgb(lab[work] + 0.92 * alpha[work, None] * displacement)
    return background


def palette_distance(left, right):
    """Mean 1-D Wasserstein distance on held-out Lab projections."""
    directions = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1], [1, 1, -1], [1, -1, 1]], dtype=np.float32)
    levels = np.linspace(0.02, 0.98, 97)
    left, right = evenly_sample(left, 6000), evenly_sample(right, 6000)
    gaps = []
    for axis in directions:
        axis = axis / np.linalg.norm(axis)
        p, q = (np.quantile(np.sum(chunk * axis, axis=1), levels) for chunk in (left, right))
        gaps.append(np.mean(np.abs(p - q)))
    return float(np.mean(gaps))


def evaluate(artifact, output):
    tested = []
    examples = {}
    preview_ids = ("B-0019", "B-0040", "B-0042", "B-0057", "B-0066", "B-0073", "B-0090")
    with ZipFile(artifact) as cache:
        manifest = list(csv.DictReader(io.StringIO(cache.read("step6_v3_benchmark_per_pair.csv").decode("utf-8-sig"))))
        prefix = cached_image_prefix(cache, manifest[0]["pair_id"])

        def image(tag, pair, mode="RGB"):
            with Image.open(io.BytesIO(cache.read(f"{prefix}/{tag}/{pair}.png"))) as source:
                return np.asarray(source.convert(mode))

        for row in manifest:
            if row["v3_changed"].casefold() != "true":
                continue
            pair = row["pair_id"]
            base, edited, ref = (image(tag, pair) for tag in ("BL", "V3_post", "clip_cloth"))
            inpaint = image("mask", pair, "L") > 127
            work = (image("clip_worn_fg", pair, "L") > 127) & inpaint
            ref_fg = image("clip_cloth_fg", pair, "L") > 127
            core = ndimage.binary_erosion(work, iterations=2)
            if core.sum() < 250:
                core = work
            source_fit, sample = region_split(core)
            reference_fit, ref_sample = region_split(ref_fg)
            if min(source_fit.sum(), sample.sum(), reference_fit.sum(), ref_sample.sum()) < 200:
                raise ValueError(f"Insufficient fitting or evaluation pixels in {pair}.")
            lab, ref_lab = srgb_to_lab(base), srgb_to_lab(ref)
            guard = color_guard(ref_lab, ref_fg, lab, work)["guard_reasons"]
            guarded = "reference_white_excluded" in guard or "worn_top_bottom_disagreement" in guard
            adjusted = base if guarded else transfer_distribution(base, lab, ref_lab, work, source_fit, reference_fit)
            if not np.array_equal(adjusted[~work], base[~work]):
                raise RuntimeError(f"Edited pixels outside the garment region in {pair}.")
            target = ref_lab[ref_sample]
            ref_median = np.median(target, axis=0)
            variants = {"BL": lab, "V3": srgb_to_lab(edited), "distribution": srgb_to_lab(adjusted)}
            scores = {}
            for key, pixels in variants.items():
                area = pixels[sample]
                scores[key] = {
                    "median_color_deltae00": float(ciede2000(np.median(area, axis=0), ref_median)),
                    "palette_distance": palette_distance(area, target),
                }
            changed = int(np.count_nonzero(np.any(adjusted != base, axis=2)))
            tested.append({"pair_id": pair, "guarded": guarded, "guard_reasons": guard,
                           "candidate_changed_pixels": changed, "scores": scores})
            if pair in preview_ids:
                examples[pair] = (ref, base, edited, adjusted)

    score_fields = ("median_color_deltae00", "palette_distance")
    report = {
        "protocol": "Development check on the VITON-HD pairs where V3 changed pixels. Fit and evaluation use disjoint tiles. Garment masks are cached estimates.",
        "evaluated_pairs": len(tested),
        "edited_pairs": sum(r["candidate_changed_pixels"] > 0 for r in tested),
        "comparisons": {
            before: {
                metric: paired_stats((row["scores"][before][metric], row["scores"]["distribution"][metric]) for row in tested)
                for metric in score_fields
            } for before in ("BL", "V3")
        },
        "pairs": tested,
    }
    (output / "step6_lab_distribution_diagnostic.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    labels = ("Ao mau", "CatVTON goc", "V3", "Chuyen phan bo Lab")
    width, height = 200, 192
    canvas = Image.new("RGB", (62 + len(labels) * width, 28 + len(examples) * height), "white")
    draw = ImageDraw.Draw(canvas)
    for i, text in enumerate(labels):
        draw.text((62 + i * width, 7), text, fill="black")
    for j, (pair, photos) in enumerate(examples.items()):
        draw.text((7, 30 + j * height), pair, fill="black")
        for i, pixels in enumerate(photos):
            photo = Image.fromarray(pixels).crop((50, 105, 718, 864))
            photo.thumbnail((width - 5, height - 4), Image.Resampling.LANCZOS)
            canvas.paste(photo, (62 + i * width, 28 + j * height))
    canvas.save(output / "step6_lab_distribution_doi_chieu.png")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    evaluate(args.artifact, args.output)
