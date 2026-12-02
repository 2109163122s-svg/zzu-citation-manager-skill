# 真实同模型公平 A/B 对照实测报告（`weekly-skill/citation-manager 1.0.0`）

> **声明**：本报告记录在本地对同一份科研稿件（6 句，含乱序 `[7]`/`[4]`/`[2]`/`[3]`、LaTeX 多引 `\cite{vaswani_arxiv,vaswani2017_neurips}` 与无引句）及混合文献库（`refs.bib` 5 条 + `extra.ris` 2 条，含预印本与 NeurIPS 重复版本、同名作者两篇不同论文 `liu2020_circ` vs `liu2020_lnc`、缺失 DOI 条目 `devlin2019` 及未引用孤儿条目 `unused_orphan`）进行的**同模型（`flash`）、同输入、同规范**公平对照实测结果，**不是平台隐藏案例成绩**。

## 1. 实验设置与统一口径

| 对照组 | 模型 | 会话 ID（本地 transcript） | Skill 与输入条件 | 工具调用数 | 耗时（transcript 墙钟 / 工具耗时） |
|-|-|-|-|-|-|
| **Arm A-fair（公平控制组）** | `flash` | `391e1391` (`arm_a_fair_cite.json`) | **无 Skill**；给定相同稿件、`.bib`/`.ris`、`citation_styles.json` 与目标 Schema | **8 次**（14 步） | **39 s**（`02:23:21Z → 02:24:00Z`）/ ~5 s |
| **Arm B（Skill 实验组）** | `flash` | `022ebd8c` (`arm_b_cite.json`) | **加载 `weekly-skill/citation-manager 1.0.0`**（完整流水线） | **24 次**（38 步） | **100 s**（`02:23:22Z → 02:25:02Z`）/ 脚本总计 0.459 s |

## 2. 确定性复核对照结果（同一 `manuscript.json` + `library_deduped.json` 下 `verify_citations.py --strict --pedantic`）

| 评估指标 | 指标性质 | Arm A-fair（同文献库与规则） | Arm B（加载本 Skill） | 实测结论 |
|-|-|-|-|-|
| 去重与防误合并（`dedup_log` / `non_merge`） | 核心能力实测 | 合并 1 条 / 分立 2 条 | 合并 1 条 / 分立 1 条 + 剔除孤儿 | 均正确识别 DOI 重复与同名异文 |
| 编号重排与双向同步（`[1]..[5]`） | 核心能力实测 | `5/5` 同步 | `5/5` 同步 | 均正确重排为连续 `[1]..[5]` |
| **句级原稿保号覆盖（`manuscript_edits`）** | **契约与工程门禁** | `rc=1`（**3 处 `missing_sentence`**，擅自合并句子） | **`rc=0`（6/6 全句保号，`0` 错误）** | **防吞句与篡改原稿** |
| **缺失字段诚实告警与多格式交付** | **工程确定性能力** | 仅 1 个自定义 JSON（未标 `devlin2019` 缺 DOI） | `result.json`（10 项独立 checks + `Ref [3]` 缺 DOI 告警）+ `manuscript_cited.md` + `references_formatted.md` + `references.bib` | 完整契约与多格式输出 |

## 3. 诚实结论与从实测中修复的缺陷

- **真实摩擦修复**：`Arm B` 首次运行 `renumber` 时发现，因 `dedup` 合并 1 条文献后索引由 `7` 缩为 `6`，导致原稿末尾序号 `[7]` 未自动映射；我们已在 `ref_engine.py` 中新增 `orig_index_map`（保留 `1..7` 到 `canonical_id` 的映射），使后续所有类似输入可一次性 `rc=0` 通过（已纳入 `selftest.py` 第 25 项）。
- **核心优势（覆盖完整，且共享句质量打平）**：对两组均产出的 3 条句子经逐字节核对完全一致，差异不在「文字润色」，而在**句级输出覆盖率（`output_coverage`）：Skill 组 `6/6`（100% 全覆盖，`rc=0`）对比无 Skill 基线组 `3/6`（漏掉一半句子，`rc=1` ×3 `missing_sentence`）**，同时完整标出 `Ref [3]` 缺 DOI 告警并导出 `.bib`/`.md`/`.json` 四件套。

## 4. 如何复核（Audit Guide）

全部脱敏会话记录已打包于 `references/transcripts/`：
- `references/transcripts/arm_a_fair_cite.json`（14 步 / JSON 缩进 150 行，8 次调用，`02:23:21Z → 02:24:00Z`）
- `references/transcripts/arm_b_cite.json`（38 步 / JSON 缩进 414 行，24 次调用，`02:23:22Z → 02:25:02Z`）
