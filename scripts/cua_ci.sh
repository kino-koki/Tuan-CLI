#!/usr/bin/env bash
# CUA 升级层 CI 等价入口（不依赖 GitHub Workflows 的 workflow scope）
# 用法: bash scripts/cua_ci.sh [--no-real]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=".:tuan_cli/tools"
REAL=1
[ "${1:-}" = "--no-real" ] && REAL=0
echo "[1/11] 静态门禁"
python3 -m cua.quality_gate tuan_cli/tools/cua --strict
echo "[2/11] 契约校验"
python3 -m cua.cli --contract | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["verify"]["ok"], d; print(d["snapshot"]["version"])'
echo "[3/11] 单元测试（升级层基线 + v2..v18）"
python3 -m unittest discover -s tests -p 'test_cua_*.py' -q
echo "[4/11] 真机测试"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m unittest tests.test_real_backend -q
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[5/11] 评测与基准"
python3 -m cua.cli --eval > /dev/null
python3 bench_cua.py > /dev/null 2>&1 || true
echo "[6/11] 契约兼容演进"
python3 -c 'from cua.api_contract import verify_history; assert verify_history()["ok"]'
echo "[7/11] 混合链路审计与图像出口"
python3 -m cua.cli --hybrid-audit | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["summary"]["image_exits_clean"] or d["summary"]["mode"] is None, d; assert d["contract_history"]["ok"], d'
echo "[8/11] 纯文本编号路线真机评测"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m cua.cli --text-only-eval | python3 -c \
    'import sys,json; d=json.load(sys.stdin); assert d["success_rate"] == 1.0, d'
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[9/11] 热切换往返演练"
python3 -m cua.cli --switch-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["audit_timeline_ordered"] and d["numbered_command_routed"], d'
echo "[10/11] 预算耗尽真实降级演练"
python3 -m cua.cli --budget-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["no_image_after_degrade"] and d["audit_ordered"], d'
echo "[11/11] 双模型自动适配 + provider smoke"
python3 -m cua.cli --adaptive-smoke | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["routes_differ"], d; print("routes_differ=True")'
python3 -m cua.cli --provider-smoke > /dev/null
echo "CUA_CI_OK"
