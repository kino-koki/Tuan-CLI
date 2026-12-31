# CUA 升级层 v7–v9 完善记录
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## v7 探针稳定性防抖
- 新增 `probe_stability.py`：连续 N 轮（默认 2，可配 `vision_probe_rounds`）严格命中校准图全部特征才升级 vision；任一轮失败立即归零并回 text_only。
- 降级原因显式分类：no_endpoint / request_failed / unsupported_image / vision_error / contradiction / incomplete_features / flaky。
- 成功结论长 TTL 缓存，失败结论短 TTL，给端点恢复机会；`force` 可重探。
- 修复端点「does not support image input」反向语序不被识别的真实缺陷。

## v8 纯文本编号观测
- 新增 `text_observation.py`：AX/DOM/OCR 结构化项编号成纯文本清单（`[2] TreeTarget (window) @ (550, 320)`），文本模型输出编号或名称，由本层解析回坐标，全程 `image_to_model=False`。
- 观测充分性门控：无结构化项 / 目标不在观测内 / 命中项无几何 → `insufficient_observation`，拒绝出点击命令，不让模型猜坐标。
- `adaptive.apply` 在 text_only 模式真实挂接 `TextLocator`，从 `perception.ax_provider` 取结构化项，不触发截屏。

## v9 运行时分级与预算
- 新增 `runtime_policy.py`：结构类任务即使 vision 模式仍走 router 固定意图短路；视觉必需类（canvas/动效/瞬时菜单/拖拽/颜色）在 text_only 明确 `cannot_perform`；图像调用与探测耗时有预算，耗尽自动降级并留痕。
- 修复中文短语后 `\b` 失效导致的「复制到剪贴板」无法短路，以及「这个文档」被宽泛提示词误判为视觉必需。
- CLI `--runtime-policy`、MCP `cua_runtime_policy`、ACP `runtime/policy` 同步；契约升至 `cua-api-1.3`。
- `scripts/cua_ci.sh` 为 CI 等价入口（门禁/契约/单测/真机/评测/双模型适配），不依赖 workflow scope。

## 口径
- 校准图仍是纯白底 + 一个蓝色方形，判定特征不变（blue / square / white_background）。
- 模型侧 `model_native_video`、`model_native_audio`、`internal_activation_access` 仍为 false，属外部依赖。
- 真机验证在无 auth 的 Xvfb（真实 X11 协议栈 + XTest）上完成，非物理桌面。
