# 命名收敛映射档案

> 本文件是 [`../NAMING_POLICY.md`](../NAMING_POLICY.md) 与 [`../ENGINEERING_RECORD.md`](../ENGINEERING_RECORD.md) 的附件，
> 逐条记录存量「字母+数字」迭代名的处置。**旧名只在本档案的元信息里保留**，
> 现行文件名一律说职责、不带轮次号。由本地一次性收敛生成，禁止手改增删条目。

收敛口径：命中 **147** 项 → 语义化改名 **138**、工作树移除 **3**、精确豁免 **6**；
旧名**路径/链接**残留引用 **0**（全仓文本扫描）；本档案内的旧名是史料元信息，不参与扫描。

## 1. 语义化改名

| 旧名 | 现名 | 命名依据 |
|---|---|---|
| `bench_v2.py` | `bench/cua_harness.py` | docstring / 用途描述里的职责词 |
| `docs/CUA_MATRIX_V2.md` | `docs/archive/cua/matrix_implementation.md` | 方案 → 实现逐项对照 |
| `docs/CUA_MATRIX_V3_FINAL.md` | `docs/archive/cua/matrix_final_check.md` | 最终逐项对照 |
| `docs/CUA_MATRIX_V4_FINAL.md` | `docs/archive/cua/matrix_no_open_items.md` | 无悬空待办对照 |
| `docs/CUA_MATRIX_V5_FINAL.md` | `docs/archive/cua/matrix_integration.md` | 可集成对照 |
| `docs/CUA_MATRIX_V6_HYBRID.md` | `docs/archive/cua/matrix_hybrid.md` | 混合版本对照 |
| `docs/CUA_MATRIX_V9_HYBRID.md` | `docs/archive/cua/matrix_hybrid_late.md` | 混合能力矩阵续篇 |
| `docs/CUA_UPGRADE_V12_HYBRID.md` | `docs/archive/cua/upgrade_hybrid.md` | 混合运行时完善记录 |
| `docs/CUA_UPGRADE_V15_SWITCH.md` | `docs/archive/cua/upgrade_model_switch.md` | 模型热切换完善记录 |
| `docs/CUA_UPGRADE_V18_VISION_BUDGET.md` | `docs/archive/cua/upgrade_vision_budget.md` | 视觉预算完善记录 |
| `docs/CUA_UPGRADE_V2.md` | `docs/archive/cua/upgrade_runtime.md` | 从空壳到真正跑通的 Agent 运行时 |
| `docs/CUA_UPGRADE_V21_CONSISTENCY.md` | `docs/archive/cua/upgrade_consistency.md` | 一致性完善记录 |
| `docs/CUA_UPGRADE_V24_ACTION_LEDGER.md` | `docs/archive/cua/upgrade_action_ledger.md` | 动作账本完善记录 |
| `docs/CUA_UPGRADE_V3_FINAL.md` | `docs/archive/cua/upgrade_final_check.md` | harness 侧完整交付 |
| `docs/CUA_UPGRADE_V42_MAIN_MENU_TUI.md` | `docs/archive/cua/upgrade_main_menu_tui.md` | 分模块一级菜单接进 TUI |
| `docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md` | `docs/archive/cua/upgrade_web_background.md` | Web 可视操作 + 后台 CUA |
| `docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md` | `docs/archive/cua/upgrade_web_cua_routing.md` | 编号直达真路由 |
| `docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md` | `docs/archive/cua/upgrade_web_cua_clickable.md` | 可视操作真正可点 |
| `docs/CUA_UPGRADE_V46_CI_GREEN.md` | `docs/archive/cua/upgrade_ci_green.md` | 完整 CI 收口 |
| `docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md` | `docs/archive/cua/upgrade_pointer_safe_background.md` | 后台 CUA 指针安全 |
| `docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md` | `docs/archive/cua/upgrade_main_cli_entry.md` | 主 CLI /cua 真接线 |
| `docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md` | `docs/archive/cua/upgrade_upstream_regression.md` | 上游降级回归修复 |
| `docs/CUA_UPGRADE_V4_FINAL.md` | `docs/archive/cua/upgrade_final_legacy.md` | 遗留项全部落地 |
| `docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md` | `docs/archive/cua/upgrade_drill_portability.md` | 真机演练环境无关 |
| `docs/CUA_UPGRADE_V51_FULL_REPO_HARDENING.md` | `docs/archive/cua/upgrade_full_repo_hardening.md` | 全仓体检收口 |
| `docs/CUA_UPGRADE_V52_TRUTH_SWEEP.md` | `docs/archive/cua/upgrade_truth_sweep.md` | 失败清单逐项清扫 |
| `docs/CUA_UPGRADE_V53_REMAINING_SWEEP.md` | `docs/archive/cua/upgrade_remaining_sweep.md` | 剩余失败清单清扫 |
| `docs/CUA_UPGRADE_V54_SESSION_BRANCH_MEMORY.md` | `docs/archive/cua/upgrade_session_branch_memory.md` | 对话分支与记忆真接线 |
| `docs/CUA_UPGRADE_V55_CI_POSTURE.md` | `docs/archive/cua/upgrade_ci_posture.md` | CI 门禁与权限边界收口 |
| `docs/CUA_UPGRADE_V56_WORKING_MEMORY_SDK_WIRING.md` | `docs/archive/cua/upgrade_working_memory_sdk_wiring.md` | 短期记忆主链路真接线 |
| `docs/CUA_UPGRADE_V57_MITNC_RELICENSE.md` | `docs/archive/cua/upgrade_mitnc_relicense.md` | 换证 MITNC-1.0 |
| `docs/CUA_UPGRADE_V5_FINAL.md` | `docs/archive/cua/upgrade_final_integration.md` | 从能跑到可集成 |
| `docs/CUA_UPGRADE_V6_HYBRID.md` | `docs/archive/cua/upgrade_hybrid_runtime.md` | 按模型自动适配 |
| `docs/CUA_UPGRADE_V9_RUNTIME.md` | `docs/archive/cua/upgrade_runtime_wiring.md` | 运行时完善记录 |
| `scripts/cua_v54_branch_memory_drill.py` | `scripts/cua_branch_memory_drill.py` | docstring / 用途描述里的职责词 |
| `scripts/verify_phase11.py` | `scripts/verify_anim_nodes.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v100_recovery_authority.py` | `tests/test_core_recovery_authority.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v101_authority_guard.py` | `tests/test_core_authority_guard.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v102_chain_verdicts.py` | `tests/test_core_chain_verdicts.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v103_chain_health.py` | `tests/test_core_chain_health.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v104_deny_anchor.py` | `tests/test_core_deny_anchor.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v86_recovery_hardening.py` | `tests/test_core_recovery_hardening.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v87_seal_grant.py` | `tests/test_core_seal_grant.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v88_clock_stages.py` | `tests/test_core_clock_stages.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v89_binding_epochs.py` | `tests/test_core_binding_epochs.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v90_concurrency.py` | `tests/test_core_concurrency.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v91_seal_manifest.py` | `tests/test_core_seal_manifest.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v92_seal_monotonic.py` | `tests/test_core_seal_monotonic.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v93_evidence_receipts.py` | `tests/test_core_evidence_receipts.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v94_sink_fail_closed.py` | `tests/test_core_sink_fail_closed.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v95_sink_state_seal.py` | `tests/test_core_sink_state_seal.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v96_restore_fidelity.py` | `tests/test_core_restore_fidelity.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v97_fidelity_guard.py` | `tests/test_core_fidelity_guard.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v98_sink_clearance.py` | `tests/test_core_sink_clearance.py` | docstring / 用途描述里的职责词 |
| `tests/test_core_v99_clearance_authority.py` | `tests/test_core_clearance_authority.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v10.py` | `tests/test_cua_hybrid_controller.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v11.py` | `tests/test_cua_audit_contract.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v12.py` | `tests/test_cua_numbered_route.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v13.py` | `tests/test_cua_timeline_truth.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v14.py` | `tests/test_cua_switch_regressions.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v15.py` | `tests/test_cua_switch_drill.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v16.py` | `tests/test_cua_vision_bridge.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v17.py` | `tests/test_cua_budget_lifecycle.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v18.py` | `tests/test_cua_audit_visibility.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v19.py` | `tests/test_cua_numbered_view.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v2.py` | `tests/test_cua_runtime_full.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v20.py` | `tests/test_cua_cache_invalidation.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v21.py` | `tests/test_cua_protocol_close.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v22.py` | `tests/test_cua_commands_completion.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v23.py` | `tests/test_cua_ledger_classification.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v24.py` | `tests/test_cua_contract_actions.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v3.py` | `tests/test_cua_platform_backends.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v4.py` | `tests/test_cua_legacy_items.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v40_menu.py` | `tests/test_cua_menu.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v41.py` | `tests/test_cua_menu_cli_entry.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v48_entry.py` | `tests/test_cua_entry.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v49_upstream.py` | `tests/test_cua_upstream.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v5.py` | `tests/test_cua_packaging_upstream.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v50_drill_portability.py` | `tests/test_cua_drill_portability.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v51_web_guard.py` | `tests/test_cua_web_guard.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v54_branch_memory.py` | `tests/test_cua_branch_memory.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v6.py` | `tests/test_cua_model_adaptation.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v7.py` | `tests/test_cua_vision_debounce.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v75_experience.py` | `tests/test_cua_experience.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v76_contract.py` | `tests/test_cua_contract.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v77_autocontract.py` | `tests/test_cua_autocontract.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v78_drift_playbook.py` | `tests/test_cua_drift_playbook.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v79_fusion_effort.py` | `tests/test_cua_fusion_effort.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v8.py` | `tests/test_cua_text_observation.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v80_preflight_freshness.py` | `tests/test_cua_preflight_freshness.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v81_invariants_resume.py` | `tests/test_cua_invariants_resume.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v82_taxonomy_scope.py` | `tests/test_cua_taxonomy_scope.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v83_advice_attestation.py` | `tests/test_cua_advice_attestation.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v84_health_forecast.py` | `tests/test_cua_health_forecast.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v85_remedy_receipt.py` | `tests/test_cua_remedy_receipt.py` | docstring / 用途描述里的职责词 |
| `tests/test_cua_v9.py` | `tests/test_cua_task_grading.py` | docstring / 用途描述里的职责词 |
| `tests/test_harden_v103_chain_health.py` | `tests/test_harden_chain_health.py` | docstring / 用途描述里的职责词 |
| `tests/test_learner_v23.py` | `tests/test_learner_margin_cv.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v3.py` | `tests/test_mediaengine_caching.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v4.py` | `tests/test_mediaengine_cpu_tensor.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v5.py` | `tests/test_mediaengine_onnx_graph.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v6.py` | `tests/test_mediaengine_web_tokens.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v7.py` | `tests/test_mediaengine_onnx_binary.py` | docstring / 用途描述里的职责词 |
| `tests/test_mediaengine_v8.py` | `tests/test_mediaengine_template_bridge.py` | docstring / 用途描述里的职责词 |
| `tests/test_new_features_v2.py` | `tests/test_write_storm_trust.py` | docstring / 用途描述里的职责词 |
| `tests/test_round10_regressions.py` | `tests/test_regressions_stream_frames.py` | docstring / 用途描述里的职责词 |
| `tests/test_round11_regressions.py` | `tests/test_regressions_retry_policy.py` | docstring / 用途描述里的职责词 |
| `tests/test_round12_regressions.py` | `tests/test_regressions_fallback_resilience.py` | docstring / 用途描述里的职责词 |
| `tests/test_round13_regressions.py` | `tests/test_regressions_tui_keys.py` | docstring / 用途描述里的职责词 |
| `tests/test_round14_regressions.py` | `tests/test_regressions_tui_icons.py` | docstring / 用途描述里的职责词 |
| `tests/test_round15_regressions.py` | `tests/test_regressions_web_svg.py` | docstring / 用途描述里的职责词 |
| `tests/test_round3_regressions.py` | `tests/test_regressions_input_and_stream.py` | docstring / 用途描述里的职责词 |
| `tests/test_round4_deep.py` | `tests/test_integration_protocols.py` | docstring / 用途描述里的职责词 |
| `tests/test_round4_gaps.py` | `tests/test_integration_gaps.py` | docstring / 用途描述里的职责词 |
| `tests/test_round4_regressions.py` | `tests/test_regressions_scroll_precision.py` | docstring / 用途描述里的职责词 |
| `tests/test_round5_regressions.py` | `tests/test_regressions_speed_knob.py` | docstring / 用途描述里的职责词 |
| `tests/test_round6_regressions.py` | `tests/test_regressions_proxy_auth.py` | docstring / 用途描述里的职责词 |
| `tests/test_round7_regressions.py` | `tests/test_regressions_proxy_http.py` | docstring / 用途描述里的职责词 |
| `tests/test_round8_regressions.py` | `tests/test_regressions_utf8_stream.py` | docstring / 用途描述里的职责词 |
| `tests/test_round9_regressions.py` | `tests/test_regressions_sse_errors.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round10.py` | `tests/test_safety_gaps_cron_mounts.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round11.py` | `tests/test_safety_gaps_reverse_shell.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round12.py` | `tests/test_safety_gaps_kernel_supply_chain.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round13.py` | `tests/test_safety_gaps_container_escape.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round14.py` | `tests/test_safety_gaps_secure_erase.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round15.py` | `tests/test_safety_gaps_env_injection.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round16.py` | `tests/test_safety_gaps_launchd_exfil.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round24_27.py` | `tests/test_safety_gaps_credential_harvest.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round5.py` | `tests/test_safety_gaps_process_substitution.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round6.py` | `tests/test_safety_gaps_exfil_persistence.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round7.py` | `tests/test_safety_gaps_exfil_privilege.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round8.py` | `tests/test_safety_gaps_cmd_injection.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_gaps_round9.py` | `tests/test_safety_gaps_interpreter_obfuscation.py` | docstring / 用途描述里的职责词 |
| `tests/test_safety_redteam_round4.py` | `tests/test_safety_redteam_scoring.py` | docstring / 用途描述里的职责词 |
| `tests/test_security_v2.py` | `tests/test_security_engine_fixes.py` | docstring / 用途描述里的职责词 |
| `tests/test_v71_runtime_guards.py` | `tests/test_runtime_guards.py` | docstring / 用途描述里的职责词 |
| `tests/test_v73_runtime_contracts.py` | `tests/test_runtime_contracts.py` | docstring / 用途描述里的职责词 |
| `tests/test_v74_contract_honesty.py` | `tests/test_contract_honesty.py` | docstring / 用途描述里的职责词 |

