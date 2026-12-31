# 对外姿态声明门禁

> 由 `python scripts/check_public_posture.py --doc` 生成, 请勿手改。
> 真值来自 `tuan_cli/_policy_defaults.py`, 不硬编码。

- 出厂默认: `deny_network_by_default=true`
- 迁移开关: `sandbox.resource.legacy_network_allow=true` (一次性, 带弃用警告)
- 覆盖 README 语种: 10 (统一锚点 `<!-- public-posture:network-default -->`)
- 后悔药窗口: `500` 条 / Popen 级 shell 钩子: 已接线 (锚点 `<!-- public-posture:undo-scope -->`)

## 校验项

- ✅ `main_readme`
- ✅ `locale_readmes`
- ✅ `changelog_semver`
- ✅ `ci_comment`
- ✅ `ci_final_applied`
- ✅ `semver_policy`
- ✅ `undo_window_truth`
- ✅ `undo_shell_hook`
- ✅ `undo_readmes`

## 当前违规

- 无

对应指南: P0-3 (默认拒绝) / P1-4 (版本政策) / P1-5 (十语种口径)。
