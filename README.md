# zzu-citation-manager-skill (`weekly-skill/citation-manager 1.0.0`)

面向 **Bohrium AI Product Challenge｜写作04｜参考文献与引用管理** 的可验证引用与文献管理 Skill。

## 目录结构
- `SKILL.md`：6 步工作流、红线约束与异常处置手册
- `scripts/ingest_refs.py`：稿件（MD/TeX/TXT/JSON/PDF）与文献库（BibTeX/RIS/JSON）解析，待引论断提示与退出码分离（`rc=2` 缺文件 / `rc=5` 加密）
- `scripts/ref_engine.py`：可解释去重（`dedup` + 防同名作者误合并）、正文首次出现顺序重排（`renumber`）与 GB/T 7714-2015 / APA / IEEE 渲染
- `scripts/verify_citations.py`：7 维确定性门禁（`original_mismatch`、编号连续、双向同步、文献真实性、防误合并、格式规范、修改理由）
- `scripts/make_result.py`：全契约 `result.json`（10 项独立自证检查）+ `manuscript_cited.md` + `references_formatted.md` + `references.bib` 导出
- `scripts/benchmark_compare.py`：可复算 `--ab-eval` 单元测试工具
- `scripts/selftest.py`：25 项回归与对抗测试套件

## 快速本地验证
```bash
python3 scripts/selftest.py
python3 scripts/benchmark_compare.py --ab-eval
```
