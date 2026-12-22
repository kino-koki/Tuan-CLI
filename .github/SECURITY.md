# Security Policy · 漏洞报告与披露

> 本文件是**漏洞报告政策 (reporting policy)**。
> 仓库根目录的 [SECURITY.md](../SECURITY.md) 是**安全子系统说明**（架构、决策树、审计闭环），
> 两者用途不同，请勿混淆。

## 报告渠道（按优先级）

1. **GitHub Private Vulnerability Reporting（首选）**
   打开本仓库 → `Security` → `Report a vulnerability`，或用直达链接
   `https://github.com/kino-koki/Tuan-CLI/security/advisories/new`。
   该通道对报告者加密、对维护者私密，最适合提交 PoC 与复现步骤。
2. **不要在公开 Issue / Discussion / PR 里贴 PoC**。若已误发，请立刻删除并改走上面的私密通道。
3. **PGP**：本项目当前**未提供**已公布的 PGP 公钥。在维护者发布并固定公钥指纹之前，
   请直接使用上面的 GitHub 私密通道；不要相信任何在 Issue / 第三方页面里出现的「公钥」。
   （本条是如实声明，不是占位承诺。）

## 响应 SLA

| 阶段 | 目标 |
|---|---|
| 确认收到 | 48 小时内（工作日） |
| 初步分级与影响范围 | 7 天内 |
| 修复或缓解方案 | 高危 30 天内；其它按下一个 patch 版本 |
| 公开披露 | 修复发布后 90 天，或经双方协商提前 |

若超过 7 天未收到确认，可在本仓库开一个**不含任何技术细节**的 Issue 仅询问进度。

## 范围（算漏洞）

- 绕过硬红线 / effects 裁决 / 出网管控，导致危险命令在未确认下执行
- 事务账本 `/undo` 被绕过或伪造，导致写入不可回滚
- 审计链可被调用方静默改写或清空而不留痕
- 隔离后端降级被误判为已生效、或 `local` 被当作 OS 级隔离宣传
- 凭据 / 密钥泄露进日志、Web 工作台、hook 子进程或第三方 provider
- Web 工作台在 `0.0.0.0` 绑定、CSRF、路径穿越等导致本地文件外泄

## 范围外（不算漏洞）

- 需要本机已有任意代码执行权限才能触发的问题（本项目是本机 CLI，不是多租户服务）
- 用户主动启用 `--yolo` / 手动关闭护栏后发生的后果（但**硬红线仍应生效**，若被绕过则算）
- 自测基准里的数字争议、文档口径、功能建议、依赖 CVE 的通用提醒
- 第三方 provider / 模型服务自身的问题（请直接报给对应厂商）

## 安全默认值（避免认知落差）

- `sandbox.resource.deny_network_by_default` **出厂为 `true`**：默认**拒绝出网**
  （单一真源 `tuan_cli/_policy_defaults.py`，v59 起为 breaking default change）。
  需要旧行为可用一次性迁移开关 `sandbox.resource.legacy_network_allow=true`
  （带弃用警告），或 `tuan Internet` / TUI `/Internet` 显式开启；
  `tuan safe baseline strict` 为完整严格预设，`tuan doctor --compact` 查看生效姿态。
- 隔离后端按 `auto` 降级，最末位是 `local`（**没有 OS 级隔离**）。
  用 `tuan doctor --compact` 查看 `isolation backend:` 一行确认当前生效层级；
  为 `local` 时 doctor 会打 WARN。
- 审计写入失败**不反噬主流程**，但会累加 `audit_failures`；用 `tuan doctor --compact`
  查看，> 0 表示有审计行丢失。

## 已知结构性限制（如实披露）

- 安全基准语料由本项目自行构造与标注（教考同源），**无第三方红队 / 外部安全审计**。
- Git 历史于 2026-09-26 重建，此前逐提交演进不可追溯，见 [PROVENANCE.md](../PROVENANCE.md)。
- 发布资产附带 `SHA256SUMS.txt` 与 GitHub 官方 **build provenance attestation**
  (Sigstore bundle, 由 OIDC 签发, 不依赖维护者私钥)；复核示例：
  `gh attestation verify <file> --owner kino-koki`。**提交本身仍未签名**,
  签名提交规范见 [CONTRIBUTING.md](../CONTRIBUTING.md)。
