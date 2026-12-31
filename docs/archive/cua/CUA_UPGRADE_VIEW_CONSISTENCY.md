# CUA 升级层 v19–v21 完善记录

## 本轮修的两个真缺陷

**① 编号视图会被构造两次，可能静默点错目标。**
`augment_prompt` 用 `refresh(obs)` 返回的视图渲染 prompt，`wrap_stream`
又 `refresh(obs)` 一次并让 `TextLocator` 用第二份视图解析 `#2`。若两次观测间
控件树变化（真实桌面常发生），prompt 里的 `[2]` 与解析器里的 `[2]` 是不同
元素——不会报错，只会点错。现控制器持有唯一 `_view`，`refresh` 只构造一次并
直接赋给 `locator.observation`；同一 ctx 不重复刷新；`TextualObservation`
新增 `signature()` 指纹，测试可机器比对两份快照一致。

**② 热切换全清全局缓存，污染其他 agent。**
两级缓存按 `(endpoint, model)` 索引，本是多 agent 宿主的正确设计；但
`switch()` 用 `CACHE.clear()`，切一个模型把同进程所有其他模型的探测结论一起
抹掉，造成无谓重复送图（校准图本身也是图像调用）。新增 `invalidate(key)` /
`keys()`，按 `run_stable_probe` 与 `VisionCapabilityProbe` 完全一致的 key
口径精准失效新旧两个 key；`SwitchResult.cache_invalidated` 给出 keys、
命中数与 `global_cleared=false` 证据。

## 新增能力

| 模块 | 作用 |
|---|---|
| `blocked_alternatives.py` | 能力级阻断的安全替代：结构化编号项 / 模型升级开关 / 预算耗尽说明 / 任务拆分 |
| 坐标边界校验 | 负坐标、超出观测尺寸、无几何时 16384 上限、provider 回复坐标，越界不出 click |
| `cache_coexistence_drill.py` | 两端点两套 key 验证切换隔离、零新增调用、仍走视觉路线 |

`blocked_visual` 审计事件现在带完整 `alternatives`，controller report 与
`hybrid_audit` 可查。替代方案只给建议、不放行、不改变判定，对齐上游
「阻断时给 command-aware safe alternatives」的既有设计。

## CI 健壮性
`scripts/cua_ci.sh` 新增 `ensure_display()`：显式 DISPLAY 不可达时自起
Xvfb（:98/:99/:97 逐个探测），退出时清理；不靠"环境变量存在"冒充可用显示。
这一步修掉了此前反复出现的「Xvfb 被回收后真机步骤全红」。

## 验收
契约 `cua-api-1.9`：32 工具 / 25 方法 / 30 开关 / 44 能力键，历史基线只增不删。
55 模块、558 单测 + 15 真机、静态门禁 0/0、12 步 CI 全通；
实测 CI 在 `DISPLAY=:98` 不可达时自起 Xvfb 后完整跑完。

## 口径不变
模型侧三项仍 false；真机为无 auth Xvfb 的真实 X11 协议栈；
`.github/workflows/cua-ci.yml` 仍受 workflow scope 限制，由 CI 脚本等效落地。
