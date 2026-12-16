"""Freeze 300 Semantic + 300 Composed benchmark cases strictly from H&M human ground truth.

Zero usage of system `metadata_ai` in sampling, query generation, or answer criteria.
"""

from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import random
import re
import unicodedata

HERE = Path(__file__).resolve().parent
GT_CSV = HERE / "hm_ground_truth.csv"
SEED = 20261215
SIZE = 300

# Unambiguous single-label categories & colors for clean query generation
CLEAN_CATEGORIES = (
    "áo thun",
    "áo sơ mi",
    "áo len",
    "áo hoodie",
    "áo khoác",
    "áo ba lỗ",
    "áo polo",
    "quần jean",
    "quần âu",
    "quần short",
    "chân váy",
    "váy đầm",
)
UPPER_AND_DRESS = ("áo thun", "áo sơ mi", "áo len", "áo hoodie", "áo khoác", "áo ba lỗ", "áo polo", "váy đầm")
CLEAN_COLORS = ("đen", "trắng", "xanh dương", "xám", "đỏ", "hồng", "be", "xanh lá", "vàng", "cam", "nâu", "tím")
CLEAN_PATTERNS = ("trơn", "sọc", "caro", "in hình", "chấm bi")
CLEAN_SLEEVES = ("dài tay", "ngắn tay", "sát nách")

VI_STRIP_TABLE = str.maketrans(
    "àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    "ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ",
    "aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd"
    "AAAAAAAAAAAAAAAAAEEEEEEEEEEEIIIIIOOOOOOOOOOOOOOOOOUUUUUUUUUUUYYYYYD",
)


