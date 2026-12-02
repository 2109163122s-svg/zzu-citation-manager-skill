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

import sys
sys.dont_write_bytecode = True

import argparse
import json
import os
import re

DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|XXX|PLACEHOLDER)\b", re.I)
BRACKET_RE = re.compile(r"\[\s*(\d+(?:\s*[,–\-−]\s*\d+)*)\s*\]")
LATEX_CITE_OUT_RE = re.compile(r"\\cite[a-zA-Z]*\{([^}]+)\}")
AUTHOR_YEAR_CITE_RE = re.compile(r"\(([A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.|&\s*[A-Z][A-Za-z'\-]+))?,?\s*(?:19\d{2}|20[0-2]\d)[a-z]?(?:\s*;\s*[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.|&\s*[A-Z][A-Za-z'\-]+))?,?\s*(?:19\d{2}|20[0-2]\d)[a-z]?)*)\)")
CAPTION_HEADING_RE = re.compile(r"^(?:#{1,6}\s+|(?:Figure|Fig\.?|Table|Tab\.?|图|表)\s*\d+\s*[:：.])", re.I)
GBT_TAG_RE = re.compile(r"\[(?:J|C|M|D|R|S|P|EB/OL|N)\]")
TOPIC_STOPWORDS = {
    "with", "that", "this", "from", "were", "have", "been", "into", "more", "than",
    "their", "which", "based", "using", "used", "study", "paper", "method", "model",
    "approach", "results", "show", "shown", "proposed", "demonstrated", "reported",
    "previous", "prior", "also", "such", "well", "over", "under", "between",
}


def extract_domain_tokens(s: str) -> set[str]:
    norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (s or "").lower()).strip()
    toks = {w for w in norm.split() if len(w) >= 4 and w not in TOPIC_STOPWORDS and not re.search(r"[\u4e00-\u9fff]", w)}
    cjk_stop = set("的了在是和与及或对将把被由从向到于为以而但且则若虽因所这那其各每更最很较并又也还只都已未可研究方法机制")
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", norm):
        filtered = "".join(ch for ch in run if ch not in cjk_stop)
        for i in range(len(filtered) - 1):
            toks.add(filtered[i:i + 2])
    return toks


