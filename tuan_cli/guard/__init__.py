"""安全能力可继承: Tuan 的护栏变成**所有子 agent 都要过的一道门**。

设计约束 (为什么这么做, 而不是"再写一层正则"):

1) **与模型无关**。审批裁决只走确定性判据 (红线库 + 效应层 keyword 旁听),
   从不调用任何 LLM。配置里写 `model` 也好、写 `local` 也好, 这里一律不读 ——
   否则"换一个模型就换一套安全结论", 安全就成了可协商的。
2) **继承而不是复制**。被委派的 agent (claude -p / codex / 自建 subagent / MCP
   server) 不可能各自实现一套 Tuan 的策略; 它们只需要一个地址和一张令牌,
   由 Tuan 的 broker 统一裁决。子进程退出, 令牌随之失效。
3) **失败即拒绝**。broker 不可达、令牌不对、命令超长、解析报错 —— 一律 deny,
   绝不"连不上所以放行"。这是与"堵"并列的另一半: 不是更聪明的识别, 而是
   把裁决权收回一个点上。

模块分工:
- ``policy.py``  纯函数裁决 (无网络/无 IO), 可单测、可复现;
- ``broker.py``  127.0.0.1 上的单行协议服务 + 令牌 + 审计;
- ``shim.py``    生成 shell 侧钩子 (bash ``BASH_ENV`` + ``DEBUG`` trap);
- ``client.py``  Python 侧客户端与 ``spawn_env()`` (给子进程注入)。
"""

from .policy import Decision, Verdict, decide
from .broker import GuardBroker, ensure_broker, read_runtime, stop_broker
from .client import check_command, guard_env, install_shim

__all__ = [
    "Decision",
    "Verdict",
    "decide",
    "GuardBroker",
    "ensure_broker",
    "read_runtime",
    "stop_broker",
    "check_command",
    "guard_env",
    "install_shim",
]
