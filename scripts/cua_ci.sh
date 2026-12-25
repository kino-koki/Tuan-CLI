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
CUA_WM_PID=""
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
      trap 'kill "${CUA_WM_PID:-}" 2>/dev/null || true; kill "${XVFB_PID:-}" 2>/dev/null || true' EXIT
      # v50: 自起显示栈必须带窗口管理器。此前只起裸 Xvfb, 第 23 步
      # 指针/装饰演练拿不到 xfwm4 装饰窗口, 按钮坐标也不同 -> 假红。
      # 与 scripts/cua_gui_boot.sh 同一姿态 (真实窗口生命周期)。
      if command -v xfwm4 >/dev/null 2>&1; then
        DISPLAY="$d" xfwm4 --display "$d" --replace >/dev/null 2>&1 &
        CUA_WM_PID=$!
        sleep 0.8
      fi
      echo "  自起 Xvfb $DISPLAY (pid $pid) wm=${CUA_WM_PID:-none}"
      return 0
    fi
    kill "$pid" 2>/dev/null || true
  done
  unset DISPLAY
  return 1
}
ensure_display || true
# 显示隔离：ensure_display 探测出可达显示后保存，随后默认 unset DISPLAY。
# 单元测试与本地 mock 演练不依赖 X11；若不隔离，真实截屏会让「本地短路」
# 类延迟断言从亚毫秒变成数百毫秒，且 Xvfb 中途回收会污染真机断言。
# 只有 [4] 真机测试与 [8] 纯文本编号路线真机评测显式带回显示。
REAL_DISPLAY="${DISPLAY:-}"
unset DISPLAY
export REAL_DISPLAY
echo "[1/36] 静态门禁"
python3 -m cua.quality_gate tuan_cli/tools/cua --strict
echo "[2/36] 契约校验"
python3 -m cua.cli --contract | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["verify"]["ok"], d; print(d["snapshot"]["version"])'
# v51: 依赖预检 —— 沙盒会话中曾出现 pytest/rich/openai 被回收, 造成
# 一批「假红」(conftest 直接 pytest.exit、探针降级成源码级核销命中陈旧
# 断言)。先给明确信号, 不把环境抖动误判成产品缺陷。
python3 -c 'import pytest, rich, openai' 2>/dev/null || {
  echo "依赖缺失: 需要 pytest / rich / openai (pip install -q pytest rich openai)"; exit 1; }
echo "[3/36] 单元测试（升级层基线 + v2..v38）"
python3 -m unittest discover -s tests -p 'test_cua_*.py' -q
echo "[4/36] 真机测试"
if [ "$REAL" = 1 ] && [ -n "${REAL_DISPLAY:-}" ]; then
  DISPLAY="$REAL_DISPLAY" python3 -m unittest tests.test_real_backend -q
else
  echo "  跳过（无可达显示或 --no-real）"
fi
echo "[5/36] 评测与基准"
python3 -m cua.cli --eval > /dev/null
python3 bench_cua.py > /dev/null 2>&1 || true
echo "[6/36] 契约兼容演进"
python3 -c 'from cua.api_contract import verify_history; assert verify_history()["ok"]'
echo "[7/36] 混合链路审计与图像出口"
python3 -m cua.cli --hybrid-audit | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["summary"]["image_exits_clean"] or d["summary"]["mode"] is None, d; assert d["contract_history"]["ok"], d'
echo "[8/36] 纯文本编号路线真机评测"
if [ "$REAL" = 1 ] && [ -n "${REAL_DISPLAY:-}" ]; then
  DISPLAY="$REAL_DISPLAY" python3 -m cua.cli --text-only-eval | python3 -c \
    'import sys,json; d=json.load(sys.stdin); assert d["success_rate"] == 1.0, d'
else
  echo "  跳过（无可达显示或 --no-real）"
