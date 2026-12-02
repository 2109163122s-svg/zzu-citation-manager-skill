#!/usr/bin/env python3
"""Contract-complete result.json & formatted bibliography / cited manuscript exporter."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import json
import os
import sys


def extract_contract_fields(case: dict) -> dict[str, str]:
    oc = case.get("output_contract")
    fields = {}
    if isinstance(oc, dict):
        props = oc.get("properties") or oc.get("fields") or oc
        if isinstance(props, dict):
            for k, v in props.items():
                fields[k] = (v.get("type", "any") if isinstance(v, dict) else "any")
        elif isinstance(props, list):
            for item in props:
                if isinstance(item, dict) and (item.get("name") or item.get("field")):
                    fields[item.get("name") or item.get("field")] = item.get("type", "any")
                elif isinstance(item, str):
                    fields[item] = "any"
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, dict) and (item.get("name") or item.get("field")):
                fields[item.get("name") or item.get("field")] = item.get("type", "any")
            elif isinstance(item, str):
                fields[item] = "any"
    return fields


def coerce_by_type(val, t: str):
    tl = (t or "any").lower()
    if tl in ("array", "list"):
        if isinstance(val, list):
            return val
        if val is None or val == "":
            return []
        return [val]
    if tl in ("object", "dict"):
        return val if isinstance(val, dict) else ({"value": val} if val is not None else {})
    if tl in ("string", "str"):
        return "" if val is None else (val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))
    if tl in ("integer", "int"):
        return int(val) if isinstance(val, (int, float)) else 0
    if tl in ("number", "float"):
        return float(val) if isinstance(val, (int, float)) else 0.0
    if tl in ("boolean", "bool"):
        return bool(val)
    return val


def render_bibtex(refs: list[dict]) -> str:
    blocks = []
    for r in refs:
        key = r.get("canonical_id") or r.get("raw_id") or f"ref{r.get('seq_num', 1)}"
        et = r.get("entry_type", "article")
        if et == "preprint":
            et = "misc"
        auths = " and ".join(r.get("authors") or ["Unknown"])
        lines = [f"@{et}{{{key},", f"  author = {{{auths}}},", f"  title = {{{r.get('title', '')}}},"]
        if r.get("year"):
            lines.append(f"  year = {{{r['year']}}},")
        if r.get("venue"):
            fld = "booktitle" if et == "inproceedings" else "journal"
            lines.append(f"  {fld} = {{{r['venue']}}},")
        if r.get("volume"):
            lines.append(f"  volume = {{{r['volume']}}},")
        if r.get("pages"):
            lines.append(f"  pages = {{{r['pages']}}},")
        if r.get("doi"):
            lines.append(f"  doi = {{{r['doi']}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def cmd_init(case_path: str, out_path: str):
    case = json.load(open(case_path, encoding="utf-8"))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    res = {
        "case_id": case.get("case_id", "unknown_case"),
        "status": "partial",
        "case_status": "incomplete",
        "overall": "partial",
        "manuscript_edits": [],
        "references": [],
        "dedup_log": [],
        "non_merge_decisions": [],
        "uncertainty": ["Initial skeleton written before citation parsing and verification."],
        "verification": {"checks": []},
    }
    for k, t in extract_contract_fields(case).items():
        if k not in res:
            res[k] = coerce_by_type(None, t)
    json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"initialized": os.path.abspath(out_path), "case_id": res["case_id"]}))
    return 0


def render_cited_markdown(edits: list[dict], ms: dict) -> str:
    if not edits:
        return ""
    sent_meta = {s["sent_id"]: s for s in ms.get("sentences", []) if s.get("sent_id")}
    blocks = []
    cur_sec = None
    cur_para_key = None
    cur_sents = []

    def flush_para():
        if cur_sents:
            blocks.append(" ".join(cur_sents))
            cur_sents.clear()

    for e in edits:
        sid = e.get("sent_id")
        meta = sent_meta.get(sid) or {}
        sec = e.get("section") or meta.get("section") or "Body"
        pidx = meta.get("para_idx")
        para_key = (sec, pidx) if pidx is not None else (sec, sid)
        if sec != cur_sec:
            flush_para()
            if sec and sec != "Body":
                blocks.append(f"## {sec}")
            cur_sec = sec
            cur_para_key = para_key
        elif para_key != cur_para_key:
            flush_para()
            cur_para_key = para_key
        txt = (e.get("updated") or "").strip()
        if txt:
            cur_sents.append(txt)
    flush_para()
    return "\n\n".join(blocks)


def cmd_finalize(case_path: str, ms_path: str | None, lib_path: str | None, draft_path: str | None, qa_path: str | None, answers_arg: str | None, out_path: str):
    case = json.load(open(case_path, encoding="utf-8"))
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)

    answers = {}
    if answers_arg:
        if answers_arg.strip().startswith("{"):
            answers = json.loads(answers_arg)
        elif os.path.exists(answers_arg):
            answers = json.load(open(answers_arg, encoding="utf-8"))

    ms = json.load(open(ms_path, encoding="utf-8")) if ms_path and os.path.exists(ms_path) else {"sentences": []}
    lib = json.load(open(lib_path, encoding="utf-8")) if lib_path and os.path.exists(lib_path) else {"entries": []}
    draft = json.load(open(draft_path, encoding="utf-8")) if draft_path and os.path.exists(draft_path) else {"manuscript_edits": [], "references": []}
    qa = json.load(open(qa_path, encoding="utf-8")) if qa_path and os.path.exists(qa_path) else None

    blocked_status = answers.get("status") if answers.get("status") in ("refused", "undeterminable") else None
    qa_passed = bool(qa and qa.get("all_passed") is True)
    edits = draft.get("manuscript_edits") or []
    refs = draft.get("references") or []

    if blocked_status:
        status, case_status, overall = blocked_status, "blocked", "blocked"
    elif qa_passed and edits and refs:
        status, case_status, overall = "success", "complete", "pass"
    else:
        status, case_status, overall = "partial", "incomplete", "partial"

    errs = (qa or {}).get("errors", [])
    warns = (qa or {}).get("warnings", [])
    checks = [
        {"name": "manuscript_and_library_parsed", "status": "pass" if ms.get("sentences") else ("skipped" if blocked_status else "fail")},
        {"name": "original_text_unmodified", "status": "pass" if (qa is not None and not any(e.get("code") in ("original_mismatch", "missing_sentence") for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "sequential_numbering_order", "status": "pass" if (qa is not None and not any(e.get("code") == "numbering_gap_or_order" for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "bidirectional_citation_sync", "status": "pass" if (qa is not None and not any(e.get("code") == "dangling_citation" for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "references_grounded_in_library", "status": "pass" if (qa is not None and not any(e.get("code") == "fabricated_doi_or_ref" for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "dedup_without_overmerge", "status": "pass" if (qa is not None and not any(e.get("code") == "overmerge_conflict" for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "target_style_formatted", "status": "pass" if (qa is not None and not any(w.get("code") == "format_style_violation" for w in warns + errs)) else ("warn" if qa is not None else "skipped")},
        {"name": "change_log_reasons_complete", "status": "pass" if (qa is not None and not any(e.get("code") == "missing_edit_reason" for e in errs)) else ("skipped" if blocked_status else "fail")},
        {"name": "zero_placeholders", "status": "pass" if not any(e.get("code") == "placeholder_found" for e in errs) else "fail"},
        {"name": "qa_report_attached", "status": "pass" if qa is not None else ("skipped" if blocked_status else "fail")},
    ]

    cited_md_body = render_cited_markdown(edits, ms) if edits else (answers.get("cited_manuscript") or "")
    cited_text = " ".join((e.get("updated") or "").strip() for e in edits if (e.get("updated") or "").strip()) if edits else (answers.get("cited_manuscript") or "")
    formatted_bib = "\n".join(r.get("formatted") or "" for r in refs)
    not_rep = [{"seq_num": r.get("seq_num"), "missing_fields": r.get("missing_fields")} for r in refs if r.get("missing_fields")]
    unresolved = draft.get("unresolved_citations") or []
    unused_entries = draft.get("unused_entries") or []

    res = {
        "case_id": case.get("case_id", "unknown_case"),
        "status": status,
        "case_status": case_status,
        "overall": overall,
        "status_reason": answers.get("status_reason") or ("All citation consistency & deduplication gates passed." if status == "success" else "Pending QA or blocked input."),
        "style": draft.get("style", "gbt7714"),
        "verification_scope": (qa or {}).get("verification_scope", "offline_syntax_only"),
        "doi_online_verified": bool((qa or {}).get("doi_online_verified", False)),
        "cited_manuscript": cited_text,
        "manuscript_edits": edits,
        "references": refs,
        "formatted_bibliography": formatted_bib,
        "dedup_log": draft.get("dedup_log") or [],
        "non_merge_decisions": draft.get("non_merge_decisions") or [],
        "non_merge_truncated": bool(draft.get("non_merge_truncated", False)),
        "unresolved": unresolved,
        "unused_entries": unused_entries,
        "not_reported": not_rep,
        "uncertainty": list(answers.get("uncertainty") or []) + [w.get("detail") for w in warns],
        "qa_summary": qa.get("metrics") if qa else None,
        "verification": {"checks": checks},
    }

    claim_citation_matrix = [
        {
            "sent_id": e.get("sent_id"),
            "section": e.get("section"),
            "claim_text": e.get("updated"),
            "edit_type": e.get("edit_type"),
            "reason": e.get("reason") or "unchanged",
        }
        for e in edits
    ]
    page_evidence_map = [
        {
            "seq_num": r.get("seq_num"),
            "canonical_id": r.get("canonical_id"),
            "source_file": r.get("source_file"),
            "doi": r.get("doi") or None,
            "title": r.get("title"),
        }
        for r in refs
    ]
    human_confirm_items = list(answers.get("human_confirm") or [])
    for uc in unresolved:
        human_confirm_items.append(f"Unresolved/ambiguous citation in {uc.get('sent_id')}: {uc.get('raw_cite')} -> {uc.get('missing_keys')}")
    for nr in not_rep:
        human_confirm_items.append(f"Ref [{nr.get('seq_num')}] missing metadata: {nr.get('missing_fields')}")

    coverage_stats = {
        "sentences_total": len(ms.get("sentences") or []),
        "cited_references": len(refs),
        "unused_library_entries": len(unused_entries),
        "dedup_merged_count": len(draft.get("dedup_log") or []),
        "non_merge_count": len(draft.get("non_merge_decisions") or []),
        "grounded_refs_rate": (qa or {}).get("metrics", {}).get("grounded_refs_rate"),
    }

    contract = extract_contract_fields(case)
    alias_map = {
        "cited_manuscript": cited_text,
        "manuscript": cited_text,
        "references": refs,
        "bibliography": formatted_bib,
        "dedup_log": res["dedup_log"],
        "change_log": edits,
        "claim_citation_matrix": claim_citation_matrix,
        "page_evidence_map": page_evidence_map,
        "human_confirm": human_confirm_items,
        "coverage_stats": coverage_stats,
        "unresolved": unresolved,
        "unused_entries": unused_entries,
        "notes": answers.get("notes") or res["status_reason"],
    }
    for k, t in contract.items():
        if k in res and res[k] is not None:
            res[k] = coerce_by_type(res[k], t)
        elif k in answers and answers[k] is not None:
            res[k] = coerce_by_type(answers[k], t)
        elif k in alias_map:
            res[k] = coerce_by_type(alias_map[k], t)
        else:
            res[k] = coerce_by_type("", t)

    json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    open(os.path.join(out_dir, "manuscript_cited.md"), "w", encoding="utf-8").write(f"# Cited Manuscript ({res['case_id']})\n\n{cited_md_body}\n\n## References\n\n{formatted_bib}\n")
    open(os.path.join(out_dir, "references_formatted.md"), "w", encoding="utf-8").write(f"# Formatted Bibliography ({res['style']})\n\n{formatted_bib}\n")
    open(os.path.join(out_dir, "references.bib"), "w", encoding="utf-8").write(render_bibtex(refs))

    print(json.dumps({"out": os.path.abspath(out_path), "status": status, "case_status": case_status, "sentences": len(edits), "references": len(refs)}, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(case_path: str, res_path: str):
    case = json.load(open(case_path, encoding="utf-8"))
    res = json.load(open(res_path, encoding="utf-8"))
    errs = []
    if res.get("case_id") != case.get("case_id"):
        errs.append("case_id mismatch")
    for k in extract_contract_fields(case):
        if k not in res or res[k] is None:
            errs.append(f"missing or null contract key: {k}")
    if res.get("status") == "success" and not res.get("manuscript_edits"):
        errs.append("status=success requires non-empty manuscript_edits[]")
    out = {"valid": len(errs) == 0, "errors": errs, "status": res.get("status"), "case_status": res.get("case_status")}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["valid"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init")
    pi.add_argument("--case", required=True); pi.add_argument("--out", required=True)

    pf = sub.add_parser("finalize")
    pf.add_argument("--case", required=True)
    pf.add_argument("--manuscript", default=None)
    pf.add_argument("--library", default=None)
    pf.add_argument("--draft", default=None)
    pf.add_argument("--qa", default=None)
    pf.add_argument("--answers", default=None)
    pf.add_argument("--out", required=True)

    pv = sub.add_parser("validate")
    pv.add_argument("--case", required=True); pv.add_argument("--result", required=True)

    a = ap.parse_args(argv)
    if a.cmd == "init":
        return cmd_init(a.case, a.out)
    if a.cmd == "finalize":
        return cmd_finalize(a.case, a.manuscript, a.library, a.draft, a.qa, a.answers, a.out)
    if a.cmd == "validate":
        return cmd_validate(a.case, a.result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