def strip_accents(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(VI_STRIP_TABLE)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_hm_gt() -> dict[int, dict]:
    gt_by_id = {}
    with GT_CSV.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            gt = json.loads(row["gt_json"])
            gt_by_id[int(row["image_id"])] = {
                "image_id": int(row["image_id"]),
                "article_id": row["article_id"],
                "filename": row["original_filename"],
                "checksum": row["checksum"],
                "hm_product_type": row["hm_product_type"],
                "hm_colour_master": row["hm_colour_master"],
                "hm_graphical": row["hm_graphical"],
                "gt": gt,
            }
    return gt_by_id


def clause_eval(gt: dict, clauses: list[dict]) -> bool | None:
    """Evaluate an H&M ground-truth item against disjunctive clauses.

    Returns:
        True  - definitively satisfies at least one clause per H&M human labels
        False - definitively fails all clauses per H&M human labels
        None  - cannot be judged (missing required field in H&M GT, e.g. sleeve not in detail_desc)
    """
    any_unknown = False
    for clause in clauses:
        clause_unknown = False
        clause_failed = False
        for field, allowed in clause.get("values", {}).items():
            actual = gt.get(field) or []
            if not actual:
                clause_unknown = True
                break
            if not any(v in allowed for v in actual):
                clause_failed = True
                break
        if not clause_failed and not clause_unknown:
            for field, denied in clause.get("exclude", {}).items():
                actual = gt.get(field) or []
                if not actual:
                    clause_unknown = True
                    break
                if any(v in denied for v in actual):
                    clause_failed = True
                    break
        if not clause_failed and not clause_unknown:
            return True
        if clause_unknown:
            any_unknown = True
    return None if any_unknown else False


def count_hm_matches(gt_by_id: dict[int, dict], clauses: list[dict], exclude_id: int | None = None) -> int:
    total = 0
    for img_id, item in gt_by_id.items():
        if exclude_id is not None and img_id == exclude_id:
            continue
        if clause_eval(item["gt"], clauses) is True:
            total += 1
    return total


def opt(values: dict, exclude: dict | None = None) -> dict:
    return {
        "values": {k: [v] if isinstance(v, str) else list(v) for k, v in values.items()},
        "exclude": {k: [v] if isinstance(v, str) else list(v) for k, v in (exclude or {}).items()},
    }


def build_semantic_300(rng: random.Random, gt_by_id: dict[int, dict]) -> list[dict]:
    # Precompute counts of clean single-value combos in H&M GT
    cat_color = Counter()
    cat_color_pat = Counter()
    cat_color_sleeve = Counter()
    cat_color_pat_sleeve = Counter()
    cat_color_gender = Counter()

    for item in gt_by_id.values():
        g = item["gt"]
        cats = [c for c in g["category"] if c in CLEAN_CATEGORIES]
        cols = [c for c in g["color"] if c in CLEAN_COLORS]
        pats = [p for p in g["pattern"] if p in CLEAN_PATTERNS]
        slvs = [s for s in g["sleeve"] if s in CLEAN_SLEEVES]
        gens = [x for x in g["gender"] if x in ("nam", "nữ")]
        for cat in cats:
            for col in cols:
                cat_color[(cat, col)] += 1
                for pat in pats:
                    cat_color_pat[(cat, col, pat)] += 1
                if cat in UPPER_AND_DRESS:
                    for slv in slvs:
                        cat_color_sleeve[(cat, col, slv)] += 1
                        for pat in pats:
                            cat_color_pat_sleeve[(cat, col, slv, pat)] += 1
                for gen in gens:
                    cat_color_gender[(cat, col, gen)] += 1

    cases: list[dict] = []
    seen_norm: set[str] = set()

    def add_case(group: str, query: str, clauses: list[dict], hm_count: int) -> bool:
        norm = " ".join(query.casefold().split())
        if norm in seen_norm:
            return False
        seen_norm.add(norm)
        cases.append({
            "id": f"HM-S{len(cases)+1:03d}",
            "group": group,
            "query": query,
            "clauses": clauses,
            "hm_target_count": hm_count,
        })
        return True

    def pick_stratified(pool_counter: Counter, quota: int, min_count: int):
        eligible = [k for k, v in pool_counter.items() if v >= min_count]
        rng.shuffle(eligible)
        by_cat = defaultdict(list)
        for combo in eligible:
            by_cat[combo[0]].append(combo)
        picked = []
        while len(picked) < quota and by_cat:
            cats = sorted(by_cat.keys())
            rng.shuffle(cats)
            for cat in cats:
                if len(picked) >= quota:
                    break
                combo = by_cat[cat].pop()
                if not by_cat[cat]:
                    del by_cat[cat]
                picked.append((combo, pool_counter[combo]))
        return picked

    # 1. category_color (75)
    for (cat, col), cnt in pick_stratified(cat_color, 75, min_count=5):
        add_case("category_color", f"{cat} màu {col}" if rng.random() < 0.35 else f"{cat} {col}",
                 [opt({"category": cat, "color": col})], cnt)

    # 2. unaccented (45) — Vietnamese without diacritics across 2-3 attributes
    unacc_pool = []
    for (cat, col), cnt in cat_color.items():
        if cnt >= 6:
            unacc_pool.append((f"{strip_accents(cat)} {strip_accents(col)}", [opt({"category": cat, "color": col})], cnt, cat))
    for (cat, col, pat), cnt in cat_color_pat.items():
        if cnt >= 5 and pat in ("trơn", "sọc", "caro"):
            unacc_pool.append((f"{strip_accents(cat)} {strip_accents(col)} {strip_accents(pat)}",
                               [opt({"category": cat, "color": col, "pattern": pat})], cnt, cat))
    for (cat, col, slv), cnt in cat_color_sleeve.items():
        if cnt >= 5 and slv in ("dài tay", "ngắn tay"):
            unacc_pool.append((f"{strip_accents(cat)} {strip_accents(col)} {strip_accents(slv)}",
                               [opt({"category": cat, "color": col, "sleeve": slv})], cnt, cat))
    rng.shuffle(unacc_pool)
    unacc_added = 0
    for q, cl, cnt, _ in unacc_pool:
        if unacc_added >= 45:
            break
        if add_case("unaccented", q, cl, cnt):
            unacc_added += 1

    # 3. pattern (60)
    pat_added = 0
    for (cat, col, pat), cnt in pick_stratified(cat_color_pat, 90, min_count=5):
        if pat_added >= 60:
            break
        phr = f"{cat} {pat} màu {col}" if pat != "trơn" and rng.random() < 0.4 else f"{cat} {col} {pat}"
        if add_case("pattern", phr, [opt({"category": cat, "color": col, "pattern": pat})], cnt):
            pat_added += 1

    # 4. sleeve (60)
    slv_added = 0
    for (cat, col, slv), cnt in pick_stratified(cat_color_sleeve, 90, min_count=5):
        if slv_added >= 60:
            break
        phr = f"{cat} {slv} màu {col}" if rng.random() < 0.4 else f"{cat} {col} {slv}"
        if add_case("sleeve", phr, [opt({"category": cat, "color": col, "sleeve": slv})], cnt):
            slv_added += 1

    # 5. multi_attribute (fill to 300 = 60)
    multi_needed = SIZE - len(cases)
    multi_pool = []
    for (cat, col, slv, pat), cnt in cat_color_pat_sleeve.items():
        if cnt >= 5:
            multi_pool.append((f"{cat} {col} {slv} {pat}",
                               [opt({"category": cat, "color": col, "sleeve": slv, "pattern": pat})], cnt))
    for (cat, col, gen), cnt in cat_color_gender.items():
        if cnt >= 6:
            multi_pool.append((f"{cat} {gen} màu {col}",
                               [opt({"category": cat, "color": col, "gender": gen})], cnt))
    rng.shuffle(multi_pool)
    multi_added = 0
    for q, cl, cnt in multi_pool:
        if multi_added >= multi_needed:
            break
        if add_case("multi_attribute", q, cl, cnt):
            multi_added += 1

    if len(cases) != SIZE:
        raise ValueError(f"Expected {SIZE} semantic cases, got {len(cases)}")
    return cases


def build_composed_300(rng: random.Random, gt_by_id: dict[int, dict]) -> list[dict]:
    # Build lookup of H&M items by clean attributes
    items_by_cat = defaultdict(list)
    cat_color_counts = Counter()
    cat_color_pat_counts = Counter()
    cat_color_slv_counts = Counter()
    cat_pat_counts = Counter()

    for item in gt_by_id.values():
        g = item["gt"]
        # Use items with unambiguous single category & single color as clean references
        if len(g["category"]) == 1 and g["category"][0] in CLEAN_CATEGORIES and len(g["color"]) == 1 and g["color"][0] in CLEAN_COLORS:
            cat = g["category"][0]
            col = g["color"][0]
            items_by_cat[cat].append(item)
            cat_color_counts[(cat, col)] += 1
            for p in g["pattern"]:
                if p in CLEAN_PATTERNS:
                    cat_color_pat_counts[(cat, col, p)] += 1
                    cat_pat_counts[(cat, p)] += 1
            if cat in UPPER_AND_DRESS:
                for s in g["sleeve"]:
                    if s in CLEAN_SLEEVES:
                        cat_color_slv_counts[(cat, col, s)] += 1

    all_clean_refs = [it for lst in items_by_cat.values() for it in lst]
    rng.shuffle(all_clean_refs)
    used_refs: set[int] = set()
    cases: list[dict] = []

    def next_ref(predicate):
        for it in all_clean_refs:
            if it["image_id"] in used_refs:
                continue
            if predicate(it):
                return it
        return None

    # 1. change_color (60): explicit change color without naming category in text (tests reference image understanding!)
    #    Wait: ALSO test both implicit ("đổi sang màu X") and explicit ("giữ kiểu {cat}, đổi sang màu X") in separate groups!
    c1 = 0
    for it in all_clean_refs:
        if c1 >= 60:
            break
        if it["image_id"] in used_refs:
            continue
        cat = it["gt"]["category"][0]
        ref_col = it["gt"]["color"][0]
        target_cols = [c for c in CLEAN_COLORS if c != ref_col and cat_color_counts[(cat, c)] >= 6]
        if not target_cols:
            continue
        t_col = rng.choice(target_cols)
        cl = [opt({"category": cat, "color": t_col})]
        q = rng.choice([f"đổi sang màu {t_col}", f"giống mẫu này nhưng màu {t_col}"])
        used_refs.add(it["image_id"])
        cases.append({
            "id": f"HM-C{len(cases)+1:03d}",
            "group": "change_color_implicit",
            "reference_id": it["image_id"],
            "reference_hm": {"category": cat, "color": ref_col, "pattern": it["gt"]["pattern"], "sleeve": it["gt"]["sleeve"]},
            "query": q,
            "clauses": cl,
            "hm_target_count": cat_color_counts[(cat, t_col)],
        })
        c1 += 1

    # 2. keep_category_change_color (60): explicitly keep category + change color
    c2 = 0
    for it in all_clean_refs:
        if c2 >= 60:
            break
        if it["image_id"] in used_refs:
            continue
        cat = it["gt"]["category"][0]
        ref_col = it["gt"]["color"][0]
        target_cols = [c for c in CLEAN_COLORS if c != ref_col and cat_color_counts[(cat, c)] >= 6]
        if not target_cols:
            continue
        t_col = rng.choice(target_cols)
        cl = [opt({"category": cat, "color": t_col})]
        q = f"Giữ kiểu {cat}, đổi sang màu {t_col}."
        used_refs.add(it["image_id"])
        cases.append({
            "id": f"HM-C{len(cases)+1:03d}",
            "group": "keep_category_change_color",
            "reference_id": it["image_id"],
            "reference_hm": {"category": cat, "color": ref_col, "pattern": it["gt"]["pattern"], "sleeve": it["gt"]["sleeve"]},
            "query": q,
            "clauses": cl,
            "hm_target_count": cat_color_counts[(cat, t_col)],
        })
        c2 += 1

    # 3. exclude_pattern (60): reference has a non-solid pattern (sọc, caro, in hình, chấm bi) -> exclude it / switch to trơn
    c3 = 0
    for it in all_clean_refs:
        if c3 >= 60:
            break
        if it["image_id"] in used_refs:
            continue
        cat = it["gt"]["category"][0]
        ref_col = it["gt"]["color"][0]
        pats = [p for p in it["gt"]["pattern"] if p in ("sọc", "caro", "in hình", "chấm bi")]
        if not pats:
            continue
        ref_pat = pats[0]
        if cat_pat_counts[(cat, "trơn")] < 6:
            continue
        if c3 % 2 == 0:
            q = f"Giữ {cat}, bỏ họa tiết {ref_pat}, đổi sang trơn."
            cl = [opt({"category": cat, "pattern": "trơn"}, exclude={"pattern": ref_pat})]
            hm_cnt = cat_pat_counts[(cat, "trơn")]
        else:
            q = f"Giữ {cat}, không lấy họa tiết {ref_pat}."
            cl = [opt({"category": cat}, exclude={"pattern": ref_pat})]
            hm_cnt = count_hm_matches(gt_by_id, cl, exclude_id=it["image_id"])
            if hm_cnt < 6:
                continue
        used_refs.add(it["image_id"])
        cases.append({
            "id": f"HM-C{len(cases)+1:03d}",
            "group": "exclude_pattern",
            "reference_id": it["image_id"],
            "reference_hm": {"category": cat, "color": ref_col, "pattern": it["gt"]["pattern"], "sleeve": it["gt"]["sleeve"]},
            "query": q,
            "clauses": cl,
            "hm_target_count": hm_cnt,
        })
        c3 += 1

    # 4. change_two_attributes (60): keep category + change color AND (sleeve OR pattern)
    c4 = 0
    for it in all_clean_refs:
        if c4 >= 60:
            break
        if it["image_id"] in used_refs:
            continue
        cat = it["gt"]["category"][0]
        ref_col = it["gt"]["color"][0]
        ref_pats = set(it["gt"]["pattern"])
        ref_slvs = set(it["gt"]["sleeve"])

        chosen = None
        if cat in UPPER_AND_DRESS and c4 % 2 == 0:
            opts = [
                (c, s, cnt)
                for (ct, c, s), cnt in cat_color_slv_counts.items()
                if ct == cat and c != ref_col and s not in ref_slvs and cnt >= 5
            ]
            if opts:
                t_col, t_slv, cnt = rng.choice(opts)
                chosen = (
                    f"Giữ {cat}, đổi sang màu {t_col} {t_slv}.",
                    [opt({"category": cat, "color": t_col, "sleeve": t_slv})],
                    cnt,
                )
        if chosen is None:
            opts = [
                (c, p, cnt)
                for (ct, c, p), cnt in cat_color_pat_counts.items()
                if ct == cat and c != ref_col and p not in ref_pats and cnt >= 5
            ]
            if opts:
                t_col, t_pat, cnt = rng.choice(opts)
                chosen = (
                    f"Giữ {cat}, đổi sang màu {t_col} {t_pat}.",
                    [opt({"category": cat, "color": t_col, "pattern": t_pat})],
                    cnt,
                )
        if chosen is None:
            continue
        q, cl, cnt = chosen
        used_refs.add(it["image_id"])
        cases.append({
            "id": f"HM-C{len(cases)+1:03d}",
            "group": "change_two_attributes",
            "reference_id": it["image_id"],
            "reference_hm": {"category": cat, "color": ref_col, "pattern": it["gt"]["pattern"], "sleeve": it["gt"]["sleeve"]},
            "query": q,
            "clauses": cl,
            "hm_target_count": cnt,
        })
        c4 += 1

    # 5. alternatives_or (60): keep category + color_A OR color_B (both != ref_col)
    c5 = 0
    for it in all_clean_refs:
        if c5 >= 60:
            break
        if it["image_id"] in used_refs:
            continue
        cat = it["gt"]["category"][0]
        ref_col = it["gt"]["color"][0]
        target_cols = [c for c in CLEAN_COLORS if c != ref_col and cat_color_counts[(cat, c)] >= 5]
        if len(target_cols) < 2:
            continue
        col_a, col_b = rng.sample(target_cols, 2)
        cl = [opt({"category": cat, "color": [col_a, col_b]})]
        q = f"Giữ {cat}, đổi sang màu {col_a} hoặc {col_b}."
        used_refs.add(it["image_id"])
        cases.append({
            "id": f"HM-C{len(cases)+1:03d}",
            "group": "alternatives_or",
            "reference_id": it["image_id"],
            "reference_hm": {"category": cat, "color": ref_col, "pattern": it["gt"]["pattern"], "sleeve": it["gt"]["sleeve"]},
            "query": q,
            "clauses": cl,
            "hm_target_count": cat_color_counts[(cat, col_a)] + cat_color_counts[(cat, col_b)],
        })
        c5 += 1

    if len(cases) != SIZE:
        raise ValueError(f"Expected {SIZE} composed cases, got {len(cases)} (counts: {c1},{c2},{c3},{c4},{c5})")
    return cases


def main():
    rng = random.Random(SEED)
    gt_by_id = load_hm_gt()
    gt_sha = sha256_file(GT_CSV)

    sem_cases = build_semantic_300(rng, gt_by_id)
    comp_cases = build_composed_300(rng, gt_by_id)

    write_json(HERE / "semantic" / "manifest.json", {
        "module": "semantic",
        "ground_truth_source": "H&M Personalized Fashion Recommendations (articles.csv) — independent human labels, zero metadata_ai used",
        "hm_ground_truth_sha256": gt_sha,
        "hm_labeled_catalog_items": len(gt_by_id),
        "sampling_seed": SEED,
        "cases": sem_cases,
    })
    write_json(HERE / "composed" / "manifest.json", {
        "module": "composed",
        "ground_truth_source": "H&M Personalized Fashion Recommendations (articles.csv) — independent human labels, zero metadata_ai used",
        "hm_ground_truth_sha256": gt_sha,
        "hm_labeled_catalog_items": len(gt_by_id),
        "sampling_seed": SEED,
        "cases": comp_cases,
    })

    print("Semantic 300 groups:", dict(Counter(c["group"] for c in sem_cases)))
    print("Composed 300 groups:", dict(Counter(c["group"] for c in comp_cases)))
    print("Sample semantic:", [(c["id"], c["group"], c["query"]) for c in sem_cases[:5]])
    print("Sample composed:", [(c["id"], c["group"], c["reference_id"], c["query"]) for c in comp_cases[:5]])


if __name__ == "__main__":
    main()
