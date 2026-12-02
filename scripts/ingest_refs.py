#!/usr/bin/env python3
"""Manuscript & Reference Library (BibTeX / RIS / JSON / Text / PDF) ingestion for Citation Management.

Exit codes: 0 ok; 2 file not found; 3 no backend; 4 no extractable text; 5 encrypted PDF.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

INSTRUCTION_NAMES = {
    "case.json", "task.md", "instruction.md", "style_guide.md",
    "target-fields.json", "config.json",
}
REF_EXTS = {".bib", ".ris"}
BRACKET_CITE_RE = re.compile(r"\[\s*(\d+(?:\s*[,–\-−]\s*\d+)*)\s*\]")
LATEX_CITE_RE = re.compile(r"\\cite[a-zA-Z]*\{([^}]+)\}")
AUTHOR_YEAR_RE = re.compile(r"\(([A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?(?:,\s*\d{4}[a-z]?)(?:\s*;\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,\s*\d{4}[a-z]?)*)\)")
CLAIM_HINT_RE = re.compile(
    r"(?:\b(?:shown|demonstrated|reported|proposed|outperforms?|achieves?|reduces?|increases?|inhibits?|previous|prior|et al\.|studies)\b"
    r"|研究表明|研究显示|已有研究|早期研究|报道|指出|发现|提出|证明|证实|揭示|相比|优于|抑制|促进|调控)",
    re.I,
)


def sha256_16(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def split_sentences_safe(text: str) -> list[str]:
    t = re.sub(
        r"\b(Fig|Figs|Eq|Eqs|Tab|Ref|Refs|Sec|No|Vol|pp|et al|vs|e\.g|i\.e|ca|approx|Dr|Prof|[A-Z]\.[a-z])\.\s*",
        lambda m: m.group(0).replace(".", "<DOT>"),
        text,
    )
    t = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", t)
    # Split on Chinese sentence enders (with or without trailing space) OR English sentence enders followed by whitespace
    parts = re.split(r"(?<=[。？！])\s*|(?<=[\.\?\!])\s+", t)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


def parse_bibtex(raw: str, src_name: str) -> list[dict]:
    entries = []
    # Split on @type{key,
    blocks = re.split(r"(?=@[A-Za-z]+\s*\{)", raw)
    for blk in blocks:
        blk = blk.strip()
        m = re.match(r"^@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,([\s\S]*)\}\s*$", blk)
        if not m:
            continue
        etype, key, body = m.group(1).lower(), m.group(2).strip(), m.group(3)
        fields = {}
        for fm in re.finditer(r"([A-Za-z_]+)\s*=\s*(?:\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}|\"([^\"]*)\"|(\d+))", body):
            fk = fm.group(1).lower()
            fv = fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))
            fields[fk] = norm_space((fv or "").replace("{", "").replace("}", ""))
        authors = [norm_space(a) for a in re.split(r"\s+and\s+", fields.get("author", "")) if norm_space(a)]
        title = fields.get("title", "")
        year = fields.get("year", "")
        venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or ""
        doi = fields.get("doi", "").strip()
        if "arxiv" in venue.lower() or "arxiv" in fields.get("archiveprefix", "").lower():
            etype = "preprint"
        missing = [k for k, v in (("authors", authors), ("title", title), ("year", year), ("venue", venue), ("doi", doi)) if not v]
        entries.append({
            "raw_id": key,
            "source_file": src_name,
            "entry_type": etype,
            "authors": authors,
            "title": title,
            "year": year,
            "venue": venue,
            "volume": fields.get("volume", ""),
            "issue": fields.get("number", ""),
            "pages": fields.get("pages", "").replace("--", "-"),
            "doi": doi,
            "url": fields.get("url", ""),
            "missing_fields": missing,
        })
    return entries


def parse_ris(raw: str, src_name: str) -> list[dict]:
    entries = []
    cur = {"authors": [], "missing_fields": []}
    idx = 0

    def flush():
        nonlocal idx, cur
        if not cur.get("title") and not cur.get("authors"):
            cur = {"authors": []}
            return
        idx += 1
        ty_map = {"JOUR": "article", "CONF": "inproceedings", "CPAPER": "inproceedings", "BOOK": "book", "THES": "thesis", "ELEC": "misc"}
        etype = ty_map.get((cur.get("ty") or "").upper(), "article")
        venue = cur.get("venue") or ""
        if "arxiv" in venue.lower() or "preprint" in venue.lower():
            etype = "preprint"
        pages = f"{cur.get('sp', '')}-{cur.get('ep', '')}".strip("-")
        rid = cur.get("id") or f"RIS_{idx:03d}"
        missing = [k for k, v in (("authors", cur.get("authors")), ("title", cur.get("title")), ("year", cur.get("year")), ("venue", venue), ("doi", cur.get("doi"))) if not v]
        entries.append({
            "raw_id": rid,
            "source_file": src_name,
            "entry_type": etype,
            "authors": cur.get("authors", []),
            "title": cur.get("title", ""),
            "year": cur.get("year", ""),
            "venue": venue,
            "volume": cur.get("vl", ""),
            "issue": cur.get("is", ""),
            "pages": pages,
            "doi": cur.get("doi", ""),
            "url": cur.get("url", ""),
            "missing_fields": missing,
        })
        cur = {"authors": []}

    for line in raw.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line.strip())
        if not m:
            continue
        tag, val = m.group(1), norm_space(m.group(2))
        if tag == "ER":
            flush()
        elif tag == "TY":
            cur["ty"] = val
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("AU", "A1"):
            if val:
                cur["authors"].append(val)
        elif tag in ("PY", "Y1"):
            ym = re.search(r"(19\d{2}|20[0-2]\d)", val)
            if ym:
                cur["year"] = ym.group(1)
        elif tag in ("JO", "JF", "T2", "JA"):
            if not cur.get("venue"):
                cur["venue"] = val
        elif tag == "VL":
            cur["vl"] = val
        elif tag == "IS":
            cur["is"] = val
        elif tag == "SP":
            cur["sp"] = val
        elif tag == "EP":
            cur["ep"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag == "UR":
            cur["url"] = val
        elif tag == "ID":
            cur["id"] = val
    flush()
    return entries


def parse_refs_file(path: str) -> list[dict]:
    ext = os.path.splitext(path)[1].lower()
    bn = os.path.basename(path)
    raw = open(path, encoding="utf-8", errors="replace").read()
    if ext == ".bib":
        return parse_bibtex(raw, bn)
    if ext == ".ris":
        return parse_ris(raw, bn)
    if ext == ".json":
        jd = json.load(open(path, encoding="utf-8"))
        items = jd.get("references") or jd.get("entries") or jd.get("items") or (jd if isinstance(jd, list) else [])
        out = []
        for idx, it in enumerate(items, 1):
            if not isinstance(it, dict):
                continue
            authors = it.get("authors") or ([it["author"]] if it.get("author") else [])
            title = it.get("title", "")
            year = str(it.get("year") or "")
            venue = it.get("venue") or it.get("journal") or ""
            doi = it.get("doi") or ""
            missing = [k for k, v in (("authors", authors), ("title", title), ("year", year), ("venue", venue), ("doi", doi)) if not v]
            out.append({
                "raw_id": str(it.get("raw_id") or it.get("id") or it.get("key") or f"REF_{idx:03d}"),
                "source_file": bn,
                "entry_type": str(it.get("entry_type") or it.get("type") or "article"),
                "authors": authors if isinstance(authors, list) else [str(authors)],
                "title": title,
                "year": year,
                "venue": venue,
                "volume": str(it.get("volume") or ""),
                "issue": str(it.get("issue") or ""),
                "pages": str(it.get("pages") or ""),
                "doi": doi,
                "url": str(it.get("url") or ""),
                "missing_fields": missing,
            })
        return out
    return []


def extract_numbered_refs_from_tail(raw_tail: str) -> dict[str, str]:
    """Parse numbered reference lines like '[1] ...' or '1. ...' from manuscript tail."""
    out: dict[str, str] = {}
    cur_n = None
    buf: list[str] = []
    for ln in raw_tail.splitlines():
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^(?:\[(\d{1,3})\]|(\d{1,3})\.)\s+(.+)$", s)
        if m:
            if cur_n is not None and buf:
                out[cur_n] = norm_space(" ".join(buf))
            cur_n = m.group(1) or m.group(2)
            buf = [m.group(3)]
        elif cur_n is not None:
            buf.append(s)
    if cur_n is not None and buf:
        out[cur_n] = norm_space(" ".join(buf))
    return out


def parse_manuscript_text(path: str):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        try:
            import fitz  # type: ignore
            try:
                fitz.TOOLS.mupdf_display_errors(False)
            except Exception:
                pass
            doc = fitz.open(path)
            if doc.is_encrypted:
                return None, 5, {"fatal": "encrypted", "message": "PDF is encrypted"}, {}
            paras = []
            ref_lines = []
            in_refs = False
            for pno, page in enumerate(doc, 1):
                for b in page.get_text("blocks") or []:
                    if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                        txt = norm_space(b[4].replace("-\n", "").replace("\n", " "))
                        if re.match(r"^(?:References|Bibliography|参考文献)\b", txt, re.I) and len(txt) <= 40:
                            in_refs = True
                            continue
                        if in_refs:
                            ref_lines.append(b[4])
                        elif txt:
                            paras.append({"section": f"Page {pno}", "text": txt})
            doc.close()
            if not paras:
                return None, 4, {"fatal": "no_text", "message": "Scanned PDF without text layer"}, {}
            return paras, 0, {}, extract_numbered_refs_from_tail("\n".join(ref_lines))
        except ImportError:
            return None, 3, {"fatal": "no_backend", "message": "PyMuPDF not available"}, {}
        except Exception as exc:
            return None, 4, {"fatal": "corrupted_file", "message": f"Failed to parse PDF: {exc}"}, {}

    if ext == ".docx":
        try:
            import docx  # type: ignore
            doc = docx.Document(path)
            cur_sec = "Body"
            paras = []
            ref_lines = []
            in_refs = False
            for p in doc.paragraphs:
                txt = norm_space(p.text)
                if not txt:
                    continue
                sname = (p.style.name or "").lower() if p.style else ""
                if sname.startswith("heading"):
                    cur_sec = txt
                    if re.match(r"^(?:References|Bibliography|参考文献)\b", cur_sec, re.I):
                        in_refs = True
                    continue
                if re.match(r"^(?:References|Bibliography|参考文献)\b", txt, re.I) and len(txt) <= 40:
                    in_refs = True
                    continue
                if in_refs:
                    ref_lines.append(txt)
                else:
                    paras.append({"section": cur_sec, "text": txt})
            if not paras:
                return None, 4, {"fatal": "no_text", "message": "DOCX contains no readable paragraphs"}, {}
            return paras, 0, {}, extract_numbered_refs_from_tail("\n".join(ref_lines))
        except ImportError:
            return None, 4, {"fatal": "unsupported_format", "message": "DOCX format requires python-docx"}, {}
        except Exception as exc:
            return None, 4, {"fatal": "unsupported_format", "message": f"Failed to parse DOCX: {exc}"}, {}

    if ext in (".doc", ".odt", ".rtf", ".zip", ".xlsx", ".pptx"):
        return None, 4, {"fatal": "unsupported_format", "message": f"Unsupported binary/archive format: {ext}"}, {}

    raw_bytes = open(path, "rb").read()
    if raw_bytes.startswith(b"PK\x03\x04"):
        return None, 4, {"fatal": "unsupported_format", "message": f"Binary ZIP/Office stream not supported for {ext or 'unknown'}"}, {}
    raw = raw_bytes.decode("utf-8", errors="replace")
    if ext == ".json":
        jd = json.load(open(path, encoding="utf-8"))
        if isinstance(jd, dict):
            paras = []
            if isinstance(jd.get("sections"), list):
                for s in jd["sections"]:
                    sname = str(s.get("title") or s.get("heading") or "Body")
                    for c in re.split(r"\n\s*\n", str(s.get("text") or s.get("content") or "")):
                        if norm_space(c):
                            paras.append({"section": sname, "text": norm_space(c)})
                return paras, 0, {}, {}
            for k in ("manuscript", "text", "abstract", "body", "content"):
                if jd.get(k):
                    return [{"section": k.title(), "text": norm_space(c)} for c in re.split(r"\n\s*\n", str(jd[k])) if norm_space(c)], 0, {}, {}

    if ext == ".tex":
        m_beg = re.search(r"\\begin\{document\}", raw)
        if m_beg:
            raw = raw[m_beg.end():]
        m_end = re.search(r"\\end\{document\}", raw)
        if m_end:
            raw = raw[:m_end.start()]
        m_bib = re.search(r"\\begin\{thebibliography\}|\\bibliography\{", raw)
        if m_bib:
            raw = raw[:m_bib.start()]
        raw = re.sub(r"(\\((?:sub)*section\*?\{[^}]+\}))", r"\n\n\1\n\n", raw)

    if ext not in (".tex", ".json", ".pdf", ".docx"):
        raw = re.sub(r"(?m)^(#{1,6}\s+.+)$", r"\n\n\1\n\n", raw)

    cur_sec = "Body"
    paras = []
    orig_refs: dict[str, str] = {}
    in_refs = False
    ref_chunks: list[str] = []
    for chunk in re.split(r"\n\s*\n", raw):
        c = chunk.strip()
        if not c:
            continue
        if in_refs:
            ref_chunks.append(c)
            continue
        if ext == ".tex":
            sm = re.match(r"^\\(?:sub)*section\*?\{([^}]+)\}", c)
            if sm:
                cur_sec = sm.group(1).strip()
                rest = c[sm.end():].strip()
                if not rest:
                    continue
                c = rest
        elif c.startswith("#"):
            lines = c.splitlines()
            cur_sec = lines[0].lstrip("#").strip() or cur_sec
            rest = "\n".join(lines[1:]).strip()
            if re.match(r"^(?:References|Bibliography|参考文献)\b", cur_sec, re.I):
                in_refs = True
                if rest:
                    ref_chunks.append(rest)
                continue
            if not rest:
                continue
            c = rest
        if re.match(r"^(?:References|Bibliography|参考文献)\b", cur_sec, re.I):
            in_refs = True
            ref_chunks.append(c)
            continue
        paras.append({"section": cur_sec, "text": norm_space(c)})
    if ref_chunks:
        orig_refs = extract_numbered_refs_from_tail("\n".join(ref_chunks))
    return paras, 0, {}, orig_refs


def cmd_inspect(input_dir: str, out_path: str | None):
    info = {
        "input_dir": os.path.abspath(input_dir),
        "manuscript_files": [],
        "reference_files": [],
        "instruction_files": [],
        "recommended_manuscript": None,
        "recommended_refs": [],
        "target_style": "gbt7714",
        "contract_keys": [],
        "case": None,
    }
    if not os.path.exists(input_dir) or not os.path.isdir(input_dir):
        if out_path:
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            json.dump(info, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps({"fatal": "not_found", "input_dir": os.path.abspath(input_dir)}, ensure_ascii=False, indent=2))
        return 2
    if os.path.isdir(input_dir):
        for dp, _, fns in os.walk(input_dir):
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                ext = os.path.splitext(fn)[1].lower()
                entry = {"path": fp, "rel": os.path.relpath(fp, input_dir), "bytes": os.path.getsize(fp)}
                if fn.lower() in INSTRUCTION_NAMES or "contract" in fn.lower():
                    info["instruction_files"].append(entry)
                elif ext in REF_EXTS or any(k in fn.lower() for k in ("ref", "bib", "library", "lit")):
                    info["reference_files"].append(entry)
                else:
                    info["manuscript_files"].append(entry)
        prio = {".md": 0, ".tex": 0, ".txt": 1, ".docx": 1, ".json": 2, ".pdf": 3}
        if info["manuscript_files"]:
            info["recommended_manuscript"] = sorted(info["manuscript_files"], key=lambda x: (prio.get(os.path.splitext(x["path"])[1].lower(), 9), -x["bytes"]))[0]["path"]
        info["recommended_refs"] = [r["path"] for r in info["reference_files"]]
        cp = next((f["path"] for f in info["instruction_files"] if os.path.basename(f["path"]).lower() == "case.json"), None)
        if cp and os.path.exists(cp):
            c = json.load(open(cp, encoding="utf-8"))
            info["case"] = c
            st = str(c.get("citation_style") or c.get("style") or "").lower()
            if "apa" in st:
                info["target_style"] = "apa"
            elif "ieee" in st:
                info["target_style"] = "ieee"
            elif "bib" in st:
                info["target_style"] = "bibtex"
            oc = c.get("output_contract")
            if isinstance(oc, dict):
                info["contract_keys"] = list((oc.get("properties") or oc.get("fields") or oc).keys())
            elif isinstance(oc, list):
                info["contract_keys"] = [x.get("name") or x.get("field") or x for x in oc]
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        json.dump(info, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    if not (info["manuscript_files"] or info["reference_files"] or info["instruction_files"]):
        print(json.dumps({"fatal": "empty_input", "input_dir": os.path.abspath(input_dir)}, ensure_ascii=False, indent=2))
        return 4
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_parse(manuscript_path: str, ref_paths: list[str], out_dir: str):
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.exists(manuscript_path):
        err = {"fatal": "not_found", "path": manuscript_path}
        json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
        print(json.dumps(err))
        return 2
    paras, code, err, orig_refs = parse_manuscript_text(manuscript_path)
    if paras is None:
        json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(err, ensure_ascii=False))
        return code

    sentences = []
    s_idx = 0
    for pi, p in enumerate(paras, 1):
        for s in split_sentences_safe(p["text"]):
            s_idx += 1
            cites_bracket = BRACKET_CITE_RE.findall(s)
            cites_latex = LATEX_CITE_RE.findall(s)
            cites_ay = AUTHOR_YEAR_RE.findall(s)
            needs_cite_hint = bool(not (cites_bracket or cites_latex or cites_ay) and CLAIM_HINT_RE.search(s))
            sentences.append({
                "sent_id": f"S{s_idx:03d}",
                "para_idx": pi,
                "section": p["section"],
                "original": s,
                "citations_found": {"bracket": cites_bracket, "latex": cites_latex, "author_year": cites_ay},
                "needs_citation_hint": needs_cite_hint,
            })

    library = []
    for rp in ref_paths:
        if not os.path.exists(rp):
            err = {"fatal": "not_found", "path": rp}
            json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
            print(json.dumps(err))
            return 2
        library.extend(parse_refs_file(rp))

    ms_payload = {
        "schema": "weekly-skill.citation_manuscript/1",
        "source_file": os.path.basename(manuscript_path),
        "source_sha256_16": sha256_16(manuscript_path),
        "sentences_count": len(sentences),
        "orig_references": orig_refs,
        "sentences": sentences,
    }
    lib_payload = {
        "schema": "weekly-skill.citation_library/1",
        "entries_count": len(library),
        "entries": library,
    }
    json.dump(ms_payload, open(os.path.join(out_dir, "manuscript.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(lib_payload, open(os.path.join(out_dir, "library.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    scaffold = {
        "manuscript_edits": [
            {"sent_id": s["sent_id"], "section": s["section"], "original": s["original"], "updated": s["original"], "edit_type": "unchanged", "reason": ""}
            for s in sentences
        ],
    }
    json.dump(scaffold, open(os.path.join(out_dir, "work_scaffold.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    digest = [f"# Citation & Manuscript Digest (`{os.path.basename(manuscript_path)}`)\n"]
    digest.append(f"- Sentences: **{len(sentences)}**, Library Entries: **{len(library)}**\n")
    digest.append("## Sentences\n")
    for s in sentences[:40]:
        hint = " [NEEDS_CITE_HINT]" if s["needs_citation_hint"] else ""
        digest.append(f"- **{s['sent_id']}** (`{s['section']}`){hint}: {s['original']}")
    open(os.path.join(out_dir, "digest.md"), "w", encoding="utf-8").write("\n".join(digest) + "\n")

    if not sentences:
        q = {"warning": "no_sentences", "sentences": 0, "message": "No sentences extracted from manuscript"}
        json.dump(q, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"out": os.path.abspath(out_dir), "sentences": len(sentences), "library_entries": len(library), **({"warning": "no_sentences"} if not sentences else {})}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("inspect")
    pi.add_argument("--input-dir", default="/input")
    pi.add_argument("--out", default=None)

    pp = sub.add_parser("parse")
    pp.add_argument("--manuscript", required=True)
    pp.add_argument("--refs", nargs="*", default=[])
    pp.add_argument("--out", default="/app/work/parsed")

    a = ap.parse_args(argv)
    if a.cmd == "inspect":
        return cmd_inspect(a.input_dir, a.out)
    if a.cmd == "parse":
        return cmd_parse(a.manuscript, a.refs, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
