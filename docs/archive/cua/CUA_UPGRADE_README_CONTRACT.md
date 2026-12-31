# CUA 升级层 v28–v30：README 落地与宣称校验

## README 直接写进大升级
主 `README.md` 新增 `## Computer use: the CUA upgrade layer`，`README_zh-CN.md`
同步中文章节，概览表各加一行。内容按上游"plainly stated"风格写：

- 自动能力适配（白底蓝色方形、全特征命中、连续两轮、fail-closed、分级 TTL、keyed 失效）
- 纯文本编号观测（共用视图快照、充分性门控、零图像 token）
- 实时链路（连续帧、audio token、同一时间轴、partial 短路、生成中 override、四队列、接管钩子）
- 安全接线（硬红线、替代方案、两级探针、动作账本、预算真实降级）
- 一键复现命令（16 步 CI + 四个演练 + 对标基准 + README 校验）
- **诚实边界**（三项模型侧 false、comparable=False 不构成排名、Xvfb、workflow scope）

## 为什么还要一个校验器
上游 `scripts/readme_numbers.py` 已把"数字不手写"做成门禁，但它只校验那个
生成块：**章节正文整段删掉也不会报错**。而且 CUA 章节里有大量定性宣称
（"零像素"、"用户输入优先"、"不构成排名"），光对数字不够。

`readme_contract.py` 一并校验：

| 项 | 真值来源 |
|---|---|
| 契约版本 / MCP / ACP / CLI / 能力键 | `api_contract.snapshot()` |
| cua 模块数、CUA 测试文件数 | 文件系统 |
| CI 步数 | `scripts/cua_ci.sh` 的 `echo "[n/N]"` |
| 模型侧仍为 false 的依赖 | `build_agent()` capabilities |
| 章节存在 + 12 个关键锚点 | README 正文 |
| 生成块逐字一致 | `render(truth())` |

新增模块/测试文件/契约升版都会让 `--check` 变红，逼着 `--write` 重新生成——
宣称与实现绑在一起，没法悄悄跑偏。CLI `--readme-check`、MCP
`cua_readme_check`、ACP `readme/check` 都能随时查。

## 验收
契约 `cua-api-1.12`：38 工具 / 31 方法 / 36 开关 / 50 能力键。
CI 扩 16 步，第 15 步校验 README；`scripts/readme_cua_numbers.py --check` 通过，
`readme_numbers.py --check` 的既有生成块未被改动（本环境缺 `rich` 依赖时该
上游脚本自身无法运行，属环境依赖，与本层无关）。

## 口径不变
模型侧三项仍 false；对标所有 `comparable=False`；真机为无 auth Xvfb；
工作流文件仍受 workflow scope 限制。
