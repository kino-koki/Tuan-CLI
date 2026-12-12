# -*- coding: utf-8 -*-
"""数据流图工作台 (阶段 13) —— 独立三栏前端页面。

服务路径 ``/web/graph`` (见 server.py)。纯内联 HTML/CSS/JS, 零 CDN, 断网可用;
消费既有 ``/api/graph/{list,get,save,validate,run}`` 后端契约。三栏布局:

  左: 节点类型面板 (text/identity/concat/llm_call/codeanim)
  中: 画布 (可拖拽节点、连边、选中/删除)
  右: 结果面板 (逐节点输出 + 图运行日志 + 媒体预览/导出)

**fail-closed**: 运行时任一节点失败 → 右侧红条显示首个失败, 不假装成功。
"""

GRAPH_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>青小团 · 数据流图工作台</title>
<style>
:root {
  --bg:#0d1117; --panel:#161b22; --panel2:#1f2630; --line:#2b3440;
  --text:#e6edf3; --muted:#8b98a5; --accent:#4f9cff; --accent2:#3fb950;
  --danger:#f85149; --warn:#d29922;
}
* { box-sizing:border-box; }
body { margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:var(--bg);
  color:var(--text); height:100vh; display:flex; flex-direction:column; }
header { padding:10px 16px; background:var(--panel); border-bottom:1px solid var(--line);
  display:flex; align-items:center; gap:12px; }
header .backlink { color:var(--muted); text-decoration:none; font-size:13px;
  padding:6px 10px; border:1px solid var(--line); border-radius:6px; white-space:nowrap; }
header .backlink:hover { color:var(--accent); border-color:var(--accent); }
header h1 { font-size:15px; margin:0; font-weight:600; }
header .sp { flex:1; }
header input { background:var(--panel2); border:1px solid var(--line); color:var(--text);
  padding:6px 10px; border-radius:6px; font-size:13px; width:180px; }
button { background:var(--panel2); color:var(--text); border:1px solid var(--line);
  padding:6px 12px; border-radius:6px; cursor:pointer; font-size:13px; }
button:hover { border-color:var(--accent); }
button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
button.danger { background:transparent; color:var(--danger); border-color:var(--danger); }
main { flex:1; display:flex; min-height:0; }
aside { width:200px; background:var(--panel); border-right:1px solid var(--line);
  padding:12px; overflow:auto; }
aside h3 { font-size:12px; color:var(--muted); text-transform:uppercase; margin:0 0 8px; }
.palette-item { background:var(--panel2); border:1px solid var(--line); border-radius:6px;
  padding:8px 10px; margin-bottom:6px; cursor:grab; font-size:13px; }
