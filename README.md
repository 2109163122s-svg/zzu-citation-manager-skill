# zzu-citation-manager-skill (`weekly-skill/citation-manager 2.0.0`)

面向 **Bohrium AI Product Challenge｜写作04｜参考文献与引用管理** 的可验证引用与文献管理 Skill。

## 目录结构
- `SKILL.md`：6 步工作流、红线约束与异常处置手册
- `scripts/ingest_refs.py`：稿件（MD/TeX/TXT/JSON/PDF，含中英文无空格断句与文末 `References` 提取）与文献库解析（`rc=2` 缺文件 / `rc=4` 损坏或无文本层 / `rc=5` 加密）
- `scripts/ref_engine.py`：可解释去重（`dedup`，支持预印本跨 DOI 合并、中文 bigram 与年份跨度防误合并）、三向引用重排（`renumber`，支持 `[N]`/`\cite{}`/`(Author, Year)`）与候选插引推荐（`suggest`）
- `scripts/verify_citations.py`：9 维确定性门禁（含 `--strict` 生效、`canonical_id` 元数据回比防伪造、图注错挂拦截、中英主题零重合拦截与歧义阻断）
- `scripts/make_result.py`：全契约 `result.json`（含 `claim_citation_matrix`、`page_evidence_map`、`human_confirm`、`coverage_stats`）+ 多格式导出
- `scripts/benchmark_compare.py`：可复算 `--ab-eval` 单元测试工具
- `scripts/selftest.py`：50 项回归与对抗测试套件

## 快速本地验证
```bash
python3 scripts/selftest.py
python3 scripts/benchmark_compare.py --ab-eval
```
