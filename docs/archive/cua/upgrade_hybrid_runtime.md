# CUA 升级层 v6 · 混合版本：按所选模型自动适配
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

> 给模型丢一张图，问「这是什么」；**只有说出来的完全符合这张图的所有特征**
> （越简单越好：纯白背景上一个蓝色方形），才开启 GPT 那种图像/视频 token
> 路线；反之使用纯文本。v6 把这条规则做成可复现、可审计、fail-closed 的
> 一等公民，并真的改 agent 接线，不是贴标签。
>
> 变更记录：初版曾用白底红圆，因易被联想到日本国旗，改为**白底蓝色方形**；
> 判定特征由 `red / circle` 同步改为 `blue / square`，全部测试与证据重跑。
> 选用蓝色方形是为了保持校准图中性、避开任何国旗/符号联想。

## 一、判定契约（严格按需求）

1. **校准图**：PIL 真实绘制 320×240 PNG，纯白 (255,255,255) 背景，
   中心一个蓝色 (30,90,220) 方形，边长 120。真实像素校验：四角纯白、
   中心蓝、白色像素 >78%，整图 805 字节——确实「越简单越好」。
2. **提问**：`这是什么？请描述图中形状、颜色和背景颜色。`
   通过 OpenAI 兼容 `/chat/completions` 把图以 `image_url` data URL 发出。
3. **完全符合所有特征**才可开视觉：三个必需特征
   `blue` / `square` / `white_background` 必须**全部命中**（中英文均可），
   且**不得出现矛盾信号**（红/绿/黄/黑方、圆形/三角/椭圆、非白底、
   「我看不到图片」、端点报不支持图像）。英文词带 `\b` 边界，
   避免 `background` 里的 `round` 被误判成圆形。漏一个特征也算失败。
4. **fail-closed**：端点未配置、超时、异常、回复为空或不可解析 → 一律
   `text_only`，并写 `diag` 留痕。
5. **缓存**：按 `(endpoint, model)` 缓存结果，可 `force` 强制重探；
   可配置关闭缓存。

判定是可解释的：`judge()` 返回 `matched / missing / contradictions` 三元组，
决策原因如 `all_features_matched` 或
`contradictory_or_incomplete: missing=... contradictions=...`。

## 二、两条路线真的不同

| | vision（GPT 那种） | text_only（纯文本） |
|---|---|---|
| 触发 | 校准图全部特征命中 | 漏特征/矛盾/不可用/超时 |
| `decision_model_receives_image` | True | False |
| `coordinate_source` | `model_vision` | `structured_tree` |
| `harness_vision_provider` | `openai_compatible_vision` | None |
| 视觉兜底 backend | 接上 | **摘掉**（`runtime.vision.backend=None`） |
| 视频 token 管线 | 真实送载荷 | `TextOnlyVideoGuard` 丢弃帧、明确拒绝 |
| 观察源 | 结构化 + 视觉 | AX/DOM/OCR 文本 / 元素 ID |
| 人工覆盖 | `--adaptive vision` | `--adaptive text_only` |

`apply()` 会**真实改接线**：text_only 摘视觉 backend、给 `video_pipeline`
套护栏、设 `text_only_enforced`；切回 vision 会恢复。护栏 `run()` 不偷偷
丢图也不假装成功，返回 `blocked=True / frames_discarded=N / hint=...`。

## 三、双模型端到端证明（`adaptive_smoke.py`）

本地起两个**真实 HTTP 端点**（不同端口，同一进程内），两个 cfg 都配置
了视觉后端，差异只能来自自动适配：
- 端点 A 回答「这是纯白色背景上的一个蓝色方形。」→ `vision`
- 端点 B 回答「我看不到图片，只能处理文字…」→ `text_only`

结果 `routes_differ=True`：
- A：image=True、guard=False、vision_backend 接上、视频管线跑出 3 个 token
- B：image=False、guard=True、vision_backend 被摘、3 帧被护栏丢弃、
  `allows_image_to_model=False`
- 两端点都确实收到了 `image_url` 校准图（不是空跑）

真机（Xvfb :99）另外验证：`text_only` 路线用真实 X11 控件树 +
ScriptedPlanner + XTest，**真实关掉窗口**（节点 5→0、executed=1），
且整条链路 `image_to_model=False`。即「模型没视觉，纯文本路线也能真做事」。

## 四、新增可观测字段（调研报告建议的四个 + 模式字段）

`adaptive_mode`、`vision_capability_probe`、`vision_probe_passed`、
`harness_vision_provider`、`decision_model_receives_image`、
`coordinate_source`、`structured_observation_source`。

未做探测时 `build_agent()` 给出 **fail-closed 默认口径**
（`text_only` / image=False / structured_tree），由 `apply()` 覆盖。
`model_native_video`、`model_native_audio`、`internal_activation_access`
继续作为模型能力事实保持 false，不被适配结果伪装。

## 五、接线与验证总账

| 项目 | v5 | v6 |
|---|---|---|
| 模块 | 40 | **43**（+`vision_capability`、`adaptive`、`adaptive_smoke`） |
| 单元 | 255 | **298**（+43 v6） |
| 真机 | 12 | **15**（+3 混合版本） |
| MCP 工具 | 20 | **23**（+`cua_vision_probe`、`cua_adaptive`、`cua_adaptive_smoke`） |
| ACP 方法 | 13 | **16** |
| CLI 开关 | 21 | **21**（`--vision-probe`、`--adaptive [mode]`、`--adaptive-smoke` 并入） |
| 门禁 | 40 文件 0/0 | **43 文件 0/0** |
| 契约 | cua-api-1.0 | 同步新工具/方法/开关/caps 键，verify 全项 ok |
| CI | 255 单元 | 298 单元 + 15 真机 + 双模型自适应冒烟 |

## 六、诚实边界

- 探针判的是**所选模型此刻能否看图并说全三个特征**，不是永久能力证书；
  模型/端点/版本变化要重探（缓存可关、支持 `force`）。
- 极简校准图**有意只测最基本的视觉解析**：通过它不等于模型能处理
  canvas、动效、瞬时菜单、运动目标或跨帧视频理解；这只决定「是否允许
  图像进入决策模型」这一路由开关。
- `vision` 模式仍不等于 Skydive 的连续视频闭环；本层只保证载荷、协议
  与视频 token 管线就绪，`model_native_video` 保持 false。
- `text_only` 模式的覆盖面取决于可结构化程度（AX/DOM/OCR 文本 / 元素 ID），
  与前述深度调研结论一致：标准表单、终端、文件、IDE、设置可达，
  任意像素 UI 不可替代。
- 显式 `vision` 覆盖会跳过探针（留 `forced_vision_override` 证据），
  用于用户明确知道模型能看图的场景；不建议默认开启。
- Xvfb 无 WM/AT-SPI（用 X11 原生控件树）；桌面评测为自建任务集，
  非 OSWorld 官方；上游 0.5.x 版本策略不变。
