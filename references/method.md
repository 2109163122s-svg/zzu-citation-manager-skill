# 方法论与 7 维核验定义（Method）

## 1. 核心算法边界
1. **两级可解释去重（`ref_engine.py dedup`）**：
   - DOI 相同 → 直接合并并优先保留正式期刊字段；DOI 均非空但不同 → **绝不合并**并记入 `non_merge_decisions[]`；
   - 无双 DOI 时，要求归一化标题 Jaccard ≥ `0.78` 且首作者姓氏一致才合并；同名作者但低相似度标题显式记入 `non_merge_decisions[]`。
2. **首次出现顺序重排（`ref_engine.py renumber`）**：扫描正文全部 `\cite{...}` 与 `[N]` / `[N,M]` / `[N-M]`，按首次出现分配 `1..K` 连续序号，区间自动压缩（`[1,2,3]` → `[1-3]`）。

## 2. 7 维确定性门禁（`verify_citations.py`）
| 维度 | 核验内容 | 对应错误/告警码 |
|-|-|-|
| ① 原稿一致防自证 | `manuscript_edits[].original` 与 `manuscript.json` 逐句一致、非空稿件与非空改写 | `original_mismatch` / `missing_sentence` / `empty_manuscript` / `empty_updated` |
| ② 编号连续有序 | 正文首次出现序号为 `1..K` 严格连续、无未解析 LaTeX 引用 | `numbering_gap_or_order` / `unresolved_cite_key` |
| ③ 正文—文末双向同步 | 正文引用必在文末存在，文末/库未引用记孤儿或未使用 | `dangling_citation` / `orphan_reference` / `unused_library_entry` / `no_citations_detected` |
| ④ 文献真实性溯源 | 参考文献可回溯至 `library.json`，拦截畸形/编造 DOI | `fabricated_doi_or_ref` / `missing_metadata_fields` |
| ⑤ 去重防误合并审计 | 合并条目不得存在冲突 DOI | `overmerge_conflict` |
| ⑥ 目标格式规范 | 如 GB/T 7714—2015 须含 `[J]/[C]//[M]/[EB/OL]` 与 `DOI: ` 规范空格 | `format_style_violation` |
| ⑦ 修改理由与零占位 | 改动句必有非空 `reason`，无 `TODO/TBD` | `missing_edit_reason` / `placeholder_found` |
