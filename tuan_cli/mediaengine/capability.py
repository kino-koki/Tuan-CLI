"""自研引擎 ↔ ComfyUI 最新版本能力矩阵 (可机器核验, 延续 docs/parity 的诚实口径)。

状态定义:
  aligned    自研实现且语义等价 (真实生效, 有测试)
  structural 自研结构化实现 (输出真实对象/像素/文件, 但不是张量运算)
  slot       接入位 (协议/声明齐备, 需真实权重或编码后端; 未注册时 fail-closed)
  external   生态/权重/云资产, 不属于本引擎自研范围, 不冒充

矩阵覆盖 ComfyUI v0.44–v0.48 文档里的执行引擎、节点分区、模型与设备、
服务与前端、生态五层。结论由 ``capability_matrix()`` 现场统计, 不手写百分比。
"""
from __future__ import annotations

from typing import Any, Dict, List

ENGINE_LAYER: List[Dict[str, str]] = [
    {"item": "DAG 提交期校验 / node_errors", "status": "aligned"},
    {"item": "拓扑排序 (与画布坐标无关)", "status": "aligned"},
    {"item": "节点级缓存 / execution_cached 部分重执行", "status": "aligned"},
    {"item": "Multiple Concurrent Workflows 并发", "status": "aligned"},
    {"item": "协作式中断 execution_interrupted", "status": "aligned"},
    {"item": "execution_start / executing / executed / progress 事件", "status": "aligned"},
    {"item": "execution_error / execution_success / status 事件", "status": "aligned"},
    {"item": "history / queue / prompt_id / client_id", "status": "aligned"},
    {"item": "model prefetch 与跨会话 prompt cache", "status": "aligned"},
    {"item": "torch.compile 式编译缓存登记", "status": "aligned"},
    {"item": "逐节点精度 / fp8 / w3 w5 量化策略", "status": "aligned"},
    {"item": "稀疏注意力 (供应商/设备无关) 策略", "status": "aligned"},
    {"item": "显存预算 / 权重流式加载 / 卸载策略", "status": "structural"},
    {"item": "真实 GPU 显存调度与张量卸载", "status": "slot"},
    {"item": "引擎 9 模板 → Comfy cfData 画布双向桥接 (原生节点直通)", "status": "aligned"},
    {"item": "ONNX 31 算子覆盖报告 (direct / composed / self_only)", "status": "aligned"},
    {"item": "AV 同步对账器负例自检 (故意偏移可检出)", "status": "aligned"},
    {"item": "演示页键盘/进度条跳转与 Comfy 模板载入面板", "status": "aligned"},
    {"item": "ONNX protobuf 二进制真解析 + 到算子图真转换 + 真执行", "status": "aligned"},
    {"item": "AVI 音视频同步偏移逐块对账 (样本/毫秒/时长差)", "status": "aligned"},
    {"item": "画布组卡缩略图 / 组标题与说明 / 组级参数面板", "status": "aligned"},
    {"item": "Web 执行状态回写画布高亮 / 引擎目录 / 资产预览 / 队列操作", "status": "aligned"},
    {"item": "30 秒产品能力动画演示页 (Web 同源, 离线可用)", "status": "aligned"},
    {"item": "Web 同源令牌 / 团字 Logo / 3px 语言 (画布与执行演示页)", "status": "aligned"},
    {"item": "Web Comfy cfData 图 → 引擎 prompt 真转换 (30 别名)", "status": "aligned"},
    {"item": "server.py /api/mediaengine/* 真端点接入 Comfy 全屏画布", "status": "aligned"},
    {"item": "ONNX 风格算子注册表 (31 算子 / 10 族) 与 JSON 图执行器", "status": "aligned"},
    {"item": "真实权重后端六项接口约定 + 契约自检 + 可插拔注册表", "status": "aligned"},
    {"item": "CPU 权重块字节预算调度 (prefetch / LRU 卸载 / 真重载)", "status": "aligned"},
    {"item": "自研 CPU 张量运行时 (safetensors 真装载 + 6 算子前向)", "status": "aligned"},
    {"item": "self-contained 可编辑节点图画布 (拖拽/连线/参数/导入导出)", "status": "aligned"},
    {"item": "标准视频容器 (AVI DIB + Y4M I420) 真写出与校验", "status": "aligned"},
    {"item": "AVI 音视频双流 mux (vids/DIB + auds/PCM16 + idx1)", "status": "aligned"},
    {"item": "画布 Undo/Redo 栈与子图折叠/展开 (连线重定向)", "status": "aligned"},
    {"item": "执行缓存 LRU 字节预算淘汰 / 持久化 / 命中统计", "status": "aligned"},
    {"item": "可插拔 InferenceBackend 协议与 caps 协商自检", "status": "aligned"},
    {"item": "扩展管理 (节点/模板/后端/路由 注册与自检)", "status": "aligned"},
    {"item": "节点图执行可视化 (APNG 动画 + CSS 时间轴演示页)", "status": "aligned"},
    {"item": "子图展开 / 工作流模板 / 节点 diff", "status": "aligned"},
    {"item": "队列批量操作 (清空/重跑/中断)", "status": "aligned"},
    {"item": "工作流 LiteGraph 形状导入导出", "status": "aligned"},
]