def title_jaccard_safe(a: str, b: str) -> float:
    ta, tb = extract_domain_tokens(a), extract_domain_tokens(b)
    if not ta or not tb:
        # Fallback to character bigrams for short titles
        na = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", (a or "").lower())
        nb = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", (b or "").lower())
        if not na or not nb:
            return 0.0
        ba = {na[i:i+2] for i in range(max(1, len(na)-1))}
        bb = {nb[i:i+2] for i in range(max(1, len(nb)-1))}
        return len(ba & bb) / len(ba | bb)
    return len(ta & tb) / len(ta | tb)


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

        bnums = expand_bracket_nums(upd)
        ay_hits = AUTHOR_YEAR_CITE_RE.findall(upd)

        # Check "挂得对": discourage citations attached directly to figure/table captions or markdown headings
        if CAPTION_HEADING_RE.match(upd.strip()) and (bnums or ay_hits):
            msg = {"code": "caption_or_heading_citation", "sent_id": sid,
                   "detail": f"Citation placed directly in heading or figure/table caption ({sid}); move citation to supporting claim sentence."}
            (errors if (strict or pedantic) else warnings).append(msg)

        if style == "apa" and bnums:
            errors.append({"code": "style_mismatch_numeric_in_apa", "sent_id": sid,
                           "detail": f"Numeric bracket citation {bnums} found in APA author-year mode ({sid})"})

        for n in bnums:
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
        # Grounding + Metadata Integrity check against library.json (closes P0-2 canonical_id spoofing!)
        cid = r.get("canonical_id")
        rids = r.get("merged_raw_ids") or ([r.get("raw_id")] if r.get("raw_id") else [])
        matched_lib = None
        if cid and cid in lib_by_id:
            matched_lib = lib_by_id[cid]
        else:
            for rid in rids:
                if rid in lib_by_raw:
                    matched_lib = lib_by_raw[rid]
                    break
        if matched_lib is None and doi and doi.lower() in lib_by_doi:
            matched_lib = lib_by_doi[doi.lower()]

        if lib_entries and matched_lib is None:
            errors.append({"code": "fabricated_doi_or_ref", "seq_num": seq, "title": r.get("title"),
                           "detail": f"Reference [{seq}] cannot be traced back to library.json"})
        elif matched_lib is not None:
            r_title = (r.get("title") or "").strip()
            l_title = (matched_lib.get("title") or "").strip()
            r_yr = str(r.get("year") or "").strip()
            l_yr = str(matched_lib.get("year") or "").strip()
            l_doi = (matched_lib.get("doi") or "").strip().lower()
            t_sim = title_jaccard_safe(r_title, l_title) if (r_title and l_title) else 1.0
            bad_title = bool(r_title and l_title and t_sim < 0.55)
            bad_year = bool(r_yr and l_yr and r_yr != "n.d." and r_yr != l_yr)
            bad_doi_spoof = bool(doi and l_doi and doi.lower() != l_doi)
            if bad_title or bad_year or bad_doi_spoof:
                errors.append({
                    "code": "fabricated_doi_or_ref",
                    "seq_num": seq,
                    "detail": f"Reference [{seq}] metadata mismatch vs library ({matched_lib.get('canonical_id') or matched_lib.get('raw_id')}): "
                              f"title_sim={t_sim:.2f}, year={r_yr} vs {l_yr}, doi={doi} vs {l_doi}",
                })
            else:
                grounded_cnt += 1
        else:
            grounded_cnt += 1

        fmt = r.get("formatted") or ""
        if style == "gbt7714" and fmt:
            bad_tag = not GBT_TAG_RE.search(fmt)
            bad_conf = "[C]" in fmt and bool(r.get("venue")) and "[C]//" not in fmt
            bad_doi = ("DOI:" in fmt and "DOI: " not in fmt)
            if bad_tag or bad_conf or bad_doi:
                msg = {"code": "format_style_violation", "seq_num": seq, "detail": f"Ref [{seq}] violates GB/T 7714-2015 formatting ([J]/[C]// tag or DOI: spacing)"}
                (errors if (strict or pedantic) else warnings).append(msg)

        if r.get("missing_fields"):
            warnings.append({"code": "missing_metadata_fields", "seq_num": seq, "fields": r["missing_fields"],
                             "detail": f"Ref [{seq}] missing metadata fields {r['missing_fields']}"})

    # Topic alignment check ("对得上"): supports both English words and Chinese bigrams
    refs_by_seq = {(r.get("seq_num") if r.get("seq_num") is not None else idx): r for idx, r in enumerate(refs, 1)}
    for sid, ed in edits_map.items():
        upd = ed.get("updated") or ""
        bnums = expand_bracket_nums(upd)
        if not bnums:
            continue
        sent_toks = extract_domain_tokens(upd)
        if len(sent_toks) < 3:
            continue
        for bn in bnums:
            rent = refs_by_seq.get(bn)
            if not rent:
                continue
            r_toks = extract_domain_tokens(rent.get("title") or "")
            if len(r_toks) >= 2 and not (sent_toks & r_toks):
                msg = {
                    "code": "topic_alignment_warning",
                    "sent_id": sid,
                    "seq_num": bn,
                    "detail": f"Sentence {sid} shares 0 domain keywords with cited ref [{bn}] ('{(rent.get('title') or '')[:45]}'); verify claim-citation match.",
                }
                (errors if (strict or pedantic) else warnings).append(msg)

    # Check unresolved_citations / ambiguity from renumber
    for uc in draft.get("unresolved_citations") or []:
        msg = {"code": "unresolved_citation_or_ambiguity", "sent_id": uc.get("sent_id"), "raw_cite": uc.get("raw_cite"), "missing_keys": uc.get("missing_keys"),
               "detail": f"Unresolved or ambiguous citation {uc.get('raw_cite')} in {uc.get('sent_id')}: {uc.get('missing_keys')}"}
        (errors if (strict or pedantic) else warnings).append(msg)

    # Cross-check dangling citations and orphan references
    for cn in sorted(cited_nums):
        if cn not in ref_nums:
            errors.append({"code": "dangling_citation", "num": cn, "detail": f"In-text citation [{cn}] missing from references[]"})
    for rn in sorted(ref_nums):
        if style == "apa":
            # In APA mode, references are matched by author-year in text rather than [rn]
            rent = refs_by_seq.get(rn) or {}
            yr = str(rent.get("year") or "")
            auths = rent.get("authors") or []
            sur = (auths[0].split(",")[0].strip() if (auths and "," in auths[0]) else (auths[0].split()[-1].strip() if auths else ""))
            in_apa = any((sur and yr and sur.lower() in (e.get("updated") or "").lower() and yr in (e.get("updated") or "")) for e in edits_map.values())
            if not in_apa:
                msg = {"code": "orphan_reference", "num": rn, "detail": f"APA reference [{rn}] ({sur}, {yr}) is never cited in text"}
                (errors if pedantic else warnings).append(msg)
        elif rn not in cited_nums:
            msg = {"code": "orphan_reference", "num": rn, "detail": f"Reference [{rn}] in references[] is never cited in text"}
            (errors if pedantic else warnings).append(msg)

    # Check unused library entries
    for ue in draft.get("unused_entries") or []:
        warnings.append({"code": "unused_library_entry", "canonical_id": ue.get("canonical_id"),
                         "detail": f"Library entry {ue.get('canonical_id')} ({(ue.get('title') or '')[:40]}) was not cited in manuscript"})

    # Check dedup_log for conflicting DOIs (allow explicit preprint-to-published cross-DOI merge)
    for dl in draft.get("dedup_log") or []:
        kid, mid = dl.get("kept_id"), dl.get("merged_raw_id")
        ke = lib_by_id.get(kid) or lib_by_raw.get(kid)
        me = lib_by_raw.get(mid)
        if ke and me:
            kd, md = (ke.get("doi") or "").strip().lower(), (me.get("doi") or "").strip().lower()
            is_preprint_pair = (ke.get("entry_type") == "preprint") or (me.get("entry_type") == "preprint") or ("arxiv" in kd) or ("arxiv" in md)
            if kd and md and kd != md and not (is_preprint_pair and "preprint" in (dl.get("basis") or "").lower()):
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
