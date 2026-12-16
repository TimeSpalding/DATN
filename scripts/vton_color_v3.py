"""Reference source for V3 color restoration in the API and benchmark notebooks."""

import logging

import numpy as np
from PIL import Image
from scipy import ndimage
from skimage.color import deltaE_ciede2000

V3_MIN_RECOVERY_FRAME_FRACTION = 0.05
V3_DELTA_E_GATE = 20.0
COLOR_LOGGER = logging.getLogger("uvicorn.error")


def compute_padding_inner_box(orig_w, orig_h, target_w, target_h):
    scale = min(target_w / float(orig_w), target_h / float(orig_h))
    nw = max(1, int(round(orig_w * scale)))
    nh = max(1, int(round(orig_h * scale)))
    x0 = max(0, (target_w - nw) // 2)
    y0 = max(0, (target_h - nh) // 2)
    return [x0, y0, min(target_w, x0 + nw), min(target_h, y0 + nh)]


def parse_schp_maps(automasker, img_pil, diagnostics=None):
    w, h = img_pil.size
    for lip_name, atr_name in (("process_schp_lip", "process_schp_atr"),
                               ("schp_lip", "schp_atr"),
                               ("schp_processor_lip", "schp_processor_atr")):
        lip = getattr(automasker, lip_name, None)
        atr = getattr(automasker, atr_name, None)
        if callable(lip) and callable(atr):
            if diagnostics is not None:
                diagnostics["schp_path"] = "direct"
            lip_pil, atr_pil = lip(img_pil), atr(img_pil)
            break
    else:
        if diagnostics is not None:
            diagnostics["schp_path"] = "preprocess_image"
        prep = automasker.preprocess_image(img_pil)
        lip_pil, atr_pil = prep["schp_lip"], prep["schp_atr"]
    if lip_pil.size != (w, h):
        lip_pil = lip_pil.resize((w, h), Image.NEAREST)
    if atr_pil.size != (w, h):
        atr_pil = atr_pil.resize((w, h), Image.NEAREST)
    return np.asarray(lip_pil), np.asarray(atr_pil)


def extract_worn_garment_mask(automasker, gen_pil, inpaint_mask_pil, category, diagnostics=None):
    inpaint_np = np.asarray(inpaint_mask_pil.convert("L")) > 127
    dil_inpaint = ndimage.binary_dilation(inpaint_np, structure=np.ones((15, 15), dtype=bool))
    try:
        lip, atr = parse_schp_maps(automasker, gen_pil, diagnostics)
        if category == "overall":
            g_lip = np.isin(lip, [5, 6, 7, 9, 10, 12])
            g_atr = np.isin(atr, [4, 5, 6, 7])
        else:
            g_lip = np.isin(lip, [5, 6, 7, 10])
            g_atr = np.isin(atr, [4, 7])
        g_mask = ndimage.binary_fill_holes((g_lip | g_atr) & dil_inpaint)
        if int(g_mask.sum()) >= 400:
            if diagnostics is not None:
                diagnostics["worn_mask_source"] = "schp"
            return Image.fromarray((g_mask.astype(np.uint8) * 255), mode="L")
    except Exception as e:
        print(f"[WARN] SCHP worn mask fallback: {e}", flush=True)
    eroded = ndimage.binary_erosion(inpaint_np, structure=np.ones((9, 9), dtype=bool))
    use_m = eroded if int(eroded.sum()) >= 200 else inpaint_np
    if diagnostics is not None:
        diagnostics["worn_mask_source"] = "inpaint_fallback"
    return Image.fromarray((use_m.astype(np.uint8) * 255), mode="L")


def srgb_to_lab(rgb_uint8):
    rgb = np.clip(rgb_uint8.astype(np.float32) / 255.0, 0.0, 1.0)
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    X = lin[:, :, 0] * 0.4124564 + lin[:, :, 1] * 0.3575761 + lin[:, :, 2] * 0.1804375
    Y = lin[:, :, 0] * 0.2126729 + lin[:, :, 1] * 0.7151522 + lin[:, :, 2] * 0.0721750
    Z = lin[:, :, 0] * 0.0193339 + lin[:, :, 1] * 0.1191920 + lin[:, :, 2] * 0.9503041
    xr, yr, zr = X / 0.95047, Y / 1.00000, Z / 1.08883
    eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
    fx = np.where(xr > eps, np.cbrt(xr), (kap * xr + 16.0) / 116.0)
    fy = np.where(yr > eps, np.cbrt(yr), (kap * yr + 16.0) / 116.0)
    fz = np.where(zr > eps, np.cbrt(zr), (kap * zr + 16.0) / 116.0)
    return np.stack([116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)], axis=-1)


def lab_to_srgb_gamut_safe(lab):
    L = np.clip(lab[:, :, 0], 0.0, 100.0)
    a0, b0 = lab[:, :, 1], lab[:, :, 2]
    eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
    fy = (L + 16.0) / 116.0
    Y = np.where(L > kap * eps, fy ** 3, L / kap)

    def _ab_to_lin(scale):
        a, b = a0 * scale, b0 * scale
        fx, fz = fy + a / 500.0, fy - b / 200.0
        xr = np.where(fx ** 3 > eps, fx ** 3, (116.0 * fx - 16.0) / kap)
        zr = np.where(fz ** 3 > eps, fz ** 3, (116.0 * fz - 16.0) / kap)
        X, Z = xr * 0.95047, zr * 1.08883
        r = X * 3.2404542 - Y * 1.5371385 - Z * 0.4985314
        g = -X * 0.9692660 + Y * 1.8760108 + Z * 0.0415560
        bl = X * 0.0556434 - Y * 0.2040259 + Z * 1.0572252
        return r, g, bl

    r, g, bl = _ab_to_lin(1.0)
    oog = (r < -1e-4) | (r > 1.0001) | (g < -1e-4) | (g > 1.0001) | (bl < -1e-4) | (bl > 1.0001)
    if np.any(oog):
        lo = np.zeros_like(L, dtype=np.float32)
        hi = np.ones_like(L, dtype=np.float32)
        for _ in range(6):
            mid = 0.5 * (lo + hi)
            rm, gm, bm = _ab_to_lin(mid)
            ok = (rm >= -1e-4) & (rm <= 1.0001) & (gm >= -1e-4) & (gm <= 1.0001) & (bm >= -1e-4) & (bm <= 1.0001)
            lo = np.where(ok, mid, lo)
            hi = np.where(ok, hi, mid)
        r, g, bl = _ab_to_lin(np.where(oog, lo, 1.0))

    lin = np.clip(np.stack([r, g, bl], axis=-1), 0.0, 1.0)
    srgb = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * (np.maximum(lin, 1e-12) ** (1.0 / 2.4)) - 0.055)
    return np.clip(np.round(srgb * 255.0), 0, 255).astype(np.uint8)


