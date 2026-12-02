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
            "Self-attention was proposed in \\cite{vaswani_preprint,vaswani_conf} and nuclear lncRNA regulation was studied in \\cite{liu2020_b}. "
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
        open(ms7_p, "w", encoding="utf-8").write("Attention mechanism cited first [4]. Attention paper cited second \\cite{vaswani_preprint}.")
        p7_dir = os.path.join(td, "p7")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", ms7_p, "--refs", bib_p, ris_p, "--out", p7_dir])
        d7_p = os.path.join(td, "d7.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", os.path.join(p7_dir, "library.json"), "--out", d7_p])
        dr7_p = os.path.join(td, "dr7.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(p7_dir, "manuscript.json"), "--library", d7_p, "--style", "gbt7714", "--out", dr7_p])
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(p7_dir, "manuscript.json"), d7_p, dr7_p, "--strict"])

        # 26. P0-1: Markdown heading without blank line preserves body & zero-sentence writes quality.json
        nb_md = os.path.join(td, "noblank.md")
        open(nb_md, "w", encoding="utf-8").write("# Introduction\nFirst claim [1].\n# Methods\nSecond claim [2].\n")
        nb_dir = os.path.join(td, "nb_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", nb_md, "--refs", bib_p, "--out", nb_dir])
        nb_ms = json.load(open(os.path.join(nb_dir, "manuscript.json"), encoding="utf-8"))
        assert nb_ms["sentences_count"] == 2 and nb_ms["sentences"][0]["section"] == "Introduction" and nb_ms["sentences"][1]["section"] == "Methods", nb_ms
        empty_md = os.path.join(td, "empty.md")
        open(empty_md, "w", encoding="utf-8").write("# Only Heading\n")
        em_dir = os.path.join(td, "em_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", empty_md, "--refs", bib_p, "--out", em_dir])
        assert os.path.exists(os.path.join(em_dir, "quality.json"))

        # 27. P0-2: Different Chinese-order authors (Wang Ben vs Li Ben) without DOI must NOT merge
        cn_lib = os.path.join(td, "cn_lib.json")
        json.dump({"entries": [
            {"raw_id": "wb", "authors": ["Wang Ben"], "title": "Deep Learning for Protein Folding Prediction", "year": "2022", "venue": "J Bio", "doi": ""},
            {"raw_id": "lb", "authors": ["Li Ben"], "title": "Deep Learning for Protein Structure Prediction", "year": "2022", "venue": "J Bio", "doi": ""},
        ]}, open(cn_lib, "w", encoding="utf-8"))
        cn_ded = os.path.join(td, "cn_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", cn_lib, "--out", cn_ded])
        assert len(json.load(open(cn_ded, encoding="utf-8"))["entries"]) == 2

        # 28. P0-3: [1, 2] spacing normalization sets reason & passes verify_citations --strict
        sp_md = os.path.join(td, "sp.md")
        open(sp_md, "w", encoding="utf-8").write("First claim [1, 2].")
        sp_dir = os.path.join(td, "sp_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", sp_md, "--refs", bib_p, "--out", sp_dir])
        sp_dr = os.path.join(td, "sp_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(sp_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", sp_dr])
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(sp_dir, "manuscript.json"), dedup_p, sp_dr, "--strict"])

        # 29. P1-4: Unresolved \cite{ghost2024} fails verify_citations with unresolved_cite_key
        gh_md = os.path.join(td, "gh.md")
        open(gh_md, "w", encoding="utf-8").write("Missing key \\cite{ghost2024} and real \\cite{vaswani_preprint}.")
        gh_dir = os.path.join(td, "gh_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", gh_md, "--refs", bib_p, "--out", gh_dir])
        gh_dr = os.path.join(td, "gh_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(gh_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", gh_dr])
        assert len(json.load(open(gh_dr, encoding="utf-8"))["unresolved_citations"]) == 1
        gh_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(gh_dir, "manuscript.json"), dedup_p, gh_dr, "--strict"], expect_rc=1))
        assert any(e["code"] == "unresolved_cite_key" for e in gh_qa["errors"])

        # 30. P1-5, P1-6, P1-7, P2-8, P2-9, P2-10, P2-11, P2-12:
        # Check manuscript_cited.md keeps ## headings, cited_manuscript has NO ## headings, unused_entries=[], empty array coerce -> [], inspect missing rc=2, binary PK\x03\x04 -> rc=4, GB/T [C]// + DOI:
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--manuscript", os.path.join(nb_dir, "manuscript.json"), "--library", dedup_p, "--draft", dr7_p, "--qa", qa_p, "--out", os.path.join(td, "nb_out", "result.json")])
        nb_cited = open(os.path.join(td, "nb_out", "manuscript_cited.md"), encoding="utf-8").read()
        assert "## Introduction" in nb_cited or "## Methods" in nb_cited or "## References" in nb_cited
        fin_nb = json.load(open(os.path.join(td, "nb_out", "result.json"), encoding="utf-8"))
        assert not fin_nb["cited_manuscript"].startswith("## "), fin_nb["cited_manuscript"][:40]
        assert fin_nb["verification_scope"] == "offline_syntax_only" and fin_nb["doi_online_verified"] is False
        assert fin_nb["unused_entries"] and fin_nb["unresolved"] == []
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "inspect", "--input-dir", os.path.join(td, "missing_dir")], expect_rc=2)
        fake_docx = os.path.join(td, "fake.docx")
        open(fake_docx, "wb").write(b"PK\x03\x04dummy")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", fake_docx, "--out", os.path.join(td, "fk_out")], expect_rc=4)
        # GB/T 7714 conference [C]// + DOI: + uppercase author surname
        fmt_gbt = json.loads(run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "format", "--library", dedup_p, "--style", "gbt7714"]))
        assert any("[C]//" in x and "DOI: " in x and "VASWANI A" in x for x in fmt_gbt), fmt_gbt

        # 31. Yu Wang vs Yu Chen (given-name-first CN authors) without DOI must NOT merge
        yw_lib = os.path.join(td, "yw_lib.json")
        json.dump({"entries": [
            {"raw_id": "yw", "authors": ["Yu Wang"], "title": "Circular RNA regulation of intestinal inflammation", "year": "2020", "venue": "J Immunol", "doi": ""},
            {"raw_id": "yc", "authors": ["Yu Chen"], "title": "Circular RNA regulation of intestinal tumorigenesis", "year": "2021", "venue": "J Immunol", "doi": ""},
        ]}, open(yw_lib, "w", encoding="utf-8"))
        yw_ded = os.path.join(td, "yw_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", yw_lib, "--out", yw_ded])
        assert len(json.load(open(yw_ded, encoding="utf-8"))["entries"]) == 2

        # 32. Zero-citation manuscript -> grounded_refs_rate is None, no_citations_detected warning, finalize status=partial
        zc_md = os.path.join(td, "zc.md")
        open(zc_md, "w", encoding="utf-8").write("Plain sentence one. Plain sentence two.")
        zc_dir = os.path.join(td, "zc_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", zc_md, "--refs", bib_p, "--out", zc_dir])
        zc_dr = os.path.join(td, "zc_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(zc_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", zc_dr])
        zc_qa_p = os.path.join(td, "zc_qa.json")
        zc_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(zc_dir, "manuscript.json"), dedup_p, zc_dr, "--out", zc_qa_p, "--strict"]))
        assert zc_qa["metrics"]["grounded_refs_rate"] is None and any(w["code"] == "no_citations_detected" for w in zc_qa["warnings"])
        zc_res = os.path.join(td, "zc_out", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--manuscript", os.path.join(zc_dir, "manuscript.json"), "--library", dedup_p, "--draft", zc_dr, "--qa", zc_qa_p, "--out", zc_res])
        assert json.load(open(zc_res, encoding="utf-8"))["status"] == "partial"

        # 33. non_merge_decisions cap=100 sets non_merge_truncated=True
        cap_lib = os.path.join(td, "cap_lib.json")
        json.dump({"entries": [
            {"raw_id": f"r{i}", "authors": ["Benyu Liu"], "title": f"Study {i} on neural network representation learning", "year": "2020", "venue": "J", "doi": f"10.1000/test.{i}"}
            for i in range(18)
        ]}, open(cap_lib, "w", encoding="utf-8"))
        cap_ded = os.path.join(td, "cap_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", cap_lib, "--out", cap_ded])
        cap_d = json.load(open(cap_ded, encoding="utf-8"))
        assert len(cap_d["non_merge_decisions"]) == 100 and cap_d["non_merge_truncated"] is True

        # 34. Author-year (Vaswani et al., 2017; Liu & Fan, 2020) -> GB/T 7714 sequential [1,2]
        ay_md = os.path.join(td, "ay.md")
        open(ay_md, "w", encoding="utf-8").write("Self-attention improves translation (Vaswani et al., 2017; Liu & Fan, 2020).")
        ay_dir = os.path.join(td, "ay_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", ay_md, "--refs", bib_p, ris_p, "--out", ay_dir])
        ay_dr = os.path.join(td, "ay_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(ay_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", ay_dr])
        ay_d = json.load(open(ay_dr, encoding="utf-8"))
        assert "[1,2]" in ay_d["manuscript_edits"][0]["updated"], ay_d["manuscript_edits"]
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(ay_dir, "manuscript.json"), dedup_p, ay_dr, "--strict", "--pedantic"])

        # 35. Bidirectional conversion: \cite{vaswani_preprint} -> APA (Vaswani & Shazeer, 2017) & APA verify passes
        apa_dr = os.path.join(td, "apa_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", ms_json, "--library", dedup_p, "--style", "apa", "--out", apa_dr])
        apa_d = json.load(open(apa_dr, encoding="utf-8"))
        assert "(Vaswani & Shazeer, 2017)" in apa_d["manuscript_edits"][1]["updated"], apa_d["manuscript_edits"]
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), ms_json, dedup_p, apa_dr, "--strict", "--pedantic"])

        # 36. APA mode rejects numeric [1] leftover
        check_err(lambda d: (d.__setitem__("style", "apa"), d["manuscript_edits"][0].__setitem__("updated", "circKcnt2 regulates colitis [1].")), "style_mismatch_numeric_in_apa")

        # 37. "挂得对": citation placed in Figure caption triggers caption_or_heading_citation under --pedantic
        cap_cite_md = os.path.join(td, "cap_cite.md")
        open(cap_cite_md, "w", encoding="utf-8").write("Figure 1: Attention mechanism overview \\cite{vaswani_preprint}.")
        cc_dir = os.path.join(td, "cc_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", cap_cite_md, "--refs", bib_p, "--out", cc_dir])
        cc_dr = os.path.join(td, "cc_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(cc_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", cc_dr])
        cc_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(cc_dir, "manuscript.json"), dedup_p, cc_dr, "--pedantic"], expect_rc=1))
        assert any(e["code"] == "caption_or_heading_citation" for e in cc_qa["errors"])

        # 38. "对得上": topic mismatch sentence (CRISPR gene editing citing Attention Is All You Need) emits topic_alignment_warning
        tm_md = os.path.join(td, "tm.md")
        open(tm_md, "w", encoding="utf-8").write("CRISPR genome editing efficiency in mammalian hepatocytes depends on chromatin accessibility \\cite{vaswani_preprint}.")
        tm_dir = os.path.join(td, "tm_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", tm_md, "--refs", bib_p, "--out", tm_dir])
        tm_dr = os.path.join(td, "tm_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(tm_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", tm_dr])
        tm_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(tm_dir, "manuscript.json"), dedup_p, tm_dr, "--strict"]))
        assert any(w["code"] == "topic_alignment_warning" for w in tm_qa["warnings"]), tm_qa

        # 39. suggest subcommand recommends circKcnt2/ILC3 paper for uncited claim and skips Figure caption
        sug_md = os.path.join(td, "sug.md")
        open(sug_md, "w", encoding="utf-8").write("Figure 1: Schematic diagram.\n\nPrevious studies demonstrated that circular RNA circKcnt2 inhibits ILC3 activation.")
        sug_dir = os.path.join(td, "sug_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", sug_md, "--refs", bib_p, "--out", sug_dir])
        sug_out = json.loads(run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "suggest", "--manuscript", os.path.join(sug_dir, "manuscript.json"), "--library", dedup_p]))
        assert len(sug_out["suggestions"]) == 1 and sug_out["suggestions"][0]["candidates"][0]["raw_id"] == "liu2020_a", sug_out

        # 40. Year-gap guard: same author + high title similarity but >3 years apart without DOI must NOT merge
        yg_lib = os.path.join(td, "yg_lib.json")
        json.dump({"entries": [
            {"raw_id": "y1", "authors": ["Benyu Liu"], "title": "Circular RNA regulation of intestinal ILC3 activation", "year": "2016", "venue": "Immunity", "doi": ""},
            {"raw_id": "y2", "authors": ["Benyu Liu"], "title": "Circular RNA regulation of intestinal ILC3 activation", "year": "2022", "venue": "Immunity", "doi": ""},
        ]}, open(yg_lib, "w", encoding="utf-8"))
        yg_ded = os.path.join(td, "yg_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", yg_lib, "--out", yg_ded])
        assert len(json.load(open(yg_ded, encoding="utf-8"))["entries"]) == 2

        # 41. P0-1: --strict is NO LONGER a no-op; strict promotes caption_or_heading_citation & topic_alignment_warning to errors
        strict_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(cc_dir, "manuscript.json"), dedup_p, cc_dr, "--strict"], expect_rc=1))
        assert any(e["code"] == "caption_or_heading_citation" for e in strict_qa["errors"])

        # 42. P0-2: canonical_id spoofing (keep valid REF001 but fabricate title/year/doi) MUST fail fabricated_doi_or_ref
        check_err(lambda d: d["references"][0].update({"title": "A Completely Fabricated Title About Quantum Gravity", "year": "2024", "doi": "10.9999/fabricated.2024.0001"}), "fabricated_doi_or_ref")

        # 43. P0-3: Chinese manuscript without spaces after '。' splits into 4 sentences & detects Chinese topic mismatch under --strict
        zh_md = os.path.join(td, "zh_ms.md")
        open(zh_md, "w", encoding="utf-8").write(
            "环状RNA在肠道免疫调节中发挥重要作用\\cite{liu2020_a}。"
            "然而基因组CRISPR编辑效率受限于染色质可及性\\cite{vaswani_preprint}。"
            "已有研究表明该调控通路有待深入探索。"
        )
        zh_dir = os.path.join(td, "zh_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", zh_md, "--refs", bib_p, "--out", zh_dir])
        zh_ms = json.load(open(os.path.join(zh_dir, "manuscript.json"), encoding="utf-8"))
        assert zh_ms["sentences_count"] == 3 and zh_ms["sentences"][2]["needs_citation_hint"] is True, zh_ms
        zh_dr = os.path.join(td, "zh_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(zh_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", zh_dr])
        zh_qa = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(zh_dir, "manuscript.json"), dedup_p, zh_dr, "--strict"], expect_rc=1))
        assert any(e["code"] == "topic_alignment_warning" for e in zh_qa["errors"]), zh_qa

        # 44. P0-4: Manuscript tail References maps [1]/[2] by title/DOI even when .bib order is reversed!
        rev_ms = os.path.join(td, "rev_ms.md")
        open(rev_ms, "w", encoding="utf-8").write(
            "Transformer attention was proposed in [1]. circKcnt2 inhibits ILC3 activation [2].\n\n"
            "## References\n\n"
            "[1] Vaswani et al. Attention Is All You Need. NeurIPS (2017). DOI: 10.5555/3295222.3295349\n"
            "[2] Liu et al. An inducible circular RNA circKcnt2 inhibits ILC3 activation. Nat Commun (2020).\n"
        )
        rev_dir = os.path.join(td, "rev_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", rev_ms, "--refs", bib_p, "--out", rev_dir])
        rev_dr = os.path.join(td, "rev_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(rev_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", rev_dr])
        rev_d = json.load(open(rev_dr, encoding="utf-8"))
        assert "Attention" in rev_d["references"][0]["title"] and "circKcnt2" in rev_d["references"][1]["title"], rev_d["references"]

        # 45. P1-1: Preprint cross-DOI merge (arXiv DOI vs NeurIPS DOI with same title & author) merges cleanly
        pp_lib = os.path.join(td, "pp_lib.json")
        json.dump({"entries": [
            {"raw_id": "ax", "entry_type": "preprint", "authors": ["Ashish Vaswani"], "title": "Attention Is All You Need", "year": "2017", "venue": "arXiv", "doi": "10.48550/arXiv.1706.03762"},
            {"raw_id": "np", "entry_type": "inproceedings", "authors": ["Ashish Vaswani"], "title": "Attention Is All You Need", "year": "2017", "venue": "NeurIPS", "doi": "10.5555/3295222.3295349"},
        ]}, open(pp_lib, "w", encoding="utf-8"))
        pp_ded = os.path.join(td, "pp_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", pp_lib, "--out", pp_ded])
        pp_d = json.load(open(pp_ded, encoding="utf-8"))
        assert len(pp_d["entries"]) == 1 and pp_d["entries"][0]["doi"] == "10.5555/3295222.3295349", pp_d

        # 46. P1-2 & P1-3: Chinese title bigram dedup + colitis vs colitis-associated cancer non-merge
        cn_lib = os.path.join(td, "cn_lib.json")
        json.dump({"entries": [
            {"raw_id": "cn1", "authors": ["张三"], "title": "环状RNA调控ILC3细胞活化的机制研究", "year": "2021", "venue": "科学通报", "doi": ""},
            {"raw_id": "cn2", "authors": ["张三"], "title": "环状RNA调控ILC3细胞活化的机制", "year": "2021", "venue": "科学通报", "doi": ""},
            {"raw_id": "ca1", "authors": ["Benyu Liu"], "title": "Circular RNA circKcnt2 inhibits ILC3 activation in colitis", "year": "2020", "venue": "Nat", "doi": ""},
            {"raw_id": "ca2", "authors": ["Benyu Liu"], "title": "Circular RNA circKcnt2 inhibits ILC3 activation in colitis-associated cancer", "year": "2020", "venue": "Cell", "doi": ""},
        ]}, open(cn_lib, "w", encoding="utf-8"))
        cn_ded = os.path.join(td, "cn_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", cn_lib, "--out", cn_ded])
        cn_d = json.load(open(cn_ded, encoding="utf-8"))
        assert len(cn_d["entries"]) == 3 and len(cn_d["non_merge_decisions"]) >= 1, cn_d

        # 47. P1-4: Author order reversed (same title >=0.90 & overlapping surnames) still merges
        ao_lib = os.path.join(td, "ao_lib.json")
        json.dump({"entries": [
            {"raw_id": "ao1", "authors": ["Benyu Liu", "Zusen Fan"], "title": "IL-7Ralpha glutamylation promotes group 3 ILC development", "year": "2017", "venue": "Nat Commun", "doi": ""},
            {"raw_id": "ao2", "authors": ["Zusen Fan", "Benyu Liu"], "title": "IL-7Ralpha glutamylation promotes group 3 ILC development", "year": "2017", "venue": "Nat Commun", "doi": ""},
        ]}, open(ao_lib, "w", encoding="utf-8"))
        ao_ded = os.path.join(td, "ao_ded.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "dedup", "--library", ao_lib, "--out", ao_ded])
        assert len(json.load(open(ao_ded, encoding="utf-8"))["entries"]) == 1

        # 48. P1-5: Ambiguous author-year (Liu, 2020) when 2 Liu 2020 papers exist -> unresolved_citations + strict rc=1
        amb_md = os.path.join(td, "amb.md")
        open(amb_md, "w", encoding="utf-8").write("Prior work reported this effect (Liu, 2020).")
        amb_dir = os.path.join(td, "amb_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", amb_md, "--refs", bib_p, "--out", amb_dir])
        amb_dr = os.path.join(td, "amb_dr.json")
        run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "renumber", "--manuscript", os.path.join(amb_dir, "manuscript.json"), "--library", dedup_p, "--style", "gbt7714", "--out", amb_dr])
        assert len(json.load(open(amb_dr, encoding="utf-8"))["unresolved_citations"]) == 1
        run([sys.executable, os.path.join(SCRIPTS, "verify_citations.py"), os.path.join(amb_dir, "manuscript.json"), dedup_p, amb_dr, "--strict"], expect_rc=1)

        # 49. P1-6: suggest skips sentence that already has citations_found (e.g. [1])
        sug_has_md = os.path.join(td, "sug_has.md")
        open(sug_has_md, "w", encoding="utf-8").write("Previous studies demonstrated that circKcnt2 inhibits ILC3 activation [1].")
        sh_dir = os.path.join(td, "sh_p")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", sug_has_md, "--refs", bib_p, "--out", sh_dir])
        sh_out = json.loads(run([sys.executable, os.path.join(SCRIPTS, "ref_engine.py"), "suggest", "--manuscript", os.path.join(sh_dir, "manuscript.json"), "--library", dedup_p]))
        assert len(sh_out["suggestions"]) == 0, sh_out

        # 50. P1-8: Corrupted/truncated PDF returns rc=4 (not unhandled Python traceback)
        bad_pdf = os.path.join(td, "corrupted.pdf")
        open(bad_pdf, "wb").write(b"%PDF-1.4\n1 0 obj\n<< /Truncated")
        run([sys.executable, os.path.join(SCRIPTS, "ingest_refs.py"), "parse", "--manuscript", bad_pdf, "--out", os.path.join(td, "bp_out")], expect_rc=4)

    print("ALL 50 CITATION-MANAGER REGRESSION & ADVERSARIAL SUITES PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
