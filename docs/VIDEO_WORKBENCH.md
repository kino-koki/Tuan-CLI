# 自研原生视频工作台（video workbench）

> 真值入口：`tuan video status --json`、`python scripts/check_video_workbench.py --check`。
> 本文只描述架构与边界，所有数字由现场真值生成，不手写百分比。

## 定位：不是 ComfyUI 套壳

`mediaengine/` 是项目自研的媒体引擎，`video_workbench.py` 是它的**原生视频工作台**编排层：

- **不启动** ComfyUI 进程、**不监听** 8188、**不转发** `/prompt`、**不 import** 任何外部节点引擎；
- 视频链每一步都是自研 `NodeInstance` + `NodeInstance.link` 组成的 DAG，由 `MediaEngine.submit()` 在**本进程内**真执行；
- 产物是真落盘文件：APNG-as-GIF、PNG 序列清单、真 AVI (RGB DIB)、真 Y4M (I420) 与容器清单；
- 工作台模块不引入 `subprocess` / `socket` / `http` / `urllib` / `requests` / `comfy` 类依赖（门禁用 AST 扫描 import 实检）。

## 六个能力面 × 30 项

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

`EditSpec` 的几何 / seed / prompt / 插值 / 去闪烁 / 回环 / 变速 / fps / 剪辑字段都真实参与帧内容或帧数；`steps` / `cfg` 按节点语义真传给后端，但内置参考后端不做权重推理、不消费这两个量，因此**不改变帧内容**——这条如实登记在 `workbench_status()["workbench_caveats"]`，不冒充画质参数。字段非法或超出后端上限直接 `ValueError`，不是静默裁剪。

标准生成链：

```
clip_text_encode → checkpoint_loader_simple → empty_video_latent → video_sampler
  → frame_interpolate → video_deflicker → [create_video → video_pingpong]
  → [video_speed] → video_gif / save_video / video_container_save
```

非线性编辑链（`reuse_manifest` 或任一 cut/retime 参数启用）：

```
video_load [+ video_load → video_concat] → video_trim → video_reverse
  → video_fps → [video_pingpong] → [video_speed] → 输出同上
```

`tail_is_video` 显式跟踪端口类型：新增 transform 节点吃 `VIDEO`，生成段尾部是 `FRAMES`，两者不能靠猜节点编号混接。

`run_edit_chain()` 真提交、真等待、真核验：返回事件序列、执行/缓存节点数、资产清单，并由 `verify_assets()` 现场重算 sha256、真解析 AVI/Y4M 头、比对容器清单里的哈希。缺文件、哈希漂移、坏容器一律判红。

## 非线性编辑（载入既有产物再剪辑）

`reuse_manifest` 指向上一次 `save_video` 写出的 `.json` 清单，`video_load` 用自研 stdlib PNG 解码逐帧重建片段，跳过生成段直接进剪辑链；`concat_manifest` 再载入一段做 `video_concat`（要求同尺寸）。`trim_start` / `trim_end` / `reverse` / `retime_fps` 分别接 `video_trim` / `video_reverse` / `video_fps`。

真跑 A/B（门禁 `nonlinear` 组，关闭 pingpong 破除回文对称）：

| 规格 | 证据 |
|---|---|
| 仅 reuse | APNG sha256 与原产物**逐字节相同**（36fd12…），证明逐帧精确重建 |
| \+ reverse | sha 变 c47687… |
| \+ trim 1–6 | 帧数 7 → 5，sha 变 73e17d… |
| \+ retime 24fps | fps 16 → 24，sha 变 d4b421… |
| \+ concat | 帧数增长，`video_concat` 真进 DAG |

诚实边界：开启 pingpong 时「先 reverse 再回环」与原序列的回环数学等价（回文对称），sha 不变是正确结果，不是参数没接线；门禁特意关闭 pingpong 来测 reverse。

## 真容器回读（写出来的 AVI/Y4M 也能当再编辑起点）

此前 `container.py` 只能**写** AVI (RGB DIB) / Y4M (I420) 并 `validate_*` 解析头与帧数，
`video_load` 却只吃 PNG 帧目录清单——真容器写出来了读不回来，是剪辑闭环的断点。
现在 `load_video_container()` 统一接 `.container.json` / `.avi` / `.y4m`，
`decode_avi()` 逐 `00db` 块把自下而上、4 字节行对齐的 BGR 还原成 RGB 帧，
`decode_y4m()` 做 BT.709 有限范围逆变换 + 色度最近邻上采样；
`video_container_load` 节点把它们接进 DAG，`EditSpec.reuse_container` 是入口。

| 回读入口 | 证据 |
|---|---|
| `.container.json` / 裸 `.avi` | APNG sha 与原产物**逐字节相同**（36fd12…，AVI 是 RGB8 无损往返） |
| 裸 `.y4m` | 帧数一致但 sha 变 e0b899…（I420 色度下采样有损，约 1.2% 字节偏差 >8） |
| 容器 + trim / reverse | sha 真变，剪辑节点真接在回读之后 |

容器清单**优先走 AVI 侧**（无损）；只有 AVI 缺失才降级 Y4M，并在返回里标注
`source_format`，不把有损回读伪装成精确重建。`reuse_manifest` 与
`reuse_container` 互斥，非法组合直接 `ValueError`。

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

`scripts/check_video_workbench.py --check` 六组判据：wiring（注册表/parser/分片/AST 无外部依赖）、faces（30 项 proof 文件真实存在、六面齐全）、truth（能力矩阵现场统计、slot 如实登记、无桥接无外部进程）、runtime（两个不同 seed 真跑链、资产 sha256 随参数变化、容器头解析 ≥2、`execution_success` 事件）、snapshot（真跑 → 真拍前像 → 真原子还原，产物归零）、nonlinear（复用产物逐字节重建、reverse/trim/retime/concat 真改变产物，外加容器清单 / 裸 AVI 无损回读、裸 Y4M 有损如实标注、容器再剪辑真改产物）。测试里的变异用例把 proof 改成不存在或删掉一面，门禁必须判红。

## 诚实边界

- 帧内容由自研确定性像素/数学算子生成；采样层是**真实数值迭代**（Karras/normal/exponential sigma、CFG、seed 可复现），但分数函数不是训练好的 UNet，不宣称等价扩散画质。
- AVI/Y4M 是**未压缩帧容器**；10-bit HEVC/HLG 压缩流、真实 GPU 显存调度、UNet/CLIP/VAE 规模权重推理在 `capability_matrix()` 里如实登记为 `slot`，未注册后端时 fail-closed，不靠改字符串刷成 `aligned`。
- 社区节点包、商业模型权重与云生态资产属 `external`，不在自研范围。
- Web 层是把 cfData 画布形状**转换成自研引擎 prompt**，不是 ComfyUI 协议桥接；画布是自研单文件 HTML。
