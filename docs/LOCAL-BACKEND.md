# 自研本地推理后端（ComfyUI 式，不依赖 ComfyUI）

> 目标：把 ComfyUI 的后端能力（模型管理 / latent 格式 / 采样器 / 条件 / 节点执行）
> 用 **Python + ONNX Runtime + PyTorch** 独立重写为 Tuan 自己的后端。
> 不调用 ComfyUI 服务，也不复制 ComfyUI 代码（ComfyUI 为 GPL-3.0，本实现为
> clean-room 独立实现，仅借鉴公开的架构思想与节点语义）。

## 1. 模块分层

| 模块 | 职责 | 对标 ComfyUI |
| --- | --- | --- |
| `tuan_cli/local/model_management.py` | 设备 / 精度 / ORT provider / 显存 / 依赖探测 | `comfy/model_management.py` |
| `tuan_cli/local/latent_formats.py` | SD1.5 / SDXL / SD3 / Flux 的 latent 通道与缩放 | `comfy/latent_formats.py` |
| `tuan_cli/local/samplers.py` | sigma 调度 + Euler/Heun/DDIM/DPM++/LMS + CFG | `comfy/samplers.py` |
| `tuan_cli/local/conditions.py` | conditioning 拼接/混合/平均/区域/时间步 | `comfy/conds.py` |
| `tuan_cli/local/onnx_backend.py` | 模型清单、ORT 会话、文本编码、去噪、VAE 编解码 | `comfy/sd.py` + `nodes.py` |
| `tuan_cli/local/torch_backend.py` | TorchScript (`torch.jit.load`) 执行内核，同一套采样/条件 | `comfy/sd.py` |
| `tuan_cli/local/nodes_local.py` | 数据流图节点执行器 | `nodes.py` |

所有重依赖 **lazy import**：未安装 onnxruntime/PyTorch 时，导入不报错，调用时
fail-closed 给出安装指引。

## 2. 安装

运行自研 ONNX 后端（最小集合）：

```bash
pip install onnxruntime numpy Pillow transformers safetensors
```

导出 ONNX 模型（可选，仅准备模型时需要）：

```bash
pip install torch onnx
```

> 不需要 `diffusers`，也不需要 ComfyUI。

## 3. 模型目录与清单

默认扫描目录（可用 `TUAN_MODEL_DIR` 覆盖，分号分隔）：

```
$TUAN_MODEL_DIR
<workspace>/models
~/.tuan/models
~/.cache/tuan/models
./models
```

### 3.1 推荐：显式清单 `tuan_model.json`

```json
{
  "format": "tuan-onnx-diffusion/v1",
  "name": "my-sd15",
  "latent_format": "sd15",
  "prediction_type": "epsilon",
  "timestep_mode": "sigma",
  "components": {
    "text_encoder": "text_encoder.onnx",
    "unet": "unet.onnx",
    "vae_decoder": "vae_decoder.onnx",
    "vae_encoder": "vae_encoder.onnx"
  },
  "tokenizer": {"type": "clip", "path": "tokenizer"},
  "defaults": {
    "width": 512, "height": 512, "steps": 20, "cfg": 7.0,
    "sampler": "euler", "scheduler": "normal"
  },
  "sigma": {"min": 0.0292, "max": 14.6146, "shift": 0.0}
}
```

字段说明：

- `latent_format`：`sd15` / `sdxl` / `sd3` / `flux`（决定 latent 通道与缩放）。
- `prediction_type`：`epsilon`（SD1.5/SDXL）、`v_prediction`、`flow`（Flux）、
  `sample`（模型直接输出 x0）。
- `timestep_mode`：
  - `sigma`：UNet 直接吃 sigma（float）；
  - `index`：UNet 吃 timestep 索引，按 `sigma/sigma_max*timestep_max` 映射；
  - `zero`：固定 0（仅供极小测试模型）。
- `tokenizer`：`clip` 用 transformers 的 CLIPTokenizer（`path` 指向目录）；
  `simple` 用内置零依赖 tokenizer（测试/极小模型）。
- `sigma.shift`：Flux 等 flow 模型的 shift（常用 3.0）。

### 3.2 TorchScript 清单（PyTorch 原生执行）

把 `format` 改为 `tuan-torchscript-diffusion/v1`，组件换成 `.pt`/`.pth` 即可：

