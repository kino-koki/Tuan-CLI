#!/usr/bin/env bash
# CUA 升级层 CI 等价入口（不依赖 GitHub Workflows 的 workflow scope）
# 用法: bash scripts/cua_ci.sh [--no-real]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=".:tuan_cli/tools"
REAL=1
[ "${1:-}" = "--no-real" ] && REAL=0
echo "[1/9] 静态门禁"
python3 -m cua.quality_gate tuan_cli/tools/cua --strict
echo "[2/9] 契约校验"
python3 -m cua.cli --contract | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["verify"]["ok"], d; print(d["snapshot"]["version"])'
echo "[3/9] 单元测试（升级层基线 + v2..v12）"
python3 -m unittest discover -s tests -p 'test_cua_*.py' -q
echo "[4/9] 真机测试"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m unittest tests.test_real_backend -q
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[5/9] 评测与基准"
python3 -m cua.cli --eval > /dev/null
python3 bench_cua.py > /dev/null 2>&1 || true
echo "[6/9] 契约兼容演进"
python3 -c 'from cua.api_contract import verify_history; assert verify_history()["ok"]'
echo "[7/9] 混合链路审计与图像出口"
python3 -m cua.cli --hybrid-audit | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["summary"]["image_exits_clean"] or d["summary"]["mode"] is None, d; assert d["contract_history"]["ok"], d'
echo "[8/9] 纯文本编号路线真机评测"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m cua.cli --text-only-eval | python3 -c \
    'import sys,json; d=json.load(sys.stdin); assert d["success_rate"] == 1.0, d'
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[9/9] 双模型自动适配 + provider smoke"
python3 -m cua.cli --adaptive-smoke | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["routes_differ"], d; print("routes_differ=True")'
python3 -m cua.cli --provider-smoke > /dev/null
echo "CUA_CI_OK"