fi
echo "[9/36] 热切换往返演练"
python3 -m cua.cli --switch-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["audit_timeline_ordered"] and d["numbered_command_routed"], d'
echo "[10/36] 预算耗尽真实降级演练"
python3 -m cua.cli --budget-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["no_image_after_degrade"] and d["audit_ordered"], d'
echo "[11/36] 多 agent 缓存共存演练"
python3 -m cua.cli --cache-coexistence | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["key_b_preserved"] and d["checks"]["b_no_new_endpoint_calls"], d'
echo "[12/36] 动作账本演练（多路径命令完整性 + 交叉校验负例）"
python3 -m cua.cli --action-ledger-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["negative"]["detected"] and d["report"]["consistency_violations"] == [], d'
echo "[13/36] 语音插话优先级演练"
python3 -m cua.cli --voice-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["evidence"]["override_queued"] and d["evidence"]["shortcut_deferred"], d'
echo "[14/36] Skydive 对标基准（含口径差异）"
python3 -m cua.cli --skydive-benchmark | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["iterations"] >= 5 and len(d["dimensions"]) == 5 and d["verdict"] and all(c["comparable"] is False for c in d["comparisons"]), d'
echo "[15/36] README CUA 章节契约校验"
python3 scripts/readme_cua_numbers.py --check
echo "[16/36] 项目结构分层契约"
python3 -m cua.structure_check | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and d["checks"]["no_upward_dependencies"] and d["checks"]["no_cycles"], d'
echo "[17/36] 并行重叠演练（四流 + 急停竞态）"
python3 -m cua.cli --parallel-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["inflight_cancelled"], d'
echo "[18/36] 跨帧时间推理演练（纯文本读时间线）"
python3 -m cua.cli --temporal-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["text_model_reads_prediction"], d'
echo "[19/36] 动作效果校验演练"
python3 -m cua.cli --effect-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["escalation_counted"], d'
echo "[20/36] 并行主链路演练（四流真接线 + 同步等价）"
python3 -m cua.cli --parallel-runtime-drill | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["all_ok"] and d["checks"]["sync_parallel_equivalence"] and d["checks"]["preemption_cancels_inflight"], d'
echo "[21/36] 结构分层契约复核（含新增模块注册）"
python3 -m cua.structure_check | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and not d["unregistered"] and not d["isolated"], d'
echo "[22/36] 双模型自动适配 + provider smoke"
python3 -m cua.cli --adaptive-smoke | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["routes_differ"], d; print("routes_differ=True")'
python3 -m cua.cli --provider-smoke > /dev/null
echo "[23/36] Web 后台 CUA 指针安全 + restorative 还原演练"
if [ "$REAL" = 1 ] && [ -n "${REAL_DISPLAY:-}" ]; then
  DISPLAY="$REAL_DISPLAY" python3 scripts/cua_web_pointer_drill.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d.get("ok") or d.get("skipped"), d; assert d.get("pointer_unchanged") or d.get("skipped"), d; assert (d.get("restorative") or {}).get("closed") or d.get("skipped"), d; print("pointer_unchanged=%s closed=%s excluded=%s" % (d.get("pointer_unchanged"), (d.get("restorative") or {}).get("closed"), d.get("decorations_excluded")))'
else
  echo "  跳过（无可达显示或 --no-real）"
fi
echo "[24/36] 主 CLI /cua 接线 + background fail-closed 门禁"
python3 scripts/cua_entry_check.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"], d; assert d["checks"]["fail_closed_no_backend"] and d["checks"]["baseline_shape"] and d["checks"]["web_hook_attached"], d; print("cua-entry ok, contract=" + d["checks"]["contract_version"])'
echo "[25/36] 上游降级哨兵 + CLI 命令面六清单一致性"
python3 scripts/cli_surface_check.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"], d; assert d["checks"]["no_downgrade"] and d["checks"]["categorized_exact"] and d["checks"]["meta_exact"], d; print("cli-surface ok, slash=" + str(d["checks"]["slash_count"]))'
echo "[26/36] 真机演练可移植性 + 显示栈自洽门禁"
python3 scripts/cua_drill_portability_check.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"], d; assert d["checks"]["ci_starts_xfwm4"] and d["checks"]["no_hardcoded_button_xy"] and d["checks"]["drill_honest_skip"], d; print("drill-portability ok")'
echo "[27/36] Web 后台策略服务端强制 + 双实现等价门禁"
python3 scripts/cua_web_safety_check.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"], d; assert d["checks"]["bridge_refuses_without_flag"] and d["checks"]["dual_impl_same_endpoints"], d; print("web-safety ok")'
echo "[28/36] 对话分支 / 短期长期记忆分层真接线演练"
python3 scripts/cua_v54_branch_memory_drill.py | python3 -c \
  'import sys,json; d=json.load(sys.stdin); b=d["branch"]; m=d["memory"]; assert d["ok"], d; assert b["boundary_verified"] and b["evidence_written"] and b["original_unchanged"], b; assert b["drift_denied"] and b["deny_has_no_side_effect"] and b["descendants_found"], b; assert m["short_never_persisted"] and m["recall_short_label"] and m["secret_redacted"], m; print("branch+memory ok, lineage=%d child=%d" % (b["lineage_len"], b["child_messages"]))'
