"""Freeze three 300-case manifests against a read-only catalog export."""

from collections import Counter, defaultdict
from pathlib import Path
import csv
import hashlib
import json
import random
import re
import unicodedata


HERE = Path(__file__).resolve().parent
BENCHMARKS = HERE.parent
SIZE = 300
SEED = 20261214
SHAPE = ("sleeve", "neckline", "pattern")
UPPER = ("áo sơ mi", "áo thun", "áo polo", "áo len", "áo khoác", "áo đá bóng", "áo hoodie", "áo ba lỗ")
COLORS = ("đen", "trắng", "xanh dương", "xám", "đỏ", "be", "xanh lá", "hồng", "nâu", "vàng", "tím", "cam")
PATTERNS = ("trơn", "sọc", "caro", "in hình", "hoa", "chấm bi")
SLEEVES = ("dài tay", "ngắn tay", "sát nách")


def table(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".part")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(query):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFC", query.casefold())))


def option(values, exclude=None):
    return {
        "values": {field: [v] if isinstance(v, str) else v for field, v in values.items()},
        "exclude": {field: [v] if isinstance(v, str) else v for field, v in (exclude or {}).items()},
    }


def matches(meta, clauses):
    return any(
        all(meta.get(k) in allowed for k, allowed in c["values"].items())
        and all(meta.get(k) is not None and meta[k] not in denied for k, denied in c["exclude"].items())
        for c in clauses
    )


def load_catalog():
    rows = table(HERE / "catalog_attributes.csv")
    catalog = {}
    for row in rows:
        label = json.loads(row["catalog_attributes"]) or {}
        catalog[int(row["image_id"])] = {
            "filename": row["original_filename"], "checksum": row["checksum"], "attributes": label
        }
    if len(catalog) != len(rows):
        raise ValueError("Catalog contains duplicate image IDs.")
    return catalog


def semantic_cases(rng, catalog):
    path = BENCHMARKS / "semantic_search"
    cases = [
        {"id": row["case_id"], "source": "legacy_queries", "group": row["group"],
         "query": row["query"], "clauses": [option(json.loads(row["expected_attributes"]))]}
        for row in table(path / "queries.tsv", "\t")
    ]
    for row in table(path / "holdout_queries.tsv", "\t"):
        cases.append({"id": f"H-{row['case_id']}", "source": "legacy_holdout", "group": row["group"],
                      "query": row["query"], "review_criteria": row["criteria"]})
    seen = {normalize(row["query"]) for row in cases}
    observed = Counter(
        (m["category"], m["color"], m["sleeve"], m["pattern"])
        for item in catalog.values()
        if all((m := item["attributes"]).get(k) for k in ("category", "color", "sleeve", "pattern"))
    )
    pools = defaultdict(Counter)
    for (cat, color, sleeve, pattern), count in observed.items():
        pools["category_color"][(cat, color)] += count
        if cat in UPPER:
            pools["sleeve"][(cat, color, sleeve)] += count
        pools["pattern"][(cat, color, pattern)] += count
        if cat in UPPER:
            pools["multi_attribute"][(cat, color, sleeve, pattern)] += count
    quotas = {"category_color": 60, "sleeve": 60, "pattern": 60, "multi_attribute": SIZE - len(cases) - 180}
    keys = {
        "category_color": ("category", "color"), "sleeve": ("category", "color", "sleeve"),
        "pattern": ("category", "color", "pattern"), "multi_attribute": ("category", "color", "sleeve", "pattern"),
    }
    for group, quota in quotas.items():
        pool = [values for values, count in pools[group].items() if count >= 4]
        rng.shuffle(pool)
        groups = defaultdict(list)
        for values in pool:
            groups[values[0]].append(values)
        added = 0
        while added < quota and groups:
            for cat in list(groups):
                if added == quota:
                    break
                vals = groups[cat].pop()
                if not groups[cat]:
                    del groups[cat]
                query = " ".join(vals)
                if normalize(query) in seen:
                    continue
                seen.add(normalize(query))
                added += 1
                cases.append({"id": f"S300-{len(cases)+1:03}", "source": "new_catalog",
                              "group": group, "query": query, "clauses": [option(dict(zip(keys[group], vals)))]})
        if added != quota:
            raise ValueError(f"Semantic group {group} has {added}/{quota} distinct cases.")
    return cases


