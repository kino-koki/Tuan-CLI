#!/usr/bin/env sh
# TUAN 四类活动图标 · Linux Shell / macOS Terminal 动态预览
# 用法:  ./scripts/icons-live.sh [--interval 0.09] [--frames 40] [--ascii] [--kind search]
# 所有参数原样透传给 python -m tuan_cli.tui.icons.live
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "icons-live: 未找到 python3/python, 请先安装 Python 3.8+" >&2
    exit 1
fi

# macOS Terminal 老版本不带 COLORTERM, 但支持 256 色; 探测在 Python 侧完成。
# 这里只保证 UTF-8 与常见 TERM 兜底, 不覆盖用户显式设置。
: "${LANG:=en_US.UTF-8}"
export LANG
if [ -z "${TERM:-}" ] || [ "${TERM:-}" = "dumb" ]; then
    TERM=xterm-256color
    export TERM
fi

exec "$PY" -m tuan_cli.tui.icons.live "$@"