echo "[29/36] 对外姿态声明门禁 (出厂默认 / 十语种 / CHANGELOG / /undo 口径)"
python3 scripts/check_public_posture.py | python3 -c \
  'import sys; s=sys.stdin.read(); assert "ci=OK" in s and "deny_by_default=True" in s and "[OK]" in s, s; print("public-posture ok (final 已落地)")'
echo "[30/36] 子进程守卫清单门禁 (Popen 级后悔药钩子 / 授权出口)"
python3 scripts/check_subprocess_guard.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d.get("ok") or d.get("enforced"), d; print("subprocess-guard ok")'
echo "[31/36] CI 姿态补丁等效门禁 (workflow scope 边界可校验)"
python3 scripts/ci_posture_gate.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and d["patch_clean"] and d["effective_ci_ok"], d; assert all(d["gates_in_effective_ci"].values()), d; assert not d["remote_apply_required"], d; print("ci-posture-gate ok, final_applied")'
echo "[32/36] 许可证姿态门禁 (MITNC-1.0 正文 / PEP 639 / SBOM / 十语种 / 第三方不回漂)"
python3 scripts/check_license_posture.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and all(d["checks"].values()), d; assert d["spdx"] == "LicenseRef-MITNC-1.0", d; print("license-posture ok, spdx=" + d["spdx"])'
echo "[33/36] 意图-效果契约 L4 差分层 (文本无关越界判红 / 自动收回 / 离线证据)"
python3 scripts/check_intent_effect.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and d["wiring"]["ok"] and d["probe"]["ok"], d; p=d["probe"]; assert p["under_declared"] and p["text_agnostic"] and p["restored"] and p["offline_matches"], p; print("intent-effect ok, restored=%s offline=%s" % (p["restored"], p["offline_matches"]))'
echo "[34/36] Agent 独特能力层 (租约衰减 / 委托收窄 / 反事实彩排 / 姿态预算)"
python3 scripts/check_agent_novelty.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and not d["missing"], d; assert all(d[k]["ok"] for k in ("leases","delegation","rehearsal","posture","wiring")), d; print("agent-novelty ok, 4 directions verified")'
echo "[35/36] 执行决策闸门真接线 (姿态制动 / 租约拒绝 / 决策证明包)"
python3 scripts/check_execution_gate.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and not d["missing"], d; assert d["runtime"]["degraded_blocks"] and d["runtime"]["lease_expired_denied"] and d["runtime"]["offline_matches"], d; print("execution-gate ok, ToolExecutor 真接线")'
echo "[36/36] 运行姿态信号桥 (真实失血自动制动 / 并发裁决 / 离线复核)"
python3 scripts/check_cua_experience.py --json | python3 -c \
  "import sys,json; d=json.load(sys.stdin); print('cua_experience:', d['ok'], d['missing']); sys.exit(0 if d['ok'] else 1)"

python3 scripts/check_runtime_bridge.py --json | python3 -c \
  'import sys,json; d=json.load(sys.stdin); assert d["ok"] and not d["missing"], d; assert d["real_brake"]["brake_without_manual_observe"] and d["fail_soft_concurrency"]["concurrent_chain_ok"], d; print("runtime-bridge ok, 真信号自动制动")'
echo "CUA_CI_OK"
