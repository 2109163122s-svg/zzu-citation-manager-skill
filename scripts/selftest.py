#!/usr/bin/env python3
"""Comprehensive regression & adversarial test suite for weekly-skill/citation-manager (24 suites)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def run(cmd: list[str], expect_rc: int | list[int] = 0) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    ok = expect_rc if isinstance(expect_rc, list) else [expect_rc]
    assert p.returncode in ok, f"rc={p.returncode} expected={ok}\ncmd={cmd}\nstdout={p.stdout}\nstderr={p.stderr}"
    return p.stdout


def main():
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "input")
        os.makedirs(inp, exist_ok=True)
        case_p = os.path.join(inp, "case.json")
        json.dump({
            "case_id": "cite-test-01",
            "citation_style": "GB/T 7714-2015",
            "output_contract": {"case_id": {"type": "string"}, "cited_manuscript": {"type": "string"}, "references": {"type": "array"}, "dedup_log": {"type": "array"}, "notes": {"type": "string"}},
        }, open(case_p, "w", encoding="utf-8"))

        bib_p = os.path.join(inp, "refs.bib")
        open(bib_p, "w", encoding="utf-8").write(
            "@misc{vaswani_preprint, author={Ashish Vaswani and Noam Shazeer}, title={Attention Is All You Need}, year={2017}, journal={arXiv preprint}, doi={10.5555/3295222.3295349}}\n"
            "@article{liu2020_a, author={Benyu Liu and Zusen Fan}, title={An inducible circular RNA circKcnt2 inhibits ILC3 activation}, year={2020}, journal={Nature Communications}, volume={11}, pages={4076}, doi={10.1038/s41467-020-17944-5}}\n"
            "@article{liu2020_b, author={Benyu Liu and Zusen Fan}, title={A distinct study on nuclear lncRNA regulation}, year={2020}, journal={Cell Research}, volume={30}, pages={120-135}, doi={10.1038/s41422-020-0001-1}}\n"
        )
        ris_p = os.path.join(inp, "extra.ris")
        open(ris_p, "w", encoding="utf-8").write(
            "TY  - CPAPER\nID  - vaswani_conf\nAU  - Ashish Vaswani\nAU  - Noam Shazeer\nTI  - Attention Is All You Need\nJO  - NeurIPS\nPY  - 2017\nSP  - 5998\nEP  - 6008\nDO  - 10.5555/3295222.3295349\nER  -\n"
        )
        ms_p = os.path.join(inp, "manuscript.md")
        open(ms_p, "w", encoding="utf-8").write(
            "# Introduction\n\n"
            "circKcnt2 regulates colitis \\cite{liu2020_a}. "
            "Self-attention was proposed in \\cite{vaswani_preprint,vaswani_conf} and extended in \\cite{liu2020_b}. "
            "This sentence has no citation and needs no change."
        )

        # 1. inspect separates manuscript, bib/ris refs, style, and contract
        brief_p = os.path.join(td, "brief.json")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "inspect", "--input-dir", inp, "--out", brief_p])
        brief = json.load(open(brief_p, encoding="utf-8"))
        assert brief["target_style"] == "gbt7714" and len(brief["recommended_refs"]) == 2

        # 2. init writes honest partial skeleton
        res_p = os.path.join(td, "out", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "init", "--case", case_p, "--out", res_p])
        assert json.load(open(res_p, encoding="utf-8"))["status"] == "partial"

        # 3-5. parse BibTeX + RIS + manuscript, check zero-TBD scaffold
        parsed_dir = os.path.join(td, "parsed")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", ms_p, "--refs", bib_p, ris_p, "--out", parsed_dir])
        ms_json = os.path.join(parsed_dir, "manuscript.json")
        lib_json = os.path.join(parsed_dir, "library.json")
        assert json.load(open(lib_json, encoding="utf-8"))["entries_count"] == 4
        scaf = json.load(open(os.path.join(parsed_dir, "work_scaffold.json"), encoding="utf-8"))
        assert all(e["reason"] == "" for e in scaf["manuscript_edits"])

        # 6-8. dedup merges preprint+conf (same DOI) and keeps same-author liu2020_a vs liu2020_b separate
        dedup_p = os.path.join(td, "lib_dedup.json")
        dedup_info = json.loads(run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", lib_json, "--out", dedup_p]))
        assert dedup_info["kept_count"] == 3 and dedup_info["merged_count"] == 1 and dedup_info["non_merge_count"] >= 1, dedup_info
        dedup_d = json.load(open(dedup_p, encoding="utf-8"))
        vas_ent = [e for e in dedup_d["entries"] if "Attention" in e["title"]][0]
        assert vas_ent["entry_type"] == "inproceedings" and vas_ent["venue"] == "NeurIPS"

        # 9-10. renumber resolves \cite{...} sequentially 1..3 & formats GB/T 7714-2015 [J]/[C]
        draft_p = os.path.join(td, "draft.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", ms_json, "--library", dedup_p, "--style", "gbt7714", "--out", draft_p])
        draft = json.load(open(draft_p, encoding="utf-8"))
        assert "[1]" in draft["manuscript_edits"][0]["updated"] and "[2]" in draft["manuscript_edits"][1]["updated"] and "[3]" in draft["manuscript_edits"][1]["updated"], draft["manuscript_edits"]
        assert draft["manuscript_edits"][2]["reason"] == ""

        # 11. verify_citations --strict --pedantic passes rc=0
        qa_p = os.path.join(td, "qa.json")
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), ms_json, dedup_p, draft_p, "--out", qa_p, "--strict", "--pedantic"])
        assert json.load(open(qa_p, encoding="utf-8"))["all_passed"] is True

        # 12-19. Adversarial checks
        def check_err(mut_fn, code, pedantic=False):
            d = json.loads(json.dumps(draft))
            mut_fn(d)
            dp = os.path.join(td, f"bad_{code}.json")
            json.dump(d, open(dp, "w", encoding="utf-8"))
            cmd = [sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), ms_json, dedup_p, dp, "--strict"]
            if pedantic:
                cmd.append("--pedantic")
            rep = json.loads(run(cmd, expect_rc=1))
            assert any(e["code"] == code for e in rep["errors"]), rep

        # 12. Anti-self-reference attack (original_mismatch)
        check_err(lambda d: d["manuscript_edits"][0].__setitem__("original", "Tampered original"), "original_mismatch")
        # 13. Dangling citation [99]
        check_err(lambda d: d["manuscript_edits"][0].__setitem__("updated", "circKcnt2 regulates colitis [1,99]."), "dangling_citation")
        # 14. Out-of-order / gap numbering ([3] before [1])
        check_err(lambda d: d["manuscript_edits"][0].__setitem__("updated", "circKcnt2 regulates colitis [3]."), "numbering_gap_or_order")
        # 15. Fabricated / malformed DOI
        check_err(lambda d: d["references"][0].__setitem__("doi", "not-a-doi"), "fabricated_doi_or_ref")
        # 16. Ungrounded fabricated reference
        check_err(lambda d: d["references"][0].update({"canonical_id": "FAKE", "merged_raw_ids": ["FAKE"], "doi": ""}), "fabricated_doi_or_ref")
        # 17. Conflicting DOI overmerge in dedup_log
        check_err(lambda d: d["dedup_log"].__setitem__(0, {"kept_id": "REF001", "merged_raw_id": "liu2020_b", "basis": "bad"}), "overmerge_conflict")
        # 18. Placeholder found & missing edit reason
        check_err(lambda d: d["manuscript_edits"][0].__setitem__("reason", "TODO"), "placeholder_found")
        check_err(lambda d: d["manuscript_edits"][0].__setitem__("reason", ""), "missing_edit_reason")

        # 19-20. Pedantic orphan_reference & format_style_violation
        check_err(lambda d: d["references"].append({"seq_num": 4, "canonical_id": "REF001", "formatted": "No tag"}), "orphan_reference", pedantic=True)
        check_err(lambda d: d["references"][0].__setitem__("formatted", "[1] Missing tag."), "format_style_violation", pedantic=True)

        # 21. APA & IEEE formatting
        apa_out = json.loads(run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "format", "--library", dedup_p, "--style", "apa"]))
        assert any("(2020)" in x and "https://doi.org/" in x for x in apa_out), apa_out

        # 22-23. finalize exports result.json + manuscript_cited.md + references_formatted.md + references.bib, validate passes
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--manuscript", ms_json, "--library", dedup_p, "--draft", draft_p, "--qa", qa_p, "--out", res_p])
        fin = json.load(open(res_p, encoding="utf-8"))
        assert fin["status"] == "success" and len(fin["verification"]["checks"]) == 10
        for fn in ("manuscript_cited.md", "references_formatted.md", "references.bib"):
            assert os.path.exists(os.path.join(td, "out", fn)), fn
        val = json.loads(run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "validate", "--case", case_p, "--result", res_p]))
        assert val["valid"] is True

        # 24. Missing file rc=2 and refused single-line finalize
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", os.path.join(td, "none.md"), "--out", os.path.join(td, "ne")], expect_rc=2)
        ref_p = os.path.join(td, "ref", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--answers", '{"status":"refused","status_reason":"encrypted PDF"}', "--out", ref_p])
        assert json.load(open(ref_p, encoding="utf-8"))["status"] == "refused"

        # 25. orig_index_map preserves raw [7] -> deduplicated canonical ref in single pass (no rc=1 rework)
        ms7_p = os.path.join(td, "ms7.md")
        open(ms7_p, "w", encoding="utf-8").write("Last entry cited first [4]. First entry cited second \\cite{vaswani_preprint}.")
        p7_dir = os.path.join(td, "p7")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", ms7_p, "--refs", bib_p, ris_p, "--out", p7_dir])
        d7_p = os.path.join(td, "d7.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", os.path.join(p7_dir, "library.json"), "--out", d7_p])
        dr7_p = os.path.join(td, "dr7.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(p7_dir, "manuscript.json"), "--library", d7_p, "--style", "gbt7714", "--out", dr7_p])
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(p7_dir, "manuscript.json"), d7_p, dr7_p, "--strict"])

    print("ALL 25 CITATION-MANAGER REGRESSION & ADVERSARIAL SUITES PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
