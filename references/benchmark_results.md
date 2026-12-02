# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部数据来自本地合成测试集与真实双组对照（`scripts/selftest.py`、`scripts/benchmark_compare.py --ab-eval` 与 `references/real_ab.md`），**不是平台隐藏案例成绩**。

## 1. 33 项回归与对抗核验测试（`scripts/selftest.py`）
运行 `python3 scripts/selftest.py`（零二进制依赖），**33/33 项全通过**：
1–5. `inspect` 分离稿件与文献库、`init` 落盘诚实骨架、`parse` 解析 BibTeX/RIS 混合库与稿件且 `work_scaffold.json` 零 `TBD`；
6–11. `dedup` 合并同 DOI 预印本与会议版并防同名作者误合并；`renumber` 单遍联合扫描按序重排并渲染 GB/T 7714-2015 `[J]/[C]`；`verify_citations --strict --pedantic` 通过 `rc=0`；
12–18. 7 维硬错误拦截（定义见 [method.md](method.md)）：`original_mismatch`、`dangling_citation`、`numbering_gap_or_order`、`fabricated_doi_or_ref`（畸形 DOI 与编造条目）、`overmerge_conflict`、`placeholder_found`、`missing_edit_reason`；
19–21. `--pedantic` 拦截 `orphan_reference` 与 `format_style_violation`；APA/IEEE 格式渲染验证；
22–24. `finalize` 同步导出 `result.json`（10 项独立 checks）+ `manuscript_cited.md` + `references_formatted.md` + `references.bib` 并通过 `validate`；`not_found (rc=2)` 与 `refused` 单行校验；
25. `orig_index_map` 在去重后仍自动映射原始末尾序号（如 `[7]` → 规范条目）一次性 `rc=0` 通过；
26–33. 覆盖 Markdown 标题无空行保正文与零句 `quality.json`、`Wang Ben/Li Ben` 与 `Yu Wang/Yu Chen` 双向中文姓名防误合并、`[1, 2]` 空格规范化、`unresolved_cite_key`、`cited_manuscript` 无 `## ` 污染、零引用返回 `partial` + `grounded_refs_rate: null`、GB/T 7714 `[C]//` 与 `DOI: ` 校验以及 `non_merge_truncated` 截断标记。

## 2. 可复算单元测试（`python3 scripts/benchmark_compare.py --ab-eval`，对手为人工构造夹具，非真实 Agent 产物）
> **就地声明**（引自 `examples/ab_eval_cases.json` `_notice`）：*Synthetic deterministic adversarial unit-test fixture for `benchmark_compare.py --ab-eval` (not an official challenge case).*
- `base_agent_output`（人工构造错例）：`all_passed: false`（`7` 处硬错：`original_mismatch`、`missing_edit_reason`、`numbering_gap_or_order`、`fabricated_doi_or_ref` ×2、`format_style_violation`、`dangling_citation`）
- `skill_output`（标准通过样例）：`all_passed: true`（`0` 错误，`grounded_refs_rate: 1.0`、`bidirectional_sync: true`）