```json
{"format": "tuan-torchscript-diffusion/v1", "name": "my-ts-sd15",
 "components": {"text_encoder": "text_encoder.pt", "unet": "unet.pt",
                 "vae_decoder": "vae_decoder.pt", "vae_encoder": "vae_encoder.pt"},
 "tokenizer": {"type": "clip", "path": "tokenizer"}}
```

TorchScript 模型由 `torch.jit.script` 或 `torch.jit.trace` 导出；固定 batch 的
trace 模型在 CFG 下会自动逐样本回退。Windows 中文路径下 `torch.jit` 的已知
路径问题已做 ASCII 临时目录回退。

### 3.3 标准三件套（无清单自动识别）

目录里直接放：

```
unet.onnx
vae_decoder.onnx
text_encoder.onnx
```

会自动生成清单（latent 默认 `sd15`，可后续补 `tuan_model.json` 覆盖）。

## 4. Web 工作台

```bash
tuan web            # 打开 /web/graph
```

- 顶部「本地: 就绪 · cpu」显示运行时状态；
- 「本地模型」下拉列出扫描到的模型；选中后自动填入当前节点的 `model_path`；
- 载入示例：
  - **自研本地文生图 (ONNX)**：`local_checkpoint_loader → local_t2i`
  - **自研本地采样链 (ONNX)**：`loader → CLIP → latent → KSampler → VAE decode`
  - **自研文生视频 (逐帧)**：`local_frames_t2i → video_from_frames → video_save`
  - **自研视频逐帧重绘**：`video_load → video_frames → local_frames_i2i → video_from_frames`

### 节点一览

| 节点 | 说明 |
| --- | --- |
| `local_model_scan` | 扫描本地模型清单 |
| `local_checkpoint_loader` | 加载模型（输出路径/清单，不返回对象） |
| `local_clip_encode` | 文本 → conditioning（`.npy`） |
| `local_empty_latent` | 空 latent（`.npy`） |
| `local_ksampler` | 去噪采样 → latent（`.npy`） |
| `local_vae_decode` | latent → PNG |
| `local_vae_encode` | 图片 → latent |
| `local_t2i` | 一步文生图 |
| `local_img2img` | 图生图 / 重绘 |
| `local_inpaint` | 局部重绘（原图 + 遮罩 → 去噪 → 贴回） |
| `local_frames_t2i` | 多个提示词 → 帧序列（逐帧文生视频） |
| `local_frames_i2i` | 视频抽帧 → 逐帧重绘 |
| `local_model_info` | 模型摘要 |
| `local_model_validate` | 加载各组件并报告输入/输出形状 |
| `local_image_load` | 载入本地图片 |
| `local_image_scale/crop` | 缩放（stretch/fit/crop/pad）、裁剪/补边 |
| `local_image_composite/blend` | 遮罩合成、两图混合 |
| `local_image_invert/sharpen/blur` | 反相、锐化、高斯模糊 |
| `local_image_to_mask` / `local_mask_to_image` | 图像↔遮罩 |
| `local_mask_composite` | 遮罩布尔组合（union/intersect/subtract/xor） |
| `local_mask_blur/grow/threshold/invert` | 遮罩模糊/扩张/阈值/反相 |
| `local_image_pad/rotate` | 图像补边/旋转翻转 |
| `local_latent_batch` | latent 批次合并 |
| `local_latent_upscale/composite/repeat` | latent 放大/混合/批次复制 |
| `local_conditioning_combine/average` | 条件混合/平均 |
| `local_upscale_onnx` | 通用 ONNX 超分（Real-ESRGAN 等） |

### 节点执行语义（对齐 ComfyUI）

- **bypass**（节点 B 按钮 / `params.bypass`）：节点不执行，输出透传首个非空输入；
- **mute**（节点 M 按钮 / `params.mute`）：节点跳过，下游标记 SKIPPED；
- **运行到此节点**（节点 ▶ 按钮 / `targets`）：只执行目标节点及其全部上游，
  未选中的节点保持 pending；
- 节点日志含 `bypassed` 字段，前端可区分"真执行"与"透传"。
- 编辑器支持节点标题/颜色、分组框（组框与坐标随图保存，后端忽略这些元数据）。

中间张量以 `.npy` 落在 `<workspace>/media/.arrays/`，节点间传路径：既保证
`/api/graph/run` 的 JSON 安全，也让缓存/异步运行可复用。

