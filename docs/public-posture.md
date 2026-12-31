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
- ❌ `ci_comment`
- ❌ `ci_final_applied`
- ✅ `semver_policy`
- ✅ `undo_window_truth`
- ✅ `undo_shell_hook`
- ✅ `undo_readmes`

## 当前违规

- ci.yml 回退且补丁方案失配 (final 未落地/不可应用), 需带 workflow scope 重新推送
- CI 权威版残留旧口径 '0.0.001' / final 失配 (stale ci.yml (final 缺失或补丁已失配)) / 补丁等效门禁未通过 (gate_ok=False)

> 注: `ci_comment` 为补丁等效态 —— 远端 ci.yml 仍待带 workflow scope 应用 `scripts/fixes/ci-gates-final.patch` (当前权威文本: stale ci.yml (final 缺失或补丁已失配))。


对应指南: P0-3 (默认拒绝) / P1-4 (版本政策) / P1-5 (十语种口径)。
