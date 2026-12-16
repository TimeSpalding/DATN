"""Build independent H&M human ground-truth table for the 8,060 H&M images in the live catalog.

Strictly uses ONLY official H&M `articles.csv` fields (zero usage of system `metadata_ai`).
"""

from collections import Counter
import csv
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
RAW_HM = HERE / "raw" / "articles.csv"
LIVE_CATALOG = HERE.parent / "visual_search_300" / "catalog_attributes.csv"
OUT_GT = HERE / "hm_ground_truth.csv"


def map_category(row: dict) -> list[str]:
    pt = (row.get("product_type_name") or "").strip()
    gg = (row.get("garment_group_name") or "").strip()
    ga = (row.get("graphical_appearance_name") or "").strip()
    desc = (row.get("detail_desc") or "").lower()
    prod = (row.get("prod_name") or "").lower()

    if pt == "T-shirt":
        return ["áo thun"]
    if pt == "Top":
        if "polo" in prod or "polo" in desc:
            return ["áo polo"]
        if "crop" in prod or "cropped" in desc:
            return ["áo croptop", "áo thun"]
        return ["áo thun"]
    if pt == "Polo shirt":
        return ["áo polo"]
    if pt == "Shirt":
        return ["áo sơ mi"]
    if pt == "Blouse":
        if "shirt" in prod or ("collar" in desc and "button" in desc):
            return ["áo sơ mi"]
        return ["áo sơ mi"]
    if pt in ("Sweater", "Cardigan"):
        if gg == "Knitwear" or any(w in desc for w in ("knit", "jumper", "cardigan", "wool")):
            return ["áo len"]
        return ["áo len"]
    if pt == "Hoodie":
        return ["áo hoodie"]
    if pt == "Vest top":
        return ["áo ba lỗ"]
    if pt == "Jacket":
        return ["áo khoác"]
    if pt == "Coat":
        return ["áo choàng", "áo khoác"]
    if pt == "Blazer":
        return ["đồ vest"]
    if pt == "Trousers":
        if gg == "Trousers Denim" or ga == "Denim" or "jeans" in desc or "denim" in desc:
            return ["quần jean"]
        return ["quần âu"]
    if pt == "Shorts":
        return ["quần short"]
    if pt == "Skirt":
        return ["chân váy"]
    if pt == "Dress":
        return ["váy đầm"]
    return []


def map_color(row: dict) -> list[str]:
    master = (row.get("perceived_colour_master_name") or "").strip()
    group = (row.get("colour_group_name") or "").strip()

    if group == "Off White":
        return ["trắng", "be"]
    mapping = {
        "Black": ["đen"],
        "White": ["trắng"],
        "Blue": ["xanh dương"],
        "Grey": ["xám"],
        "Red": ["đỏ"],
        "Pink": ["hồng"],
        "Beige": ["be"],
        "Green": ["xanh lá"],
        "Yellow": ["vàng"],
        "Orange": ["cam"],
        "Brown": ["nâu"],
        "Lilac Purple": ["tím"],
        "Khaki green": ["xanh lá", "nâu", "be"],
        "Turquoise": ["xanh dương", "xanh lá"],
        "Mole": ["nâu", "xám", "be"],
        "Yellowish Green": ["xanh lá", "vàng"],
    }
    return mapping.get(master, [])


def map_pattern(row: dict) -> list[str]:
    ga = (row.get("graphical_appearance_name") or "").strip()
    desc = (row.get("detail_desc") or "").lower()

    if ga == "Stripe":
        return ["sọc"]
    if ga == "Check":
        return ["caro"]
    if ga == "Dot":
        return ["chấm bi"]
    if ga in ("Front print", "Placement print"):
        return ["in hình"]
    if ga == "All over pattern":
        if any(w in desc for w in ("floral", "flower")):
            return ["hoa", "in hình"]
        if "stripe" in desc:
            return ["sọc"]
        if "check" in desc or "plaid" in desc:
            return ["caro"]
        if "dot" in desc:
            return ["chấm bi"]
        return ["in hình"]
    if ga in ("Solid", "Melange", "Denim", "Chambray", "Treatment", "Slub", "Other structure"):
        if any(w in desc for w in ("printed", "print ", "motif", "striped", "checked", "polka")):
            return []
        return ["trơn"]
    return []


