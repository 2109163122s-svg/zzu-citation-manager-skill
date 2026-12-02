# 最小调用示例（Minimal Example — 仅作接口演示，非正式案例结果）

```bash
python3 scripts/ingest_refs.py inspect --input-dir /input --out /app/work/case_brief.json
python3 scripts/make_result.py init --case /input/case.json --out /app/output/result.json
python3 scripts/ingest_refs.py parse --manuscript /input/manuscript.md --refs /input/refs.bib /input/extra.ris --out /app/work/parsed
python3 scripts/ref_engine.py dedup --library /app/work/parsed/library.json --out /app/work/library_deduped.json
python3 scripts/ref_engine.py renumber --manuscript /app/work/parsed/manuscript.json --library /app/work/library_deduped.json --style gbt7714 --out /app/work/citation_draft.json
python3 scripts/verify_citations.py /app/work/parsed/manuscript.json /app/work/library_deduped.json /app/work/citation_draft.json --out /app/work/qa_report.json --strict
python3 scripts/make_result.py finalize --case /input/case.json --manuscript /app/work/parsed/manuscript.json --library /app/work/library_deduped.json --draft /app/work/citation_draft.json --qa /app/work/qa_report.json --out /app/output/result.json
python3 scripts/make_result.py validate --case /input/case.json --result /app/output/result.json
```
