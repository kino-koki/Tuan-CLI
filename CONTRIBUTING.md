# 贡献指南 (Contributing)

感谢你对 **青小团 (Tuan-CLI)** 感兴趣！

青小团是一个以「最小影响半径」为核心理念的纯 Python Agent CLI：shell 执行前静态风险拦截、自我改进闭环、10 个进程内外部能力引擎。设计上借鉴了 DeepSeek Harness 的插件化容器与 Hermes Agent 的自进化技能蒸馏思路，并在此基础上有自己的工程取舍。

我们欢迎一切让"青小团"更聪明、更稳、更能干的贡献。

## 开发环境

```bash
git clone <your-fork>
cd Tuan-CLI
python -m venv .venv && source .venv/Scripts/activate   # Windows (Git Bash); PowerShell 用 .venv\Scripts\Activate.ps1
# macOS/Linux: python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/ -q
```

> 测试全部离线（Mock 模型，不联网、不读真实密钥）。CI 与本机都用同一套 `.venv`。

## 架构速览

```
tuan_cli/
  app.py            内核装配 (build_kernel) 与 Agent 工厂 (create_agent)
  core/             agent(ReAct 循环) / prompts / context / subagents / background / sandbox / retry / swarm
  models/           模型适配层: openai_compat / anthropic / router(运行时热切换) / provider_catalog / plugin
  tools/            内置工具 + 派发 (dispatch_tasks 并发子任务)
  memory/           三层记忆 (FTS5) + 会话事件流 (SessionStore)
  config/           四层组合配置 (默认 → 用户 → profile → patch)
  ext/              9 个纯 Python 外部能力引擎 (diff/crypto/index/ansi/safety/json/search/notify/rules) + 注册中心（skill_market 仅为规划，未接入注册表）
  skills/           技能系统 (加载 / 蒸馏 / 技能市场)
  self_improve/     自我改进闭环 (执行后复盘 → 护栏下次分发前生效)
  cron/             定时任务 (持久化调度 + 常驻守护进程)
  audit/            审计日志
  context/          上下文构建与 codebase 地图
  cli/              tuan 命令行入口与子命令
  ui/               终端界面 (Rich REPL / 全屏 TUI / 吉祥物 / 共享主题 theme.py)
```

设计原则：**模型可插拔、工具即插件、记忆可成长、会话可回放**。任何新能力优先以 Plugin / Tool / Skill 形式接入，避免在主干里堆 if-else。

## 提交流程

1. Fork 并切出特性分支：`git checkout -b feat/your-feature`
2. 写代码 + **补测试**（新功能必须有对应离线测试）
3. 跑通 `pytest tests/ -q` 与 `tuan config validate`
4. 提交信息清晰说明「为什么」：`feat: 支持 Claude 网关热切换`
5. 发起 PR，描述动机与测试覆盖

## 代码规范

- Python 3.11+，类型注解尽量完整
- 不允许在源码/日志里硬编码密钥；密钥一律走环境变量 + `.env`（已被 `.gitignore` 排除）
- 中文注释与中文用户文案为主（项目面向中文用户），标识符用英文
- 工具/插件改动需同步更新 README 的相关章节

## 报告问题

- Bug：开 Issue，附复现步骤、`tuan doctor` 输出、`tuan config dump` 脱敏版
- 安全漏洞：**请勿公开 Issue**，按 [SECURITY.md](./SECURITY.md) 通过 GitHub 私密漏洞报告提交

## 提交规范（2026-12-08 起）

- **禁止巨型合并提交**：一次提交只做一个主题，便于 review 与单独回滚。
  历史里「一次合入 6 轮完善」的做法不再允许。
- **单次 PR 单一主题**：PR 描述必须写清「改了什么 / 为什么 / 可复跑验收命令」。
- **AI 辅助生成必须声明**：若代码、文档或测试由 AI 工具辅助产出，在 PR 模板的
  「AI 辅助声明」写明工具、生成范围与人工复核了哪些部分。不禁止使用，禁止不声明。
- **身份与签名**：提交应使用可验证的真实身份并签名（`git config commit.gpgsign true`）。
  当前仓库历史里存在 `Yuanbao <yuanbao@local>` 这类 AI 辅助提交与未签名提交，
  属于已登记的历史事实（见 [PROVENANCE.md](./PROVENANCE.md)），不能 retroactively
  伪造签名；新提交请勿沿用占位身份。
- **文档数字**：README 的数量断言由 `scripts/readme_numbers.py --check` 与
  `scripts/verify_doc_numbers.py` 把关，不要手写漂移数字。

## 报告问题

- Bug：开 Issue，附复现步骤、`tuan doctor` 输出、`tuan config dump` 脱敏版
- 安全漏洞：**请勿公开 Issue**，按 [漏洞报告政策](./.github/SECURITY.md) 通过 GitHub 私密漏洞报告提交
  （根目录 [SECURITY.md](./SECURITY.md) 是子系统说明，不是报告渠道）

## 行为准则

见 [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md)。我们对所有参与者一视同仁，零容忍骚扰与歧视。

## 工程纪律（提交前必读）

- **命名**：根目录 [`NAMING_POLICY.md`](NAMING_POLICY.md) 禁止「字母+数字」迭代文件名；
  名字说职责、不说轮次。新增文件闸门由 `scripts/check_naming.py --check` 守护，
  存量映射见 [`docs/NAMING_MIGRATION.md`](docs/NAMING_MIGRATION.md)。
- **归位与索引**：目录职责见 [`docs/MAINTENANCE.md`](docs/MAINTENANCE.md)；
  新增 `docs/*.md` 必须补 `docs/README.md` 链接，并
  `python scripts/check_doc_inventory.py --emit` 重生成清单。
- **门禁**：至少跑 `check_naming`、`check_doc_inventory`、
  `check_performance_scheduling`、`readme_numbers --check`、`api_contract --check`；
  涉及代码再跑 mypy / ruff / pytest。
- **性能**：多线程、GPU 加速与 RAM 优化的需求与调度契约见
  [`docs/PERFORMANCE_SCHEDULING.md`](docs/PERFORMANCE_SCHEDULING.md)；
  加速路径一律默认关闭 / 可选 extra / 懒导入，不得放宽安全判据。
- **署名**：git 署名恒为 `kino-koki`；本地迭代随意，推送只推已有的最好那份。