def image_cases(rng, catalog):
    path = BENCHMARKS / "image_search" / "cases.tsv"
    cases = [
        {"id": row["case_id"], "source": "legacy_fixture", "group": row["group"],
         "image_id": int(row["image_id"])}
        for row in table(path, "\t")
    ]
    forbidden = {catalog[row["image_id"]]["checksum"] for row in cases}
    pool = defaultdict(list)
    candidates = sorted(catalog)
    rng.shuffle(candidates)
    for image_id in candidates:
        item = catalog[image_id]
        if item["checksum"] and item["checksum"] not in forbidden and item["attributes"].get("category"):
            pool[item["attributes"]["category"]].append(image_id)
            forbidden.add(item["checksum"])
    transforms = ("crop", "background", "resize", "lighting", "occlusion", "compression")
    totals = Counter(row["group"] for row in cases)
    wanted = [g for g in transforms for _ in range(SIZE // len(transforms) - totals[g])]
    rng.shuffle(wanted)
    for transform in wanted:
        first = min(pool, key=lambda cat: sum(catalog[c["image_id"]]["attributes"].get("category") == cat for c in cases))
        image_id = pool[first].pop()
        if not pool[first]:
            del pool[first]
        cases.append({"id": f"I300-{len(cases)+1:03}", "source":"new_catalog", "group": transform, "image_id": image_id})
    for row in cases:
        row["input_checksum"] = catalog[row["image_id"]]["checksum"]
        row["category"] = catalog[row["image_id"]]["attributes"].get("category")
    return cases


def composed_cases(rng, catalog):
    path = BENCHMARKS / "composed_search"
    cases, excluded, seen = [], [], set()
    meta = {key: val["attributes"] for key, val in catalog.items()}
    index = defaultdict(set)
    for image_id, fields in meta.items():
        for field, value in fields.items():
            if isinstance(value, str):
                index[field,value].add(image_id)

    def candidates(clauses):
        all_matches = set()
        for c in clauses:
            sets = [set().union(*(index[key, value] for value in allowed)) for key, allowed in c["values"].items()]
            active = set.intersection(*sets)
            for key, rejected in c["exclude"].items():
                active -= set().union(*(index[key, value] for value in rejected))
            all_matches |= active
        return all_matches

    def add(row):
        distinct = (row["reference_id"], normalize(row["query"]))
        if distinct in seen:
            return False
        row["known_target_count"] = len(candidates(row["clauses"]) - {row["reference_id"]})
        row["reference_checksum"] = catalog[row["reference_id"]]["checksum"]
        seen.add(distinct)
        cases.append(row)
        return True

    for r in table(path / "catalog_combinations_queries.tsv", "\t"):
        ref = int(r["reference_id"])
        assert ref in catalog, r
        clauses = [option({"category": r["category"], **v}, json.loads(r["exclude"])) for v in json.loads(r["options"])]
        add({"id": f"COMB-{r['case_id']}", "source": "legacy_combinations", "group": f"legacy_{r['case_id'][0]}",
             "reference_id": ref, "query": r["query"], "clauses": clauses})
    for filename, stem in (("catalog_color_queries.tsv","COLOR"),("catalog_style_queries.tsv","STYLE"),
                           ("catalog_rank_validation.tsv","RANK")):
        for r in table(path / filename, "\t"):
            ref = int(r["reference_id"])
            assert ref in catalog, r
            item = {"id": f"{stem}-{r['case_id']}", "source": f"legacy_{stem.lower()}", "group": "legacy_keep_style",
                    "reference_id": ref, "query": r["text"],
                    "clauses": [option({"category": r["target_category"], "color": r["target_color"]})],
                    "shape": {k: meta[ref][k] for k in SHAPE if meta[ref].get(k)}}
            if not add(item):
                excluded.append({"id":item["id"],"query":item["query"],"reason":"duplicate_reference_and_query"})
    filenames = {r["filename"] for r in catalog.values()}
    for r in table(path / "cases.tsv", "\t"):
        if r["reference_filename"] in filenames:
            raise ValueError("A named legacy fixture is present. Resolve explicitly before declaring missing.")
        excluded.append({"id":f"NAMED-{r['case_id']}", "query":r["query"],"reference_filename":r["reference_filename"],
                         "known_target_filenames":r["known_target_filenames"],"reason":"reference_filename_not_in_active_catalog"})

    source_ids = sorted(i for i,m in meta.items() if m.get("category") in UPPER and all(m.get(k) for k in ("color",*SHAPE)))
    rng.shuffle(source_ids)
    used_fresh_refs = {row["reference_id"] for row in cases}
    text_seen = {normalize(row["query"]) for row in cases}
    fresh_groups = ("change_color", "keep_style", "remove_pattern", "attribute_pairs")
    extra_each, rest = divmod(SIZE - len(cases),len(fresh_groups))
    for g_index, group in enumerate(fresh_groups):
        quota = extra_each + int(g_index < rest)
        made = 0
        for ref in source_ids:
            if made == quota:
                break
            if ref in used_fresh_refs:
                continue
            m=meta[ref]
            cat, old_pattern, old_color=m["category"],m["pattern"],m["color"]
            colors=[c for c in COLORS if c!=old_color]
            rng.shuffle(colors)
            for primary in colors[:5]:
                exclude = {}
                shape = None
                if group=="change_color":
                    values=[{"category":cat,"color":primary}]
                    query=f"Đổi sang {cat} màu {primary}."
                elif group=="keep_style":
                    shape={k:m[k] for k in SHAPE}
                    values=[{"category":cat,"color":primary}]
                    query=f"Giữ {cat} {m['sleeve']} {m['pattern']}, đổi sang màu {primary}."
                    if len(candidates([option({**values[0], **shape})]) - {ref}) < 2:
                        continue
                elif group=="remove_pattern":
                    if old_pattern=="trơn":
                        break
                    values=[{"category":cat,"color":primary,"pattern":"trơn"}]
                    exclude={"pattern":old_pattern}
                    query=f"Bỏ họa tiết {old_pattern}, đổi sang {cat} {primary} trơn."
                else:
                    alternate = next(c for c in colors if c != primary)
                    if rng.randrange(2):
                        first,second = rng.sample(SLEEVES,2)
                        field = "sleeve"
                    else:
                        first,second = rng.sample(PATTERNS,2)
                        field = "pattern"
                    values=[{"category":cat,"color":primary,field:first},{"category":cat,"color":alternate,field:second}]
                    query=f"Giữ {cat}, đổi sang {primary} {first} hoặc {alternate} {second}."
                clauses = [option(v,exclude) for v in values]
                if normalize(query) in text_seen or any(len(candidates([c]) - {ref}) < 3 for c in clauses):
                    continue
                item = {"id":f"C300-{len(cases)+1:03}","source":"new_catalog","group":group,
                        "query":query,"reference_id":ref,"clauses":clauses}
                if shape:
                    item["shape"]=shape
                if add(item):
                    used_fresh_refs.add(ref)
                    text_seen.add(normalize(query))
                    made += 1
                    break
        if made != quota:
            raise ValueError(f"Composed group {group} has {made}/{quota} distinct cases.")
    return cases, excluded


def main():
    catalog = load_catalog()
    composed,excluded=composed_cases(random.Random(SEED+2),catalog)
    suites = {
        "semantic": semantic_cases(random.Random(SEED),catalog),
        "image": image_cases(random.Random(SEED+1),catalog),
        "composed": composed,
    }
    catalog_sha = sha(HERE / "catalog_attributes.csv")
    for mode,cases in suites.items():
        assert len(cases)==SIZE and len({row["id"] for row in cases})==SIZE, mode
        random.Random(SEED).shuffle(cases)
        out=HERE/mode/"manifest.json"
        payload={"module":mode,"sampling_seed":SEED,"catalog_size":len(catalog),"catalog_sha256":catalog_sha,"cases":cases}
        if out.exists() and json.loads(out.read_text(encoding="utf-8"))!=payload:
            raise ValueError(f"Existing manifest is locked: {out}")
        if not out.exists():
            write_json(out,payload)
        print(mode,len(cases),dict(Counter(row["source"] for row in cases)),flush=True)
    write_json(HERE/"composed"/"legacy_excluded.json",excluded)


if __name__=="__main__":
    main()
