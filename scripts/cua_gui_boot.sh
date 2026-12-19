#!/usr/bin/env bash
# 沙盒 Linux GUI 引导：Xvfb(真实 X11) + xfwm4(窗口管理器) + 可选 x11vnc。
# 供 CUA computer-use 在无物理显示环境下获得可驱动的桌面。
set -e
: "${CUA_DISPLAY:=:98}" ; : "${CUA_GEOM:=1600x1000x24}"
export DISPLAY="$CUA_DISPLAY"
mkdir -p /tmp/cua-gui
# 1) X 服务器
if ! xdpyinfo >/dev/null 2>&1; then
  Xvfb "$CUA_DISPLAY" -screen 0 "$CUA_GEOM" -dpi 96 +extension RANDR +extension XTEST -nolisten tcp >/tmp/cua-gui/xvfb.log 2>&1 &
  sleep 1.5
fi
# 2) 窗口管理器（真实窗口生命周期，非纯根窗口）
if ! pgrep -f "xfwm4.*$CUA_DISPLAY" >/dev/null 2>&1; then
  xfwm4 --display "$CUA_DISPLAY" --replace >/tmp/cua-gui/wm.log 2>&1 &
  sleep 1
fi
# 3) 可选 VNC（远程肉眼可见）
if command -v x11vnc >/dev/null 2>&1 && [ "${CUA_VNC:-0}" = "1" ]; then
  pgrep -f x11vnc >/dev/null || x11vnc -display "$CUA_DISPLAY" -nopw -once - forever >/tmp/cua-gui/vnc.log 2>&1 &
fi
xdpyinfo | grep -E "dimensions|screen #" | head -3
echo "GUI_READY display=$DISPLAY wm=$(pgrep -f xfwm4 | head -1 | tr -d '\n')"
# 注: xfwm4 默认不广播 _NET_ACTIVE_WINDOW，xdotool 激活告警无害；
#     computer-use 用 windowfocus/xdotool mousemove+click 聚焦即可。