.palette-item:hover { border-color:var(--accent); }
.palette-item small { display:block; color:var(--muted); font-size:11px; margin-top:2px; }
#canvas { flex:1; position:relative; background:
  radial-gradient(circle, #1c2430 1px, transparent 1px) 0 0/24px 24px, var(--bg); overflow:hidden; }
.node { position:absolute; width:200px; background:var(--panel); border:1px solid var(--line);
  border-radius:8px; box-shadow:0 2px 8px rgba(0,0,0,.4); }
.node.sel { border-color:var(--accent); }
.node.ok { border-color:#2ecc71; box-shadow:0 0 0 1px #2ecc71 inset; }
.node.failed { border-color:var(--danger); box-shadow:0 0 0 1px var(--danger) inset; }
.node.bypassed { opacity:.65; border-style:dashed; }
.node.muted { opacity:.45; filter:grayscale(.6); }
.node .hd { padding:8px 10px; font-size:13px; font-weight:600; display:flex;
  background:var(--nc, transparent); border-radius:8px 8px 0 0;
  justify-content:space-between; align-items:center; }
.node .hd .del { color:var(--muted); cursor:pointer; font-size:12px; }
.node .hd .del:hover { color:var(--danger); }
.node .hd .ntools { display:flex; align-items:center; gap:4px; }
.node .hd .ntitle { cursor:text; max-width:120px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.node .hd .ncolor { width:16px; height:16px; padding:0; border:1px solid var(--line);
  border-radius:3px; background:transparent; cursor:pointer; }
.group { position:absolute; border:1px dashed var(--line); border-radius:10px;
  background:rgba(79,156,255,.04); z-index:0; }
.group .gtitle { position:absolute; top:-11px; left:10px; font-size:11px; color:var(--muted);
  background:var(--bg); padding:0 6px; cursor:move; user-select:none; }
.group .gdel { position:absolute; top:4px; right:8px; color:var(--muted); cursor:pointer; font-size:12px; }
.group .gdel:hover { color:var(--danger); }
.node { z-index:1; }
.node .hd .mode-btn, .node .hd .run-to { cursor:pointer; font-size:11px; padding:1px 5px;
  border:1px solid var(--line); border-radius:4px; color:var(--muted); }
.node .hd .mode-btn.on { background:var(--accent); color:#fff; border-color:var(--accent); }
.node .hd .run-to:hover, .node .hd .mode-btn:hover { border-color:var(--accent); color:var(--accent); }
aside .search { width:100%; background:var(--panel2); border:1px solid var(--line);
  color:var(--text); border-radius:6px; padding:6px 8px; font-size:12px; margin-bottom:8px; }
.node .bd { padding:6px 10px 10px; }
.node .bd label { font-size:11px; color:var(--muted); display:block; margin:6px 0 3px; }
.node .bd input, .node .bd select, .node .bd textarea { width:100%; background:var(--panel2);
  border:1px solid var(--line); color:var(--text); border-radius:4px; padding:4px 6px;
  font-size:12px; }
.node .bd textarea { resize:vertical; min-height:40px; font-family:monospace; }
.node .ports { display:flex; justify-content:space-between; padding:2px 10px 8px; }
.port { font-size:10px; color:var(--accent2); background:rgba(63,185,80,.12);
  border:1px solid rgba(63,185,80,.4); padding:1px 6px; border-radius:8px;
  cursor:crosshair; user-select:none; }
.port.in { color:var(--accent); background:rgba(79,156,255,.12); border-color:rgba(79,156,255,.4); }
.port.lk { border-style:dashed; border-color:var(--accent); }
.edge-x { fill:#fff; stroke:var(--danger); stroke-width:1; cursor:pointer; pointer-events:auto; }
.edge-x:hover { fill:var(--danger); }
#wireLine { stroke:var(--accent2); stroke-width:2; stroke-dasharray:6 4; fill:none; }
#ghost { position:fixed; width:18px; height:18px; border-radius:50%; background:var(--accent2);
  pointer-events:none; z-index:99; display:none; box-shadow:0 0 10px rgba(63,185,80,.9); }
#results { width:320px; background:var(--panel); border-left:1px solid var(--line);
  padding:12px; overflow:auto; }
#results h3 { font-size:12px; color:var(--muted); text-transform:uppercase; margin:0 0 8px; }
.log-item { font-size:12px; padding:4px 8px; border-left:3px solid var(--muted);
  margin-bottom:4px; background:var(--panel2); border-radius:0 4px 4px 0; }
.log-item.ok { border-color:var(--accent2); }
.log-item.failed { border-color:var(--danger); color:var(--danger); }
.node-out { font-size:12px; background:var(--panel2); border-radius:6px; padding:6px 8px;
  margin-bottom:6px; word-break:break-all; }
.node-out img { max-width:100%; border-radius:4px; }
.media-preview { margin-top:8px; }
.media-preview video, .media-preview img { max-width:100%; border-radius:6px; }
.bar { font-size:12px; padding:6px 10px; border-radius:6px; margin-bottom:8px; }
.bar.ok { background:rgba(63,185,80,.15); color:var(--accent2); }
.bar.err { background:rgba(248,81,73,.15); color:var(--danger); }
.muted { color:var(--muted); font-size:12px; }
.dl { color:var(--accent2); text-decoration:none; border:1px solid rgba(63,185,80,.4);
  padding:5px 10px; border-radius:6px; background:rgba(63,185,80,.08); }
.dl:hover { border-color:var(--accent2); background:rgba(63,185,80,.16); }
</style>
</head>
<body>
<header>
  <a href="/" class="backlink" title="返回主工作台">← 返回</a>
  <h1>数据流图工作台</h1>
  <input id="gname" placeholder="图名称 (如 demo)" value="demo">
  <button id="saveBtn" class="primary">保存</button>
  <button id="runBtn" class="primary">运行</button>
  <button id="runAsyncBtn" class="primary">后台运行</button>
  <button id="cancelBtn">取消</button>
  <button id="validateBtn">校验</button>
  <button id="clearCacheBtn" title="清空跨运行节点缓存">清缓存</button>
  <button id="newGroupBtn">新建组</button>
  <button id="clearBtn" class="danger">清空</button>
  <div class="sp"></div>
  <button id="uploadBtn">上传媒体</button>
  <input type="file" id="uploadFile" accept="video/*,image/*,audio/*" style="display:none">
  <span id="localStatus" title="点击重新检测自研本地推理栈" style="font-size:12px;color:var(--muted);cursor:pointer;">本地: 检测中…</span>
  <select id="localModelList" style="max-width:220px;" title="本地模型清单"></select>
  <button id="localModelsBtn">重扫模型</button>
  <span id="comfyStatus" title="点击重新检测本地 ComfyUI" style="font-size:12px;color:var(--muted);cursor:pointer;">ComfyUI: 检测中…</span>
  <div class="sp"></div>
  <button id="presetBtn">载入示例</button>
  <select id="presetList"></select>
  <button id="loadBtn">加载图</button>
  <select id="graphList"></select>
  <button id="runsBtn">运行历史</button>
  <select id="runsList" style="max-width:220px;"></select>
  <div class="sp"></div>
  <a id="mediaLink" href="/" title="回到媒体工作台队列面板" style="font-size:13px;">⇦ 媒体工作台</a>
  <button id="exportBtn">导出 JSON</button>
  <button id="importBtn">导入 JSON</button>
  <input type="file" id="importFile" accept="application/json,.json" style="display:none">
  <button id="comfyImportBtn">导入 ComfyUI</button>
  <input type="file" id="comfyImportFile" accept="application/json,.json" style="display:none">
  <button id="comfyExportBtn">导出 ComfyUI</button>
</header>
<main>
  <aside>
    <h3>节点类型</h3>
    <input id="paletteSearch" class="search" placeholder="搜索节点…">
    <h4 style="margin:6px 0 4px;color:var(--muted);font-size:11px;">基础</h4>
    <div class="palette-item" draggable="true" data-type="text">text
      <small>常量文本输出</small></div>
    <div class="palette-item" draggable="true" data-type="identity">identity
      <small>透传输入</small></div>
    <div class="palette-item" draggable="true" data-type="concat">concat
      <small>拼接多输入</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">LLM / 动效</h4>
    <div class="palette-item" draggable="true" data-type="llm_call">llm_call
      <small>经 ModelGateway 直调模型</small></div>
    <div class="palette-item" draggable="true" data-type="codeanim">codeanim
      <small>出单帧 / 整片视频</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">扩散生成</h4>
    <div class="palette-item" draggable="true" data-type="diffusion_image">扩散 · 文生图
      <small>FLUX / SDXL / gpt-image-1</small></div>
    <div class="palette-item" draggable="true" data-type="diffusion_video">扩散 · 视频生成
      <small>Wan2.2 T2V/I2V · sora-2</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">音频</h4>
    <div class="palette-item" draggable="true" data-type="audio_tts">TTS 旁白
      <small>edge-tts / pyttsx3 / 内置</small></div>
    <div class="palette-item" draggable="true" data-type="audio_music">音频合成
      <small>ffmpeg lavfi 正弦/方波</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">编码 / 保存</h4>
    <div class="palette-item" draggable="true" data-type="video_encode">视频编码
      <small>多图→mp4 (ffmpeg)</small></div>
    <div class="palette-item" draggable="true" data-type="media_save">媒体保存
      <small>复制上游产物到 workspace</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">Comfy · 核心采样</h4>
    <div class="palette-item" draggable="true" data-type="checkpoint_loader">checkpoint_loader
      <small>加载 checkpoint (provider/model)</small></div>
    <div class="palette-item" draggable="true" data-type="clip_text_encode">clip_text_encode
      <small>正/负向提示词 → conditioning</small></div>
    <div class="palette-item" draggable="true" data-type="latent_empty">latent_empty
      <small>空白 latent 尺寸</small></div>
    <div class="palette-item" draggable="true" data-type="ksampler">ksampler
      <small>KSampler 采样 → 图像</small></div>
    <div class="palette-item" draggable="true" data-type="vae_decode">vae_decode
      <small>latent → 图像</small></div>
    <div class="palette-item" draggable="true" data-type="vae_encode">vae_encode
      <small>图像 → latent (fail-closed)</small></div>
    <div class="palette-item" draggable="true" data-type="controlnet">controlnet
      <small>ControlNet 条件 (fail-closed)</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">Comfy · 图像</h4>
    <div class="palette-item" draggable="true" data-type="img2img">img2img
      <small>图生图重绘 (端点缺失 fail-closed)</small></div>
    <div class="palette-item" draggable="true" data-type="upscale">upscale
      <small>超分 (ffmpeg scale)</small></div>
    <div class="palette-item" draggable="true" data-type="image_blend">image_blend
      <small>两图混合</small></div>
    <div class="palette-item" draggable="true" data-type="image_mask">image_mask
      <small>合成遮罩</small></div>
    <div class="palette-item" draggable="true" data-type="preview_image">preview_image
      <small>预览图像</small></div>
    <div class="palette-item" draggable="true" data-type="image_save">image_save
      <small>保存图像</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">Comfy · AI 视频生成</h4>
    <div class="palette-item" draggable="true" data-type="video_t2v">video_t2v
      <small>文本→视频 (Wan2.2/Sora)</small></div>
    <div class="palette-item" draggable="true" data-type="video_i2v">video_i2v
      <small>图像→视频 (I2V)</small></div>
    <div class="palette-item" draggable="true" data-type="video_to_video">video_to_video
      <small>视频→视频像素管线</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">Comfy · 视频处理</h4>
    <div class="palette-item" draggable="true" data-type="video_load">video_load
      <small>加载本地视频</small></div>
    <div class="palette-item" draggable="true" data-type="video_frames">video_frames
      <small>抽帧</small></div>
    <div class="palette-item" draggable="true" data-type="video_concat">video_concat
      <small>拼接 ≥2 路视频</small></div>
    <div class="palette-item" draggable="true" data-type="video_trim">video_trim
      <small>裁剪时间</small></div>
    <div class="palette-item" draggable="true" data-type="video_speed">video_speed
      <small>变速</small></div>
    <div class="palette-item" draggable="true" data-type="video_reverse">video_reverse
      <small>倒放</small></div>
    <div class="palette-item" draggable="true" data-type="video_pingpong">video_pingpong
      <small>往返</small></div>
    <div class="palette-item" draggable="true" data-type="video_fps">video_fps
      <small>重定帧率</small></div>
    <div class="palette-item" draggable="true" data-type="video_gif">video_gif
      <small>GIF 输出</small></div>
    <div class="palette-item" draggable="true" data-type="video_interpolate">video_interpolate
      <small>帧插值</small></div>
    <div class="palette-item" draggable="true" data-type="video_upscale">video_upscale
      <small>视频超分</small></div>
    <div class="palette-item" draggable="true" data-type="video_noise">video_noise
      <small>加噪颗粒</small></div>
    <div class="palette-item" draggable="true" data-type="video_fade">video_fade
      <small>淡入淡出</small></div>
    <div class="palette-item" draggable="true" data-type="video_flow">video_flow
      <small>光流插值</small></div>
    <div class="palette-item" draggable="true" data-type="video_blend">video_blend
      <small>视频叠加混合</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">自研本地推理 (ONNX)</h4>
    <div class="palette-item" draggable="true" data-type="local_model_scan">local_model_scan
      <small>扫描本地模型清单</small></div>
    <div class="palette-item" draggable="true" data-type="local_checkpoint_loader">local_checkpoint_loader
      <small>加载本地 ONNX 模型</small></div>
    <div class="palette-item" draggable="true" data-type="local_clip_encode">local_clip_encode
      <small>文本 → conditioning</small></div>
    <div class="palette-item" draggable="true" data-type="local_empty_latent">local_empty_latent
      <small>空 latent</small></div>
    <div class="palette-item" draggable="true" data-type="local_ksampler">local_ksampler
      <small>自研采样器 (Euler/DDIM/DPM++)</small></div>
    <div class="palette-item" draggable="true" data-type="local_vae_decode">local_vae_decode
      <small>latent → 图像</small></div>
    <div class="palette-item" draggable="true" data-type="local_vae_encode">local_vae_encode
      <small>图像 → latent</small></div>
    <div class="palette-item" draggable="true" data-type="local_t2i">local_t2i
      <small>本地文生图 (一步)</small></div>
    <div class="palette-item" draggable="true" data-type="local_img2img">local_img2img
      <small>本地图生图</small></div>
    <div class="palette-item" draggable="true" data-type="local_inpaint">local_inpaint
      <small>局部重绘 (遮罩)</small></div>
    <div class="palette-item" draggable="true" data-type="local_frames_t2i">local_frames_t2i
      <small>逐帧文生图 → 视频帧</small></div>
    <div class="palette-item" draggable="true" data-type="local_frames_i2i">local_frames_i2i
      <small>视频逐帧重绘</small></div>
    <div class="palette-item" draggable="true" data-type="local_model_info">local_model_info
      <small>模型摘要</small></div>
    <div class="palette-item" draggable="true" data-type="local_model_validate">local_model_validate
      <small>校验模型组件/IO 形状</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">自研本地 · 图像/latent</h4>
    <div class="palette-item" draggable="true" data-type="local_image_load">local_image_load
      <small>载入本地图片</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_scale">local_image_scale
      <small>缩放 (stretch/fit/crop/pad)</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_crop">local_image_crop
      <small>裁剪 / 补边</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_composite">local_image_composite
      <small>遮罩合成</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_blend">local_image_blend
      <small>两图混合</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_invert">local_image_invert
      <small>反相</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_sharpen">local_image_sharpen
      <small>锐化</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_blur">local_image_blur
      <small>高斯模糊</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_to_mask">local_image_to_mask
      <small>图像 → 遮罩</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_to_image">local_mask_to_image
      <small>遮罩 → 图像</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_composite">local_mask_composite
      <small>遮罩布尔组合</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_blur">local_mask_blur
      <small>遮罩模糊</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_grow">local_mask_grow
      <small>遮罩扩张</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_threshold">local_mask_threshold
      <small>遮罩阈值</small></div>
    <div class="palette-item" draggable="true" data-type="local_mask_invert">local_mask_invert
      <small>遮罩反相</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_pad">local_image_pad
      <small>图像补边</small></div>
    <div class="palette-item" draggable="true" data-type="local_image_rotate">local_image_rotate
      <small>图像旋转/翻转</small></div>
    <div class="palette-item" draggable="true" data-type="local_latent_batch">local_latent_batch
      <small>latent 批合并</small></div>
    <div class="palette-item" draggable="true" data-type="local_latent_upscale">local_latent_upscale
      <small>latent 放大</small></div>
    <div class="palette-item" draggable="true" data-type="local_latent_composite">local_latent_composite
      <small>latent 混合</small></div>
    <div class="palette-item" draggable="true" data-type="local_latent_repeat">local_latent_repeat
      <small>latent 批次复制</small></div>
    <div class="palette-item" draggable="true" data-type="local_conditioning_combine">local_conditioning_combine
      <small>条件混合</small></div>
    <div class="palette-item" draggable="true" data-type="local_conditioning_average">local_conditioning_average
      <small>条件平均</small></div>
    <div class="palette-item" draggable="true" data-type="local_upscale_onnx">local_upscale_onnx
      <small>ONNX 超分 (Real-ESRGAN 等)</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">本地 ComfyUI (可选集成)</h4>
    <div class="palette-item" draggable="true" data-type="comfyui_run">comfyui_run
      <small>驱动本机 ComfyUI (API 格式 workflow)</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">视频收尾 / 音频 / 合成</h4>
    <div class="palette-item" draggable="true" data-type="video_save">video_save
      <small>收尾保存 (显式命名)</small></div>
    <div class="palette-item" draggable="true" data-type="video_preview">video_preview
      <small>收尾预览</small></div>
    <div class="palette-item" draggable="true" data-type="video_extract_audio">video_extract_audio
      <small>抽取音轨</small></div>
    <div class="palette-item" draggable="true" data-type="video_add_audio">video_add_audio
      <small>加音轨 (替换/混合)</small></div>
    <div class="palette-item" draggable="true" data-type="video_transition">video_transition
      <small>双片 xfade 转场</small></div>
    <div class="palette-item" draggable="true" data-type="video_crop">video_crop
      <small>裁剪/补边/拉伸</small></div>
    <div class="palette-item" draggable="true" data-type="video_rotate">video_rotate
      <small>旋转/翻转</small></div>
    <div class="palette-item" draggable="true" data-type="video_color">video_color
      <small>调色 (亮度/对比度/饱和度)</small></div>
    <div class="palette-item" draggable="true" data-type="video_watermark">video_watermark
      <small>图片水印</small></div>
    <div class="palette-item" draggable="true" data-type="video_loop">video_loop
      <small>循环 N 次</small></div>
    <div class="palette-item" draggable="true" data-type="video_from_frames">video_from_frames
      <small>帧序列 + 音轨 → mp4</small></div>
    <div class="palette-item" draggable="true" data-type="video_thumbnail">video_thumbnail
      <small>抽封面图</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">团队协作</h4>
    <div class="palette-item" draggable="true" data-type="team_task_create">team_task_create
      <small>建共享任务板任务</small></div>
    <div class="palette-item" draggable="true" data-type="team_task_assign">team_task_assign
      <small>改派任务 (接上游 task)</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">Comfy · 视频增强</h4>
    <div class="palette-item" draggable="true" data-type="video_save">video_save
      <small>收尾保存</small></div>
    <div class="palette-item" draggable="true" data-type="video_preview">video_preview
      <small>收尾预览</small></div>
    <div class="palette-item" draggable="true" data-type="video_extract_audio">video_extract_audio
      <small>抽音轨</small></div>
    <div class="palette-item" draggable="true" data-type="video_add_audio">video_add_audio
      <small>加音轨 (替换/混合)</small></div>
    <div class="palette-item" draggable="true" data-type="video_transition">video_transition
      <small>双片转场 (xfade)</small></div>
    <div class="palette-item" draggable="true" data-type="video_crop">video_crop
      <small>裁剪/补边/拉伸</small></div>
    <div class="palette-item" draggable="true" data-type="video_rotate">video_rotate
      <small>旋转/翻转</small></div>
    <div class="palette-item" draggable="true" data-type="video_color">video_color
      <small>亮度/对比度/饱和度</small></div>
    <div class="palette-item" draggable="true" data-type="video_watermark">video_watermark
      <small>图片水印</small></div>
    <div class="palette-item" draggable="true" data-type="video_loop">video_loop
      <small>循环 N 次</small></div>
    <div class="palette-item" draggable="true" data-type="video_from_frames">video_from_frames
      <small>帧序列→mp4</small></div>
    <div class="palette-item" draggable="true" data-type="video_thumbnail">video_thumbnail
      <small>抽封面图</small></div>
    <h4 style="margin:10px 0 4px;color:var(--muted);font-size:11px;">ComfyUI 远端</h4>
    <div class="palette-item" draggable="true" data-type="comfyui_run">comfyui_run
      <small>提交 ComfyUI workflow</small></div>
  </aside>
  <div id="canvas"></div>
  <div id="results">
    <h3>结果 / 日志</h3>
    <div id="bars"></div>
    <div id="logs"></div>
    <h3 style="margin-top:14px">节点输出</h3>
    <div id="nodeOuts"></div>
    <h3 style="margin-top:14px">媒体预览</h3>
    <div id="media" class="media-preview"></div>
    <div id="mediaBar" style="margin-top:8px;display:none;">
      <a id="downloadBtn" class="dl" download style="font-size:13px;">⬇ 下载产物</a>
    </div>
  </div>
</main>
<svg id="edgeLayer" style="position:absolute;inset:0;pointer-events:none;width:100%;height:100%;"></svg>
<div id="ghost"></div>
<script>
const $ = (s) => document.querySelector(s);
const canvas = $("#canvas");
const edgeLayer = $("#edgeLayer");
let nodes = {};       // id -> {id,type,x,y,params,inputs,outputs}
let edges = [];       // {src,srcPort,dst,dstPort}
let groups = [];      // 节点分组框 {id,title,x,y,w,h,color}
let selected = null;
let nextId = 1;
let drag = null;
let pending = null;   // 待连边: {from:"out"/"in", node, port}
let lastMedia = null; // 最近一次产物 {url, name, type} → 供下载按钮
let nodeStatus = {};  // 节点运行状态: id -> "ok"|"failed" (阶段23, 按 logs 权威状态上色)
let selectedSet = new Set();  // 多选节点 (Ctrl/Shift 点选)
let clipboard = null;         // 内部复制缓冲 {nodes, edges}
let history = [], historyIdx = -1, restoring = false;  // 撤销/重做

const NODE_META = {
  text:    {inputs:[], outputs:["out"], params:{content:"hello"}},
  identity:{inputs:["in"], outputs:["out"], params:{}},
  concat:  {inputs:["a","b"], outputs:["out"], params:{separator:" "}},
  llm_call:{inputs:[], outputs:["out","project_json"], params:{prompt:"Explain AI in one line", intent:"", provider_id:"", max_tokens:200}},
  codeanim:{inputs:["project_json"], outputs:["out"], params:{mode:"frame", t:0, fps:30, project_json:{width:640,height:360,fps:30,duration:2,nodes:[{type:"bg",start:0,end:2,props:{type:"solid"}}]}}},
  diffusion_image:{inputs:[], outputs:["image"], params:{prompt:"A serene mountain landscape at sunset", model:"", width:1024, height:1024, steps:0, seed:0}},
  diffusion_video:{inputs:["image"], outputs:["video"], params:{prompt:"Cinematic slow motion of ocean waves", image_path:"", model:"", duration:5.0, aspect_ratio:"16:9"}},
  audio_tts:{inputs:[], outputs:["audio"], params:{text:"欢迎使用 Tuan-CLI 视频工作台", voice:"", lang:"zh", engine:"auto"}},
  audio_music:{inputs:[], outputs:["audio"], params:{duration:5.0, freq:440.0, waveform:"sine", volume:0.5}},
  video_encode:{inputs:["image","audio"], outputs:["video"], params:{fps:30, duration:3.0}},
  media_save:{inputs:["media"], outputs:["out"], params:{}},
};

// ====== ComfyUI 节点族 (与 comfy_nodes.py COMFY_NODE_TYPES 对齐) ======
// 数据驱动: 每个条目 {i:输入端口, o:输出端口, p:参数默认值, f:检查器字段}
// 字段: [键, 标签, 类型(text|textarea|number|select), 选项数组?]
// 端口名须与 comfy_nodes.py 各 _exec_* 读取的 inputs 键一致 (fail-closed 由后端兜底)。
const COMFY_META = {
  // ---- 核心采样链: checkpoint → CLIP → latent → KSampler → VAE ----
  checkpoint_loader:{i:[], o:["model"], p:{provider:"auto", model:""},
    f:[["provider","provider (留空=auto)","text"],["model","模型","text"]]},
  clip_text_encode:{i:[], o:["conditioning"], p:{prompt:"", negative:""},
    f:[["prompt","正向提示词","textarea"],["negative","负向提示词","textarea"]]},
  latent_empty:{i:[], o:["latent"], p:{width:512, height:512, batch_size:1},
    f:[["width","宽","number"],["height","高","number"],["batch_size","批次","number"]]},
  ksampler:{i:["model","positive","negative","latent_image"], o:["image"],
    p:{prompt:"", provider:"auto", model:"", steps:0, cfg:7.0, seed:0, width:1024, height:1024},
    f:[["prompt","提示词","textarea"],["provider","provider","text"],["model","模型","text"],
       ["steps","steps (0=默认)","number"],["cfg","cfg","number"],["seed","seed (0=随机)","number"]]},
  vae_decode:{i:["latent"], o:["image"], p:{}, f:[]},
  vae_encode:{i:["image"], o:["latent"], p:{}, f:[], honest:"需本地 SD 后端 (fail-closed)"},
  controlnet:{i:["conditioning","image"], o:["conditioning"], p:{}, f:[], honest:"需本地 SD + ControlNet 权重 (fail-closed)"},
  img2img:{i:["image"], o:["image"], p:{prompt:"", provider:"auto", model:"", denoise:0.75},
    f:[["prompt","重绘提示词","textarea"],["provider","provider","text"],["model","模型","text"],
       ["denoise","重绘强度 0-1","number"]]},
  upscale:{i:["image"], o:["image"], p:{factor:2, target_width:0, target_height:0},
    f:[["factor","倍数","number"],["target_width","目标宽 (0=等比)","number"],
       ["target_height","目标高 (0=等比)","number"]]},
  image_blend:{i:["image1","image2"], o:["image"], p:{factor:0.5},
    f:[["factor","混合比 0-1","number"]]},
  image_mask:{i:["destination","source","mask"], o:["image"], p:{}, f:[]},
  preview_image:{i:["image"], o:["image"], p:{}, f:[]},
  image_save:{i:["image"], o:["out"], p:{filename_prefix:""},
    f:[["filename_prefix","文件名前缀","text"]]},
  // ---- AI 视频生成 (Wan2.2 / Sora, 远端真实出片) ----
  video_t2v:{i:[], o:["video"], p:{prompt:"", provider:"auto", model:"", duration:5.0, aspect_ratio:"16:9"},
    f:[["prompt","提示词","textarea"],["provider","provider","text"],["model","模型","text"],
       ["duration","时长(秒)","number"],["aspect_ratio","画幅","select",["16:9","9:16","1:1","4:3"]]]},
  video_i2v:{i:["image"], o:["video"], p:{prompt:"", image_path:"", duration:5.0, aspect_ratio:"16:9"},
    f:[["prompt","提示词","textarea"],["image_path","源图 (留空=接上游 image)","text"],
       ["duration","时长(秒)","number"],["aspect_ratio","画幅","select",["16:9","9:16","1:1","4:3"]]]},
  video_to_video:{i:["video"], o:["video"],
    p:{factor:0, target_width:0, target_height:0, unsharp:0, noise:0, fps:0, speed:1.0},
    f:[["factor","超分倍数 (0=不超分)","number"],["target_width","目标宽","number"],
       ["target_height","目标高","number"],["unsharp","锐化 0-10","number"],
       ["noise","颗粒强度 >0","number"],["fps","重定时 >0","number"],["speed","变速 >0","number"]]},
  // ---- 视频处理 (VHS 式, ffmpeg 真实落地) ----
  video_load:{i:[], o:["video"], p:{video_path:""}, f:[["video_path","视频路径","text"]]},
  video_frames:{i:["video"], o:["frames"], p:{fps:1},
    f:[["fps","抽帧密度 (0=全部)","number"]]},
  video_concat:{i:["video1","video2"], o:["video"], p:{}, f:[], note:"接 ≥2 路视频输入"},
  video_trim:{i:["video"], o:["video"], p:{start:0, end:0, accurate:false},
    f:[["start","起点(秒)","number"],["end","终点(秒,0=结尾)","number"],
       ["accurate","精确切割 (重编码)","bool"]]},
  video_speed:{i:["video"], o:["video"], p:{factor:1.0, keep_audio:true},
    f:[["factor","变速 (>1 加速)","number"],
       ["keep_audio","保留并同步音轨","bool"]]},
  video_reverse:{i:["video"], o:["video"], p:{}, f:[]},
  video_pingpong:{i:["video"], o:["video"], p:{}, f:[]},
  video_fps:{i:["video"], o:["video"], p:{fps:24}, f:[["fps","目标帧率","number"]]},
  video_gif:{i:["video"], o:["video"], p:{fps:12, width:480},
    f:[["fps","帧率","number"],["width","宽","number"]]},
  video_interpolate:{i:["video"], o:["video"], p:{fps:60, mi_mode:"mci"},
    f:[["fps","目标帧率","number"],["mi_mode","插值模式","select",["mci","mcdi","blend","dup"]]]},
  video_upscale:{i:["video"], o:["video"], p:{factor:0, width:0, height:0, unsharp:0},
    f:[["factor","倍数","number"],["width","目标宽","number"],["height","目标高","number"],
       ["unsharp","锐化 0-10","number"]]},
  video_noise:{i:["video"], o:["video"], p:{amount:8, type:"grain"},
    f:[["amount","颗粒强度 0-100","number"],["type","颗粒特征","select",
       ["grain","uniform","temporal","avg","pattern"]]]},
  video_fade:{i:["video"], o:["video"], p:{fade_in:0, fade_out:0, color:"black"},
    f:[["fade_in","淡入(秒)","number"],["fade_out","淡出(秒)","number"],["color","颜色","text"]]},
  video_flow:{i:["video"], o:["video"], p:{fps:30, mode:"mci"},
    f:[["fps","目标帧率","number"],["mode","插值模式","select",["mci","mcdi","blend","dup"]]]},
  video_blend:{i:["video","overlay"], o:["video"], p:{mode:"overlay", opacity:1.0, overlay_path:""},
    f:[["mode","混合模式","select",["overlay","screen","multiply","lighten","darken","softlight"]],
       ["opacity","不透明度 0-1","number"],["overlay_path","前景路径(留空=接 overlay)","text"]]},
  // ---- 自研本地推理 (ONNX; 不依赖 ComfyUI) ----
  local_model_scan:{i:[], o:["models"], p:{dirs:""},
    f:[["dirs","模型目录 (分号分隔, 留空=默认)","text"]]},
  local_checkpoint_loader:{i:[], o:["model"], p:{model_path:""},
    f:[["model_path","模型清单路径 (tuan_model.json / 目录)","text"]]},
  local_clip_encode:{i:["model"], o:["conditioning"], p:{text:"", negative:""},
    f:[["text","正向提示词","textarea"],["negative","负向提示词","textarea"]]},
  local_empty_latent:{i:["model"], o:["latent"],
    p:{width:512, height:512, batch_size:1, latent_format:""},
    f:[["width","宽 (8 的倍数)","number"],["height","高 (8 的倍数)","number"],
       ["batch_size","批次","number"],
       ["latent_format","latent 格式 (留空=接模型/默认 sd15)","text"]]},
  local_ksampler:{i:["model","positive","negative_cond","latent"], o:["latent"],
    p:{prompt:"", negative:"", width:0, height:0, steps:20, cfg:7.0, seed:0,
       denoise:1.0, sampler:"euler", scheduler:"normal", batch_size:1},
    f:[["prompt","提示词 (未接 positive 时用)","textarea"],
       ["negative","负向提示词","textarea"],
       ["width","宽 (0=按 latent)","number"],["height","高 (0=按 latent)","number"],
       ["steps","步数","number"],["cfg","CFG","number"],["seed","seed","number"],
       ["control_after_generate","seed 生成后","select",
        ["fixed","randomize","increment","decrement"]],
       ["denoise","重绘强度 0-1","number"],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]],
       ["batch_size","批次","number"]]},
  local_vae_decode:{i:["model","latent"], o:["image"], p:{}, f:[]},
  local_vae_encode:{i:["model","image"], o:["latent"], p:{image_path:""},
    f:[["image_path","源图 (留空=接上游 image)","text"]]},
  local_t2i:{i:["model"], o:["image"],
    p:{prompt:"a cinematic photo", negative:"", width:512, height:512,
       steps:20, cfg:7.0, seed:0, sampler:"euler", scheduler:"normal"},
    f:[["prompt","提示词","textarea"],["negative","负向提示词","textarea"],
       ["width","宽","number"],["height","高","number"],["steps","步数","number"],
       ["cfg","CFG","number"],["seed","seed","number"],
       ["control_after_generate","seed 生成后","select",
        ["fixed","randomize","increment","decrement"]],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]]]},
  local_img2img:{i:["model","image"], o:["image"],
    p:{prompt:"", negative:"", image_path:"", width:0, height:0, steps:20,
       cfg:7.0, denoise:0.75, seed:0, sampler:"euler", scheduler:"normal"},
    f:[["prompt","提示词","textarea"],["negative","负向提示词","textarea"],
       ["image_path","源图 (留空=接上游 image)","text"],
       ["denoise","重绘强度 0-1","number"],["steps","步数","number"],
       ["cfg","CFG","number"],["seed","seed","number"],
       ["control_after_generate","seed 生成后","select",
        ["fixed","randomize","increment","decrement"]],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]]]},
  local_inpaint:{i:["model","image","mask"], o:["image"],
    p:{prompt:"", negative:"", image_path:"", mask_path:"", steps:20,
       cfg:7.0, denoise:0.75, seed:0, sampler:"euler", scheduler:"normal"},
    f:[["prompt","重绘提示词","textarea"],["negative","负向提示词","textarea"],
       ["image_path","原图 (留空=接上游 image)","text"],
       ["mask_path","遮罩 (留空=接上游 mask)","text"],
       ["denoise","重绘强度 0-1","number"],["steps","步数","number"],
       ["cfg","CFG","number"],["seed","seed","number"],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]]]},
  local_frames_t2i:{i:["model"], o:["frames"],
    p:{prompts:"", negative:"", width:512, height:512, steps:20, cfg:7.0,
       seed:0, sampler:"euler", scheduler:"normal", fps:8},
    f:[["prompts","每帧提示词 (换行或 | 分隔)","textarea"],
       ["negative","负向提示词","textarea"],
       ["width","宽","number"],["height","高","number"],["steps","步数","number"],
       ["cfg","CFG","number"],["seed","seed (每帧 +1)","number"],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]],
       ["fps","输出帧率","number"]]},
  local_frames_i2i:{i:["model","frames"], o:["frames"],
    p:{prompt:"", negative:"", steps:20, cfg:7.0, denoise:0.5, seed:0,
       sampler:"euler", scheduler:"normal", fps:8},
    f:[["prompt","重绘提示词","textarea"],["negative","负向提示词","textarea"],
       ["denoise","重绘强度 0-1","number"],["steps","步数","number"],
       ["cfg","CFG","number"],["seed","seed (每帧 +1)","number"],
       ["sampler","采样器","select",["euler","euler_ancestral","heun","ddim","dpmpp_2m","lms"]],
       ["scheduler","sigma 调度","select",["normal","karras","exponential","beta","ddim_uniform"]],
       ["fps","输出帧率","number"]]},
  local_model_info:{i:["model"], o:["model"], p:{}, f:[]},
  local_model_validate:{i:["model"], o:["model"], p:{}, f:[]},
  // ---- 自研本地 · 图像 / latent / 条件 ----
  local_image_load:{i:[], o:["image"], p:{image_path:""},
    f:[["image_path","图片路径","text"]]},
  local_image_scale:{i:["image"], o:["image"],
    p:{width:512, height:512, factor:0, mode:"stretch", bg:"black"},
    f:[["width","宽","number"],["height","高","number"],
       ["factor","倍数 (0=用宽高)","number"],
       ["mode","模式","select",["stretch","fit","crop","pad"]],
       ["bg","补边颜色","text"]]},
  local_image_crop:{i:["image"], o:["image"],
    p:{x:0, y:0, width:256, height:256, mode:"crop", bg:"black"},
    f:[["x","x","number"],["y","y","number"],["width","宽","number"],
       ["height","高","number"],["mode","模式","select",["crop","pad"]],
       ["bg","补边颜色","text"]]},
  local_image_composite:{i:["image","overlay","mask"], o:["image"],
    p:{opacity:1.0, mask_path:""},
    f:[["opacity","不透明度 0-1","number"],
       ["mask_path","遮罩路径 (留空=用 opacity)","text"]]},
  local_image_blend:{i:["image1","image2"], o:["image"], p:{factor:0.5},
    f:[["factor","混合比 0-1","number"]]},
  local_image_invert:{i:["image"], o:["image"], p:{}, f:[]},
  local_image_sharpen:{i:["image"], o:["image"],
    p:{radius:2.0, percent:150, threshold:3},
    f:[["radius","半径","number"],["percent","强度%","number"],
       ["threshold","阈值","number"]]},
  local_image_blur:{i:["image"], o:["image"], p:{radius:2.0},
    f:[["radius","高斯半径","number"]]},
  local_image_to_mask:{i:["image"], o:["mask"],
    p:{channel:"luma", invert:false},
    f:[["channel","通道","select",["luma","alpha","red","green","blue"]],
       ["invert","反相","bool"]]},
  local_mask_to_image:{i:["mask"], o:["image"], p:{}, f:[]},
  local_mask_composite:{i:["mask1","mask2"], o:["mask"], p:{op:"union"},
    f:[["op","组合","select",["union","intersect","subtract","xor"]]]},
  local_mask_blur:{i:["mask"], o:["mask"], p:{radius:4},
    f:[["radius","高斯半径","number"]]},
  local_mask_grow:{i:["mask"], o:["mask"], p:{radius:4},
    f:[["radius","扩张像素","number"]]},
  local_mask_threshold:{i:["mask"], o:["mask"], p:{threshold:128},
    f:[["threshold","阈值 0-255","number"]]},
  local_mask_invert:{i:["mask"], o:["mask"], p:{}, f:[]},
  local_image_pad:{i:["image"], o:["image"],
    p:{width:512, height:512, x:0, y:0, bg:"black"},
    f:[["width","宽","number"],["height","高","number"],["x","x","number"],
       ["y","y","number"],["bg","背景色","text"]]},
  local_image_rotate:{i:["image"], o:["image"], p:{angle:90, flip:""},
    f:[["angle","顺时针角度","select",[0,90,180,270]],
       ["flip","翻转","select",["","h","v"]]]},
  local_latent_batch:{i:["latent1","latent2","latent3","latent4"], o:["latent"],
    p:{}, f:[]},
  local_latent_upscale:{i:["latent"], o:["latent"], p:{factor:2},
    f:[["factor","放大倍数 >1","number"]]},
  local_latent_composite:{i:["latent1","latent2"], o:["latent"], p:{factor:0.5},
    f:[["factor","混合比 0-1","number"]]},
  local_latent_repeat:{i:["latent"], o:["latent"], p:{batch_size:2},
    f:[["batch_size","批次复制次数","number"]]},
  local_conditioning_combine:{i:["conditioning1","conditioning2"], o:["conditioning"],
    p:{ratio:0.5}, f:[["ratio","混合比 0-1","number"]]},
  local_conditioning_average:{i:["conditioning1","conditioning2","conditioning3","conditioning4"],
    o:["conditioning"], p:{}, f:[]},
  local_upscale_onnx:{i:["image"], o:["image"],
    p:{model_path:"", input_range:"0-1", tile_size:0, tile_pad:16},
    f:[["model_path","超分 ONNX 路径 (Real-ESRGAN 等)","text"],
       ["input_range","输入范围","select",["0-1","-1-1"]],
       ["tile_size","分块边长 (0=关闭, 超大图防爆显存)","number"],
       ["tile_pad","分块 halo 像素","number"]]},
  // ---- 本地 ComfyUI 后端 (API 格式 workflow; 需本机 ComfyUI 已启动) ----
  comfyui_run:{i:["workflow","image"], o:["video","image","out_path"],
    p:{workflow:{}, workflow_path:"", server:"", prompt:"", image_path:"",
       output_node:"", timeout:1800, poll_interval:1.0, filename_prefix:"comfy"},
    f:[["server","ComfyUI 地址 (留空=TUAN_COMFYUI_URL/8188)","text"],
       ["workflow_path","workflow 文件路径 (API 格式 JSON)","text"],
       ["workflow","workflow JSON (API 格式, 非 UI 格式)","json"],
       ["prompt","注入 {{prompt}} 的提示词","textarea"],
       ["image_path","注入 {{image}} 的图片 (留空=接上游 image)","text"],
       ["output_node","只取该节点输出 (可选)","text"],
       ["timeout","执行超时(秒)","number"],["poll_interval","轮询间隔(秒)","number"],
       ["filename_prefix","文件名前缀","text"]],
    note:"ComfyUI 需已启动; 用开发模式 Save (API Format) 导出 workflow"},
  // ---- 视频收尾 / 音频 / 转场 / 几何 / 调色 / 合成 ----
  video_save:{i:["video"], o:["video"], p:{filename_prefix:""},
    f:[["filename_prefix","文件名前缀 (留空=原地)","text"]]},
  video_preview:{i:["video"], o:["video"], p:{}, f:[]},
  video_extract_audio:{i:["video"], o:["audio"], p:{format:"m4a", bitrate:"192k"},
    f:[["format","格式","select",["m4a","wav","aac"]],["bitrate","码率","text"]]},
  video_add_audio:{i:["video","audio"], o:["video"],
    p:{mode:"replace", volume:1.0, audio_volume:1.0, loop:true, audio_path:""},
    f:[["mode","模式","select",["replace","mix"]],
       ["volume","原音轨音量","number"],["audio_volume","新音轨音量","number"],
       ["loop","循环音轨铺满视频","bool"],
       ["audio_path","音轨路径 (留空=接上游 audio)","text"]]},
  video_transition:{i:["video1","video2"], o:["video"], p:{type:"fade", duration:0.5, offset:0},
    f:[["type","转场","select",["fade","fadeblack","dissolve","pixelize",
       "wipeleft","wiperight","wipeup","wipedown","slideleft","slideright",
       "slideup","slidedown","circleopen","circleclose","zoomin","hblur"]],
       ["duration","转场时长(秒)","number"],
       ["offset","起始偏移 (0=首片结尾-时长)","number"]]},
  video_crop:{i:["video"], o:["video"],
    p:{mode:"crop", width:0, height:0, x:0, y:0, aspect_ratio:"", bg:"black"},
    f:[["mode","模式","select",["crop","pad","stretch"]],
       ["aspect_ratio","宽高比 (如 9:16, 可留空)","text"],
       ["width","宽 (0=按比例)","number"],["height","高 (0=按比例)","number"],
       ["x","裁剪 x","number"],["y","裁剪 y","number"],["bg","补边颜色","text"]]},
  video_rotate:{i:["video"], o:["video"], p:{rotate:90, flip:""},
    f:[["rotate","旋转","select",[0,90,180,270]],
       ["flip","翻转","select",["","h","v","both"]]]},
  video_color:{i:["video"], o:["video"],
    p:{brightness:0.0, contrast:1.0, saturation:1.0, gamma:1.0, hue:0.0},
    f:[["brightness","亮度 -1..1","number"],["contrast","对比度 0..3","number"],
       ["saturation","饱和度 0..3","number"],["gamma","gamma 0.1..10","number"],
       ["hue","色相 -180..180","number"]]},
  video_watermark:{i:["video","image"], o:["video"],
    p:{position:"bottomright", scale:0.2, opacity:1.0, margin:16, image_path:""},
    f:[["position","位置","select",["topleft","top","topright","left","center",
       "right","bottomleft","bottom","bottomright"]],
       ["scale","缩放 (≤1=视频宽度比例)","number"],["opacity","透明度 0-1","number"],
       ["margin","边距(px)","number"],
       ["image_path","水印图 (留空=接上游 image)","text"]]},
  video_loop:{i:["video"], o:["video"], p:{count:2},
    f:[["count","循环次数 (≥2)","number"]]},
  video_from_frames:{i:["frames","audio"], o:["video"], p:{fps:24, audio_path:""},
    f:[["fps","帧率","number"],["audio_path","音轨路径 (留空=接上游 audio)","text"]]},
  video_thumbnail:{i:["video"], o:["image"], p:{t:0, format:"png", width:0},
    f:[["t","时间点(秒)","number"],["format","格式","select",["png","jpg"]],
       ["width","宽 (0=原始)","number"]]},
  // ---- 团队协作 (共享任务板, 真实落盘 .tuan/task_board.json) ----
  team_task_create:{i:[], o:["task"],
    p:{title:"", assignee:"", desc:"", priority:"normal", actor:"graph"},
    f:[["title","任务标题","text"],["assignee","指派给 (成员 id, 留空=不指派)","text"],
       ["desc","描述","textarea"],
       ["priority","优先级","select",["low","normal","high","urgent"]],
       ["actor","操作者 (默认 graph)","text"]]},
  team_task_assign:{i:["task"], o:["task"],
    p:{task_id:"", assignee:"", actor:"graph"},
    f:[["task_id","任务 id (留空=接上游 task)","text"],
       ["assignee","改派给 (成员 id)","text"],["actor","操作者 (默认 graph)","text"]]},
  // ---- 视频增强 / 收尾 / ComfyUI 远端运行 ----
  comfyui_run:{i:["workflow","prompt","image"], o:["video"],
    p:{workflow_path:"", prompt:"", image_path:""},
    f:[["workflow_path","API 格式 workflow 路径","text"],["prompt","prompt 占位替换","textarea"],
       ["image_path","源图 (留空=接上游 image)","text"]],
    honest:"需本地 ComfyUI 服务 (COMFYUI_URL), 未配置时 fail-closed"},
  video_save:{i:["video"], o:["video"], p:{filename_prefix:""},
    f:[["filename_prefix","文件名前缀 (留空=原样)","text"]]},
  video_preview:{i:["video"], o:["video"], p:{}, f:[]},
  video_extract_audio:{i:["video"], o:["audio"], p:{format:"wav", bitrate:""},
    f:[["format","格式","select",["wav","m4a","aac"]],["bitrate","码率 (如 192k)","text"]]},
  video_add_audio:{i:["video","audio"], o:["video"],
    p:{audio_path:"", mode:"replace", volume:1.0, audio_volume:1.0},
    f:[["audio_path","音轨路径 (留空=接上游 audio)","text"],
       ["mode","模式","select",["replace","mix"]],["volume","新音轨音量","number"],
       ["audio_volume","原音轨音量 (mix)","number"]]},
  video_transition:{i:["video1","video2"], o:["video"],
    p:{type:"fade", duration:0.5, offset:0},
    f:[["type","转场类型","select",["fade","wipeleft","wiperight","slideleft","slideup","circleopen"]],
       ["duration","时长(秒)","number"],["offset","起点(秒, 0=自动)","number"]]},
  video_crop:{i:["video"], o:["video"],
    p:{mode:"crop", width:0, height:0, aspect_ratio:"", x:0, y:0, bg:"black"},
    f:[["mode","模式","select",["crop","pad","stretch"]],["width","宽 (0=自动)","number"],
       ["height","高 (0=自动)","number"],["aspect_ratio","宽高比 (如 9:16)","text"],
       ["bg","补边色","text"]]},
  video_rotate:{i:["video"], o:["video"], p:{rotate:90, flip:""},
    f:[["rotate","旋转","select",["90","180","270"]],["flip","翻转","select",["","h","v"]]]},
  video_color:{i:["video"], o:["video"],
    p:{brightness:0.0, contrast:1.0, saturation:1.0, gamma:1.0, hue:0.0},
    f:[["brightness","亮度 (-1..1)","number"],["contrast","对比度","number"],
       ["saturation","饱和度","number"],["gamma","gamma","number"],["hue","色相","number"]]},
  video_watermark:{i:["video","image"], o:["video"],
    p:{image_path:"", position:"bottom_right", scale:0.2, opacity:0.8, margin:20},
    f:[["image_path","水印图 (留空=接上游 image)","text"],
       ["position","位置","select",["top_left","top_right","bottom_left","bottom_right","center"]],
       ["scale","缩放 0-1","number"],["opacity","不透明度 0-1","number"],["margin","边距 px","number"]]},
  video_loop:{i:["video"], o:["video"], p:{count:2}, f:[["count","循环次数","number"]]},
  video_from_frames:{i:["images","audio"], o:["video"],
    p:{images:"", fps:24, audio_path:""},
    f:[["images","帧目录/序列 (留空=接上游)","text"],["fps","帧率","number"],
       ["audio_path","音轨路径 (可选)","text"]]},
  video_thumbnail:{i:["video"], o:["image"], p:{t:0, width:0, format:"jpg"},
    f:[["t","时间点(秒)","number"],["width","宽 (0=原始)","number"],
       ["format","格式","select",["jpg","png"]]]},
};
// 规范化到 NODE_META 契约 ({inputs, outputs, params}), 供 addNode/collectGraph 复用;
// 检查器字段仍留在 COMFY_META 里 (comfyBody 直接读 f/honest/note)。
for (const [t, m] of Object.entries(COMFY_META)) {
  NODE_META[t] = {inputs: m.i, outputs: m.o, params: m.p};
}

