# v46: 完整 22 步 CI 收口 + 带窗口管理器的真机评测真修
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 起点：把「之前说全通」改成「这次真的跑完」

此前多轮汇报里的「CI 全通」是较早版本的结论；v43–v45 期间新增了端点、
契约、菜单与多语言文件，却没有再跑完整 `scripts/cua_ci.sh`。本轮完整跑，
直接暴露 **11 项单测失败 + 2 项真机失败**（后又在第 8 步发现 4/4 评测红）。
全部按「补真实能力 / 修真实缺陷」处理，没有删除或弱化断言来换绿。

## 1. 11 项单测失败的根因与修复

| 失败 | 根因 | 修复 |
|---|---|---|
| `test_cua_readme_contract` 6 项 | README 生成数字块停留在 `test_files=30`、contract 1.14、flags 41；真值 55 / 1.15 / 42。MCP/ACP/CLI 三通道的 `cua_readme_check` 也因此返回 `ok=false` | `scripts/readme_cua_numbers.py --write` 由真值重算；`--check` / `--readme-check` 恢复绿 |
| `test_cua_v40_menu.test_i18n_all_locales` | 10 个语言包里只有 5 个有 22 个 `menu.*` 键；`zh_CN`/`zh_TW`/`ko`/`pt_BR`/`ru` 全缺 | 补齐 5 个语言包，键集与既有 5 个一致（简体中文为默认语言，含「模型与供应商」「安全与回滚」「Tuan 独有」） |
| `test_cua_v40_menu.test_render_has_modules_and_badge` | 默认语言 zh-CN 缺键 → `t()` 回退英文 | 上一条补齐后自然恢复中文渲染 |
| `test_cua_v41` 2 项 `--menu` | v40 起就欠着「CLI 入口 --menu 也还没挂」，v41 却写了回归测试 | 给 `cua.cli` 挂 `--menu [render\|table\|json\|check]`：render/table 输出文本，json/check 输出可解析 JSON 且 check 非 0 退出码表示失败；放在构建 agent 之前，纯数据纯函数 |
| `test_cua_v24.test_ci_13_steps` | 写死 `[13/13]`，CI 已 22 步 | 改结构性断言：步号连续、分母统一、不少于历史 13 步 |

契约随 `--menu` 升 **`cua-api-1.15`**：`CLI_FLAGS` 41→42，
`COMPATIBILITY_BASELINES` 登记 1.15（43/36/42/56），`verify_history()` 仍绿。

## 2. 真机评测：窗口管理器装饰导致的连锁误判

CI 第 4 步 `test_09_desktop_eval` 与 `test_14_text_only_route_real_desktop_action`
红（25→25 节点、0/4）；第 8 步 `--text-only-eval` 也红（`ref='#10'`、
`state_not_changed`）。手动复现 + `xwininfo -root -tree` 定位到同一根因：

带 xfwm4 时，WM 会给 xmessage 建 **310x174 的 frame 与一堆装饰子窗口**，
其中 16x16 的装饰角窗口（如 `(594,358)`）恰好落在 client 窗口
`(305,229,300,140)` 的「底部 70%」区域，且 y 比真实按钮
`(310,347,36,17)` 更大。

- `desktop_eval._button_center` 用 `max(cand, key=y)` 选到装饰角 → 真实注入点击落空 →
  桌面评测 0/4、纯文本路线真副作用不生效。
- `text_only_eval._one` 再用「30px 阈值内**第一个**节点」找编号，装饰角
  `(308,366)` 编号 `#10` 排在真实按钮 `#23` 前面 → `#10` 点空。

**结构性修复**（不是调阈值糊过去）：
1. `platform_backends.X11NativeTree.tree()` 输出新增 `parent` 字段（父窗口 id），
   让扁平的 X11 原生树能判别归属；下游只读 `name/box/center/id` 的调用方不受影响。
2. `_button_center` 沿 `parent` 链把候选限定为 **client 窗口的子孙**，
   WM frame 的装饰窗口父是 frame，自然被排除；无 parent 的历史数据仍按几何兜底。
3. `_one` 改为取**距离最近**的编号节点（按钮中心与原生树节点同源，正常 0px
   精确命中），保留 30px 兜底。

实测：桌面评测 `4/4, success_rate=1.0`（25→5、26→5、45→25 节点）；
`--text-only-eval` `4/4, ref='#23', image_to_model=false`；
15 项真机测试全过。`parent` 字段也让 Web 后台 CUA 的控件树归属信息更完整。

## 3. 验收总账

- **`bash scripts/cua_ci.sh` EXIT=0，22/22 步全通，`CUA_CI_OK`**
  （1288 单测 OK/skipped=21；15 真机 OK；热切换/预算/缓存/账本/语音/对标/
  并行/跨帧/效果/结构/适配演练全部通过）。
- `python3 scripts/api_contract.py --check`：未变 716 / 新增 0，绿（Web API 冻结面未动）。
- `python3 -m cua.cli --readme-check`：7 项检查全 true。
- `python3 -m cua.structure_check`：71 模块、0 未注册、0 环、0 反向依赖。
- `python3 -m pytest tests/test_api_contract.py tests/test_api_contract_expanded.py`：48 passed。
- web 与桥接回归 22 OK（含新增的 `/api/cua/timeline`、401 鉴权、契约登记断言）。
- 演练写出的动态端口/证据 json 已恢复，不把副产物提交进仓库。

## 诚实边界

- Xvfb 仍是无 auth 的真实 X11 协议栈，带 xfwm4 WM；`window_click` 是
  XSendEvent 窗口级事件，不代表 AT-SPI 元素级无障碍点击。
- 模型侧三项能力（`model_native_video` / `model_native_audio` /
  `internal_activation_access`）仍为 `false`；对标全部 `comparable=False`。
- `.github/workflows/cua-ci.yml` 仍受 token 缺 `workflow` scope 限制，
  以 `scripts/cua_ci.sh` 为等效入口；本轮验收即在该入口完成。
