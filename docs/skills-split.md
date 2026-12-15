# 内置技能拆分：系统必要提示词 vs 独立技能仓库

本轮把 `tuan_cli/resources/skills/builtin/` 从"125 个技能包整包随 wheel 分发"
拆成两层。**系统必要**的留在主仓，其余 **95 个技能包**迁入独立仓库
[`kino-koki/Tuan-Skills`](https://github.com/kino-koki/Tuan-Skills) 的
`skills/<name>/`，经仓库根 `registry.json` 按需安装。

## 拆分口径（可复算）

原 `builtin/` = 23 个顶层 `*.md` + 102 个目录型技能包，约 42.1 万行。
拆分后：

| 层 | 内容 | 规模 |
|---|---|---|
| 主仓保留 · 系统必要提示词 | 23 个顶层 `*.md` | 约 1,500 行 |
| 主仓保留 · 发现契约最小包 | `tuan-code`、`tuan-design` | 85 文件 / 8,293 行 |
| 主仓保留 · 运行时引擎包 | `zcode-xlsx`、`zcode-pdf`、`zcode-visualize`、`wb-paper`、`wb-workbuddy-pptx` | 165 文件 / 85,670 行 |
| 独立仓库 · 可选技能包 | 其余 95 个目录型技能包 | 1,341 文件 / 325,290 行（32.53 万） |

即移出约 **32.5 万行 / 1,341 文件**，主仓从约 88.8 万行降到约 **56.2 万行**。

## 为什么这 30 项必须留（删了会真的坏）

1. **23 个顶层 `*.md`**：`app.seed_builtin_skills()` 只播种
   `builtin/*.md` 到 `~/.tuan/skills/`，`tests/test_skills_seed.py`、
   `tests/test_ecosystem.py`、`tests/test_frontend_skills.py`、
   `tests/test_system_prompt_enhancements.py` 均按名字断言其内容。
   它们是系统提示词/清单，不是可选技能。
2. **`tuan-code` / `tuan-design`**：
   `tests/test_skills_seed.py::test_packaged_builtins_discovered` 断言
   `SkillManager._discover()` 能发现 `<pkg>/SKILL.md` 且来源标记为
   `builtin`；`test_packaged_builtins_paths_resolve` 逐项校验包内
   `references/`、`companies/`、`scripts/` 相对路径。这是"技能发现契约"的
   最小可执行样本，移走会让契约测试失去对象。
3. **5 个运行时引擎包**：`tuan_cli/tools/office_engines.py` 的
   `_ENGINES` 直接以 `_BUILTIN / "<pkg>/scripts/xxx.py"` 定位并
   `subprocess` 调用 `xlsx.py`、`pdf.py`、`render.py`、
   `validate_paper_spec.py`、`prepare_sources.py`、`reset_typeset.py`、
   `doc_image_extractor.py`。这些是**运行时依赖的 Python 引擎**，不是提示词；
   移走后工具面会返回"引擎未找到"，属于功能退化而非瘦身。

> 如需连这 5 个引擎包也拆出去，正确做法是把被引擎直调的脚本移到
> `tuan_cli/tools/engines/` 并改 `office_engines.py` 的定位逻辑，而不是直接
> 删目录。本轮未做，如实记为后续项。

## 独立仓库协议（沿用既有代码，未新增协议）

主仓 `tuan_cli/ecosystem/registry.py` 的默认远端本来就是
`https://raw.githubusercontent.com/kino-koki/Tuan-Skills/main/registry.json`，
`repo_map["skill"]` 也指向 `kino-koki/Tuan-Skills`。因此拆分不改动任何
客户端代码：

```bash
tuan skills list                  # 读 registry.json
tuan skills install <name>        # git sparse-checkout，失败回退 zip archive
tuan skills update <name>
tuan skills remove <name>
tuan skills pull-all              # 一次性拉全部 95 个
```

`registry.json` 顶层 `{"version": 1, "skills": [...]}`，每条
`name/version/description/author/sha/path/tags`，`sha` 为该包
`SKILL.md` 的 sha256，`path` = `skills/<name>`。由独立仓库
`scripts/build_registry.py` 生成，`--check` 可复现校验；当前 95/95 一致。

## 影响面核对

- **打包**：`pyproject.toml` 的 `resources/skills/**/*` 与 `MANIFEST.in` 的
  `recursive-include` 保持不变，但匹配到的文件少了 1,341 个，wheel 直接变小。
- **文档对齐**：`scripts/check_doc_alignment.py` 的 `DATA` 明确排除
  `tuan_cli/resources/`，故不受影响。
- **SBOM**：`sbom.spdx.json` 不列具体 skill 路径，无残留引用。
- **fail-open 清单**：`scripts/failopen_inventory.txt` 由
  `scripts/scan_failopen.py` 重生成，已移除被迁出文件的行。
- **测试**：`tests/test_cmd_skills.py` 等用 `monkeypatch` 把 `_builtin_dir`
  指向临时目录，不依赖真实技能包内容；`tests/test_dsh_plugin_loader.py`
  用的是 `tests/fixtures/tuan-skills-bundle`，与本拆分无关。
- **许可如实**：独立仓库骨架为 MIT，但各技能自带 `LICENSE` /
  `Proprietary` 声明优先，见其 README「许可说明」。

## 回退方式

需要恢复某个技能到主仓时，从独立仓库 `skills/<name>/` 复制回
`tuan_cli/resources/skills/builtin/<name>/` 即可；`SkillManager._discover()`
和 `seed_builtin_skills()` 不需要改动。若要整包恢复，按 `registry.json`
的 `path` 逐条复制并以 `sha` 核对 `SKILL.md`。