def map_sleeve(row: dict) -> list[str]:
    desc = (row.get("detail_desc") or "").lower()
    has_long = bool(re.search(r"\blong[- ]sleeve[ds]?\b|\blong sleeves\b", desc))
    has_short = bool(re.search(r"\bshort[- ]sleeve[ds]?\b|\bshort sleeves\b", desc))
    has_none = bool(re.search(r"\bsleeveless\b", desc))
    found = []
    if has_long:
        found.append("dài tay")
    if has_short:
        found.append("ngắn tay")
    if has_none:
        found.append("sát nách")
    # Only return when unambiguous (exactly 1 sleeve type mentioned)
    return found if len(found) == 1 else []


def map_gender(row: dict) -> list[str]:
    ig = (row.get("index_group_name") or "").strip()
    sec = (row.get("section_name") or "").lower()
    if ig == "Menswear":
        return ["nam"]
    if ig in ("Ladieswear", "Divided"):
        return ["nữ"]
    if ig == "Baby/Children":
        return ["trẻ em"]
    if ig == "Sport":
        if "men" in sec and "women" not in sec:
            return ["nam"]
        if "ladies" in sec or "women" in sec:
            return ["nữ"]
    return []


def main():
    with RAW_HM.open(encoding="utf-8") as f:
        hm_by_id = {r["article_id"].zfill(10): r for r in csv.DictReader(f)}

    rows_out = []
    agree = Counter()
    total = Counter()

    with LIVE_CATALOG.open(encoding="utf-8-sig") as f:
        for cat_row in csv.DictReader(f):
            fn = cat_row["original_filename"]
            m = re.fullmatch(r"([0-9]{10})\.jpg", fn)
            if not m or m.group(1) not in hm_by_id:
                continue
            aid = m.group(1)
            hm = hm_by_id[aid]
            gt = {
                "category": map_category(hm),
                "color": map_color(hm),
                "pattern": map_pattern(hm),
                "sleeve": map_sleeve(hm),
                "gender": map_gender(hm),
            }
            rows_out.append({
                "image_id": int(cat_row["image_id"]),
                "article_id": aid,
                "original_filename": fn,
                "checksum": cat_row["checksum"],
                "hm_product_type": hm["product_type_name"],
                "hm_garment_group": hm["garment_group_name"],
                "hm_colour_master": hm["perceived_colour_master_name"],
                "hm_colour_group": hm["colour_group_name"],
                "hm_graphical": hm["graphical_appearance_name"],
                "hm_index_group": hm["index_group_name"],
                "hm_detail_desc": hm["detail_desc"],
                "gt_json": json.dumps(gt, ensure_ascii=False),
            })

            # Diagnostic audit ONLY (never written to gt_json): compare zero-shot metadata_ai vs H&M GT
            pred = json.loads(cat_row["catalog_attributes"] or "{}")
            for field in ("category", "color", "pattern", "sleeve", "gender"):
                if gt[field]:
                    total[field] += 1
                    if pred.get(field) in gt[field]:
                        agree[field] += 1

    with OUT_GT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Wrote {len(rows_out)} H&M ground-truth rows -> {OUT_GT}")
    print("\nDiagnostic audit — Zero-shot FashionCLIP (metadata_ai) vs H&M Human Ground Truth:")
    for field in ("category", "color", "pattern", "sleeve", "gender"):
        t = total[field]
        a = agree[field]
        print(f"  {field:10s}: {a:5d} / {t:5d} ({100.0*a/t:.2f}%)")


if __name__ == "__main__":
    main()
