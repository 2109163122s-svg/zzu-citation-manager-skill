# 异常处置手册（Failure Modes）

| 异常场景 | 识别信号 | 标准处置 |
|-|-|-|
| 文件路径不存在 | `ingest_refs.py parse` `rc=2` (`fatal: "not_found"`) | 检查路径拼写后重跑，不作为拒答 |
| 扫描版无文字层 | `ingest_refs.py parse` `rc=4` (`fatal: "no_text"`) | `finalize --answers '{"status":"undeterminable","status_reason":"..."}'` |
| 损坏 PDF / 非法流 | `ingest_refs.py parse` `rc=4` (`fatal: "corrupted_file"` / `"unsupported_format"`) | 捕获异常返回 `rc=4`，转 `undeterminable` 并报告损坏细节 |
| 加密 PDF | `ingest_refs.py parse` `rc=5` (`fatal: "encrypted"`) | `finalize --answers '{"status":"refused","status_reason":"..."}'` |
| 文献库字段缺失 | `missing_fields` 非空 | 诚实列入 `not_reported[]` 与 `human_confirm`，严禁编造 DOI |
| 著者-年歧义或越界区间 | `unresolved_citations` 非空 | `--strict` 下触发 `unresolved_citation_or_ambiguity`，交人工确认 |
| 正文悬空或断号 | `dangling_citation` / `numbering_gap_or_order` | 重跑 `ref_engine.py renumber` 同步正文与列表 |