## 5. HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/local/status` | 运行时状态（torch/ORT/设备/provider） |
| GET | `/api/local/models?dirs=a;b` | 扫描模型清单 |
| GET | `/api/local/model?id=<path>` | 读取单个模型清单 |
| POST | `/api/local/model/register` | 校验/登记清单（body: `{"path": ...}`） |
| POST | `/api/local/model/init` | 标准组件目录 → 自动生成清单 |
| POST | `/api/local/unload` | 卸载缓存模型 |
| POST | `/api/local/workflow/convert` | ComfyUI API workflow → Tuan 图 |
| GET | `/api/local/progress?key=` | 节点/采样步进度（无 key 返回最近列表） |
| POST | `/api/local/workflow/export` | Tuan 图 → ComfyUI API workflow |

### 5.1 执行缓存

同一 workspace 内跨运行复用节点结果（cache key = 节点类型 + 参数 + 上游签名）。
命中时日志 `cache_hit=true`；前端「清缓存」或 `POST /api/graph/cache/clear` 可清空。

### 5.2 ComfyUI workflow 导入

工作台顶部「导入 ComfyUI」选择 API 格式 workflow JSON，前端会调用
`/api/local/workflow/convert` 自动映射到本地节点并载入画布。
已映射：CheckpointLoaderSimple / CLIPTextEncode / EmptyLatentImage /
KSampler / VAEDecode / VAEEncode / LoadImage / ImageScale / ImageBlend /
SaveImage / PreviewImage。`ckpt_name` 会原样填入 `model_path` 并提示改为
本地模型清单；LoRA/ControlNet/自定义节点默认 fail-closed，可用
`strict=false` 跳过并查看 warnings。

反向导出：工作台「导出 ComfyUI」把当前图转为 API workflow JSON；
`local_checkpoint_loader.model_path` 会导出为 `ckpt_name` 文件名，本地专有
节点在 `strict=false` 下跳过并告警。

## 6. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `TUAN_LOCAL_DEVICE` | `auto` | `cpu` / `cuda` |
| `TUAN_LOCAL_DTYPE` | `auto` | `fp32` / `fp16` / `bf16` |
| `TUAN_ORT_PROVIDERS` | 自动 | 逗号分隔的 ORT provider |
| `TUAN_ORT_THREADS` | 0 | ORT 线程数（0=自动） |
| `TUAN_MODEL_DIR` | - | 额外模型目录（分号分隔） |

## 7. 采样器与调度

- 采样器：`euler`、`euler_ancestral`、`heun`、`ddim`、`dpmpp_2m`、`lms`
- sigma 调度：`normal`、`karras`、`exponential`、`beta`、`ddim_uniform`
- CFG：cond/uncond 批量拼接，一次 UNet 前向完成分类器引导

## 8. 诚实边界

- 当前支持 **ONNX** 与 **TorchScript** 模型；标准 `.safetensors` checkpoint
  需要先导出 ONNX/TorchScript。依赖无关读取器 `tuan_cli/local/safetensors_io.py`
  已实现（零依赖、不引入 `safetensors` 包的重依赖，`GET /api/local/safetensors`
  体检），但**完整推理链路仍需真实权重验证**，故未接入 `discover_models`
  可加载清单（单文件无法自证架构，硬塞会产出后端加载不了的假阳性条目）。
- 文本编码器只输出最终 hidden state 时，`clip_skip > 1` 会明确报错（不静默忽略）。
- 视频能力当前是 **逐帧扩散 + ffmpeg 合成**；原生视频扩散模型
  （AnimateDiff / SVD / Wan）尚未接入。
- `local_upscale_onnx` 支持分块（tile）推理：`tile_size>0` 时按 tile + halo
  切块再拼回整图（ComfyUI 同款策略），防整图推理爆显存；`tile_size=0`（默认）
  为整图推理。
- CPU 推理速度取决于模型大小与步数；工作台建议用异步「后台运行」。
- 缺 ORT/模型文件/tokenizer 一律 fail-closed，不返回假产物。

## 9. 许可

ComfyUI 为 GPL-3.0。本目录代码是独立实现，未复制 ComfyUI 源码；仅使用其公开
的节点命名与架构概念（checkpoint/CLIP/latent/KSampler/VAE 等通用术语）。