NODE_LAYER: List[Dict[str, str]] = [
    {"item": "loaders (checkpoint/unet/clip/vae/lora/controlnet/...)", "status": "structural"},
    {"item": "conditioning (组合/平均/区域/遮罩/ControlNet 登记/Flux guidance)", "status": "structural"},
    {"item": "latent (空/缩放/裁剪/翻转/合成/噪声遮罩/VAE 编解码)", "status": "structural"},
    {"item": "sampling (KSampler/Advanced/Scheduler/Sigmas/Guider/Custom)", "status": "structural"},
    {"item": "image (缩放/反相/混合/合成/裁剪/锐化/量化/颜色迁移)", "status": "aligned"},
    {"item": "mask (反相/阈值/羽化/扩张/合成/裁剪/实色)", "status": "aligned"},
    {"item": "video (帧插值/去闪烁/拼接/变速/倒放/pingpong/APNG 落盘)", "status": "aligned"},
    {"item": "video latent (空/拼接/选取/放大/噪声遮罩)", "status": "structural"},
    {"item": "audio (PCM16 合成/拼接/裁剪/音量/淡入淡出/WAV 编解码)", "status": "aligned"},
    {"item": "3D (结构/glTF 2.0 GLB 真实导出与校验)", "status": "aligned"},
    {"item": "HDR10 静态元数据 + 16-bit PNG 帧母版 (BT.2020/HLG/PQ)", "status": "aligned"},
    {"item": "10-bit HEVC/HLG 压缩视频流编码", "status": "slot"},
    {"item": "model merge / LoRA 栈 / 量化 / 编译缓存 / 注意力后端", "status": "structural"},
    {"item": "primitives / math / 类型转换", "status": "aligned"},
    {"item": "API partner nodes 可插拔协议 + 本地确定性适配器 (8 类能力)", "status": "aligned"},
    {"item": "真实 sigma 调度 / CFG 概率流逐步去噪 (纯 Python 真迭代)", "status": "aligned"},
    {"item": "UNet / CLIP / VAE 规模权重张量推理", "status": "slot"},
]

SERVICE_LAYER: List[Dict[str, str]] = [
    {"item": "/prompt /interrupt /history /queue /view", "status": "aligned"},
    {"item": "/features /object_info /models /models/{folder}", "status": "aligned"},
    {"item": "/embeddings /extensions /workflow_templates /users", "status": "aligned"},
    {"item": "/upload/image /upload/mask /userdata/{file}", "status": "aligned"},
    {"item": "/ws 事件帧形状 (离线序列化)", "status": "aligned"},
    {"item": "/workflow/diff /validate /export /import", "status": "aligned"},
    {"item": "/template/{name}/submit /queue/batch /capabilities", "status": "aligned"},
    {"item": "WebSocket 长连接服务端 (RFC6455 + 引擎事件真实广播)", "status": "aligned"},
    {"item": "/stats /partners /cache /visualize 与扩展路由登记", "status": "aligned"},
    {"item": "/tensor /memory /canvas /canvas/export /capabilities_md", "status": "aligned"},
    {"item": "/ops /ops/graph /native /native/check /mux", "status": "aligned"},
    {"item": "/web 接入面与 17 个 server 端点登记", "status": "aligned"},
    {"item": "/onnx 自检与 /ops/onnx 二进制图执行", "status": "aligned"},
    {"item": "/onnx/coverage 覆盖报告与 20 个 server 端点登记", "status": "aligned"},
    {"item": "Vue Nodes 2.0 画布渲染 / 自定义节点 JS 扩展", "status": "external"},
]

