# Agent 工具面能力接线对照表

> 由 `python scripts/dump_tool_wiring.py` 生成 (审计 #20: 核对「有命令、
> 无接线」)。方法: 在最小内核 (config + tool_registry) 上逐个真实激活
> `builtin_tool_plugins()` 的全部插件, 记录其注册进注册表的工具。
> 生成时工具面共 **423** 个工具; 激活失败插件 **0** 个。

| 工具 | 注册插件 | 只读 | 分组 | 默认暴露层级 |
|---|---|---|---|---|
| `delete_dir` | tools.filesystem | no | filesystem | extended |
| `delete_file` | tools.filesystem | no | filesystem | extended |
| `diff_preview` | tools.filesystem | yes | filesystem | core |
| `edit_file` | tools.filesystem | no | filesystem | core |
| `edit_files` | tools.filesystem | no | filesystem | core |
| `glob` | tools.filesystem | yes | filesystem | core |
| `list_dir` | tools.filesystem | yes | filesystem | core |
| `move_file` | tools.filesystem | no | filesystem | extended |
| `read_file` | tools.filesystem | yes | filesystem | core |
| `read_files` | tools.filesystem | yes | filesystem | core |
| `search_files` | tools.filesystem | yes | filesystem | core |
| `write_file` | tools.filesystem | no | filesystem | core |
| `bg_shell` | tools.shell | no | shell | extended |
| `run_shell` | tools.shell | no | shell | core |
| `web_fetch` | tools.web | yes | web | extended |
| `web_search` | tools.web | yes | web | extended |
| `memory_delete` | tools.memory | no | memory | extended |
| `memory_note_append` | tools.memory | no | memory | extended |
| `memory_recall` | tools.memory | yes | memory | extended |
| `memory_recent` | tools.memory | yes | memory | extended |
| `memory_search` | tools.memory | yes | memory | extended |
| `memory_stats` | tools.memory | yes | memory | extended |
| `memory_update_user` | tools.memory | yes | memory | extended |
| `memory_write` | tools.memory | no | memory | extended |
| `skill_install` | tools.skills | no | skills | extended |
| `skill_list` | tools.skills | yes | skills | extended |
| `skill_read` | tools.skills | yes | skills | extended |
| `skill_remove` | tools.skills | no | skills | extended |
| `skill_save` | tools.skills | no | skills | extended |
| `skill_update` | tools.skills | no | skills | extended |
| `codebase_map` | tools.code | yes | code | deferred (tool_search 按需检索) |
| `doctor` | tools.code | yes | agent | deferred (tool_search 按需检索) |
| `find_references` | tools.code | yes | code | extended |
| `find_symbol` | tools.code | yes | code | extended |
| `git_diff` | tools.code | yes | code | extended |
| `git_log` | tools.code | yes | code | extended |
| `git_status` | tools.code | yes | code | extended |
| `open_file` | tools.code | yes | code | extended |
| `run_tests` | tools.code | no | code | core |
| `dispatch_tasks` | tools.dispatch | no | agent | deferred (tool_search 按需检索) |
| `pipeline_list_tools` | tools.pipeline | no | orchestration | deferred (tool_search 按需检索) |
| `pipeline_run` | tools.pipeline | no | orchestration | deferred (tool_search 按需检索) |
| `code_review` | tools.code_review | yes | code | extended |
| `code_review_quick` | tools.code_review | yes | code | extended |
| `ext_ansi_strip` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_crypto_seal` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_crypto_unseal` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_diff` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_index_build` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_index_query` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_json_diff` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_json_merge` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_json_pointer` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_merge3` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_notify` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_patch` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_rules_check` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_rules_load` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_safety_score` | tools.external | no | general | deferred (tool_search 按需检索) |
| `ext_search` | tools.external | no | general | deferred (tool_search 按需检索) |
| `language_checks` | tools.languages | yes | code | deferred (tool_search 按需检索) |
| `project_languages` | tools.languages | yes | code | extended |
| `checkpoint` | tools.checkpoint | no | session | extended |
| `background_status` | tools.task | yes | agent | extended |
| `task` | tools.task | no | agent | extended |
| `ask_user` | tools.session | yes | session | core |
| `enter_plan_mode` | tools.session | yes | session | core |
| `exit_plan_mode` | tools.session | yes | session | core |
| `todo_read` | tools.session | yes | session | extended |
| `todo_write` | tools.session | yes | session | extended |
| `todo_list` | tools.todo | yes | session | extended |
| `code_dependency_graph` | tools.code_graph | yes | code | deferred (tool_search 按需检索) |
| `generate_from_template` | tools.backend_dev | no | backend | deferred (tool_search 按需检索) |
| `list_templates` | tools.backend_dev | yes | backend | deferred (tool_search 按需检索) |
| `sandbox_cleanup` | tools.sandbox | yes | sandbox | deferred (tool_search 按需检索) |
| `sandbox_diff` | tools.sandbox | yes | sandbox | deferred (tool_search 按需检索) |
| `sandbox_run` | tools.sandbox | no | sandbox | deferred (tool_search 按需检索) |
| `sandbox_snapshot` | tools.sandbox | yes | sandbox | deferred (tool_search 按需检索) |
| `dynamic_workflow` | tools.dynamic_workflow | no | agent | extended |
| `workflow_status` | tools.dynamic_workflow | no | agent | extended |
| `team_list_members` | tools.team | yes | team | deferred (tool_search 按需检索) |
| `team_post_update` | tools.team | no | team | deferred (tool_search 按需检索) |
| `team_read_updates` | tools.team | yes | team | deferred (tool_search 按需检索) |
| `team_share_note` | tools.team | no | team | deferred (tool_search 按需检索) |
| `image_generate` | tools.image_gen | no | image | deferred (tool_search 按需检索) |
| `image_list_generated` | tools.image_gen | yes | image | deferred (tool_search 按需检索) |
| `pick_files` | tools.picker | yes | navigation | extended |
| `tool_search` | tools.tool_search | yes | meta | core |
| `browser_close` | tools.browser | no | browser | extended |
| `browser_status` | tools.browser | yes | browser | extended |
| `browser_task` | tools.browser | no | browser | extended |
| `background_monitor` | tools.monitor | yes | agent | extended |
| `notebook_edit` | tools.notebook | no | filesystem | deferred (tool_search 按需检索) |
| `notebook_read` | tools.notebook | yes | filesystem | deferred (tool_search 按需检索) |
| `create_artifact` | tools.artifact | no | tools | deferred (tool_search 按需检索) |
| `list_agents` | tools.messaging | yes | messaging | extended |
| `receive_messages` | tools.messaging | yes | messaging | deferred (tool_search 按需检索) |
| `send_message` | tools.messaging | yes | messaging | deferred (tool_search 按需检索) |
| `agents_list` | tools.subagent | yes | agent | extended |
| `subagent` | tools.subagent | yes | agent | extended |
| `subagent_resume` | tools.subagent | yes | agent | extended |
| `workflow` | tools.workflow | no | agent | deferred (tool_search 按需检索) |
| `cron` | tools.cron | no | tools | extended |
| `gh` | tools.gh | yes | tools | extended |
| `ecosystem` | tools.ecosystem | no | tools | extended |
| `audit_query` | tools.audit | no | tools | extended |
| `external_dispatch` | tools.external_dispatch | no | tools | extended |
| `convert_to_pdf` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `create_docx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `create_pdf` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `create_pptx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `create_xlsx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `edit_docx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `edit_pptx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `read_xlsx` | deep_integration.documents | no | documents | deferred (tool_search 按需检索) |
| `office_extract_images` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_paper_prepare` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_paper_reset` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_paper_validate` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_pdf_engine` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_visualize_render` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `office_xlsx_qa` | deep_integration.office_engines | no | documents | deferred (tool_search 按需检索) |
| `sheet_calculate` | deep_integration.office_sheet | no | documents | deferred (tool_search 按需检索) |
| `sheet_fill_formula` | deep_integration.office_sheet | no | documents | deferred (tool_search 按需检索) |
| `sheet_ranges` | deep_integration.office_sheet | no | documents | deferred (tool_search 按需检索) |
| `sheet_resolve` | deep_integration.office_sheet | no | documents | deferred (tool_search 按需检索) |
| `sheet_search` | deep_integration.office_sheet | no | documents | deferred (tool_search 按需检索) |
| `doc_check` | deep_integration.office_document | no | documents | deferred (tool_search 按需检索) |
| `doc_read` | deep_integration.office_document | no | documents | deferred (tool_search 按需检索) |
| `doc_read_docx` | deep_integration.office_document | no | documents | deferred (tool_search 按需检索) |
| `doc_read_pptx` | deep_integration.office_document | no | documents | deferred (tool_search 按需检索) |
| `doc_search` | deep_integration.office_document | no | documents | deferred (tool_search 按需检索) |
| `pptx_add_table` | deep_integration.office_pptx | no | documents | deferred (tool_search 按需检索) |
| `pptx_chart` | deep_integration.office_pptx | no | documents | deferred (tool_search 按需检索) |
| `pptx_edit_text` | deep_integration.office_pptx | no | documents | deferred (tool_search 按需检索) |
| `pptx_slides` | deep_integration.office_pptx | no | documents | deferred (tool_search 按需检索) |
| `cua_activate_window` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_check_permissions` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_click` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_drag` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_get_clipboard` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_get_window_text` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_hotkey` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_list_windows` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_move_mouse` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_open_app` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_paste_text` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_press_key` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_screenshot` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_scroll` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_scroll_line_down` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_scroll_line_up` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_scroll_page_down` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_scroll_page_up` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_select_text` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_set_clipboard` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_type_text` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_window_close` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_window_maximize` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_window_minimize` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `cua_window_restore` | deep_integration.computer_use | no | computer_use | deferred (tool_search 按需检索) |
| `node_eval` | deep_integration.node_repl | no | node_repl | deferred (tool_search 按需检索) |
| `node_run_file` | deep_integration.node_repl | no | node_repl | deferred (tool_search 按需检索) |
| `visualize_chart` | deep_integration.visualize | no | visualize | deferred (tool_search 按需检索) |
| `visualize_describe` | deep_integration.visualize | no | visualize | deferred (tool_search 按需检索) |
| `visualize_html` | deep_integration.visualize | no | visualize | deferred (tool_search 按需检索) |
| `design_html_page` | deep_integration.design | no | design | deferred (tool_search 按需检索) |
| `design_skeleton` | deep_integration.design | no | design | deferred (tool_search 按需检索) |
| `image_download` | deep_integration.image_search | no | image | deferred (tool_search 按需检索) |
| `image_info` | deep_integration.image_search | no | image | deferred (tool_search 按需检索) |
| `image_search` | deep_integration.image_search | no | image | deferred (tool_search 按需检索) |
| `image_to_base64` | deep_integration.image_search | no | image | deferred (tool_search 按需检索) |
| `plugin_create` | deep_integration.skill_creator | no | skill_creator | deferred (tool_search 按需检索) |
| `skill_create` | deep_integration.skill_creator | no | skill_creator | deferred (tool_search 按需检索) |
| `skill_scan` | deep_integration.skill_creator | no | skill_creator | deferred (tool_search 按需检索) |
| `skill_validate` | deep_integration.skill_creator | no | skill_creator | deferred (tool_search 按需检索) |
| `code_analyze` | deep_integration.code_analysis | no | code_analysis | deferred (tool_search 按需检索) |
| `code_detect_language` | deep_integration.code_analysis | no | code_analysis | deferred (tool_search 按需检索) |
| `code_project` | deep_integration.code_analysis | no | code_analysis | deferred (tool_search 按需检索) |
| `code_symbols` | deep_integration.code_analysis | no | code_analysis | deferred (tool_search 按需检索) |
| `code_syntax_tree` | deep_integration.code_analysis | no | code_analysis | deferred (tool_search 按需检索) |
| `file_compare` | deep_integration.file_sync | no | file_sync | deferred (tool_search 按需检索) |
| `file_duplicates` | deep_integration.file_sync | no | file_sync | deferred (tool_search 按需检索) |
| `file_sync` | deep_integration.file_sync | no | file_sync | deferred (tool_search 按需检索) |
| `file_watch` | deep_integration.file_sync | no | file_sync | deferred (tool_search 按需检索) |
| `android_devices` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `android_install` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `android_screenshot` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `android_shell` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `device_status` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `ios_boot` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `ios_devices` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `ios_screenshot` | deep_integration.simulator | no | simulator | deferred (tool_search 按需检索) |
| `web_check_element` | deep_integration.web_gui | no | web_gui | deferred (tool_search 按需检索) |
| `web_gui_test` | deep_integration.web_gui | no | web_gui | deferred (tool_search 按需检索) |
| `web_screenshot` | deep_integration.web_gui | no | web_gui | deferred (tool_search 按需检索) |
| `workflow_chat` | deep_integration.workflow_engine | no | workflow | deferred (tool_search 按需检索) |
| `workflow_run` | deep_integration.workflow_engine | no | workflow | deferred (tool_search 按需检索) |
| `workflow_schema` | deep_integration.workflow_engine | yes | workflow | deferred (tool_search 按需检索) |
| `workflow_validate` | deep_integration.workflow_engine | yes | workflow | deferred (tool_search 按需检索) |
| `kb_add` | deep_integration.knowledge | no | knowledge | deferred (tool_search 按需检索) |
| `kb_context` | deep_integration.knowledge | yes | knowledge | deferred (tool_search 按需检索) |
| `kb_index` | deep_integration.knowledge | no | knowledge | deferred (tool_search 按需检索) |
| `kb_persist` | deep_integration.knowledge | no | knowledge | deferred (tool_search 按需检索) |
| `kb_retrieve` | deep_integration.knowledge | yes | knowledge | deferred (tool_search 按需检索) |
| `kb_stats` | deep_integration.knowledge | yes | knowledge | deferred (tool_search 按需检索) |
| `rr_list` | deep_integration.record_replay | yes | record_replay | deferred (tool_search 按需检索) |
| `rr_replay` | deep_integration.record_replay | no | record_replay | deferred (tool_search 按需检索) |
| `rr_start` | deep_integration.record_replay | no | record_replay | deferred (tool_search 按需检索) |
| `rr_status` | deep_integration.record_replay | yes | record_replay | deferred (tool_search 按需检索) |
| `rr_stop` | deep_integration.record_replay | no | record_replay | deferred (tool_search 按需检索) |
| `browser_cdp_back` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_click` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_close` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_connect` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_eval` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_fill` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_forward` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_navigate` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_new_tab` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_press` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_screenshot` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_tabs` | deep_integration.browser_cdp | yes | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_text` | deep_integration.browser_cdp | yes | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_title` | deep_integration.browser_cdp | yes | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_type` | deep_integration.browser_cdp | no | browser_cdp | deferred (tool_search 按需检索) |
| `browser_cdp_url` | deep_integration.browser_cdp | yes | browser_cdp | deferred (tool_search 按需检索) |
| `code_comment` | deep_integration.code_intel | no | code_intel | deferred (tool_search 按需检索) |
| `code_debug` | deep_integration.code_intel | no | code_intel | deferred (tool_search 按需检索) |
| `code_explain` | deep_integration.code_intel | no | code_intel | deferred (tool_search 按需检索) |
| `code_intel_agents` | deep_integration.code_intel | yes | code_intel | deferred (tool_search 按需检索) |
| `code_optimize` | deep_integration.code_intel | no | code_intel | deferred (tool_search 按需检索) |
| `ut_generate` | deep_integration.code_intel | no | code_intel | deferred (tool_search 按需检索) |
| `connector_complete_reminder` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_create_contact` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_create_draft` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_create_event` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_create_note` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_create_reminder` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_delete_event` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_delete_reminder` | deep_integration.connectors | no | connectors | deferred (tool_search 按需检索) |
| `connector_get_contact` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_get_event_details` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_get_note` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_get_reminder` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_calendars` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_contacts` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_events` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_folders` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_groups` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_lists` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_mailboxes` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_notes` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_recent_messages` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_list_reminders` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_read_message` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_search_contacts` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_search_messages` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `connector_search_notes` | deep_integration.connectors | yes | connectors | deferred (tool_search 按需检索) |
| `coze_chat` | deep_integration.coze_api | no | coze_api | deferred (tool_search 按需检索) |
| `coze_knowledge_add` | deep_integration.coze_api | no | coze_api | deferred (tool_search 按需检索) |
| `coze_plugin` | deep_integration.coze_api | no | coze_api | deferred (tool_search 按需检索) |
| `coze_workflow` | deep_integration.coze_api | no | coze_api | deferred (tool_search 按需检索) |
| `code_diagram` | deep_integration.code_diagram | no | code_diagram | deferred (tool_search 按需检索) |
| `remotedev_connect` | deep_integration.remotedev | no | remotedev | deferred (tool_search 按需检索) |
| `remotedev_list` | deep_integration.remotedev | yes | remotedev | deferred (tool_search 按需检索) |
| `remotedev_run` | deep_integration.remotedev | no | remotedev | deferred (tool_search 按需检索) |
| `trae_py_lint` | deep_integration.trae_python | no | dev | deferred (tool_search 按需检索) |
| `trae_py_test` | deep_integration.trae_python | no | dev | deferred (tool_search 按需检索) |
| `trae_py_venv` | deep_integration.trae_python | no | dev | deferred (tool_search 按需检索) |
| `coze_daemon_check_sandbox` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_daemon_diagnostics` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_daemon_start` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_daemon_status` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_daemon_stop` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_daemon_version` | deep_integration.coze_daemon | no | coze_daemon | deferred (tool_search 按需检索) |
| `coze_mcp_export` | deep_integration.coze_mcp_config | no | coze_mcp_config | deferred (tool_search 按需检索) |
| `coze_mcp_import` | deep_integration.coze_mcp_config | no | coze_mcp_config | deferred (tool_search 按需检索) |
| `coze_mcp_validate` | deep_integration.coze_mcp_config | no | coze_mcp_config | deferred (tool_search 按需检索) |
| `zcode_cua_available` | deep_integration.zcode_cua_helper | no | zcode_cua_helper | deferred (tool_search 按需检索) |
| `zcode_cua_status` | deep_integration.zcode_cua_helper | no | zcode_cua_helper | deferred (tool_search 按需检索) |
| `zcode_plugin_info` | deep_integration.zcode_plugins | no | zcode_plugins | deferred (tool_search 按需检索) |
| `zcode_plugin_list` | deep_integration.zcode_plugins | no | zcode_plugins | deferred (tool_search 按需检索) |
| `coze_capability_catalog` | deep_integration.coze_capability | no | coze_capability | deferred (tool_search 按需检索) |
| `coze_capability_group` | deep_integration.coze_capability | no | coze_capability | deferred (tool_search 按需检索) |
| `codearts_agent_capability` | deep_integration.codearts_api | no | codearts_api | deferred (tool_search 按需检索) |
| `codearts_agent_chat` | deep_integration.codearts_api | no | codearts_api | deferred (tool_search 按需检索) |
| `codearts_agent_code_review` | deep_integration.codearts_api | no | codearts_api | deferred (tool_search 按需检索) |
| `codearts_agent_list_tools` | deep_integration.codearts_api | no | codearts_api | deferred (tool_search 按需检索) |
| `coze_sandbox_classify` | deep_integration.coze_sandbox | no | coze_sandbox | deferred (tool_search 按需检索) |
| `coze_sandbox_policy_analyze` | deep_integration.coze_sandbox | no | coze_sandbox | deferred (tool_search 按需检索) |
| `coze_sandbox_policy_catalog` | deep_integration.coze_sandbox | no | coze_sandbox | deferred (tool_search 按需检索) |
| `coze_sandbox_policy_validate` | deep_integration.coze_sandbox | no | coze_sandbox | deferred (tool_search 按需检索) |
| `coze_browser_capabilities` | deep_integration.coze_browser | no | coze_browser | deferred (tool_search 按需检索) |
| `coze_browser_cli_status` | deep_integration.coze_browser | no | coze_browser | deferred (tool_search 按需检索) |
| `coze_browser_step_build` | deep_integration.coze_browser | no | coze_browser | deferred (tool_search 按需检索) |
| `coze_browser_step_validate` | deep_integration.coze_browser | no | coze_browser | deferred (tool_search 按需检索) |
| `coze_eval_catalog` | deep_integration.coze_eval | no | coze_eval | deferred (tool_search 按需检索) |
| `coze_eval_evaluators` | deep_integration.coze_eval | no | coze_eval | deferred (tool_search 按需检索) |
| `coze_eval_task` | deep_integration.coze_eval | no | coze_eval | deferred (tool_search 按需检索) |
| `coze_download_unique_path` | deep_integration.coze_infra | no | coze_infra | deferred (tool_search 按需检索) |
| `coze_download_validate` | deep_integration.coze_infra | no | coze_infra | deferred (tool_search 按需检索) |
| `coze_infra_catalog` | deep_integration.coze_infra | no | coze_infra | deferred (tool_search 按需检索) |
| `coze_local_skills_validate` | deep_integration.coze_infra | no | coze_infra | deferred (tool_search 按需检索) |
| `zcode_cua_backend_catalog` | deep_integration.zcode_cua_backend | no | zcode_cua_backend | deferred (tool_search 按需检索) |
| `zcode_cua_backend_operation` | deep_integration.zcode_cua_backend | no | zcode_cua_backend | deferred (tool_search 按需检索) |
| `zcode_cua_backend_protocol` | deep_integration.zcode_cua_backend | no | zcode_cua_backend | deferred (tool_search 按需检索) |
| `trae_chronicle_catalog` | deep_integration.trae_chronicle | no | trae_chronicle | deferred (tool_search 按需检索) |
| `trae_chronicle_cleanup` | deep_integration.trae_chronicle | no | trae_chronicle | deferred (tool_search 按需检索) |
| `trae_chronicle_validate_query` | deep_integration.trae_chronicle | no | trae_chronicle | deferred (tool_search 按需检索) |
| `codearts_kernel_agents` | deep_integration.native_runtime | no | native_runtime | extended |
| `codearts_kernel_cli` | deep_integration.native_runtime | no | native_runtime | extended |
| `codearts_kernel_mcp` | deep_integration.native_runtime | no | native_runtime | extended |
| `codearts_kernel_providers` | deep_integration.native_runtime | no | native_runtime | extended |
| `codearts_kernel_run` | deep_integration.native_runtime | no | native_runtime | extended |
| `codearts_kernel_status` | deep_integration.native_runtime | no | native_runtime | extended |
| `coze_browser_cli` | deep_integration.native_runtime | no | native_runtime | extended |
| `coze_browser_runtime_catalog` | deep_integration.native_runtime | no | native_runtime | extended |
| `coze_browser_runtime_doc` | deep_integration.native_runtime | no | native_runtime | extended |
| `coze_browser_runtime_status` | deep_integration.native_runtime | no | native_runtime | extended |
| `trae_ctxfs_exec` | deep_integration.native_runtime | no | native_runtime | extended |
| `trae_runtime_catalog` | deep_integration.native_runtime | no | native_runtime | extended |
| `trae_runtime_status` | deep_integration.native_runtime | no | native_runtime | extended |
| `zcode_cua_runtime_catalog` | deep_integration.native_runtime | no | native_runtime | extended |
| `zcode_cua_runtime_status` | deep_integration.native_runtime | no | native_runtime | extended |
| `gitignore_generate` | deep_integration.gitignore_templates | no | gitignore_templates | extended |
| `gitignore_template_list` | deep_integration.gitignore_templates | no | gitignore_templates | extended |
| `gitignore_template_read` | deep_integration.gitignore_templates | no | gitignore_templates | extended |
| `codearts_mcp_market_catalog` | deep_integration.codearts_mcp_market | no | codearts_mcp_market | extended |
| `codearts_mcp_market_query` | deep_integration.codearts_mcp_market | no | codearts_mcp_market | extended |
| `codearts_mcp_settings_read` | deep_integration.codearts_mcp_market | no | codearts_mcp_market | extended |
| `codearts_mcp_settings_status` | deep_integration.codearts_mcp_market | no | codearts_mcp_market | extended |
| `codearts_mcp_settings_write` | deep_integration.codearts_mcp_market | no | codearts_mcp_market | extended |
| `coze_browser_aria_catalog` | deep_integration.coze_browser_protocol | no | coze_browser_protocol | extended |
| `coze_browser_protocol_catalog` | deep_integration.coze_browser_protocol | no | coze_browser_protocol | extended |
| `coze_browser_recorder_catalog` | deep_integration.coze_browser_protocol | no | coze_browser_protocol | extended |
| `coze_browser_runtime_version` | deep_integration.coze_browser_protocol | no | coze_browser_protocol | extended |
| `coze_connect_agent_catalog` | deep_integration.coze_device_protocol | no | coze_device_protocol | extended |
| `coze_device_protocol_catalog` | deep_integration.coze_device_protocol | no | coze_device_protocol | extended |
| `coze_tree_sitter_status` | deep_integration.coze_device_protocol | no | coze_device_protocol | extended |
| `zcode_model_catalog` | deep_integration.zcode_model_catalog | no | zcode_model_catalog | extended |
| `zcode_model_query` | deep_integration.zcode_model_catalog | no | zcode_model_catalog | extended |
| `zcode_model_summary` | deep_integration.zcode_model_catalog | no | zcode_model_catalog | extended |
| `trae_sandbox_cli` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `trae_sandbox_config` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `trae_sandbox_environment_check` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `trae_sandbox_exec` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `trae_sandbox_install_dependency` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `trae_sandbox_status` | deep_integration.trae_sandbox | no | trae_sandbox | extended |
| `git_ai_checkpoint` | deep_integration.trae_git_ai | no | trae_git_ai | extended |
| `git_ai_cli` | deep_integration.trae_git_ai | no | trae_git_ai | extended |
| `git_ai_control_socket_catalog` | deep_integration.trae_git_ai | no | trae_git_ai | extended |
| `git_ai_daemon` | deep_integration.trae_git_ai | no | trae_git_ai | extended |
| `git_ai_status` | deep_integration.trae_git_ai | no | trae_git_ai | extended |
| `settings_sync_agent` | deep_integration.zcode_settings_sync | no | zcode_settings_sync | extended |
| `settings_sync_catalog` | deep_integration.zcode_settings_sync | no | zcode_settings_sync | extended |
| `settings_sync_detect` | deep_integration.zcode_settings_sync | no | zcode_settings_sync | extended |
| `zcode_emulator_catalog` | deep_integration.zcode_emulator_catalog | no | zcode_emulator_catalog | extended |
| `zcode_emulator_query` | deep_integration.zcode_emulator_catalog | no | zcode_emulator_catalog | extended |
| `trae_integrations_catalog` | deep_integration.trae_integrations | no | trae_integrations | extended |
| `trae_integrations_endpoints` | deep_integration.trae_integrations | no | trae_integrations | extended |
| `trae_browser_bridge_auth_catalog` | deep_integration.trae_browser_bridge | no | trae_browser_bridge | extended |
| `trae_browser_bridge_probe` | deep_integration.trae_browser_bridge | no | trae_browser_bridge | extended |
| `trae_browser_bridge_status` | deep_integration.trae_browser_bridge | no | trae_browser_bridge | extended |
| `trae_im_bridge_catalog` | deep_integration.trae_im_bridge | no | trae_im_bridge | extended |
| `trae_im_bridge_endpoints` | deep_integration.trae_im_bridge | no | trae_im_bridge | extended |
| `zcode_sites_api_catalog` | deep_integration.zcode_sites | no | zcode_sites | extended |
| `zcode_sites_cli_catalog` | deep_integration.zcode_sites | no | zcode_sites | extended |
| `zcode_sites_status` | deep_integration.zcode_sites | no | zcode_sites | extended |
| `zcode_cli_catalog` | deep_integration.zcode_cli_ext | no | zcode_cli_ext | extended |
| `zcode_cli_invoke` | deep_integration.zcode_cli_ext | no | zcode_cli_ext | extended |
| `zcode_cli_subcommands` | deep_integration.zcode_cli_ext | no | zcode_cli_ext | extended |
| `prompt_format_catalog` | deep_integration.prompt_formats | no | prompt_formats | extended |
| `prompt_format_classify` | deep_integration.prompt_formats | no | prompt_formats | extended |
| `prompt_format_fold_regions` | deep_integration.prompt_formats | no | prompt_formats | extended |
| `codearts_auth_catalog` | deep_integration.codearts_auth | no | codearts_auth | extended |
| `codearts_auth_decode_profile` | deep_integration.codearts_auth | no | codearts_auth | extended |
| `codearts_auth_refresh_plan` | deep_integration.codearts_auth | no | codearts_auth | extended |
| `codearts_auth_token_url` | deep_integration.codearts_auth | no | codearts_auth | extended |
| `codearts_billing_catalog` | deep_integration.codearts_billing | no | codearts_billing | extended |
| `codearts_billing_endpoint` | deep_integration.codearts_billing | no | codearts_billing | extended |
| `codearts_billing_order_payload` | deep_integration.codearts_billing | no | codearts_billing | extended |
| `codearts_billing_plan_url` | deep_integration.codearts_billing | no | codearts_billing | extended |
| `gitstash_apply_file` | deep_integration.gitstash | no | gitstash | extended |
| `gitstash_catalog` | deep_integration.gitstash | no | gitstash | extended |
| `gitstash_list` | deep_integration.gitstash | no | gitstash | extended |
| `gitstash_op` | deep_integration.gitstash | no | gitstash | extended |
| `gitstash_restore_file` | deep_integration.gitstash | no | gitstash | extended |
| `reach_doctor` | tools.reach | yes | web | extended |
| `reach_fetch` | tools.reach | yes | web | extended |
| `video_generate` | tools.video_gen | no | media | extended |
| `video_render` | tools.video_render | no | media | extended |
| `video_watch` | tools.video_watch | yes | media | extended |
| `zcode_browser_use_catalog` | deep_integration.zcode_browser_use | no | zcode_browser_use | extended |
| `zcode_browser_use_recording` | deep_integration.zcode_browser_use | no | zcode_browser_use | extended |
| `zcode_browser_use_rpc` | deep_integration.zcode_browser_use | no | zcode_browser_use | extended |
| `zcode_browser_use_validate` | deep_integration.zcode_browser_use | no | zcode_browser_use | extended |
| `zcode_host_offpeak_machine` | deep_integration.zcode_host_rpc | no | zcode_host_rpc | extended |
| `zcode_host_rpc_catalog` | deep_integration.zcode_host_rpc | no | zcode_host_rpc | extended |
| `zcode_host_rpc_method` | deep_integration.zcode_host_rpc | no | zcode_host_rpc | extended |
| `zcode_host_rpc_validate` | deep_integration.zcode_host_rpc | no | zcode_host_rpc | extended |
| `coze_plugin_drive_catalog` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_delete` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_list` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_mkdir` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_read` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_rename` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_resolve` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_search` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `plugin_drive_write` | deep_integration.coze_plugin_drive | no | coze_plugin_drive | extended |
| `trae_computer_use_batch` | deep_integration.trae_computer_use | no | trae_computer_use | extended |
| `trae_computer_use_catalog` | deep_integration.trae_computer_use | no | trae_computer_use | extended |
| `trae_computer_use_grounding` | deep_integration.trae_computer_use | no | trae_computer_use | extended |
| `trae_computer_use_safety` | deep_integration.trae_computer_use | no | trae_computer_use | extended |
| `trae_computer_use_tool` | deep_integration.trae_computer_use | no | trae_computer_use | extended |
| `zcode_gen_ui_render` | deep_integration.zcode_gen_ui | no | zcode_gen_ui | extended |
| `zcode_gen_ui_surface` | deep_integration.zcode_gen_ui | no | zcode_gen_ui | extended |
| `zcode_gen_ui_vendor` | deep_integration.zcode_gen_ui | no | zcode_gen_ui | extended |
| `trae_skill_hash_dir` | deep_integration.trae_skill_materialize | no | trae_skill_materialize | extended |
| `trae_skill_install` | deep_integration.trae_skill_materialize | no | trae_skill_materialize | extended |
| `trae_skill_materialize_catalog` | deep_integration.trae_skill_materialize | no | trae_skill_materialize | extended |
| `trae_skill_validate_name` | deep_integration.trae_skill_materialize | no | trae_skill_materialize | extended |
| `trae_skill_validate_source` | deep_integration.trae_skill_materialize | no | trae_skill_materialize | extended |

## 激活失败 / 需要额外服务的插件 (接线缺口)

(无 —— 全部内置工具插件在最小内核上激活成功。)

## 口径说明

- 本表只回答「Agent 工具面接了什么」; CLI 子命令面 (`tuan ...`) 是另一套
  入口, 二者不一一对应。历史上 `create_artifact` / `send_message` /
  `subagent` / `workflow` / `cron` / `gh` / `ecosystem` / `audit` /
  `dispatch` 等只有 CLI 命令、未接 Agent 工具面, 0.4.5 起已补齐接线
  (见 `tuan_cli/tools/__init__.py` 内注释)。
- 「激活失败」多数表示该插件需要额外服务 (如 memory/skill 的引擎服务),
  在完整内核里是否可用以运行时为准; 本表给出的是**最小内核**下的接线事实。
