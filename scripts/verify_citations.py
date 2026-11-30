#!/usr/bin/env python3
"""Deterministic 7-dimension Citation & Reference Management verifier.

Hard errors (always rc=1):
- original_mismatch (prevents self-reference edits[].original bypass)
- missing_sentence, placeholder_found, missing_edit_reason
- dangling_citation (in-text [N] not in references[])
- numbering_gap_or_order (first appearance must be sequential 1..K without gaps)
- fabricated_doi_or_ref (invalid DOI syntax or ungrounded reference not traceable to library.json)
- overmerge_conflict (merged entries with conflicting DOIs)

Warnings in prod (hard error under --pedantic):
- orphan_reference (reference listed but never cited in text)
- format_style_violation (e.g. GB/T 7714 missing [J]/[C]/[M]/[EB/OL] tag)
- missing_metadata_fields (reference missing authors/title/year/doi)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|XXX|PLACEHOLDER)\b", re.I)
BRACKET_RE = re.compile(r"\[\s*(\d+(?:\s*[,–\-−]\s*\d+)*)\s*\]")
LATEX_CITE_OUT_RE = re.compile(r"\\cite[a-zA-Z]*\{([^}]+)\}")
GBT_TAG_RE = re.compile(r"\[(?:J|C|M|D|R|S|P|EB/OL|N)\]")


def expand_bracket_nums(s: str) -> list[int]:
    out = []
    for m in BRACKET_RE.finditer(s or ""):
        for part in re.split(r"\s*,\s*", m.group(1)):
            if re.match(r"^\d+\s*[–\-−]\s*\d+$", part):
                a, b = [int(x) for x in re.split(r"\s*[–\-−]\s*", part)]
                if b >= a and b - a <= 50:
                    out.extend(range(a, b + 1))
            elif part.isdigit():
                out.append(int(part))
    return out


def verify(ms: dict, lib: dict, draft: dict, strict: bool = False, pedantic: bool = False) -> dict:
    errors, warnings = [], []
    orig_sents = {s["sent_id"]: s for s in ms.get("sentences", [])}
    lib_entries = lib.get("entries", [])
    lib_by_id = {e.get("canonical_id") or e.get("raw_id"): e for e in lib_entries}
    lib_by_raw = {e.get("raw_id"): e for e in lib_entries if e.get("raw_id")}
    lib_by_doi = {(e.get("doi") or "").strip().lower(): e for e in lib_entries if (e.get("doi") or "").strip()}

    edits = draft.get("manuscript_edits") or []
    edits_map = {e.get("sent_id"): e for e in edits if e.get("sent_id")}
    refs = draft.get("references") or []
    style = (draft.get("style") or "gbt7714").lower()

    for sid in orig_sents:
        if sid not in edits_map:
            errors.append({"code": "missing_sentence", "sent_id": sid, "detail": f"Sentence {sid} missing from manuscript_edits[]"})

    if not orig_sents:
        errors.append({"code": "empty_manuscript", "detail": "No sentences found in manuscript.json"})

    seen_seq_order = []
    cited_nums = set()
    modified_cnt = 0

    for sid, ed in edits_map.items():
        ms_orig = (orig_sents.get(sid) or {}).get("original") or ""
        orig = ed.get("original") or ms_orig
        upd = ed.get("updated") or ""
        reason = (ed.get("reason") or "").strip()

        if ms_orig and orig.strip() != ms_orig.strip():
            errors.append({"code": "original_mismatch", "sent_id": sid, "detail": f"{sid}: manuscript_edits[].original does not match manuscript.json"})
            orig = ms_orig

        if PLACEHOLDER_RE.search(upd) or PLACEHOLDER_RE.search(reason):
            errors.append({"code": "placeholder_found", "sent_id": sid, "detail": f"Placeholder found in {sid}"})
            continue
        if not upd.strip():
            errors.append({"code": "empty_updated", "sent_id": sid, "detail": f"Empty updated sentence for {sid}"})
            continue

        if upd.strip() != orig.strip():
            modified_cnt += 1
            if not reason or len(reason) < 4:
                errors.append({"code": "missing_edit_reason", "sent_id": sid, "detail": f"Modified sentence {sid} requires non-empty reason"})

        for m_lc in LATEX_CITE_OUT_RE.finditer(upd):
            errors.append({"code": "unresolved_cite_key", "sent_id": sid, "raw": m_lc.group(0),
                           "detail": f"Unresolved LaTeX citation {m_lc.group(0)} remains in {sid}"})

        for n in expand_bracket_nums(upd):
            cited_nums.add(n)
            if n not in seen_seq_order:
                seen_seq_order.append(n)

    # Check sequential 1..K numbering order on first appearance
    if style in ("gbt7714", "ieee", "sequential") and seen_seq_order:
        expected = list(range(1, len(seen_seq_order) + 1))
        if seen_seq_order != expected:
            errors.append({"code": "numbering_gap_or_order", "observed_first_appearance": seen_seq_order, "expected": expected,
                           "detail": f"In-text citation first-appearance order {seen_seq_order} is not sequential {expected}"})

    # Reference list validation
    ref_nums = set()
    grounded_cnt = 0
    for idx, r in enumerate(refs, 1):
        seq = r.get("seq_num") if r.get("seq_num") is not None else idx
        ref_nums.add(seq)
        doi = (r.get("doi") or "").strip()
        if doi and not DOI_VALID_RE.match(doi):
            errors.append({"code": "fabricated_doi_or_ref", "seq_num": seq, "doi": doi, "detail": f"Malformed DOI '{doi}' in ref [{seq}]"})
        # Grounding check against library.json
        cid = r.get("canonical_id")
        rids = r.get("merged_raw_ids") or ([r.get("raw_id")] if r.get("raw_id") else [])
        is_grounded = bool((cid and cid in lib_by_id) or any(rid in lib_by_raw for rid in rids) or (doi and doi.lower() in lib_by_doi))
        if lib_entries and not is_grounded:
            errors.append({"code": "fabricated_doi_or_ref", "seq_num": seq, "title": r.get("title"),
                           "detail": f"Reference [{seq}] cannot be traced back to library.json"})
        else:
            grounded_cnt += 1

        fmt = r.get("formatted") or ""
        if style == "gbt7714" and fmt:
            bad_tag = not GBT_TAG_RE.search(fmt)
            bad_conf = "[C]" in fmt and "[C]//" not in fmt
            bad_doi = ("DOI:" in fmt and "DOI: " not in fmt)
            if bad_tag or bad_conf or bad_doi:
                msg = {"code": "format_style_violation", "seq_num": seq, "detail": f"Ref [{seq}] violates GB/T 7714-2015 formatting ([J]/[C]// tag or DOI: spacing)"}
                (errors if pedantic else warnings).append(msg)

        if r.get("missing_fields"):
            warnings.append({"code": "missing_metadata_fields", "seq_num": seq, "fields": r["missing_fields"],
                             "detail": f"Ref [{seq}] missing metadata fields {r['missing_fields']}"})

    # Cross-check dangling citations and orphan references
    for cn in sorted(cited_nums):
        if cn not in ref_nums:
            errors.append({"code": "dangling_citation", "num": cn, "detail": f"In-text citation [{cn}] missing from references[]"})
    for rn in sorted(ref_nums):
        if rn not in cited_nums:
            msg = {"code": "orphan_reference", "num": rn, "detail": f"Reference [{rn}] in references[] is never cited in text"}
            (errors if pedantic else warnings).append(msg)

    # Check unused library entries
    for ue in draft.get("unused_entries") or []:
        warnings.append({"code": "unused_library_entry", "canonical_id": ue.get("canonical_id"),
                         "detail": f"Library entry {ue.get('canonical_id')} ({(ue.get('title') or '')[:40]}) was not cited in manuscript"})

    # Check dedup_log for conflicting DOIs
    for dl in draft.get("dedup_log") or []:
        kid, mid = dl.get("kept_id"), dl.get("merged_raw_id")
        ke = lib_by_id.get(kid) or lib_by_raw.get(kid)
        me = lib_by_raw.get(mid)
        if ke and me:
            kd, md = (ke.get("doi") or "").strip().lower(), (me.get("doi") or "").strip().lower()
            if kd and md and kd != md:
                errors.append({"code": "overmerge_conflict", "kept_id": kid, "merged_raw_id": mid,
                               "detail": f"Merged entries have conflicting DOIs: {kd} vs {md}"})

    # Warn when manuscript has sentences but zero citations/references
    if orig_sents and not cited_nums and not refs:
        warnings.append({"code": "no_citations_detected", "detail": "No citations or references detected in manuscript"})

    all_passed = len(errors) == 0
    return {
        "schema": "weekly-skill.citation_qa/1",
        "mode": "pedantic" if pedantic else ("strict" if strict else "standard"),
        "verification_scope": "offline_syntax_only",
        "doi_online_verified": False,
        "all_passed": all_passed,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": {
            "sentences_total": len(orig_sents),
            "sentences_modified": modified_cnt,
            "cited_count": len(cited_nums),
            "references_count": len(refs),
            "grounded_refs_rate": round(grounded_cnt / len(refs), 4) if refs else None,
            "bidirectional_sync": not any(e["code"] in ("dangling_citation", "numbering_gap_or_order") for e in errors) if refs else False,
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manuscript")
    ap.add_argument("library")
    ap.add_argument("draft")
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--pedantic", action="store_true")
    a = ap.parse_args(argv)
    for p in (a.manuscript, a.library, a.draft):
        if not os.path.exists(p):
            print(json.dumps({"error": f"File not found: {p}"}))
            return 2
    ms = json.load(open(a.manuscript, encoding="utf-8"))
    lib = json.load(open(a.library, encoding="utf-8"))
    dr = json.load(open(a.draft, encoding="utf-8"))
    rep = verify(ms, lib, dr, strict=a.strict, pedantic=a.pedantic)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
