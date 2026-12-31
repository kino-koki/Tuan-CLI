"""生命周期域: 应用关闭与动画心跳。

本模块由 tui.py 的 QxtTUI 拆分而来, 方法体逐行原样迁移 (无逻辑改动)。
模块级常量/工具/小类集中在 `tuan_cli.tui.common`, 由 `from .common import *`
注入到本模块命名空间, 因此方法体内对模块级名字的引用保持不变。
"""

from __future__ import annotations

from .common import *  # noqa: F401,F403

from ..ui.slogans import mapping  # noqa: F401  (tui.py 顶部同名 import)

import logging
log = logging.getLogger(__name__)


class LifecycleMixin:
    """生命周期域: 应用关闭与动画心跳。"""

    # ---- 跨 mixin 共享实例属性/方法 (纯声明, 运行期不赋值) ----
    _app: Any
    _busy: Any
    _closed: Any
    _frame: Any
    _moon_frame: Any
    _running: Any
    _slogan_dispatch: Callable[..., Any]
    _slogan_lock: Any
    _slogan_log: Any
    _slogan_owner: Any
    # close() 封存的是 mapping.take_owner_log 的 SloganDecision 快照，
    # 与 _release_slogan_owner 的 dict 行共存 —— 元素类型按 Any 声明
    _slogan_sealed: Tuple[Any, ...]
    _streaming: Any
    _toast: Any
    _toast_until: Any
    _bindings_mtime: Any
    _build_keys: Callable[..., Any]
    apply_mouse_tracking: Callable[..., Any]

    def _maybe_reload_bindings(self) -> None:
        """键位文件 mtime 变化 → 运行时重建 KeyBindings (CC 热加载语义)。

        在动画心跳里轮询, 不引入额外线程; ``Application.key_bindings`` 是
        普通实例属性, KeyProcessor 每轮按键都重新合并注册表, 因此替换即时
        生效。任何异常只记日志, 心跳与既有键位表继续可用 (fail-safe)。
        """
        from .keybindings import bindings_mtime
        try:
            m = bindings_mtime()
        except Exception as exc:  # noqa: BLE001
            log.debug("LifecycleMixin._maybe_reload_bindings(): 非致命异常已忽略: %s", exc)
            return
        if m == getattr(self, "_bindings_mtime", 0.0):
            return
        self._bindings_mtime = m
        if not (self._app and self._app.is_running):
            return
        try:
            self._app.key_bindings = self._build_keys()
            self._toast = "键位表已热加载"
            self._toast_until = time.monotonic() + 2.0
        except Exception as exc:  # noqa: BLE001
            log.warning("LifecycleMixin._maybe_reload_bindings(): 重建失败, 沿用旧键位: %s", exc)

    def close(self) -> None:
            self._closed = True
            # slogans: close() 先记 session.exit → take_owner_log 取走 owner 桶
            # (避免被记成被动淘汰) → 在锁内把**全局桶返回的决策快照**封存为
            # sealed (含 session.exit, 供 slogan_closed_trace 回放)。
            try:
                self._slogan_dispatch("session.exit")
            except Exception as exc:  # noqa: BLE001
                log.warning("LifecycleMixin.close(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            sealed = mapping.take_owner_log(self._slogan_owner)
            with self._slogan_lock:
                self._slogan_sealed = sealed
            # 退出前撤销全部鼠标上报能力, 避免残留悬停/拖拽序列污染宿主终端。
            try:
                from .inputkit.hermes_mouse import reset_mouse_tracking_sequences
                out = getattr(getattr(self, "_app", None), "output", None)
                if out is not None and hasattr(out, "write_raw"):
                    for seq in reset_mouse_tracking_sequences():
                        out.write_raw(seq)
                    out.flush()
            except Exception as exc:  # noqa: BLE001
                log.warning("LifecycleMixin.close(): 鼠标跟踪撤销失败: %s", exc)
            if self._app and self._app.is_running:
                self._app.exit()

    def _animate(self) -> None:
            # Claude Code TUI 融入: 动画档位 (full/reduced/off) 在心跳上做
            # 降级, 而不是切换渲染基座 / 备用屏 —— 与自管 DECSET/DECRST 的
            # Hermes 鼠标契约、双缓冲 diff 完全解耦 (见 footer_zones.py 注释)。
            while not self._closed:
                # 首帧就绪后应用 Hermes 分级鼠标跟踪 (此时 output 已可用)。
                # pt 的 mouse_support 已置 False, 序列完全由我们控制。
                if (not getattr(self, "_mouse_tracking_applied", False)
                        and self._app and self._app.is_running):
                    try:
                        self.apply_mouse_tracking()
                    except Exception as exc:  # noqa: BLE001
                        log.warning("LifecycleMixin._animate(): 鼠标跟踪应用失败: %s", exc)
                # 键位热加载探测 (CC 同款 mtime 轮询, 无额外线程)。
                try:
                    self._maybe_reload_bindings()
                except Exception as exc:  # noqa: BLE001
                    log.debug("LifecycleMixin._animate(): 热加载探测降级: %s", exc)
                try:
                    from ..ui import prefs as _prefs
                    profile = _prefs.animation_profile()
                except Exception as exc:  # noqa: BLE001 - 偏好不可用保持 full
                    log.debug("LifecycleMixin._animate(): 动画档位降级: %s", exc)
                    profile = "full"
                active = bool(self._busy or self._streaming or self._running)
                # off 档不推进动画帧, 但仍保留低频 invalidate 让 toast /
                # 模式徽标 / 状态提示能过期与刷新 (无障碍档不做"装忙"动画)。
                if profile != "off" and active:
                    self._moon_frame = (self._moon_frame + 1) % len(_MOON_FRAMES)
                    self._frame = (self._frame + 1) % len(_SPLASH_FRAMES)
                try:
                    from ..ui import prefs as _prefs
                    interval = _prefs.animation_interval(profile, active, _MOON_INTERVAL)
                except Exception as exc:  # noqa: BLE001
                    log.debug("LifecycleMixin._animate(): 动画间隔降级: %s", exc)
                    interval = _MOON_INTERVAL if active else 0.3
                time.sleep(interval)
                if self._app and self._app.is_running:
                    self._app.invalidate()