## 2. 工作树移除（git 历史可完整取回）

| 旧名 | 处置 | 理由 |
|---|---|---|
| `scripts/_fix_silent_except_r3.py` | 移除 | 一次性修复脚本，git 历史可完整取回 |
| `scripts/_fix_silent_except_r4.py` | 移除 | 一次性修复脚本，git 历史可完整取回 |
| `scripts/_fix_silent_except_r5.py` | 移除 | 一次性修复脚本，git 历史可完整取回 |

## 3. 精确豁免（领域语义数字 / 上游约定）

| 路径 | 豁免理由 |
|---|---|
| `bench/safety_bench_10k.py` | 样本量语义（10k 对抗样本），数字是领域口径不是轮次 |
| `tuan_cli/resources/skills/builtin/codearts-generate-java-ut/references/phase-1-dependencies.md` | 内置技能资源包的流程阶段名（各阶段职责不同，属上游约定，且资源数据不参与命名交付） |
| `tuan_cli/resources/skills/builtin/codearts-generate-java-ut/references/phase-2-context.md` | 内置技能资源包的流程阶段名（各阶段职责不同，属上游约定，且资源数据不参与命名交付） |
| `tuan_cli/resources/skills/builtin/codearts-generate-java-ut/references/phase-3-mocking.md` | 内置技能资源包的流程阶段名（各阶段职责不同，属上游约定，且资源数据不参与命名交付） |
| `tuan_cli/resources/skills/builtin/codearts-generate-java-ut/references/phase-4-assertions.md` | 内置技能资源包的流程阶段名（各阶段职责不同，属上游约定，且资源数据不参与命名交付） |
| `tuan_cli/resources/skills/builtin/codearts-generate-java-ut/references/phase-5-output.md` | 内置技能资源包的流程阶段名（各阶段职责不同，属上游约定，且资源数据不参与命名交付） |

## 4. 门禁口径

- `scripts/check_naming.py --check` 全仓硬扫描 + 新增文件闸门；本档案中的旧名不参与扫描（只扫路径名）。
- `EXEMPT` 为精确路径清单：只豁免上述既有资产，不豁免任何新增文件。
- 归档区 `docs/archive/cua/` 只读保留；新增同类文档一律按 `NAMING_POLICY.md` 第 4、5 节判红。