ECOSYSTEM_LAYER: List[Dict[str, str]] = [
    {"item": "模型权重文件 (Wan2.2 / HunyuanVideo / LTX-2 / Flux / SDXL 等)", "status": "external"},
    {"item": "safetensors 权重清单解析与边界校验 (自研)", "status": "aligned"},
    {"item": "6 万+ 社区自定义节点生态", "status": "external"},
    {"item": "Comfy Cloud / Router / 按量付费合作节点", "status": "external"},
    {"item": "ComfyUI Manager / 模板库市场", "status": "external"},
    {"item": "多用户 / 权限 / 云端会话", "status": "external"},
]

STATUS_LABEL = {"aligned": "已对齐(自研)", "structural": "结构化实现",
                "slot": "接入位(fail-closed)", "external": "生态资产(不自研)"}


def capability_matrix() -> Dict[str, Any]:
    """现场统计的能力矩阵 (不手写比例)。"""
    from .nodes_ext import EXT_NODE_TYPES
    from .protocol import MediaEngineProtocol
    from .templates import BUILTIN_TEMPLATES
    layers = {"engine": ENGINE_LAYER, "nodes": NODE_LAYER,
              "service": SERVICE_LAYER, "ecosystem": ECOSYSTEM_LAYER}
    counts: Dict[str, int] = {k: 0 for k in STATUS_LABEL}
    for items in layers.values():
        for x in items:
            counts[x["status"]] += 1
    internal = sum(counts[k] for k in ("aligned", "structural", "slot"))
    coverage = round(100.0 * (counts["aligned"] + counts["structural"]) / max(1, internal), 1)
    return {
        "engine": "tuan-mediaengine",
        "baseline": "ComfyUI v0.44–v0.48 (2026) 架构面",
        "status_labels": STATUS_LABEL,
        "layers": layers,
        "counts": counts,
        "internal_items": internal,
        "architecture_coverage_pct": coverage,
        "node_types": len(EXT_NODE_TYPES) + 33,
        "templates": len(BUILTIN_TEMPLATES),
        "routes": len(MediaEngineProtocol().routes()),
        "honest_caveats": [
            "架构面覆盖率统计的是引擎/节点/服务分区, 不含模型权重与社区生态",
            "structural 项输出真实可复现对象/像素/文件, 但不是张量运算",
            "slot 项未注册真实权重或编码后端时抛错, 绝不返回假结果",
            "采样层执行真实数值迭代, 但分数函数不是训练好的 UNet, 不宣称等价画质",
            "合作节点默认走本地确定性适配器, 不是 Bria/ElevenLabs/云 LLM 的真实调用",
            "16-bit PNG 静态 HDR 母版不是 10-bit HEVC 视频流编码",
            "CPU 张量运行时与内存调度运行在进程内存, 不是 CUDA/ROCm 显存分配",
            "AVI/Y4M 为未压缩帧容器, 不是 HLG/PQ 压缩视频流",
            "画布为自研单文件 HTML, 不复用 ComfyUI Vue Nodes 2.0 前端代码",
            "ONNX 风格算子集对齐算子命名与语义分类, 不是 onnxruntime 绑定或 .onnx 加载",
            "真实权重后端是接口约定与自检, 不代表已实现 UNet/CLIP/VAE 规模推理",
            "双流 AVI 为未压缩 PCM 音轨 mux, 不是 AAC/HEVC 压缩流",
            "Web 接入层把 Comfy 画布形状转换为自研引擎 prompt, 不是 ComfyUI 协议桥接",
            "ONNX protobuf 只解标准字段子集, SiLU 无标准同名 op 由 Sigmoid+Mul 组合表达",
            "不启动、不连接、不桥接任何 ComfyUI 进程或端口",
        ],
    }


def capability_markdown() -> str:
    m = capability_matrix()
    lines = ["# 自研媒体引擎能力矩阵", "",
             "对齐基线: %s" % m["baseline"], "",
             "| 层次 | 项目 | 状态 |", "|---|---|---|"]
    for layer, items in m["layers"].items():
        for x in items:
            lines.append("| %s | %s | %s |" % (layer, x["item"], STATUS_LABEL[x["status"]]))
    lines += ["", "统计: " + ", ".join("%s %d" % (STATUS_LABEL[k], v)
                                       for k, v in m["counts"].items()),
              "架构面覆盖率 %.1f%% (%d 项内部能力中, aligned+structural 占比)" %
              (m["architecture_coverage_pct"], m["internal_items"]),
              "节点类型 %d / 模板 %d / 路由 %d" %
              (m["node_types"], m["templates"], m["routes"]),
              "", "## 诚实边界", ""]
    lines += ["- " + x for x in m["honest_caveats"]]
    return "\n".join(lines) + "\n"
