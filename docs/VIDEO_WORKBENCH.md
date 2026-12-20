# 自研原生视频工作台（video workbench）

> 真值入口：`tuan video status --json`、`python scripts/check_video_workbench.py --check`。
> 本文只描述架构与边界，所有数字由现场真值生成，不手写百分比。

## 定位：不是 ComfyUI 套壳

`mediaengine/` 是项目自研的媒体引擎，`video_workbench.py` 是它的**原生视频工作台**编排层：

- **不启动** ComfyUI 进程、**不监听** 8188、**不转发** `/prompt`、**不 import** 任何外部节点引擎；
- 视频链每一步都是自研 `NodeInstance` + `NodeInstance.link` 组成的 DAG，由 `MediaEngine.submit()` 在**本进程内**真执行；
- 产物是真落盘文件：APNG-as-GIF、PNG 序列清单、真 AVI (RGB DIB)、真 Y4M (I420) 与容器清单；
- 工作台模块不引入 `subprocess` / `socket` / `http` / `urllib` / `requests` / `comfy` 类依赖（门禁用 AST 扫描 import 实检）。

## 六个能力面 × 27 项

对齐 ComfyUI v0.44–v0.48 架构面里视频工作流的分区，每项在 `VIDEO_FACES` 里给出**可核验的实现位置**：

| 面 | 覆盖 | 代表实现 |
|---|---|---|
| generate | 空视频潜空间 / 视频采样 / 文本条件 / sigma 调度 / 模型管理 | `nodes.py`、`diffusion.py`、`engine.py` |
| transform | trim / concat / speed / reverse / pingpong / fps / load | `nodes.py` 视频节点族 |
| enhance | 帧插值 / 去闪烁 / 放大 / 分块解码 / HDR 元数据 | `nodes_ext.py`、`hdr.py` |
| output | create/save/gif / AVI+Y4M / 双流 mux / 容器校验 | `container.py` |
| orchestration | DAG 校验 / 节点缓存 / 并发 / 中断 / 事件 / diff / 算子图 | `graph.py`、`engine.py`、`ops.py` |
| interop | 9 模板 / 自研离线画布 / Web 桥接 / API 端点 / CLI | `templates.py`、`canvas.py`、`web_bridge.py`、`api.py`、`cli/cmd_video.py` |

## 声明式编辑链

`EditSpec` 的每个字段都真实参与输出（改 seed / cfg / steps 产物 sha256 就变），字段非法或超出后端上限直接 `ValueError`，不是静默裁剪。

```
clip_text_encode → checkpoint_loader_simple → empty_video_latent → video_sampler
  → frame_interpolate → video_deflicker → [create_video → video_pingpong]
  → [video_speed] → video_gif / save_video / video_container_save
```

`run_edit_chain()` 真提交、真等待、真核验：返回事件序列、执行/缓存节点数、资产清单，并由 `verify_assets()` 现场重算 sha256、真解析 AVI/Y4M 头、比对容器清单里的哈希。缺文件、哈希漂移、坏容器一律判红。

## CLI 一等入口

```
tuan video status [--json]          # 工作台真值汇总
tuan video faces [--json]           # 六能力面 × 实现位置
tuan video nodes|templates          # 节点目录 / 内建模板
tuan video run [--spec F.json] [--snapshot]   # 真建图 → 真执行 → 真核验
tuan video undo [--n N] [--force]             # 后悔药还原视频工作台产物
tuan video validate WF.json         # 提交期 node_errors
tuan video diff A.json B.json       # 工作流 diff
tuan video canvas --output PATH     # 导出离线可编辑画布
tuan video queue|history            # 队列 / 历史
```

命令经 `_command_registry_static.py` 静态注册（由 `scripts/gen_command_registry.py --emit` 从源码 AST 生成，`--check` 防漂移），与其它命令同口径。

## 与后悔药联动（产物也能吃后悔药）

`--snapshot` 把视频工作台接进自研 `core/regret.py`：执行前对产物目录拍前像
（限定 `paths`，不遍历整个工作区），执行后把本次新落盘的产物逐文件登记为
「命令前不存在」，再提交成一条 `provenance=video_workbench` 的线性链记录；
`tuan video undo` 按来源隔离撤销，漂移检测默认 fail-closed，不误撤别的命令。

真跑 A/B：空目录下一次编辑链落 19 个文件 → undo 全部删除；已有 19 个旧产物时
再跑一次 → undo 回到旧文件集且内容哈希全同。产物目录越出纳管根直接报
`snapshot_error`，不假成功。

诚实边界：能还原的是本机文件系统副作用；与后悔药一致，外部副作用只能补偿，
文件系统一致 ≠ 系统一致。

## 门禁与验证

`scripts/check_video_workbench.py --check` 四组判据：wiring（注册表/parser/分片/AST 无外部依赖）、faces（27 项 proof 文件真实存在、六面齐全）、truth（能力矩阵现场统计、slot 如实登记、无桥接无外部进程）、runtime（两个不同 seed 真跑链、资产 sha256 随参数变化、容器头解析 ≥2、`execution_success` 事件）、snapshot（真跑 → 真拍前像 → 真原子还原，产物归零）。测试里的变异用例把 proof 改成不存在或删掉一面，门禁必须判红。

## 诚实边界

- 帧内容由自研确定性像素/数学算子生成；采样层是**真实数值迭代**（Karras/normal/exponential sigma、CFG、seed 可复现），但分数函数不是训练好的 UNet，不宣称等价扩散画质。
- AVI/Y4M 是**未压缩帧容器**；10-bit HEVC/HLG 压缩流、真实 GPU 显存调度、UNet/CLIP/VAE 规模权重推理在 `capability_matrix()` 里如实登记为 `slot`，未注册后端时 fail-closed，不靠改字符串刷成 `aligned`。
- 社区节点包、商业模型权重与云生态资产属 `external`，不在自研范围。
- Web 层是把 cfData 画布形状**转换成自研引擎 prompt**，不是 ComfyUI 协议桥接；画布是自研单文件 HTML。
