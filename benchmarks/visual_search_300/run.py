"""Run locked search benchmarks through the live Java API."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import argparse
import csv
import hashlib
import io
import json
import math
import statistics
import time

from prepare import HERE, load_catalog, matches, sha, write_json


K = (1, 5, 10)
MODES = ("semantic", "image", "composed")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def percentile(values, probability):
    if not values:
        return None
    values = sorted(values)
    return round(values[max(0, math.ceil(probability * len(values)) - 1)], 2)


def request_json(url, timeout, body=None, content_type=None):
    headers = {"Content-Type": content_type} if content_type else {}
    req = Request(url, data=body, headers=headers)
    started = time.perf_counter()
    try:
        with urlopen(req, timeout=timeout) as response:
            payload = json.load(response)
            status = response.status
        data = payload["data"]
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ValueError("Missing list at data.results")
        ids = [int(row["imageId"]) for row in data["results"][:max(K)]]
        if min(ids, default=1) < 1 or len(set(ids)) != len(ids):
            raise ValueError("Invalid or duplicate result image IDs")
        details = data.get("composedDetails") or {}
        return {
            "ids": ids, "http": status, "error": None, "total_elements": data.get("totalElements"),
            "match_mode": details.get("matchMode") or data.get("matchMode"),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except HTTPError as exc:
        with exc:
            problem = f"HTTP {exc.code}"
        status = exc.code
    except (URLError, OSError, KeyError, ValueError, TypeError) as exc:
        problem = f"{type(exc).__name__}: {str(exc)[:180]}"
        status = None
    return {"ids": [], "http": status, "error": problem, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)}


def image_fixture(api, case, timeout, legacy_dir):
    if case["source"] == "legacy_fixture":
        return (legacy_dir / (case["id"] + ".jpg")).read_bytes()

    from PIL import Image, ImageDraw, ImageEnhance, ImageOps

    with urlopen(f"{api}/images/{case['image_id']}", timeout=timeout) as response:
        with Image.open(io.BytesIO(response.read())) as image:
            photo = ImageOps.exif_transpose(image).convert("RGB")
    group = case["group"]
    canvas = Image.new("RGB", (600, 620), (246, 246, 246))
    if group == "crop":
        w, h = photo.size
        photo = photo.crop((round(w*.08),round(h*.08),round(w*.92),round(h*.92)))
    if group == "background":
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((0, 0, 600, 620), fill="#576d7b")
        draw.rectangle((0, 400, 600, 620), fill="#d0a072")
        draw.ellipse((0, 190, 190, 410), fill="#697a4d")
        draw.ellipse((460, 70, 595, 360), fill="#aa7786")
    if group == "lighting":
        photo = ImageEnhance.Brightness(photo).enhance(0.6 if case["image_id"] % 2 else 1.4)
    dims = {"resize": (120, 160), "background": (310, 455)}.get(group, (576, 596))
    photo = ImageOps.contain(photo, dims, Image.Resampling.LANCZOS)
    x = (600 - photo.width) // 2
    y = (620 - photo.height) // 2
    canvas.paste(photo,(x,y))
    if group == "occlusion":
        width, height = photo.size
        ImageDraw.Draw(canvas).rectangle((x+round(width*.65), y+round(height*.55), x+width, y+round(height*.89)), fill="#827e88")
    encoded = io.BytesIO()
    canvas.save(encoded, "JPEG", quality=27 if group == "compression" else 92, optimize=False)
    return encoded.getvalue()


def exercise(api, module, case, timeout, legacy_dir):
    query = {"limit": 100, "page": 1, "pageSize": max(K)}
    if module == "semantic":
        query.update(q=case["query"], mode="semantic")
        return request_json(f"{api}/search/text?{urlencode(query)}", timeout)
    if module == "composed":
        fields = urlencode({"imageId": case["reference_id"], "text": case["query"], "imageWeight": "0.6"})
        return request_json(f"{api}/search/composed?{urlencode(query)}", timeout,
                            fields.encode("ascii"), "application/x-www-form-urlencoded")
    started = time.perf_counter()
    try:
        fixture = image_fixture(api,case,timeout,legacy_dir)
    except (OSError, ValueError) as exc:
        return {"ids":[],"http":None,"error":f"fixture: {exc}","elapsed_ms":0}
    prep_ms = round((time.perf_counter() - started) * 1000, 2)
    boundary = "datnSearchFixture" + digest(fixture)[:16]
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
            f"filename=\"{case['id']}.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n").encode("ascii")
    response = request_json(f"{api}/search/image?{urlencode(query)}", timeout,
                            head + fixture + f"\r\n--{boundary}--\r\n".encode("ascii"),
                            "multipart/form-data; boundary=" + boundary)
    return {**response,"fixture_sha256":digest(fixture),"fixture_ms":prep_ms}


def score(row, case, module, catalog):
    ids = row["ids"]
    if module == "image":
        row["relevance"] = [i == case["image_id"] for i in ids]
        return
    if "clauses" not in case:
        row["relevance"] = None
        return
    row["relevance"] = [
        i != case.get("reference_id") and matches(catalog.get(i,{}).get("attributes",{}),case["clauses"])
        for i in ids
    ]
    if case.get("shape"):
        row["strict_shape"] = [
            match and all(catalog[i]["attributes"].get(key)==val for key,val in case["shape"].items())
            for i,match in zip(ids,row["relevance"])
        ]
    if "reference_id" in case:
        row["self_reference_leak"] = case["reference_id"] in ids
    row["ids_without_catalog_label"] = [i for i in ids if not catalog.get(i,{}).get("attributes")]


def metrics(rows, module):
    usable=[r for r in rows if r["relevance"] is not None]
    good=[r["elapsed_ms"] for r in rows if not r["error"]]
    out={
        "queries":len(rows),"judged_by_automatic_criteria":len(usable),
        "manual_review_queries":len(rows)-len(usable),
        "api_success":len(good),"nonempty":sum(bool(r["ids"]) for r in rows),
        "errors":dict(Counter(r["error"] for r in rows if r["error"])),
        "missing_catalog_labels_in_results":sum(len(r.get("ids_without_catalog_label",[])) for r in rows),
        "latency_p50_ms":percentile(good,.5),"latency_p95_ms":percentile(good,.95),
        "latency_mean_ms":round(statistics.mean(good),2) if good else None,
    }
    if not usable:
        return out
    for k in K:
        hits=sum(any(r["relevance"][:k]) for r in usable)
        precision=sum(sum(r["relevance"][:k]) for r in usable)/(k*len(usable))
        out[("recall" if module=="image" else "hit")+f"@{k}"] = round(hits/len(usable),4)
        out[f"hits@{k}"] = hits
        if module!="image":
            out[f"precision@{k}"]=round(precision,4)
    out["mrr@10"]=round(sum(next((1.0/k for k,flag in enumerate(r["relevance"],1) if flag),0) for r in usable)/len(usable),4)
    shape=[r["strict_shape"] for r in rows if "strict_shape" in r]
    if shape:
        out["strict_shape_queries"]=len(shape)
        out["strict_shape_top1"]=sum(bool(labels and labels[0]) for labels in shape)
        out["strict_shape_hit@5"]=sum(any(labels[:5]) for labels in shape)
    if module=="composed":
        out["self_reference_leaks"]=sum(bool(r.get("self_reference_leak")) for r in rows)
    return out


def summaries(rows, module):
    groups=defaultdict(list)
    sources=defaultdict(list)
    for row in rows:
        groups[row["group"]].append(row)
        sources[row["source"]].append(row)
    return {
        "all":metrics(rows,module),
        "by_group":{k:metrics(v,module) for k,v in sorted(groups.items())},
        "by_source":{k:metrics(v,module) for k,v in sorted(sources.items())},
    }


def review_table(path, rows, cases):
    with path.open("w",encoding="utf-8-sig",newline="") as handle:
        output=csv.writer(handle,delimiter="\t")
        output.writerow(("case_id","query","criteria","rank","image_id","verdict"))
        for row,case in zip(rows,cases):
            if "review_criteria" in case:
                for rank,image_id in enumerate(row["ids"][:5],1):
                    output.writerow((case["id"],case["query"],case["review_criteria"],rank,image_id,""))


def run(args, module, catalog):
    src=HERE/module/"manifest.json"
    manifest=json.loads(src.read_text(encoding="utf-8"))
    fingerprint=sha(HERE/"catalog_attributes.csv")
    if fingerprint != manifest["catalog_sha256"]:
        raise ValueError("Catalog changed after sample selection")
    cases=manifest["cases"]
    folder=HERE/module/args.label
    folder.mkdir(parents=True,exist_ok=True)
    signature={"manifest_sha256":sha(src),"catalog_sha256":fingerprint,"api":args.api,"module":module,
               "top_k":list(K),"timeout_s":args.timeout,"runtime_images_sha256":sha(HERE/"runtime_images.txt"),
               "runner_sha256":sha(Path(__file__)),"label":args.label}
    state=folder/"run.json"
    if state.exists():
        prior=json.loads(state.read_text(encoding="utf-8"))
        if prior["protocol"]!=signature:
            raise ValueError(f"Existing run {folder} belongs to a different protocol. Use a new label.")
    else:
        prior={"protocol":signature,"started_at_utc":utc_now()}
        write_json(state,prior)
    journal=folder/"rows.jsonl"
    rows=[json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
    if len(rows)>len(cases) or any(r["case_id"]!=c["id"] for r,c in zip(rows,cases)):
        raise ValueError("Journal cases do not match the locked manifest")
    if len(rows)<len(cases):
        for c in cases[:3]:
            warm=exercise(args.api,module,c,args.timeout,args.legacy_fixtures)
            if warm["error"]:
                raise RuntimeError(f"{module} warmup failed: {warm['error']}")
    errors=0
    with journal.open("a",encoding="utf-8") as handle:
        for case in cases[len(rows):]:
            row={"case_id":case["id"],"group":case["group"],"source":case["source"],
                 **exercise(args.api,module,case,args.timeout,args.legacy_fixtures)}
            score(row,case,module,catalog)
            handle.write(json.dumps(row,ensure_ascii=False)+"\n")
            handle.flush()
            rows.append(row)
            errors=errors+1 if row["error"] else 0
            if len(rows)%25==0 or row["error"]:
                print(module,len(rows),"/",len(cases),row["case_id"],row["error"] or "OK",flush=True)
            if errors>=5:
                raise RuntimeError(f"{module}: five successive errors, results retained in {journal}")
    document={**prior,"finished_at_utc":utc_now(),"complete":True,**summaries(rows,module)}
    write_json(folder/"summary.json",document)
    if module=="semantic":
        review_table(folder/"review_legacy_holdout.tsv",rows,cases)
    print(module,json.dumps(document["all"],ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module",choices=(*MODES,"all"))
    parser.add_argument("--api",default="http://127.0.0.1:8080/visual-search/v1")
    parser.add_argument("--label",default="current_20261214")
    parser.add_argument("--timeout",type=float,default=30)
    parser.add_argument("--legacy-fixtures",type=Path,default=HERE/"image"/"legacy_fixtures")
    args=parser.parse_args()
    url=urlsplit(args.api)
    if url.scheme not in {"http","https"} or not url.netloc or url.username or url.query or url.fragment:
        parser.error("Use a Java API base URL without credentials or query parameters.")
    if Path(args.label).name!=args.label or not args.label or args.label in {".",".."}:
        parser.error("Use a simple result directory name as --label.")
    args.api=args.api.rstrip("/")
    catalog=load_catalog()
    for module in MODES if args.module=="all" else (args.module,):
        run(args,module,catalog)


if __name__=="__main__":
    main()
