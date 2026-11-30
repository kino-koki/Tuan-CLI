# 安全继承: 子 agent 的每条命令都回 Tuan 审批

## 一句话
Tuan 起一个只监听 `127.0.0.1` 的审批代理; 被委派的 agent (claude -p / codex /
自建 subagent) 拿到 `BASH_ENV` + 地址 + 令牌, 它们起的每个非交互 bash 里都装了
`DEBUG` 钩子 —— 每条命令先问一句, 被拒就**不执行**(钩子直接 `exit 1`)。

## 为什么不是"给每个 agent 各写一套规则"
规则只有一份 (`ext/safety_redline` + `effects/`), 子 agent 只需要"地址 + 令牌"。
这样加一个 agent 不会多一套判据, 也不会出现"这个 agent 忘了检查"。

## 与模型无关
`guard/policy.py` 只调 `is_extreme` / `is_redline` / `effects.analyze(advisor_mode="keyword")`,
**从不调用任何 LLM**。配置里把 advisor 写成 `model` 也不生效 —— 换模型不能换结论。

## 失败语义
代理不可达 / 令牌错 / 响应不可解析 / 命令超长 → 一律 deny。可用
`TUAN_GUARD_FAILCLOSED=0` 显式降级 (默认是 1, 且不建议改)。

## 边界 (不粉饰)
- 只覆盖 **bash**: `sh`/`dash` 不读 `BASH_ENV`, zsh 只对交互 shell 读 `ZDOTDIR`。
  用绝对路径直接 exec 二进制 (`/bin/rm`) 也绕过 PATH 层。
- 静态链接的工具、语言内部 API (`os.remove` 在已运行的 Python 里) 不经过 shell,
  钩子看不到 —— 这类由 Tuan 自己的 shell 护栏与沙箱兜底。
- 钩子会让脚本在"被拒"时中止 (这是拒绝的代价, 不是 bug); 需要"只警告"时把
  `TUAN_GUARD_FAILCLOSED=0` 并且自行接受风险。

## 运维
- 运行时: `<TUAN_HOME>/guard/runtime.json` (0600, 含端口与令牌), 钩子文件
  `<TUAN_HOME>/guard/bash_env_v5.sh`, 审计 `<TUAN_HOME>/audit/guard.jsonl`。
- 令牌是每进程随机生成的; Tuan 退出后旧令牌即失效 (代理不在, 钩子 fail-closed)。
