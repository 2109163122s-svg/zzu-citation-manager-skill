# 方法论与 9 维核验定义（Method）

## 1. 核心算法边界
1. **多级可解释去重（`ref_engine.py dedup`）**：
   - **同 DOI**：直接合并并优先保留正式期刊/会议字段；
   - **预印本跨 DOI 合并**：当至少一方为 `preprint`/`arXiv`、标题 Jaccard ≥ `0.85`（支持英文词与中文 2-gram）且作者姓氏重叠时，合并并保留正式版 DOI，记录 `Preprint-to-published cross-DOI merge`；
   - **不同正式 DOI**：绝不合并，记入 `non_merge_decisions[]`；
   - **无双 DOI**：要求归一化标题 Jaccard ≥ `0.85`、年份相差 ≤ `3` 年、且作者姓氏一致（当标题相似度 ≥ `0.90` 时兼容作者列表顺序颠倒）。
2. **原稿 `[N]` 精准回溯与三向重排（`ref_engine.py renumber`）**：
   - 优先解析原稿文末 `References` / `参考文献` 段落，将原稿 `[N]` 按 DOI/标题映射到 `library.json`，再 fallback 到顺序索引；
   - 同步支持 `\cite{...}`、`[N,M]`/`[N-M]` 与著者-出版年 `(Author, Year)` 三向输入及 GB/T 7714—2015 / APA 7th / IEEE 双向转换；著者-年歧义返回 `unresolved_citations`。

## 2. 9 维确定性门禁（`verify_citations.py --strict --pedantic`）
| 维度 | 核验内容 | 对应错误/告警码 |
|-|-|-|
| ① 原稿一致防自证 | `manuscript_edits[].original` 与 `manuscript.json` 逐句一致、非空稿件 | `original_mismatch` / `missing_sentence` / `empty_manuscript` / `empty_updated` |
| ② 编号连续与无歧义 | 正文首次出现序号 `1..K` 严格连续、无未解析或歧义引用 | `numbering_gap_or_order` / `unresolved_cite_key` / `unresolved_citation_or_ambiguity` |
| ③ 正文—文末双向同步 | 正文引用必在文末存在，文末/库未引用记孤儿或未使用 | `dangling_citation` / `orphan_reference` / `unused_library_entry` / `no_citations_detected` |
| ④ 元数据回比防挂名伪造 | 不仅检查 `canonical_id` 存在，更强制比对 `title`/`year`/`doi` 与 `library.json` 一致 | `fabricated_doi_or_ref` / `missing_metadata_fields` |
| ⑤ 去重防误合并审计 | 非预印本跨 DOI 合并直接报错 | `overmerge_conflict` |
| ⑥ 目标格式规范 | GB/T 7714—2015 `[J]/[C]//` 与 `DOI: ` 空格；APA 禁用 `[N]` | `format_style_violation` / `style_mismatch_numeric_in_apa` |
| ⑦ 修改理由与零占位 | 改动句必有非空 `reason`，无 `TODO/TBD` | `missing_edit_reason` / `placeholder_found` |
| ⑧ 挂得对（位置校验） | 拦截将引用直接挂在图表注（`Figure 1:`）或纯标题行上的错位引用 | `caption_or_heading_citation` |
| ⑨ 对得上（主题匹配） | 支持中英文双语 2-gram 主题词重合校验，拦截零重合错配 | `topic_alignment_warning` |
