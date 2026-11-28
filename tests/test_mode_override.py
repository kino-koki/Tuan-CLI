"""mode 解析测试: 锁定「mode.current 是唯一运行态权威; mode.default 不驱动权限」的行为。

回归背景 (§3 语义收紧):
  历史版本以 ``mode.default`` 作为会话回退 —— config.yaml 里残留一行
  ``default: yolo`` 就会让裸 ``tuan`` 永久开启全权 (表现为"总是自动开 yolo")。
  现已彻底切断该路径: 运行态只看 ``mode.current`` (由 ``switch_mode`` /
  ``tuan mode`` 显式写入), ``mode.default`` 降级为纯展示层启动偏好。

本测试锁定 _apply_mode_override 的优先级:
  yes(--yolo) > mode(--mode) > mode.current
并且 ``mode.default`` **不参与**判定 (安全回归锁定)。
"""

from tuan_cli.app import build_kernel
from tuan_cli.cli.commands import _apply_mode_override


def _kernel_with_mode_current(tuan_home, value: str):
    """写入运行态权威 mode.current (等价于 tuan mode <value> 的持久化效果)。"""
    kernel = build_kernel()
    config = kernel.require("config")
    config.data.setdefault("mode", {})["current"] = value
    return kernel


def test_bare_tuan_uses_mode_current(tuan_home):
    """裸 tuan (无 --yolo / --mode): 采用运行态权威 mode.current。"""
    kernel = _kernel_with_mode_current(tuan_home, "sync")
    assert _apply_mode_override(kernel, None, yes=False) == "sync"


def test_bare_tuan_respects_mode_current_yolo(tuan_home):
    """mode.current=yolo: 裸 tuan 尊重它 (这是 tuan mode yolo 的显式意图)。"""
    kernel = _kernel_with_mode_current(tuan_home, "yolo")
    assert _apply_mode_override(kernel, None, yes=False) == "yolo"


def test_mode_default_does_not_drive_runtime(tuan_home):
    """安全回归锁定: 残留 mode.default=yolo 不得让裸 tuan 自动进入 yolo。

    mode.default 只是启动偏好, 不是权限开关; 运行态只认 mode.current。
    未显式 switch_mode 时 current 保持默认 chat —— 即使 default 被写成 yolo。
    """
    kernel = build_kernel()
    config = kernel.require("config")
    config.data.setdefault("mode", {})["default"] = "yolo"
    assert _apply_mode_override(kernel, None, yes=False) != "yolo"


def test_yolo_flag_forces_yolo_even_when_current_sync(tuan_home):
    """--yolo 应强制 yolo, 即使 mode.current 是 sync。"""
    kernel = _kernel_with_mode_current(tuan_home, "sync")
    assert _apply_mode_override(kernel, None, yes=True) == "yolo"


def test_mode_argument_overrides_current(tuan_home):
    """--mode standard 应覆盖 mode.current=yolo。"""
    kernel = _kernel_with_mode_current(tuan_home, "yolo")
    assert _apply_mode_override(kernel, "standard", yes=False) == "standard"


def test_yolo_flag_beats_mode_argument(tuan_home):
    """--yolo 与 --mode 同时给出时, --yolo (yes) 优先。"""
    kernel = _kernel_with_mode_current(tuan_home, "sync")
    assert _apply_mode_override(kernel, "standard", yes=True) == "yolo"
