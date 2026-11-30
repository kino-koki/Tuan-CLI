"""效应层 (effects): 用「后果」而不是「长相」判安全。

与 ``ext/safety_redline`` 的模式匹配是**两条并行判据**:

* 红线层问「这条命令像不像坏事」(pattern) —— 快、确定、可枚举, 但只能覆盖见过的形状;
* 效应层问「这条命令会造成什么后果」(capability) —— 解析 argv/路径/出网,
  再拿策略判「这些后果是否越界」。越界判定不依赖攻击载荷长什么样, 所以
  换一种写法 (别名、函数、脚本、`find -delete`、`tar -C /`) 也照样成立。

两条线在 ``tools/shell._guard_effects`` 汇合: 红线仍可硬拦 (保留"堵"的路),
效应层则按后果给出 allow/ask/deny, 并由 ``fusion`` 只升不降地合并。
"""

from .model import Decision, Effect, EffectKind, EffectSet, Severity

__all__ = ["Decision", "Effect", "EffectKind", "EffectSet", "Severity"]
