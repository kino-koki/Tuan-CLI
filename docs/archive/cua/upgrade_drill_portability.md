# v50: CI 显示栈自洽 + 真机演练环境无关
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 起点：v49 的 25 步 CI 在第 23 步假红

清空显示栈后跑 `bash scripts/cua_ci.sh`，`ensure_display` 自起的是**裸 Xvfb**
（无 xfwm4）。第 23 步 Web 后台 CUA 演练报：

```
decorations_excluded=0  numbered_items=5
button_numbered=False   restorative.closed=False
nodes "5→5"  detail 仍是上一次 window_click 的残留
```

根因有两层，都不是产品代码回归，但会让 CI 说谎：

1. **CI 显示栈不自洽**：`scripts/cua_gui_boot.sh`（Linux GUI 接线）明确是
   `Xvfb + xfwm4 + 可选 VNC`，而 CI 的 `ensure_display` 只起 Xvfb。带 WM 时
   才有的 20 个装饰窗口、按钮的装饰偏移坐标，在裸 Xvfb 下都不成立。
2. **演练脚本环境耦合 + 证据伪造**：`btn` 用硬编码 `(328,355)` 找按钮；
   无 WM 时真实按钮在 `(324,327)`，找不到就不发 restorative 动作，却把
   `status()['job']` 里**上一次 window_click 的残留**填进 `restorative` 字段，
   还断言 `decorations_excluded > 0`。结果既假红，也把旧证据当新证据。

## 1. CI 自起显示栈带 WM

`scripts/cua_ci.sh` 的 `ensure_display` 在自起 Xvfb 成功后：

- 若 `xfwm4` 可用，`DISPLAY=$d xfwm4 --display $d --replace` 起窗口管理器，
  记录 `CUA_WM_PID`；
- `trap` 同时回收 WM 与 Xvfb；
- 日志打印 `wm=<pid|none>`，姿态可核验。

复用已有可达显示时不干预（不杀用户已有的桌面）。

## 2. 演练动态定位按钮 + 诚实 skipped

`scripts/cua_web_pointer_drill.py`：

- 用 `desktop_eval._window_id("xmessage", ids)` + `_button_center(ids, win)`
  按 `parent` 链定位真实按钮，再回 `observe()` 的编号视图找对应项；
  报告 `button_center` 实测值。
- 不再硬编码任何坐标；`decorations_excluded` 仅作报告字段（`>= 0`），
  有 WM 时 20、无 WM 时 0 都合法。
- 定位不到按钮时明确 `skipped=True` + 原因并直接返回，**不**伪造
  restorative 证据；CI 第 23 步对 skipped 有放行逻辑。

两种环境实测：
- Xvfb+xfwm4：按钮 (328,355)、装饰排除 20、xmessage 真关闭 25→5 节点、
  指针精确还原；
- 裸 Xvfb：按钮 (324,327)、装饰排除 0、xmessage 真关闭 5→0 节点、
  指针精确还原。

即演练现在**环境无关**，且两种形态都验证到真副作用。

## 3. 防再犯

- `scripts/cua_drill_portability_check.py`（8 项静态哨兵）：CI 自起带 WM、
  trap 回收 WM、`cua_gui_boot.sh` 有 WM/XTEST、演练用 `_button_center`、
  无硬编码坐标、有诚实 skipped 分支、报告 button_center、
  装饰排除只作报告。
- `scripts/cua_ci.sh` 25→26 步，第 26 步跑该门禁。
- `tests/test_cua_drill_portability.py` 8 项回归：显示栈标记、演练
  可移植性、门禁自跑、两种窗口树形态下 `_button_center` 都定位到真按钮
  （含带 WM 装饰角诱饵）、契约 1.18 与能力键。
- 契约 `cua-api-1.17 → 1.18`，新增 `ci_display_wm`、
  `drill_dynamic_button` 能力键（60→62），登记 1.18 基线；
  README 生成数字块由真值重算（test_files 58、CI steps 26）。

## 4. 验收

- `bash scripts/cua_ci.sh` 26/26 全通 `CUA_CI_OK`（1319 单测 + 15 真机）。
- `scripts/cua_web_pointer_drill.py` 在 Xvfb+xfwm4 与裸 Xvfb 两种显示栈
  下均 `ok=true`、`pointer_unchanged=true`、`restorative.closed=true`、
  `image_to_model=false`。
- `scripts/cli_surface_check.py` 15 项全 true、
  `scripts/cua_drill_portability_check.py` 8 项全 true、
  `scripts/api_contract.py --check` 绿、`readme_cua_numbers --check` 绿、
  `pytest tests/test_internet_gate.py tests/test_api_contract*.py` 72 passed。

## 诚实边界

- v49 的「全仓 pytest 全量没跑完」仍成立：本轮验收的是定向关键回归 +
  26 步 CUA CI，不是 679 个文件的完整一轮。
- 模型侧三项能力仍 `false`；对标全部 `comparable=False`；Xvfb 无 AT-SPI；
  workflow 文件仍受 token 缺 `workflow` scope 限制。