def segment_cloth_fg_host(cloth_rgb_np, inner_box):
    h, w, _ = cloth_rgb_np.shape
    x0, y0, x1, y1 = inner_box
    crop = cloth_rgb_np[y0:y1, x0:x1]
    ch, cw, _ = crop.shape
    lab = srgb_to_lab(crop)
    bw = max(2, min(6, min(ch, cw) // 40))
    bmask = np.zeros((ch, cw), dtype=bool)
    bmask[:bw, :] = bmask[-bw:, :] = bmask[:, :bw] = bmask[:, -bw:] = True
    blab = lab[bmask]
    bright = blab[blab[:, 0] > 60.0]
    bg_med = np.median(bright if len(bright) >= 50 else blab, axis=0)
    thr = 5.5 if bg_med[0] > 93.0 else 8.0
    bg_cand = np.linalg.norm(lab - bg_med[None, None, :], axis=-1) < thr
    lbl, _ = ndimage.label(bg_cand)
    bids = np.unique(lbl[bmask])
    bids = bids[bids > 0]
    fg = ndimage.binary_fill_holes(~np.isin(lbl, bids))
    if fg.mean() < 0.08 or fg.mean() > 0.98:
        yy, xx = np.ogrid[:ch, :cw]
        fg = (((xx - cw / 2.0) / (0.35 * cw)) ** 2 + ((yy - ch / 2.0) / (0.38 * ch)) ** 2) <= 1.0
    fg_er = ndimage.binary_erosion(fg, structure=np.ones((5, 5), dtype=bool))
    if int(fg_er.sum()) < 200:
        fg_er = fg
    full = np.zeros((h, w), dtype=bool)
    full[y0:y1, x0:x1] = fg_er
    return full


def normalized_gaussian_in_mask(arr2d, mask_bool, sigma):
    m = mask_bool.astype(np.float32)
    num = ndimage.gaussian_filter(arr2d.astype(np.float32) * m, sigma=sigma)
    den = ndimage.gaussian_filter(m, sigma=sigma)
    return np.where(den > 1e-4, num / np.maximum(den, 1e-4), arr2d)


def apply_v3_color_restoration(gen_rgb, cloth_rgb, cloth_fg_mask, worn_garment_mask, inpaint_mask, de00_gate=V3_DELTA_E_GATE, dark_L_thr=35.0, strength=0.90):
    work_mask = worn_garment_mask & inpaint_mask
    if int(work_mask.sum()) < 250 or int(cloth_fg_mask.sum()) < 200:
        return gen_rgb, False, None

    lab_c = srgb_to_lab(cloth_rgb)
    lab_g = srgb_to_lab(gen_rgb)

    core_g = ndimage.binary_erosion(work_mask, structure=np.ones((5, 5), dtype=bool))
    if int(core_g.sum()) < 150:
        core_g = work_mask

    pts_c = lab_c[cloth_fg_mask]
    pts_g = lab_g[core_g]
    med_c = np.median(pts_c, axis=0)
    med_g = np.median(pts_g, axis=0)

    # Ngưỡng kích hoạt thống nhất theo chuẩn CIEDE2000 >= de00_gate (20.0)
    raw_de00 = float(deltaE_ciede2000(med_c[None, :], med_g[None, :])[0])
    if raw_de00 < float(de00_gate):
        return gen_rgb, False, raw_de00

    L_c_vals = pts_c[:, 0]
    L_g_vals = pts_g[:, 0]
    frac_bright_c = float(np.mean(L_c_vals > (med_c[0] + 24.0)))
    frac_dark_c = float(np.mean(L_c_vals < (med_c[0] - 24.0)))
    has_bright_motif_on_dark = (med_c[0] < float(dark_L_thr)) and (frac_bright_c >= 0.008)
    has_dark_motif_on_light = (med_c[0] > 55.0) and (frac_dark_c >= 0.008)

    if has_bright_motif_on_dark:
        cut_c = float(np.percentile(L_c_vals, max(75.0, (1.0 - frac_bright_c * 1.35) * 100.0)))
        cut_g = float(np.percentile(L_g_vals, max(75.0, (1.0 - frac_bright_c * 1.35) * 100.0)))
        c_body = pts_c[pts_c[:, 0] <= cut_c]
        g_body = pts_g[pts_g[:, 0] <= cut_g]
    elif has_dark_motif_on_light:
        cut_c = float(np.percentile(L_c_vals, min(25.0, frac_dark_c * 1.35 * 100.0)))
        cut_g = float(np.percentile(L_g_vals, min(25.0, frac_dark_c * 1.35 * 100.0)))
        c_body = pts_c[pts_c[:, 0] >= cut_c]
        g_body = pts_g[pts_g[:, 0] >= cut_g]
    else:
        c_body, g_body = pts_c, pts_g

    if len(c_body) < 80:
        c_body = pts_c
    if len(g_body) < 80:
        g_body = pts_g

    tgt_med = np.median(c_body, axis=0)
    src_med = np.median(g_body, axis=0)

    tgt_iqr_L = max(3.2, float(np.percentile(c_body[:, 0], 75) - np.percentile(c_body[:, 0], 25)))
    src_iqr_L = max(3.2, float(np.percentile(g_body[:, 0], 75) - np.percentile(g_body[:, 0], 25)))
    scale_base_L = float(np.clip(tgt_iqr_L / src_iqr_L, 0.28, 1.08))

    sigma_g = max(3.0, min(gen_rgb.shape[:2]) / 90.0)
    sigma_c = max(3.0, min(cloth_rgb.shape[:2]) / 90.0)

    L_gen = lab_g[:, :, 0]
    L_base = normalized_gaussian_in_mask(L_gen, work_mask, sigma=sigma_g)
    L_detail = L_gen - L_base

    L_c_base = normalized_gaussian_in_mask(lab_c[:, :, 0], cloth_fg_mask, sigma=sigma_c)
    L_c_detail_vals = (lab_c[:, :, 0] - L_c_base)[cloth_fg_mask]
    L_g_detail_vals = L_detail[core_g]
    iqr_hf_c = max(1.2, float(np.percentile(L_c_detail_vals, 80) - np.percentile(L_c_detail_vals, 20)))
    iqr_hf_g = max(1.2, float(np.percentile(L_g_detail_vals, 80) - np.percentile(L_g_detail_vals, 20)))
    detail_gain = float(np.clip((iqr_hf_c / iqr_hf_g) * 1.15, 0.35, 0.96))

    L_mapped = tgt_med[0] + (L_base - src_med[0]) * scale_base_L + L_detail * detail_gain
    max_L_allow = min(98.0, max(tgt_med[0] + 28.0, float(np.percentile(c_body[:, 0], 98)) + 8.0))
    L_mapped = np.clip(L_mapped, max(1.5, tgt_med[0] - 12.0), max_L_allow)

    a_base = normalized_gaussian_in_mask(lab_g[:, :, 1], work_mask, sigma=sigma_g)
    b_base = normalized_gaussian_in_mask(lab_g[:, :, 2], work_mask, sigma=sigma_g)
    a_detail = lab_g[:, :, 1] - a_base
    b_detail = lab_g[:, :, 2] - b_base

    chroma_tgt = float(np.hypot(tgt_med[1], tgt_med[2]))
    if tgt_med[0] < 26.0 and chroma_tgt < 6.5:
        ab_scale, ab_hf_scale = 0.18, 0.35
    else:
        ab_scale, ab_hf_scale = 0.55, 0.70

    a_mapped = tgt_med[1] + (a_base - src_med[1]) * ab_scale + a_detail * ab_hf_scale
    b_mapped = tgt_med[2] + (b_base - src_med[2]) * ab_scale + b_detail * ab_hf_scale

    w_motif_keep = np.zeros_like(L_gen, dtype=np.float32)
    interior_mask = ndimage.binary_erosion(work_mask, iterations=5)
    if int(interior_mask.sum()) < 100:
        interior_mask = core_g
    if has_bright_motif_on_dark:
        local_contrast = L_gen - normalized_gaussian_in_mask(L_gen, work_mask, sigma=sigma_g * 2.5)
        s_abs = np.clip((L_gen - (src_med[0] + 20.0)) / 10.0, 0.0, 1.0)
        s_loc = np.clip((local_contrast - 9.0) / 10.0, 0.0, 1.0)
        w_motif_keep = np.clip(np.minimum(s_abs, s_loc) * interior_mask.astype(np.float32), 0.0, 0.96)
    elif has_dark_motif_on_light:
        local_contrast = normalized_gaussian_in_mask(L_gen, work_mask, sigma=sigma_g * 2.5) - L_gen
        s_abs = np.clip(((src_med[0] - 20.0) - L_gen) / 10.0, 0.0, 1.0)
        s_loc = np.clip((local_contrast - 9.0) / 10.0, 0.0, 1.0)
        w_motif_keep = np.clip(np.minimum(s_abs, s_loc) * interior_mask.astype(np.float32), 0.0, 0.92)

    eroded_1 = ndimage.binary_erosion(work_mask, structure=np.ones((3, 3), dtype=bool))
    alpha = ndimage.gaussian_filter(eroded_1.astype(np.float32), sigma=1.6)
    alpha = alpha * work_mask.astype(np.float32) * float(strength) * (1.0 - w_motif_keep)
    alpha = np.clip(alpha, 0.0, 1.0)

    lab_out = lab_g.copy()
    lab_out[:, :, 0] = lab_g[:, :, 0] * (1.0 - alpha) + L_mapped * alpha
    lab_out[:, :, 1] = lab_g[:, :, 1] * (1.0 - alpha) + a_mapped * alpha
    lab_out[:, :, 2] = lab_g[:, :, 2] * (1.0 - alpha) + b_mapped * alpha

    rgb_out = lab_to_srgb_gamut_safe(lab_out)
    rgb_out = np.where(inpaint_mask[:, :, None], rgb_out, gen_rgb)
    changed = not np.array_equal(rgb_out, gen_rgb)
    return rgb_out, bool(changed), raw_de00


def recover_white_fabric(rgb, original, *, support=None):
    # Catalog photos with a flat light background can preserve weak cloth edges missed by IS-Net.
    height,width=original.shape
    reduced=(max(16,width//4),max(16,height//4))
    thumb=np.asarray(Image.fromarray(rgb).resize(reduced,Image.Resampling.BOX),dtype=np.int16)
    border=np.concatenate((thumb[:3].reshape(-1,3),thumb[-3:].reshape(-1,3),
                           thumb[:,:3].reshape(-1,3),thumb[:,-3:].reshape(-1,3)))
    colors,counts=np.unique(border,axis=0,return_counts=True)
    background=colors[int(counts.argmax())]
    border_distance=np.max(np.abs(border-background),axis=1)
    if background.min()<200 or np.mean(border_distance<=2)<0.88:
        return original.copy(),False
    distance=np.max(np.abs(thumb-background),axis=2)
    edge_support=distance>=max(3.0,float(np.quantile(border_distance,0.97))+2)
    seed=original if support is None else (original|support)
    seed_small=np.asarray(Image.fromarray(seed).resize(reduced,Image.Resampling.NEAREST))
    joined=ndimage.binary_closing(edge_support|seed_small,iterations=3)
    labels,num=ndimage.label(joined)
    agreement=np.bincount(labels[seed_small],minlength=num+1)
    if len(agreement)<2 or not agreement[1:].any():
        return original.copy(),False
    body=ndimage.binary_fill_holes(labels==(int(agreement[1:].argmax())+1))
    if body.mean()>0.90 or (body&seed_small).sum()<0.72*seed_small.sum():
        return original.copy(),False
    silhouette=np.asarray(Image.fromarray(body).resize((width,height),Image.Resampling.NEAREST))
    white=(rgb.min(axis=2)>=218)&((rgb.max(axis=2).astype(np.int16)-rgb.min(axis=2))<=24)
    return original|(silhouette&white),True


def limited_recovery(rgb, original, minimum_fraction, *, support=None):
    proposed, flat = recover_white_fabric(rgb, original, support=support)
    count = int((proposed & ~original).sum())
    used = proposed if count >= minimum_fraction * original.size else original
    return used, flat, count


def prepare_v3_masks(automasker, result, cloth, original_cloth_size, raw_mask, category, diagnostics=None):
    """Return the recovered reference mask, predicted worn mask and edit allowance."""
    reference = np.asarray(cloth.convert("RGB"))
    allowed = np.asarray(raw_mask.convert("L")) > 127
    inner_box = compute_padding_inner_box(*original_cloth_size, *cloth.size)
    cloth_mask = segment_cloth_fg_host(reference, inner_box)
    cloth_mask, _, _ = limited_recovery(reference, cloth_mask, V3_MIN_RECOVERY_FRAME_FRACTION)
    worn = np.asarray(extract_worn_garment_mask(automasker, result, raw_mask, category, diagnostics)) > 127
    return cloth_mask, worn, allowed


def restore_tryon_result(
    result, cloth, original_cloth_size, raw_mask, category, mask_mode, *,
    automasker, prepared_masks=None, diagnostics=None,
):
    """Apply the deployed V3 color stage for standard upper-body try-on."""
    if category != "upper" or mask_mode != "baseline":
        return result, "out-of-scope"

    try:
        generated = np.asarray(result.convert("RGB"))
        reference = np.asarray(cloth.convert("RGB"))
        cloth_mask, worn, allowed = (
            prepare_v3_masks(automasker, result, cloth, original_cloth_size, raw_mask, category, diagnostics)
            if prepared_masks is None else prepared_masks
        )
        work = worn & allowed
        restored, edited, gate_delta = apply_v3_color_restoration(generated, reference, cloth_mask, work, allowed)
        if diagnostics is not None:
            diagnostics["v3_gate_deltae00"] = gate_delta
            diagnostics["v3_gate_passed"] = gate_delta >= V3_DELTA_E_GATE if gate_delta is not None else None
        if edited:
            restored = np.where(work[..., None], restored, generated)
            if not np.array_equal(restored, generated):
                return Image.fromarray(restored), "applied"
        return result, "unchanged"
    except Exception:
        COLOR_LOGGER.exception("V3 color restoration failed; returning the CatVTON image.")
        return result, "error"
