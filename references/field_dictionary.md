# 字段字典（Field Dictionary）

| 字段 | 类型 | 说明 |
|-|-|-|
| `manuscript_edits[]` | list | 逐句对照：`sent_id`, `section`, `original`, `updated`, `edit_type`, `reason` |
| `references[]` | list | 重排去重后的参考文献列表：`seq_num`, `canonical_id`, `raw_id`, `merged_raw_ids`, `entry_type`, `authors`, `title`, `year`, `venue`, `doi`, `missing_fields`, `formatted` |
| `dedup_log[]` | list | 文献去重记录：`kept_id`, `merged_raw_id`, `basis` |
| `non_merge_decisions[]` | list | 显式拒绝合并记录（防同名作者不同论文误合并）：`kept_id`, `separate_id`, `reason` |
| `not_reported[]` | list | 缺失元数据的文献条目与字段清单（绝不编造 DOI） |