function nid(){ return "n" + (nextId++); }
function esc(s){ return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function isOn(v){ return v === true || String(v).toLowerCase() === "true" || String(v) === "1"; }

// ---- 撤销/重做: 每次结构性修改后压一份快照 ----
function snapshot(){ return JSON.stringify({nodes, edges, groups, nextId}); }
function pushHistory(){
  if(restoring) return;
  history = history.slice(0, historyIdx + 1);
  history.push(snapshot());
  if(history.length > 120) history.shift();
  historyIdx = history.length - 1;
}
function restoreHistory(s){
  restoring = true;
  try{
    const d = JSON.parse(s);
    nodes = d.nodes || {}; edges = d.edges || []; groups = d.groups || []; nextId = d.nextId || 1;
    selectedSet.clear(); selected = null; render();
  }finally{ restoring = false; }
}
function undo(){ if(historyIdx <= 0) return; historyIdx--; restoreHistory(history[historyIdx]); bar("已撤销", true); }
function redo(){ if(historyIdx >= history.length - 1) return; historyIdx++; restoreHistory(history[historyIdx]); bar("已重做", true); }

function addNode(type, x, y){
  const meta = NODE_META[type]; const id = nid();
  nodes[id] = {id, type, x, y, params:{...(meta.params||{})}, inputs:[...meta.inputs], outputs:[...meta.outputs]};
  selectedSet = new Set([id]); selected = id;
  pushHistory(); render();
}
function removeNode(id){
  edges = edges.filter(e => e.src !== id && e.dst !== id);
  delete nodes[id];
  selectedSet.delete(id); if(selected === id) selected = null;
  pushHistory(); render();
}
function render(){
  // 清理: 已不在 nodes 里的旧 DOM 节点 (applyGraph/清空后避免幽灵节点残留)
  [...canvas.querySelectorAll(".node")].forEach(el => { if(!nodes[el.id]) el.remove(); });
  // 分组框: 画在节点下层 (z-index 0)
  [...canvas.querySelectorAll(".group")].forEach(el => {
    if(!groups.some(g => g.id === el.id)) el.remove();
  });
  groups.forEach(g => {
    let gel = document.getElementById(g.id);
    if(!gel){
      gel = document.createElement("div");
      gel.className = "group"; gel.id = g.id;
      canvas.insertBefore(gel, canvas.firstChild);
    }
    gel.style.left = g.x+"px"; gel.style.top = g.y+"px";
    gel.style.width = g.w+"px"; gel.style.height = g.h+"px";
    gel.style.borderColor = g.color || "";
    gel.innerHTML = `<div class="gtitle" data-gdrag="${g.id}" title="拖动组框 (含组内节点)">${esc(g.title||"组")}</div>
      <span class="gdel" data-gdel="${g.id}" title="删除组框">✕</span>`;
    const titleEl = gel.querySelector("[data-gdrag]");
    titleEl.ondblclick = (ev) => {
      ev.stopPropagation();
      const v = prompt("组标题", g.title || "");
      if(v === null) return;
      g.title = v.trim(); pushHistory(); render();
    };
    titleEl.onmousedown = (ev) => {
      ev.stopPropagation();
      const sx = ev.clientX, sy = ev.clientY, gx = g.x, gy = g.y;
      const contained = Object.values(nodes).filter(n =>
        n.x + 100 >= g.x && n.x + 100 <= g.x + g.w &&
        n.y + 60 >= g.y && n.y + 60 <= g.y + g.h);
      const start = contained.map(n => ({n, x:n.x, y:n.y}));
      const mv = e2 => {
        const dx = e2.clientX - sx, dy = e2.clientY - sy;
        g.x = gx + dx; g.y = gy + dy;
        start.forEach(st => { st.n.x = st.x + dx; st.n.y = st.y + dy; });
        render();
      };
      const up = () => {
        document.removeEventListener("mousemove", mv);
        document.removeEventListener("mouseup", up);
        pushHistory();
      };
      document.addEventListener("mousemove", mv);
      document.addEventListener("mouseup", up);
    };
    gel.querySelector("[data-gdel]").onclick = (ev) => {
      ev.stopPropagation();
      groups = groups.filter(x => x.id !== g.id);
      pushHistory(); render();
    };
  });
  // nodes
  Object.values(nodes).forEach(n => {
    let el = document.getElementById(n.id);
    if(!el){
      el = document.createElement("div"); el.className="node"; el.id=n.id;
      el.addEventListener("mousedown", e => {
        if(e.target.closest(".ntools")) return;
        const additive = e.shiftKey || e.ctrlKey || e.metaKey;
        if(additive){
          if(selectedSet.has(n.id)) selectedSet.delete(n.id); else selectedSet.add(n.id);
        } else if(!selectedSet.has(n.id)){
          selectedSet = new Set([n.id]);
        }
        selected = selectedSet.has(n.id) ? n.id : ([...selectedSet].pop() || null);
        render();
        // 拖动所有选中节点 (多选整体移动)
        const start = {};
        selectedSet.forEach(id => { if(nodes[id]) start[id] = {x:nodes[id].x, y:nodes[id].y}; });
        const sx = e.clientX, sy = e.clientY;
        const mv = ev => {
          selectedSet.forEach(id => {
            const s = start[id]; if(!s) return;
            nodes[id].x = s.x + ev.clientX - sx;
            nodes[id].y = s.y + ev.clientY - sy;
          });
          render();
        };
        const up = () => {
          document.removeEventListener("mousemove", mv);
          document.removeEventListener("mouseup", up);
          pushHistory();
        };
        document.addEventListener("mousemove", mv); document.addEventListener("mouseup", up);
      });
      canvas.appendChild(el);
    }
    el.style.left = n.x+"px"; el.style.top = n.y+"px";
    if(n.params.__color) el.style.setProperty("--nc", n.params.__color);
    else el.style.removeProperty("--nc");
    el.classList.toggle("sel", selectedSet.has(n.id));
    // 阶段23: 按运行状态上色 (ok→绿 / failed→红)
    el.classList.toggle("ok", nodeStatus[n.id] === "ok");
    el.classList.toggle("failed", nodeStatus[n.id] === "failed");
    const bypassOn = isOn(n.params.bypass) || String(n.params.mode||"") === "bypass";
    const muteOn = isOn(n.params.mute) || String(n.params.mode||"") === "mute";
    el.classList.toggle("bypassed", bypassOn);
    el.classList.toggle("muted", muteOn);
    const meta = NODE_META[n.type];
    const title = String(n.params.__title || n.type);
    el.innerHTML = `<div class="hd"><span class="ntitle" data-title="${n.id}" title="双击重命名">${esc(title)}</span><span class="ntools">
        <span class="mode-btn ${bypassOn?"on":""}" data-mode="bypass" data-node="${n.id}" title="bypass: 透传输入">B</span>
        <span class="mode-btn ${muteOn?"on":""}" data-mode="mute" data-node="${n.id}" title="mute: 跳过此节点">M</span>
        <input type="color" class="ncolor" data-color="${n.id}" title="节点颜色"
               value="${n.params.__color || "#161b22"}">
        <span class="run-to" data-run="${n.id}" title="运行到此节点">▶</span>
        <span class="del" data-del="${n.id}">✕</span></span></div>
      <div class="bd">${meta.inputs.map((p,i)=>`<label>in·${esc(p)}</label><input data-in="${i}" value="">`).join("")}
      ${bodyFor(n)}</div>
      <div class="ports">${meta.inputs.map(p=>`<span class="port in" data-node="${esc(n.id)}" data-port="${esc(p)}" data-dir="in">${esc(p)}</span>`).join("")}
      ${meta.outputs.map(p=>`<span class="port" data-node="${esc(n.id)}" data-port="${esc(p)}" data-dir="out">${esc(p)}</span>`).join("")}</div>`;
    el.querySelectorAll("[data-del]").forEach(b => b.onclick = (ev) => { ev.stopPropagation(); removeNode(b.dataset.del); });
    el.querySelectorAll("[data-mode]").forEach(b => b.onclick = (ev) => {
      ev.stopPropagation();
      const id = b.dataset.node, key = b.dataset.mode;
      const other = key === "bypass" ? "mute" : "bypass";
      const on = !isOn(nodes[id].params[key]);
      nodes[id].params[key] = on;
      if(on) nodes[id].params[other] = false;
      delete nodes[id].params.mode;
      pushHistory(); render();
    });
    el.querySelectorAll("[data-color]").forEach(c => c.onchange = (ev) => {
      ev.stopPropagation();
      nodes[c.dataset.color].params.__color = c.value;
      pushHistory(); render();
    });
    el.querySelectorAll("[data-title]").forEach(t => t.ondblclick = (ev) => {
      ev.stopPropagation();
      const cur = nodes[t.dataset.title].params.__title || "";
      const val = prompt("节点标题 (留空=恢复类型名)", cur);
      if(val === null) return;
      nodes[t.dataset.title].params.__title = val.trim();
      pushHistory(); render();
    });
    el.querySelectorAll("[data-run]").forEach(b => b.onclick = (ev) => {
      ev.stopPropagation(); runToNode(b.dataset.run);
    });
    bindBody(n, el);
    bindPorts(n, el);
  });
  // edges (data-idx 携带该边在 edges 中的真实下标, 供"删除连线"用)
  edgeLayer.innerHTML = edges.map((e,i) => {
    const a = portPos(e.src, e.srcPort, "out"), b = portPos(e.dst, e.dstPort, "in");
    if(!a || !b) return "";
    const mx=(a.x+b.x)/2;
    return `<path d="M${a.x},${a.y} C${mx},${a.y} ${mx},${b.y} ${b.x},${b.y}" fill="none" stroke="rgba(79,156,255,.7)" stroke-width="2"/>
      <circle class="edge-x" cx="${(a.x+b.x)/2}" cy="${(a.y+b.y)/2}" r="7" data-idx="${i}">
        <title>删除连线</title></circle>`;
  }).join("") + `<path id="wireLine" d=""></path>`;
  edgeLayer.querySelectorAll("[data-idx]").forEach(c => c.addEventListener("mousedown", ev => {
    ev.stopPropagation();
    edges.splice(Number(c.dataset.idx), 1); pushHistory(); render();
  }));
}
function bodyFor(n){
  const p = n.params || {};
  switch(n.type){
    case "text": return `<label>content</label><input data-param="content" value="${esc(p.content||"")}">`;
    case "concat": return `<label>separator</label><input data-param="separator" value="${esc(p.separator||"")}">`;
    case "llm_call": return `<label>prompt</label><textarea data-param="prompt">${esc(p.prompt||"")}</textarea>
      <label>intent</label><input data-param="intent" value="${esc(p.intent||"")}">
      <label>provider_id</label><input data-param="provider_id" list="providerOptions" value="${esc(p.provider_id||"")}">
      <datalist id="providerOptions"></datalist>
      <label>max_tokens</label><input data-param="max_tokens" value="${esc(p.max_tokens||"")}">`;
    case "codeanim": return `<label>mode</label><select data-param="mode">
      <option value="frame" ${p.mode==="frame"?"selected":""}>单帧</option>
      <option value="render" ${p.mode==="render"?"selected":""}>整片</option></select>
      <label>t</label><input data-param="t" value="${esc(p.t??"")}">
      <label>fps</label><input data-param="fps" value="${esc(p.fps??"")}">
      <label>project_json (JSON)</label><textarea data-param="project_json" data-json="1">${esc(JSON.stringify(p.project_json||{width:640,height:360,fps:30,duration:2,nodes:[{type:"bg",start:0,end:2,props:{type:"solid"}}]}))}</textarea>`;
    case "diffusion_image": return `<label>prompt</label><textarea data-param="prompt">${esc(p.prompt||"")}</textarea>
      <label>model (留空=自动)</label><input data-param="model" value="${esc(p.model||"")}" list="imgModelOptions">
      <datalist id="imgModelOptions"></datalist>
      <label>width</label><input data-param="width" value="${esc(p.width??"")}">
      <label>height</label><input data-param="height" value="${esc(p.height??"")}">
      <label>steps (0=默认)</label><input data-param="steps" value="${esc(p.steps??"")}">
      <label>seed (0=随机)</label><input data-param="seed" value="${esc(p.seed??"")}">`;
    case "diffusion_video": return `<label>prompt</label><textarea data-param="prompt">${esc(p.prompt||"")}</textarea>
      <label>image_path (留空=T2V)</label><input data-param="image_path" value="${esc(p.image_path||"")}">
      <label>model (留空=自动)</label><input data-param="model" value="${esc(p.model||"")}" list="vidModelOptions">
      <datalist id="vidModelOptions"></datalist>
      <label>duration (秒)</label><input data-param="duration" value="${esc(p.duration??"")}">
      <label>aspect_ratio</label><select data-param="aspect_ratio">
        <option value="16:9" ${p.aspect_ratio==="16:9"?"selected":""}>16:9</option>
        <option value="9:16" ${p.aspect_ratio==="9:16"?"selected":""}>9:16</option>
        <option value="1:1" ${p.aspect_ratio==="1:1"?"selected":""}>1:1</option></select>`;
    case "audio_tts": return `<label>text</label><textarea data-param="text">${esc(p.text||"")}</textarea>
      <label>voice (留空=默认)</label><input data-param="voice" value="${esc(p.voice||"")}">
      <label>lang</label><select data-param="lang">
        <option value="zh" ${p.lang==="zh"?"selected":""}>中文</option>
        <option value="en" ${p.lang==="en"?"selected":""}>English</option></select>
      <label>engine</label><select data-param="engine">
        <option value="auto" ${p.engine==="auto"?"selected":""}>自动</option>
        <option value="synth" ${p.engine==="synth"?"selected":""}>内置 (离线)</option>
        <option value="edge-tts" ${p.engine==="edge-tts"?"selected":""}>edge-tts</option>
        <option value="pyttsx3" ${p.engine==="pyttsx3"?"selected":""}>pyttsx3</option></select>`;
    case "audio_music": return `<label>duration (秒)</label><input data-param="duration" value="${esc(p.duration??"")}">
      <label>freq (Hz)</label><input data-param="freq" value="${esc(p.freq??"")}">
      <label>waveform</label><select data-param="waveform">
        <option value="sine" ${p.waveform==="sine"?"selected":""}>正弦</option>
        <option value="square" ${p.waveform==="square"?"selected":""}>方波</option>
        <option value="triangle" ${p.waveform==="triangle"?"selected":""}>三角</option></select>
      <label>volume (0-1)</label><input data-param="volume" value="${esc(p.volume??"")}">`;
    case "video_encode": return `<label>fps</label><input data-param="fps" value="${esc(p.fps??"")}">
      <label>duration (单图循环秒数)</label><input data-param="duration" value="${esc(p.duration??"")}">
      <small style="color:var(--muted);font-size:11px;">接入: image(可多上游) + audio</small>`;
    case "media_save": return `<small style="color:var(--muted);font-size:11px;">复制上游媒体产物到 workspace/media/</small>`;
    default: return comfyBody(n);
  }
}
// 数据驱动检查器: 按 COMFY_META[n.type].f 渲染字段 (ComfyUI 右侧检查器体验)。
function comfyField(f, p){
  const k = f[0], label = f[1], type = f[2], opts = f[3] || [];
  const v = p[k];
  const val = (v==null ? "" : (type==="json" && typeof v!=="string" ? JSON.stringify(v, null, 2) : String(v)));
  if(type === "textarea") return `<label>${esc(label)}</label><textarea data-param="${esc(k)}">${esc(val)}</textarea>`;
  if(type === "json") return `<label>${esc(label)}</label><textarea data-param="${esc(k)}" data-json="1">${esc(val)}</textarea>`;
  if(type === "bool"){
    const truth = (v===true || String(v).toLowerCase()==="true" || String(v)==="1");
    return `<label>${esc(label)}</label><select data-param="${esc(k)}">
      <option value="true" ${truth?"selected":""}>true</option>
      <option value="false" ${truth?"":"selected"}>false</option></select>`;
  }
  if(type === "select") return `<label>${esc(label)}</label><select data-param="${esc(k)}">${
      opts.map(o => `<option value="${esc(o)}" ${val===String(o)?"selected":""}>${esc(o)}</option>`).join("")
    }</select>`;
  if(type === "number") return `<label>${esc(label)}</label><input data-param="${esc(k)}" type="number" value="${esc(val)}">`;
  return `<label>${esc(label)}</label><input data-param="${esc(k)}" value="${esc(val)}">`;
}
function comfyBody(n){
  const m = COMFY_META[n.type]; if(!m) return "";
  const p = n.params || {};
  let html = (m.f || []).map(f => comfyField(f, p)).join("");
  if(m.honest) html += `<small style="color:var(--danger,var(--accent));font-size:11px;">⚠ ${esc(m.honest)}</small>`;
  if(m.note) html += `<small style="color:var(--muted);font-size:11px;">${esc(m.note)}</small>`;
  return html;
}
function bindBody(n, el){
  el.querySelectorAll("[data-param]").forEach(inp => {
    inp.oninput = () => {
      let v = inp.value;
      if(inp.dataset.json){ try{ v = JSON.parse(v); }catch(e){ return; } }
      n.params[inp.dataset.param] = v;
    };
    inp.onchange = () => pushHistory();  // 参数改动进入撤销栈 (input 阶段太密)
  });
  el.querySelectorAll("[data-in]").forEach(inp => {
    inp.oninput = () => { /* input ports read from edges at runtime; free-form text ignored */ };
  });
}
function portPos(id, port, dir){
  const n = nodes[id]; if(!n) return null;
  const el = document.getElementById(id); if(!el) return null;
  const ports = el.querySelectorAll(".port");
  let idx = -1;
  if(dir==="out"){ const outs=[...el.querySelectorAll(".port:not(.in)")]; idx = outs.findIndex(x=>x.textContent===port); }
  else { const ins=[...el.querySelectorAll(".port.in")]; idx = ins.findIndex(x=>x.textContent===port); }
  const r = el.getBoundingClientRect(), cr = canvas.getBoundingClientRect();
  const base = ports[idx] ? ports[idx].getBoundingClientRect() : null;
  if(base){ return {x: base.left-cr.left+base.width/2, y: base.top-cr.top+base.height/2}; }
  return {x: n.x+ (dir==="out"?200:0), y: n.y+30};
}

// ---- 端口连边: 按住输出/输入端口拖到对端端口, 松手即连 ----
const ghost = $("#ghost");
function bindPorts(n, el){
  el.querySelectorAll(".port").forEach(sp => {
    sp.addEventListener("mousedown", e => {
      e.stopPropagation();
      pending = {from: sp.dataset.dir, node: n.id, port: sp.dataset.port};
      ghost.style.display = "block";
      ghost.style.left = (e.clientX-9)+"px"; ghost.style.top = (e.clientY-9)+"px";
    });
  });
}
function dropTarget(e){
  const el = e.target && e.target.closest ? e.target.closest(".port") : null;
  if(!el) return null;
  return {from: el.dataset.dir, node: el.dataset.node, port: el.dataset.port};
}
function wire(a, b){
  if(!a || !b || a.from === b.from || a.node === b.node) return false;
  const out = a.from === "out" ? a : b, inn = a.from === "out" ? b : a;
  if(edges.some(x => x.src===out.node && x.srcPort===out.port && x.dst===inn.node && x.dstPort===inn.port)) return false;
  edges.push({src: out.node, srcPort: out.port, dst: inn.node, dstPort: inn.port});
  bar(`已连边: ${out.node}.${out.port} → ${inn.node}.${inn.port}`, true);
  pushHistory(); render();
  return true;
}
document.addEventListener("mousemove", e => {
  if(!pending) return;
  ghost.style.left = (e.clientX-9)+"px"; ghost.style.top = (e.clientY-9)+"px";
  // 实时预览待连边 (虚线跟随光标)
  const start = portPos(pending.node, pending.port, pending.from);
  if(start){
    const cr = canvas.getBoundingClientRect();
    const d = `M${start.x},${start.y} L${e.clientX-cr.left},${e.clientY-cr.top}`;
    document.querySelector("#wireLine").setAttribute("d", d);
  }
});
document.addEventListener("mouseup", e => {
  if(!pending) return;
  const src = pending; pending = null;
  ghost.style.display = "none";
  const wl = document.querySelector("#wireLine"); if(wl) wl.setAttribute("d", "");
  wire(src, dropTarget(e));
});
document.addEventListener("keydown", e => {
  if(e.key !== "Escape" || !pending) return;
  pending = null; ghost.style.display = "none";
  const wl = document.querySelector("#wireLine"); if(wl) wl.setAttribute("d", "");
  render();
});

// ---- 拖放创建 ----
document.querySelectorAll(".palette-item").forEach(item => {
  item.addEventListener("dragstart", e => e.dataTransfer.setData("text/plain", item.dataset.type));
});
canvas.addEventListener("dragover", e => e.preventDefault());
canvas.addEventListener("drop", e => {
  e.preventDefault();
  const type = e.dataTransfer.getData("text/plain");
  const r = canvas.getBoundingClientRect();
  addNode(type, e.clientX - r.left - 20, e.clientY - r.top - 10);
});

// ---- 调色板搜索 ----
$("#paletteSearch").oninput = e => {
  const q = String(e.target.value || "").toLowerCase();
  document.querySelectorAll(".palette-item").forEach(it => {
    it.style.display = it.textContent.toLowerCase().includes(q) ? "" : "none";
  });
};
// ---- 画布空白处点击取消选择 ----
canvas.addEventListener("mousedown", e => {
  if(e.target === canvas){ selectedSet.clear(); selected = null; render(); }
});
// ---- 快捷键: 撤销/重做/复制/粘贴/全选/删除/取消选择 ----
document.addEventListener("keydown", e => {
  const tag = (e.target && e.target.tagName || "").toLowerCase();
  if(tag === "input" || tag === "textarea" || tag === "select") return;
  const mod = e.ctrlKey || e.metaKey;
  const key = String(e.key || "").toLowerCase();
  if(mod && key === "z"){ e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
  if(mod && key === "y"){ e.preventDefault(); redo(); return; }
  if(mod && key === "c"){ e.preventDefault(); copySelection(); return; }
  if(mod && key === "v"){ e.preventDefault(); pasteClipboard(); return; }
  if(mod && key === "a"){
    e.preventDefault(); selectedSet = new Set(Object.keys(nodes)); selected = null; render(); return;
  }
  if(key === "delete" || key === "backspace"){
    if(selectedSet.size){ e.preventDefault(); [...selectedSet].forEach(removeNode); }
    return;
  }
  if(key === "escape"){ selectedSet.clear(); selected = null; render(); }
});

// ---- 图序列化 (字段名须与 graph_api._from_dict_with_cache 的契约一致) ----
function collectGraph(){
  return { name: $("#gname").value || "demo", nodes: Object.values(nodes).map(n => ({
      node_id:n.id, ntype:n.type, params:n.params, x:n.x, y:n.y,
      inputs:(NODE_META[n.type].inputs||[]).map(p => ({name:p, ptype:"any"})),
      outputs:(NODE_META[n.type].outputs||[]).map(p => ({name:p, ptype:"any"})),
    })),
    edges: edges.map(e => ({src_node:e.src, src_port:e.srcPort, dst_node:e.dst, dst_port:e.dstPort})),
    groups: groups.map(g => ({...g})),
  };
}
async function api(path, opts){ const r = await fetch(path, opts); return r.json(); }

$("#saveBtn").onclick = async () => {
  const id = $("#gname").value.trim() || "demo";
  const data = collectGraph();
  const res = await api("/api/graph/save", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({id, data})});
  bar(res.ok ? "已保存 "+id : "保存失败: "+(res.error||""), res.ok);
  refreshList();
};
$("#validateBtn").onclick = async () => {
  const id = $("#gname").value.trim() || "demo";
  const res = await api("/api/graph/get?id="+encodeURIComponent(id));
  if(!res.ok){ bar("未找到图 "+id, false); return; }
  const v = await api("/api/graph/validate?id="+encodeURIComponent(id));
  bar(v.ok && v.valid ? "图合法" : "校验失败: "+(v.error||""), v.ok && v.valid);
};
function clearResults(){
  $("#logs").innerHTML=""; $("#nodeOuts").innerHTML=""; $("#media").innerHTML="";
  nodeStatus = {};  // 阶段23: 运行前清空节点状态
  lastMedia = null; updateMediaBar();
}
// 统一渲染一次运行结果 (同步 /api/graph/run 与后台任务共用)
function renderRunResult(res){
  // 阶段23: 按 logs 权威状态给节点上色 (ok→绿 / failed→红)
  (res.logs||[]).forEach(l => { if(l.node_id && l.status) nodeStatus[l.node_id] = (l.status==="ok"||l.status==="completed") ? "ok" : (l.status==="failed" ? "failed" : ""); });
  render();
  if(!res.ok){ bar("运行失败 (fail-closed): "+(res.error||""), false); showLog({node_id:"-",status:"failed",message:res.error}); refreshRuns(); return; }
  bar("运行成功 · "+Object.keys(res.results||{}).length+" 节点", true);
  refreshRuns();
  (res.logs||[]).forEach(showLog);
  Object.entries(res.results||{}).forEach(([k,v]) => showOut(k,v));
  // 找 codeanim / diffusion / audio / 视频节点产物 → 预览 (用 media_rel 拼 /api/media)
  Object.entries(res.results||{}).forEach(([k,v]) => {
    if(v && (v.media_rel || v.out_path || (v.png_data_url&&v.png_data_url.startsWith("data:")))){
      const rel = String(v.media_rel || v.out_path || "");
      const isVid = /\\.(mp4|webm|mov|mkv|avi|gif)$/i.test(rel);
      const isAud = /\\.(wav|mp3|ogg|flac|m4a|aac)$/i.test(rel);
      let url = null, name = k+".bin", ctype = "application/octet-stream";
      if(v.media_rel){
        url = "/api/media?path="+encodeURIComponent(v.media_rel);
        name = v.media_rel.split(/[\\/]/).pop();
        ctype = isVid ? "video/mp4" : (isAud ? "audio/wav" : "image/png");
        $("#media").innerHTML += isVid
          ? `<video controls src="${url}"></video>`
          : (isAud ? `<audio controls src="${url}"></audio>`
                   : `<img src="${url}">`);
      } else if(isVid){
        $("#media").innerHTML += `<video controls src="${esc(v.out_path)}"></video>`;
        url = v.out_path; name = k+".mp4"; ctype = "video/mp4";
      } else if(isAud){
        $("#media").innerHTML += `<audio controls src="${esc(v.out_path)}"></audio>`;
        url = v.out_path; name = k+".wav"; ctype = "audio/wav";
      } else {
        $("#media").innerHTML += `<img src="${esc(v.png_data_url||v.out_path)}">`;
        url = v.out_path || v.png_data_url; name = k+".png"; ctype = "image/png";
      }
      if(url) lastMedia = {url, name, ctype};
    }
  });
  // seed 生成后控制 (ComfyUI control_after_generate)
  Object.entries(res.results||{}).forEach(([k, v]) => {
    const n = nodes[k];
    if(!n || !v || typeof v !== "object") return;
    const mode = n.params.control_after_generate;
    if(!mode || mode === "fixed") return;
    const seed = Number(v.seed ?? n.params.seed ?? 0);
    if(!Number.isFinite(seed)) return;
    if(mode === "randomize") n.params.seed = Math.floor(Math.random() * 2147483647);
    else if(mode === "increment") n.params.seed = seed + 1;
    else if(mode === "decrement") n.params.seed = seed - 1;
  });
  render();
  updateMediaBar();
}
// ---- 复制 / 粘贴 / 多选删除 ----
function copySelection(){
  const ids = [...selectedSet];
  if(!ids.length) return;
  const ns = ids.map(id => ({...nodes[id], params:{...(nodes[id].params||{})}}));
  const internal = edges.filter(e => selectedSet.has(e.src) && selectedSet.has(e.dst));
  clipboard = {nodes: ns, edges: internal};
  bar(`已复制 ${ids.length} 个节点`, true);
}
function pasteClipboard(){
  if(!clipboard) return;
  const map = {}, offset = 40;
  const pasted = [];
  clipboard.nodes.forEach(src => {
    const id = nid(); map[src.id] = id;
    nodes[id] = {...src, id, x: src.x + offset, y: src.y + offset,
                 params: {...(src.params||{})}};
    pasted.push(id);
  });
  clipboard.edges.forEach(e => {
    if(map[e.src] && map[e.dst]) {
      edges.push({src: map[e.src], srcPort: e.srcPort,
                  dst: map[e.dst], dstPort: e.dstPort});
    }
  });
  selectedSet = new Set(pasted);
  selected = pasted[0] || null;
  pushHistory(); render();
  bar(`已粘贴 ${pasted.length} 个节点`, true);
}
// ---- 运行到某节点 (只跑目标 + 全部上游) ----
async function runToNode(id){
  const data = collectGraph();
  clearResults();
  const res = await api("/api/graph/run", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({data, graph_id: $("#gname").value.trim() || "demo",
                          name: $("#gname").value.trim() || "demo",
                          targets: [id]})});
  renderRunResult(res);
}
$("#newGroupBtn").onclick = () => {
  let x = 40, y = 60, w = 400, h = 300;
  const ids = [...selectedSet];
  if(ids.length){
    const xs = ids.map(id => nodes[id].x), ys = ids.map(id => nodes[id].y);
    x = Math.min(...xs) - 20; y = Math.min(...ys) - 40;
    w = Math.max(...xs) - Math.min(...xs) + 240;
    h = Math.max(...ys) - Math.min(...ys) + 220;
  }
  const title = prompt("组标题", "组 " + (groups.length + 1));
  if(title === null) return;
  groups.push({id:"g"+Date.now(), title:title||"组", x, y,
               w:Math.max(160,w), h:Math.max(100,h), color:"#2b3440"});
  pushHistory(); render();
};
$("#clearCacheBtn").onclick = async () => {
  const res = await api("/api/graph/cache/clear", {method:"POST",
    headers:{"Content-Type":"application/json"}, body:"{}"});
  bar(res.ok ? `已清空 ${res.cleared} 条图缓存` : "清缓存失败: "+(res.error||""), !!res.ok);
};
$("#runBtn").onclick = async () => {
  const data = collectGraph();
  clearResults();
  const res = await api("/api/graph/run", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({data, graph_id: $("#gname").value.trim() || "demo",
                          name: $("#gname").value.trim() || "demo"})});
  renderRunResult(res);
};
// ---- 后台运行: 长耗时视频生成不阻塞页面, 轮询任务状态 ----
let pollTimer = null, pollJobId = null, pollRunId = null;
function stopPolling(){ if(pollTimer){ clearInterval(pollTimer); pollTimer = null; } pollRunId = null; }
$("#runAsyncBtn").onclick = async () => {
  const data = collectGraph();
  clearResults(); stopPolling();
  const res = await api("/api/graph/submit", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({data, graph_id: $("#gname").value.trim() || "demo",
                          name: $("#gname").value.trim() || "demo"})});
  if(!res.ok){ bar("提交后台任务失败: "+(res.error||""), false); return; }
  pollJobId = res.job_id; pollRunId = res.run_id || null;
  bar("已提交后台任务 "+pollJobId+" · 运行中…", true);
  pollTimer = setInterval(async () => {
    const r = await api("/api/graph/job?id="+encodeURIComponent(pollJobId));
    if(!r.ok){ stopPolling(); bar("查询后台任务失败: "+(r.error||""), false); return; }
    const job = r.job || {};
    if(job.status === "pending" || job.status === "running"){
      let ptext = "";
      if(pollRunId){
        try{
          const pr = await api("/api/local/progress?key="+encodeURIComponent(pollRunId));
          const p = pr.progress || {};
          if(p.total){
            ptext = ` · ${p.node_id||"node"} ${p.current}/${p.total}` +
                    (p.message === "sampling" ? " · 采样" : "");
          }
        }catch(err){ /* 进度不可用时忽略 */ }
      }
      bar(`后台运行中 · ${job.status}${ptext} · ${Math.round(job.elapsed||0)}s`, true);
      return;
    }
    stopPolling();
    if(job.status === "done"){
      const out = job.result || {};
      renderRunResult({ok:true, results:out.results, logs:out.logs, nodes:out.nodes});
      bar("后台运行完成 · "+Object.keys(out.results||{}).length+" 节点", true);
    } else {
      bar("后台运行失败 (fail-closed): "+(job.error||""), false);
      showLog({node_id:"-", status:"failed", message:job.error});
      refreshRuns();
    }
  }, 1000);
};
$("#cancelBtn").onclick = async () => {
  if(!pollJobId){ bar("没有正在跟踪的后台任务", false); return; }
  const res = await api("/api/graph/cancel", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({job_id: pollJobId})});
  stopPolling();
  bar(res.ok ? "已请求取消 "+pollJobId : "取消失败: "+(res.error||""), !!res.ok);
};
function updateMediaBar(){
  const barEl = $("#mediaBar"); const btn = $("#downloadBtn");
  if(lastMedia){ barEl.style.display="block"; btn.href = lastMedia.url; btn.download = lastMedia.name; btn.textContent = "⬇ 下载 "+lastMedia.name; }
  else { barEl.style.display="none"; btn.removeAttribute("href"); }
}
$("#clearBtn").onclick = () => {
  nodes={}; edges=[]; groups=[]; nextId=1; selectedSet.clear(); selected=null;
  pushHistory(); render();
};
$("#loadBtn").onclick = async () => {
  const id = $("#graphList").value; if(!id) return;
  const res = await api("/api/graph/get?id="+encodeURIComponent(id));
  if(!res.ok){ bar("未找到图 "+id, false); return; }
  applyGraph(id, res.graph);
};
$("#presetBtn").onclick = async () => {
  const id = $("#presetList").value; if(!id) return;
  const res = await api("/api/graph/preset?id="+encodeURIComponent(id));
  if(!res.ok){ bar("未找到示例 "+id+": "+(res.error||""), false); return; }
  const pre = res.preset || {};
  applyGraph(id, {name: pre.name || id, data: pre.data || {}});
  bar(`已载入示例「${pre.name || id}」· 点「运行」即可出结果`, true);
  // 载入示例 → 自动落盘为自定义图 (presets→自定义图持久化闭环, 供「加载图」复用)
  const saved = await api("/api/graph/save", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({id, data: collectGraph()})});
  if(saved.ok){ refreshList(); bar(`已载入示例「${pre.name || id}」· 已同步保存为自定义图 ${id}`, true); }
  else { bar(`已载入示例「${pre.name || id}」· 自动保存失败: ${saved.error||""}`, false); }
};
$("#runsBtn").onclick = async () => {
  const rid = $("#runsList").value; if(!rid) return;
  const res = await api("/api/graph/runlog?id="+encodeURIComponent(rid));
  if(!res.ok){ bar("未找到运行记录 "+rid, false); return; }
  const rec = res.run || {};
  const data = rec.data || {nodes:[],edges:[]};
  const gid = rec.graph_id || "replay";
  applyGraph(gid, {name: rec.name || gid, data});
  bar(`已载入运行记录 ${rec.ok?"✓":"✗"} · ${rec.name||gid} (${data.nodes?.length||0}节点) · 点「运行」复现`, true);
};
// 把序列化图数据填进画布 (载入图 / 载入示例共用)
function applyGraph(id, graph){
  $("#gname").value = id;
  const data = graph.data || graph || {};
  nodes={}; edges=[]; groups=[]; nextId=1;
  (data.nodes||[]).forEach(n => {
    nodes[n.node_id] = {
      id:n.node_id, type:n.ntype,
      x: n.x != null ? n.x : 40+(nextId%5)*240,
      y: n.y != null ? n.y : 60+Math.floor(nextId/5)*90,
      params:n.params||{}, inputs:(n.inputs||[]).map(p=>p.name),
      outputs:(n.outputs||[]).map(p=>p.name)};
    nextId++;
  });
  edges = (data.edges||[]).map(e => ({
    src: e.src_node!==undefined? e.src_node : e.src,
    srcPort: e.src_port!==undefined? e.src_port : e.srcPort,
    dst: e.dst_node!==undefined? e.dst_node : e.dst,
    dstPort: e.dst_port!==undefined? e.dst_port : e.dstPort,
  }));
  groups = (data.groups||[]).map(g => ({...g}));
  if(!groups.length) autoLayout();  // 阶段24: 按 DAG 拓扑分层排列, 避免堆叠
  selectedSet.clear(); selected = null;
  pushHistory();
  render();
}
// 阶段24: 自动布局 — 按拓扑深度分层 (左→右), 同层内纵向排布
function autoLayout(){
  const ids = Object.keys(nodes); if(!ids.length) return;
  const level = {}; ids.forEach(id=>level[id]=0);
  // Kahn 求层深: dst 层 = max(dst 层, src 层+1)
  const indeg = {}; ids.forEach(id=>indeg[id]=0);
  const adj = {}; ids.forEach(id=>adj[id]=[]);
  edges.forEach(e => { if(adj[e.src] && level[e.dst]!==undefined){ adj[e.src].push(e.dst); indeg[e.dst]=(indeg[e.dst]||0)+1; } });
  let q = ids.filter(id => (indeg[id]||0)===0);
  while(q.length){
    const nq=[];
    q.forEach(id => (adj[id]||[]).forEach(dst => {
      level[dst] = Math.max(level[dst]||0, (level[id]||0)+1);
      indeg[dst]--; if(indeg[dst]===0) nq.push(dst);
    }));
    q=nq;
  }
  // 按层分组
  const byLevel = {}; ids.forEach(id => { const L=level[id]||0; (byLevel[L]=byLevel[L]||[]).push(id); });
  const gapX=230, gapY=80, padX=40, padY=40;
  const maxRows = Math.max(...Object.values(byLevel).map(a=>a.length), 1);
  Object.keys(byLevel).forEach(L => {
    const row = byLevel[L];
    row.forEach((id, i) => {
      nodes[id].x = padX + (+L)*gapX;
      nodes[id].y = padY + i*gapY + (maxRows-row.length)*gapY/2;
    });
  });
}
async function refreshList(){
  const res = await api("/api/graph/list");
  const sel = $("#graphList"); sel.innerHTML = "";
  (res.graphs||[]).forEach(g => { const o=document.createElement("option"); o.value=g.id; o.textContent=g.name+" ("+g.nodes+"节点)"; sel.appendChild(o); });
}
async function refreshPresets(){
  const res = await api("/api/graph/presets");
  const sel = $("#presetList"); sel.innerHTML = "";
  (res.presets||[]).forEach(p => { const o=document.createElement("option");
    o.value=p.id; o.textContent=p.name+" ("+p.nodes+"节点/"+p.edges+"连线)"; sel.appendChild(o); });
}
async function refreshRuns(){
  const res = await api("/api/graph/runs");
  const sel = $("#runsList"); sel.innerHTML = "";
  (res.runs||[]).slice(0,20).forEach(r => {
    const o=document.createElement("option"); o.value=r.run_id;
    const t = new Date(r.ts||0); const hm = `${String(t.getHours()).padStart(2,"0")}:${String(t.getMinutes()).padStart(2,"0")}`;
    o.textContent = `${hm} · ${r.ok?"✓":"✗"} ${r.name||r.graph_id||"未命名"} (${Object.keys(r.summary?.node_states||{}).length||"?"}节点)`;
    sel.appendChild(o);
  });
}
// 拉取可用模型目录, 填充 llm_call/diffusion_* 的下拉提示
async function refreshProviders(){
  try{
    const res = await api("/api/graph/models");
    const dl = $("#providerOptions"); if(dl){ dl.innerHTML = "";
      (res.providers||[]).forEach(p => { const o=document.createElement("option"); o.value=p.provider; o.textContent=p.label; dl.appendChild(o); }); }
    const dlImg = $("#imgModelOptions"); if(dlImg){ dlImg.innerHTML = "";
      (res.image_models||[]).forEach(m => { const o=document.createElement("option"); o.value=m.model; o.textContent=m.label; dlImg.appendChild(o); }); }
    const dlVid = $("#vidModelOptions"); if(dlVid){ dlVid.innerHTML = "";
      (res.video_models||[]).forEach(m => { const o=document.createElement("option"); o.value=m.model; o.textContent=m.label; dlVid.appendChild(o); }); }
  }catch(e){ /* 面板不可用时静默 */ }
}
function bar(msg, ok){ $("#bars").innerHTML = `<div class="bar ${ok?"ok":"err"}">${esc(msg)}</div>`; }
// ---- 图导出/导入 JSON (阶段21): 工作台图可移植, 与 collectGraph 契约一致 ----
$("#exportBtn").onclick = () => {
  const data = collectGraph();
  data.name = $("#gname").value || "demo";
  const blob = new Blob([JSON.stringify(data, null, 2)], {type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = ($("#gname").value || "graph") + ".json";
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(a.href);
  bar("已导出 "+a.download+" (JSON)", true);
};
$("#comfyExportBtn").onclick = async () => {
  const res = await api("/api/local/workflow/export", {method:"POST",
    headers:{"Content-Type":"application/json"},
    body: JSON.stringify({graph: collectGraph(), strict: false})});
  if(!res.ok){ bar("ComfyUI 导出失败: "+(res.error||""), false); return; }
  const blob = new Blob([JSON.stringify(res.workflow, null, 2)],
                        {type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = ($("#gname").value || "workflow") + "_comfy.json";
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(a.href);
  bar(`已导出 ComfyUI API workflow (${res.exported_nodes}/${res.source_nodes} 节点)` +
      (res.warnings && res.warnings.length ? ` · ${res.warnings.length} 条提示` : ""), true);
  (res.warnings || []).slice(0, 3).forEach(w =>
    showLog({node_id:"comfy", status:"", message:w}));
};
$("#comfyImportBtn").onclick = () => $("#comfyImportFile").click();
$("#comfyImportFile").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  if(!f) return;
  try{
    const wf = JSON.parse(await f.text());
    const res = await api("/api/local/workflow/convert", {method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify({workflow: wf, strict: false})});
    if(!res.ok){ bar("ComfyUI 转换失败: "+(res.error||""), false); return; }
    applyGraph("comfy_import", {name:"comfy_import",
      data:{nodes: res.nodes || [], edges: res.edges || []}});
    bar(`已转换 ComfyUI workflow: ${res.mapped_nodes}/${res.source_nodes} 节点` +
        (res.warnings && res.warnings.length ? ` · ${res.warnings.length} 条提示` : ""), true);
    (res.warnings || []).slice(0, 3).forEach(w =>
      showLog({node_id:"comfy", status:"", message:w}));
  }catch(err){ bar("ComfyUI 导入失败: "+err.message, false); }
  e.target.value = "";
};
$("#importBtn").onclick = () => $("#importFile").click();
$("#importFile").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  if(!f) return;
  try{
    const text = await f.text();
    const data = JSON.parse(text);
    if(!data || !Array.isArray(data.nodes) || !Array.isArray(data.edges)) throw new Error("缺 nodes/edges 数组");
    applyGraph(data.name || "imported", {name: data.name || "imported", data});
    bar("已导入 JSON: "+(data.name||"imported")+" ("+data.nodes.length+"节点/"+(data.edges||[]).length+"连线) · 点「保存」落盘", true);
  }catch(err){ bar("导入失败: "+err.message, false); }
  e.target.value = "";
};
function showLog(l){ $("#logs").innerHTML += `<div class="log-item ${l.status==="ok"?"ok":(l.status==="failed"?"failed":"")}">${esc(l.node_id)}·${esc(l.status)}${l.message?": "+esc(l.message):""}</div>`; }
function showOut(k,v){
  let txt = typeof v==="string"?v:(v && v.text? v.text : JSON.stringify(v).slice(0,300));
  $("#nodeOuts").innerHTML += `<div class="node-out"><b>${esc(k)}</b><br>${esc(txt)}</div>`;
}
// ---- 媒体上传: 原始字节流 → workspace/media/uploads/ ----
$("#uploadBtn").onclick = () => $("#uploadFile").click();
$("#uploadFile").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  if(!f) return;
  try{
    const r = await fetch("/api/media/upload", {method:"POST",
      headers:{"X-Tuan-Filename": f.name, "Content-Type": f.type || "application/octet-stream"},
      body: f});
    const res = await r.json();
    if(!res.ok){ bar("上传失败: "+(res.error||""), false); return; }
    const path = res.path || res.media_rel;
    // 若当前选中节点有对应参数, 自动填入 (video_load.video_path / img2img.image_path / ...)
    const n = selected && nodes[selected];
    if(n){
      const keys = res.kind === "video" ? ["video_path","overlay_path"]
                 : (res.kind === "audio" ? ["audio_path"] : ["image_path","overlay_path"]);
      const key = keys.find(k => Object.prototype.hasOwnProperty.call(n.params||{}, k));
      if(key){ n.params[key] = path; render(); bar(`已上传并填入 ${n.type}.${key}: ${res.media_rel}`, true); e.target.value=""; return; }
    }
    try{ await navigator.clipboard.writeText(path); bar(`已上传: ${res.media_rel} (绝对路径已复制)`, true); }
    catch(err){ bar(`已上传: ${res.media_rel} (路径: ${path})`, true); }
  }catch(err){ bar("上传失败: "+err.message, false); }
  e.target.value = "";
};
// ---- 本地 ComfyUI 状态 (顶部指示, 点击重测) ----
async function refreshComfyStatus(){
  const el = $("#comfyStatus"); if(!el) return;
  try{
    const res = await api("/api/comfy/status");
    if(res.available){ el.textContent = "ComfyUI: 在线"; el.style.color = "var(--accent)"; }
    else { el.textContent = "ComfyUI: 离线"; el.style.color = "var(--muted)"; }
    el.title = res.detail || "";
  }catch(err){ el.textContent = "ComfyUI: 未知"; }
}
$("#comfyStatus").onclick = refreshComfyStatus;
// ---- 自研本地推理: 状态 + 模型清单 ----
async function refreshLocalStatus(){
  const el = $("#localStatus"); if(!el) return;
  try{
    const res = await api("/api/local/status");
    if(res.ready){
      el.textContent = "本地: 就绪 · " + (res.device || "cpu");
      el.style.color = "var(--accent)";
    } else {
      el.textContent = "本地: 缺依赖";
      el.style.color = "var(--muted)";
    }
    el.title = "ORT: " + ((res.ort_providers_selected || []).join(", ") || "-");
  }catch(err){ el.textContent = "本地: 未知"; }
}
async function refreshLocalModels(){
  const sel = $("#localModelList"); if(!sel) return;
  try{
    const res = await api("/api/local/models");
    sel.innerHTML = "";
    const models = res.models || [];
    if(!models.length){
      const o = document.createElement("option");
      o.value = ""; o.textContent = "未发现本地模型"; sel.appendChild(o);
      return;
    }
    models.forEach(m => {
      const o = document.createElement("option");
      o.value = m.source || m.path || "";
      o.textContent = `${m.name} · ${m.latent_format}${m.backend ? " · " + m.backend : ""}`;
      o.title = m.path || "";
      sel.appendChild(o);
    });
    bar(`发现 ${models.length} 个本地模型`, true);
  }catch(err){ /* 静默: 状态栏已提示 */ }
}
$("#localStatus").onclick = refreshLocalStatus;
$("#localModelsBtn").onclick = refreshLocalModels;
$("#localModelList").onchange = () => {
  const path = $("#localModelList").value; if(!path) return;
  const n = selected && nodes[selected];
  if(n && Object.prototype.hasOwnProperty.call(n.params || {}, "model_path")){
    n.params.model_path = path; render();
    bar(`已填入 ${n.type}.model_path`, true);
    return;
  }
  try{ navigator.clipboard.writeText(path); bar("模型路径已复制: "+path, true); }
  catch(err){ bar("模型路径: "+path, true); }
};

// 初始: 放一个 demo 节点
addNode("text", 40, 60);
addNode("codeanim", 40, 260);
refreshList();
refreshPresets();
refreshRuns();
refreshProviders();
refreshComfyStatus();
refreshLocalStatus();
refreshLocalModels();
</script>
</body>
</html>
"""

__all__ = ["GRAPH_HTML"]
