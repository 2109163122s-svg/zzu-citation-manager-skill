#!/usr/bin/env python3
"""Deterministic Reference Deduplication, Sequential Renumbering, & Style Formatting Engine."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STYLES_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "references", "citation_styles.json")


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (t or "").lower()).strip()


def title_tokens(t: str) -> set[str]:
    return {w for w in norm_title(t).split() if len(w) >= 2}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


CN_SURNAMES = {
    "wang", "li", "zhang", "liu", "chen", "yang", "huang", "zhao", "wu", "zhou",
    "xu", "sun", "ma", "zhu", "hu", "guo", "he", "lin", "luo", "gao", "zheng",
    "liang", "xie", "song", "tang", "deng", "han", "feng", "cao", "peng", "zeng",
    "xiao", "tian", "dong", "yuan", "pan", "yu", "jiang", "cai", "wei", "cheng",
    "su", "du", "ding", "ren", "shen", "lu", "yao", "fan", "fang", "shi", "tan",
    "liao", "zou", "xiong", "jin", "bai", "meng", "qin", "qiu", "hou", "shao",
    "yin", "duan", "lei", "long", "tao", "mao", "hao", "gu", "gong", "wan",
    "qian", "yan", "kang", "jia", "xia", "fu", "ye", "dai", "zhong",
}


def first_author_surname(entry: dict) -> str:
    auths = entry.get("authors") or []
    if not auths:
        return ""
    a0 = auths[0].strip()
    if "," in a0:
        return a0.split(",", 1)[0].strip().lower()
    if re.search(r"[\u4e00-\u9fff]", a0):
        return a0[:1].lower()
    parts = [p for p in a0.split() if p]
    if len(parts) >= 2:
        if parts[0].lower() in CN_SURNAMES and parts[-1].lower() not in CN_SURNAMES and len(parts[1]) <= 4:
            return parts[0].lower()
        return parts[-1].strip().lower()
    return parts[0].strip().lower() if parts else ""


def author_surnames(entry: dict) -> set[str]:
    surs = set()
    for a in entry.get("authors") or []:
        s = a.strip()
        if not s:
            continue
        if "," in s:
            surs.add(s.split(",", 1)[0].strip().lower())
        elif re.search(r"[\u4e00-\u9fff]", s):
            surs.add(s[:1].lower())
        else:
            parts = [p for p in s.split() if p]
            if len(parts) >= 2 and parts[0].lower() in CN_SURNAMES and parts[-1].lower() not in CN_SURNAMES and len(parts[1]) <= 4:
                surs.add(parts[0].lower())
            elif parts:
                surs.add(parts[-1].strip().lower())
    return {x for x in surs if x}


def cmd_dedup(lib_path: str, out_path: str):
    lib = json.load(open(lib_path, encoding="utf-8"))
    cfg = json.load(open(STYLES_PATH, encoding="utf-8"))["dedup_thresholds"]
    entries = lib.get("entries", [])

    kept = []
    dedup_log = []
    non_merge = []
    non_merge_truncated = False
    ref_map = {}  # old raw_id -> canonical_id
    orig_index_map = {}  # 1-based raw index str -> canonical_id

    for raw_idx, ent in enumerate(entries, 1):
        rid = ent["raw_id"]
        doi = (ent.get("doi") or "").strip().lower()
        t_tok = title_tokens(ent.get("title", ""))
        sur = first_author_surname(ent)
        a_sur = author_surnames(ent)
        matched = None
        basis = ""

        for k in kept:
            k_doi = (k.get("doi") or "").strip().lower()
            if doi and k_doi:
                if doi == k_doi:
                    matched = k
                    basis = f"Exact DOI match ({doi})"
                    break
                else:
                    # Different non-empty DOIs -> never merge!
                    if sur and sur == first_author_surname(k):
                        if len(non_merge) < 100:
                            non_merge.append({"kept_id": k["canonical_id"], "separate_id": rid, "reason": f"Same first-author surname '{sur}' but distinct DOIs ({k_doi} vs {doi})"})
                        else:
                            non_merge_truncated = True
                    continue
            sim = jaccard(t_tok, title_tokens(k.get("title", "")))
            k_sur = first_author_surname(k)
            k_a_sur = author_surnames(k)
            surnames_overlap = (not a_sur or not k_a_sur) or bool(a_sur & k_a_sur)
            same_sur = (not cfg["require_same_first_author_surname"]) or (not sur and not k_sur) or (sur == k_sur)
            if sim >= cfg["title_jaccard_min"] and same_sur and surnames_overlap:
                matched = k
                basis = f"Normalized title match (Jaccard={sim:.2f}, surname='{sur}')"
                break
            elif sur and sur == k_sur and 0.20 <= sim < cfg["title_jaccard_min"]:
                if len(non_merge) < 100:
                    non_merge.append({"kept_id": k["canonical_id"], "separate_id": rid, "reason": f"Same first-author surname '{sur}' but distinct works (title Jaccard={sim:.2f})"})
                else:
                    non_merge_truncated = True

        if matched:
            cid = matched["canonical_id"]
            ref_map[rid] = cid
            orig_index_map[str(raw_idx)] = cid
            # Prefer journal/conference over preprint and enrich missing fields
            if matched.get("entry_type") == "preprint" and ent.get("entry_type") != "preprint":
                for fld in ("entry_type", "venue", "volume", "issue", "pages", "year", "doi"):
                    if ent.get(fld):
                        matched[fld] = ent[fld]
            else:
                for fld in ("doi", "venue", "volume", "issue", "pages", "year"):
                    if not matched.get(fld) and ent.get(fld):
                        matched[fld] = ent[fld]
            if not matched.get("authors") and ent.get("authors"):
                matched["authors"] = ent["authors"]
            matched["missing_fields"] = [k for k in ("authors", "title", "year", "venue", "doi") if not matched.get(k)]
            matched.setdefault("merged_raw_ids", []).append(rid)
            dedup_log.append({"kept_id": cid, "merged_raw_id": rid, "basis": basis})
        else:
            cid = f"REF{len(kept)+1:03d}"
            ne = dict(ent)
            ne["canonical_id"] = cid
            ne["merged_raw_ids"] = [rid]
            kept.append(ne)
            ref_map[rid] = cid
            orig_index_map[str(raw_idx)] = cid

    out = {"schema": "weekly-skill.citation_deduped/1", "entries": kept, "ref_map": ref_map, "orig_index_map": orig_index_map, "dedup_log": dedup_log, "non_merge_decisions": non_merge, "non_merge_truncated": non_merge_truncated}
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    json.dump(out, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"out": os.path.abspath(out_path), "raw_count": len(entries), "kept_count": len(kept), "merged_count": len(dedup_log), "non_merge_count": len(non_merge)}, ensure_ascii=False, indent=2))
    return 0


CONF_KW_RE = re.compile(r"\b(conference|proceedings|symposium|workshop|naacl|acl|emnlp|neurips|icml|iclr|cvpr|aaai|ijcai|iccv|eccv)\b", re.I)


def format_gbt_authors(authors: list[str]) -> str:
    if not authors:
        return "Unknown Author"
    has_cjk = any(re.search(r"[\u4e00-\u9fff]", a) for a in authors)
    formatted = []
    for a in authors[:3]:
        s = a.strip()
        if not s:
            continue
        if re.search(r"[\u4e00-\u9fff]", s):
            formatted.append(s)
        elif "," in s:
            sur, giv = [p.strip() for p in s.split(",", 1)]
            inits = "".join(w[0].upper() for w in re.split(r"[\s\-]+", giv) if w)
            formatted.append(f"{sur.upper()} {inits}".strip())
        else:
            parts = [p for p in s.split() if p]
            if len(parts) >= 2:
                if parts[0].lower() in CN_SURNAMES and parts[-1].lower() not in CN_SURNAMES and len(parts[1]) <= 4:
                    sur = parts[0].upper()
                    inits = "".join(w[0].upper() for w in parts[1:] if w)
                else:
                    sur = parts[-1].upper()
                    inits = "".join(w[0].upper() for w in parts[:-1] if w)
                formatted.append(f"{sur} {inits}".strip())
            else:
                formatted.append(s.upper())
    res = ", ".join(formatted)
    if len(authors) > 3:
        res += ", 等" if has_cjk else ", et al"
    return res or "Unknown Author"


def format_entry(ent: dict, idx: int, style: str) -> str:
    auths = ", ".join(ent.get("authors") or []) or "Unknown Author"
    title = ent.get("title") or "[Title not reported]"
    year = ent.get("year") or "n.d."
    venue = ent.get("venue") or ""
    vol = ent.get("volume") or ""
    iss = ent.get("issue") or ""
    pgs = ent.get("pages") or ""
    doi = ent.get("doi") or ""
    tag_map = json.load(open(STYLES_PATH, encoding="utf-8"))["gbt7714_type_tags"]
    etype = (ent.get("entry_type") or "article").lower()
    if etype == "article" and CONF_KW_RE.search(venue):
        etype = "inproceedings"
    tag = tag_map.get(etype, "[J]")

    if style == "apa":
        v_str = f"{venue}" + (f", {vol}" if vol else "") + (f"({iss})" if iss else "") + (f", {pgs}" if pgs else "")
        d_str = f" https://doi.org/{doi}" if doi else ""
        return f"{auths} ({year}). {title}. {v_str}.{d_str}".replace("..", ".")
    if style == "ieee":
        v_str = f"{venue}" + (f", vol. {vol}" if vol else "") + (f", no. {iss}" if iss else "") + (f", pp. {pgs}" if pgs else "") + f", {year}"
        d_str = f", doi: {doi}" if doi else ""
        return f"[{idx}] {auths}, \"{title},\" {v_str}{d_str}."
    # Default: GB/T 7714-2015
    gbt_auths = format_gbt_authors(ent.get("authors") or [])
    vi = f"{year}" + (f", {vol}" if vol else "") + (f"({iss})" if iss else "") + (f": {pgs}" if pgs else "")
    d_str = f" DOI: {doi}." if doi else "."
    sep = "//" if tag == "[C]" else ". "
    v_part = f"{venue}, {vi}" if venue else vi
    return f"[{idx}] {gbt_auths}. {title}{tag}{sep}{v_part}{d_str}"


def compress_nums(nums: list[int]) -> str:
    nums = sorted(set(nums))
    if not nums:
        return ""
    ranges = []
    s = p = nums[0]
    for n in nums[1:]:
        if n == p + 1:
            p = n
        else:
            ranges.append(f"{s}-{p}" if p - s >= 2 else (f"{s},{p}" if p > s else f"{s}"))
            s = p = n
    ranges.append(f"{s}-{p}" if p - s >= 2 else (f"{s},{p}" if p > s else f"{s}"))
    return "[" + ",".join(ranges) + "]"


def cmd_renumber(ms_path: str, lib_path: str, style: str, out_path: str):
    ms = json.load(open(ms_path, encoding="utf-8"))
    lib = json.load(open(lib_path, encoding="utf-8"))
    entries = lib.get("entries", [])
    ref_map = lib.get("ref_map") or {e["raw_id"]: e.get("canonical_id", e["raw_id"]) for e in entries}
    by_cid = {e.get("canonical_id", e["raw_id"]): e for e in entries}
    # Fallback numeric index map (1-based original order)
    by_orig_idx = lib.get("orig_index_map") or {str(i): e.get("canonical_id", e["raw_id"]) for i, e in enumerate(entries, 1)}

    order = []  # list of canonical_ids in first-appearance order
    cid_to_num = {}

    def assign(cid: str) -> int:
        if cid not in cid_to_num:
            order.append(cid)
            cid_to_num[cid] = len(order)
        return cid_to_num[cid]

    edits = []
    unresolved_citations = []
    for s in ms.get("sentences", []):
        orig = s["original"]
        upd = orig
        changed_reasons = []

        def repl_combined(m):
            if m.group(1) is not None:
                keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
                nums = []
                missing_k = []
                for k in keys:
                    cid = ref_map.get(k, k)
                    if cid in by_cid:
                        nums.append(assign(cid))
                    else:
                        missing_k.append(k)
                if missing_k:
                    unresolved_citations.append({"sent_id": s["sent_id"], "raw_cite": m.group(0), "missing_keys": missing_k})
                if nums and not missing_k:
                    changed_reasons.append(f"Resolved LaTeX citation(s) {keys} to sequential {compress_nums(nums)}")
                    return compress_nums(nums)
                if nums and missing_k:
                    changed_reasons.append(f"Partially resolved LaTeX citation(s) {keys}; unresolved={missing_k}")
                return m.group(0)
            inner = m.group(2)
            raw_nums = []
            for part in re.split(r"\s*,\s*", inner):
                if re.match(r"^\d+\s*[–\-−]\s*\d+$", part):
                    a, b = [int(x) for x in re.split(r"\s*[–\-−]\s*", part)]
                    raw_nums.extend(range(a, b + 1))
                elif part.isdigit():
                    raw_nums.append(int(part))
            mapped = []
            for rn in raw_nums:
                cid = by_orig_idx.get(str(rn))
                if cid:
                    mapped.append(assign(cid))
            if mapped:
                out_s = compress_nums(mapped)
                if out_s != m.group(0):
                    changed_reasons.append(f"Renumbered/normalized {m.group(0)} -> {out_s}")
                return out_s
            return m.group(0)

        upd = re.sub(r"\\cite[a-zA-Z]*\{([^}]+)\}|\[\s*(\d+(?:\s*[,–\-−]\s*\d+)*)\s*\]", repl_combined, orig)
        reason_str = "; ".join(changed_reasons)
        if upd != orig and not reason_str:
            reason_str = "Normalized citation formatting"
        edits.append({
            "sent_id": s["sent_id"],
            "section": s["section"],
            "original": orig,
            "updated": upd,
            "edit_type": "renumber_sync" if upd != orig else "unchanged",
            "reason": reason_str if upd != orig else "",
        })

    ordered_refs = []
    for cid in order:
        num = cid_to_num[cid]
        ent = dict(by_cid[cid])
        ent["seq_num"] = num
        ent["formatted"] = format_entry(ent, num, style)
        ordered_refs.append(ent)

    unused_entries = [
        {"canonical_id": e.get("canonical_id", e.get("raw_id")), "raw_id": e.get("raw_id"), "title": e.get("title")}
        for e in entries
        if e.get("canonical_id", e.get("raw_id")) not in cid_to_num
    ]

    draft = {
        "schema": "weekly-skill.citation_draft/1",
        "style": style,
        "manuscript_edits": edits,
        "references": ordered_refs,
        "dedup_log": lib.get("dedup_log") or [],
        "non_merge_decisions": lib.get("non_merge_decisions") or [],
        "non_merge_truncated": bool(lib.get("non_merge_truncated", False)),
        "unresolved_citations": unresolved_citations,
        "unused_entries": unused_entries,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    json.dump(draft, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"out": os.path.abspath(out_path), "sentences": len(edits), "cited_refs": len(ordered_refs), "style": style}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pd = sub.add_parser("dedup")
    pd.add_argument("--library", required=True)
    pd.add_argument("--out", required=True)

    pr = sub.add_parser("renumber")
    pr.add_argument("--manuscript", required=True)
    pr.add_argument("--library", required=True)
    pr.add_argument("--style", default="gbt7714", choices=["gbt7714", "apa", "ieee"])
    pr.add_argument("--out", required=True)

    pf = sub.add_parser("format")
    pf.add_argument("--library", required=True)
    pf.add_argument("--style", default="gbt7714", choices=["gbt7714", "apa", "ieee"])

    a = ap.parse_args(argv)
    if a.cmd == "dedup":
        return cmd_dedup(a.library, a.out)
    if a.cmd == "renumber":
        return cmd_renumber(a.manuscript, a.library, a.style, a.out)
    if a.cmd == "format":
        lib = json.load(open(a.library, encoding="utf-8"))
        out = [format_entry(e, i, a.style) for i, e in enumerate(lib.get("entries", []), 1)]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
