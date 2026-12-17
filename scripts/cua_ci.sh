#!/usr/bin/env bash
# CUA 升级层 CI 等价入口（不依赖 GitHub Workflows 的 workflow scope）
# 用法: bash scripts/cua_ci.sh [--no-real]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=".:tuan_cli/tools"
REAL=1
[ "${1:-}" = "--no-real" ] && REAL=0

# 显示保障：显式 DISPLAY 不可达或根本没有时，自动起一个 Xvfb。
# 真机步骤依赖真实 X11 协议栈，不能靠"环境变量存在"冒充可用显示。
XVFB_PID=""
ensure_display() {
  local d pid
  if [ -n "${DISPLAY:-}" ]; then
    if python3 -c 'from cua import platform_backends as pb; raise SystemExit(0 if pb.probe_capabilities().display else 1)' >/dev/null 2>&1; then
      return 0
    fi
    echo "  DISPLAY=$DISPLAY 不可达，尝试自起 Xvfb"
  fi
  command -v Xvfb >/dev/null 2>&1 || { unset DISPLAY; return 1; }
  for d in :98 :99 :97; do
    Xvfb "$d" -screen 0 1280x1024x24 -nolisten tcp >/dev/null 2>&1 &
    pid=$!
    sleep 0.8
    if DISPLAY="$d" python3 -c 'from cua import platform_backends as pb; raise SystemExit(0 if pb.probe_capabilities().display else 1)' >/dev/null 2>&1; then
      export DISPLAY="$d"
      XVFB_PID="$pid"
      trap 'kill "${XVFB_PID:-}" 2>/dev/null || true' EXIT
      echo "  自起 Xvfb $DISPLAY (pid $pid)"
      return 0
    fi
    kill "$pid" 2>/dev/null || true
  done
  unset DISPLAY
  return 1
}
ensure_display || true
echo "[1/13] 静态门禁"
python3 -m cua.quality_gate tuan_cli/tools/cua --strict
echo "[2/13] 契约校验"
python3 -m cua.cli --contract | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["verify"]["ok"], d; print(d["snapshot"]["version"])'
echo "[3/13] 单元测试（升级层基线 + v2..v24）"
python3 -m unittest discover -s tests -p 'test_cua_*.py' -q
echo "[4/13] 真机测试"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m unittest tests.test_real_backend -q
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[5/13] 评测与基准"
python3 -m cua.cli --eval > /dev/null
python3 bench_cua.py > /dev/null 2>&1 || true
echo "[6/13] 契约兼容演进"
python3 -c 'from cua.api_contract import verify_history; assert verify_history()["ok"]'
echo "[7/13] 混合链路审计与图像出口"
python3 -m cua.cli --hybrid-audit | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["summary"]["image_exits_clean"] or d["summary"]["mode"] is None, d; assert d["contract_history"]["ok"], d'
echo "[8/13] 纯文本编号路线真机评测"
if [ "$REAL" = 1 ] && [ -n "${DISPLAY:-}" ]; then
  python3 -m cua.cli --text-only-eval | python3 -c \
    'import sys,json; d=json.load(sys.stdin); assert d["success_rate"] == 1.0, d'
else
  echo "  跳过（无 DISPLAY 或 --no-real）"
fi
echo "[9/13] 热切换往返演练"
python3 -m cua.cli --switch-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["audit_timeline_ordered"] and d["numbered_command_routed"], d'
echo "[10/13] 预算耗尽真实降级演练"
python3 -m cua.cli --budget-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["no_image_after_degrade"] and d["audit_ordered"], d'
echo "[11/13] 多 agent 缓存共存演练"
python3 -m cua.cli --cache-coexistence | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["key_b_preserved"] and d["checks"]["b_no_new_endpoint_calls"], d'
echo "[12/13] 动作账本演练（多路径命令完整性 + 交叉校验负例）"
python3 -m cua.cli --action-ledger-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["negative"]["detected"] and d["report"]["consistency_violations"] == [], d'
echo "[13/13] 双模型自动适配 + provider smoke"
python3 -m cua.cli --adaptive-smoke | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["routes_differ"], d; print("routes_differ=True")'
python3 -m cua.cli --provider-smoke > /dev/null
echo "CUA_CI_OK"
