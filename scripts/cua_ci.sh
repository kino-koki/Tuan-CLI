#!/usr/bin/env bash
# CUA 升级层 CI 等价入口（不依赖 GitHub Workflows 的 workflow scope）
# 用法: bash scripts/cua_ci.sh [--no-real]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=".:tuan_cli/tools"
REAL=1
[ "${1:-}" = "--no-real" ] && REAL=0
echo "[1/6] 静态门禁"
python3 -m cua.quality_gate tuan_cli/tools/cua --strict
echo "[2/6] 契约校验"
python3 -m cua.cli --contract | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["verify"]["ok"], d; print(d["snapshot"]["version"])'
echo "[3/6] 单元测试（v2..v9 + 升级层基线）"
python3 -m unittest discover -s tests -p 'test_cua_*.py' -q
echo "[4/6] 真机测试"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m unittest tests.test_real_backend -q
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[5/6] 评测与基准"
python3 -m cua.cli --eval > /dev/null
python3 bench_cua.py > /dev/null 2>&1 || true
echo "[6/6] 双模型自动适配 + provider smoke"
python3 -m cua.cli --adaptive-smoke | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["routes_differ"], d; print("routes_differ=True")'
python3 -m cua.cli --provider-smoke > /dev/null
echo "CUA_CI_OK"
