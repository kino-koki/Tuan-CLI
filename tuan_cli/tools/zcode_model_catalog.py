"""深度融入 - ZCode 模型能力描述符目录 (参考 zcode-builtin.json)。

能力参考: ``G:\\ZCODE\\resources\\config\\provider\\zcode-builtin.json``
(schemaVersion=1, revision=44)。该文件是 ZCode 的**模型/供应商能力注册表**, 由
host/scheduler 在运行时编译成可用的模型配置面:

- ``config.modelConfigRules.modelRules``      (83 条, 正则 modelMatch → 能力描述符)
- ``config.modelConfigRules.modelApiRules``   (73 条, modelMatch+apiTypeMatch)
- ``config.modelConfigRules.providerSiteRules``(58 条, modelMatch+apiTypeMatch+baseUrlMatch)
- ``config.modelConfigRules.templateModelRules``(317 条, templateId+modelId → config)
- ``config.modelConfigRules.builtinProviderModelRules``(30 条, 账户计划 → 内置模型门控)
- ``config.providerConfigRules.providerRules``(10 条, 账户计划 access/api/group)
- ``config.providerConfigRules.templateRules``(34 条, API 模板 baseUrl/access)

能力描述符携带: contextWindow / inputFormat{supportsText,Image,Video,Audio,Pdf} /
outputFormat{supportsText} / supportsToolCall / supportsJsonSchemaOutput /
supportsNativeWebSearch / supportsMidConversationSystem / requiresMfjsToolSchema /
optionSpecs{maxOutputTokens{max,map}, reasoningLevel{values,map}}。

工具: ``zcode_model_catalog`` / ``zcode_model_query`` / ``zcode_model_summary``。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_DEFAULT_JSON = Path(r"G:\ZCODE\resources\config\provider\zcode-builtin.json")

# 能力描述符的已知键 (参考 zcode-builtin.json config.modelConfigRules.modelRules[].config)
_CAPABILITY_KEYS = [
    "contextWindow", "inputFormat", "outputFormat", "supportsToolCall",
    "supportsJsonSchemaOutput", "supportsNativeWebSearch",
    "supportsMidConversationSystem", "requiresMfjsToolSchema", "optionSpecs",
]

# 参考 zcode-builtin.json 的顶层分区 (供目录/校验)
_SECTIONS = {
    "templateRules": "config.providerConfigRules.templateRules",
    "providerRules": "config.providerConfigRules.providerRules",
    "modelRules": "config.modelConfigRules.modelRules",
    "modelApiRules": "config.modelConfigRules.modelApiRules",
    "providerSiteRules": "config.modelConfigRules.providerSiteRules",
    "templateModelRules": "config.modelConfigRules.templateModelRules",
    "builtinProviderModelRules": "config.modelConfigRules.builtinProviderModelRules",
}


def _json_path() -> Optional[Path]:
    env = os.environ.get("TUAN_ZCODE_BUILTIN_JSON")
    p = Path(env).expanduser() if env else _DEFAULT_JSON
    return p if p.exists() else None


def _load() -> Optional[dict[str, Any]]:
    p = _json_path()
    if not p:
        return None
    try:
        data: dict[str, Any] | None = json.loads(p.read_text(encoding="utf-8"))
        return data
    except (OSError, json.JSONDecodeError):
        return None


def _section(data: dict[str, Any], name: str) -> list[dict[str, Any]]:
    path = _SECTIONS.get(name, "")
    node: Any = data
    for part in path.split("."):
        if isinstance(node, dict):
            node = node.get(part, {})
        else:
            return []
    return node if isinstance(node, list) else []


def zcode_model_catalog(ctx: ToolContext) -> str:
    """ZCode 模型能力描述符目录 (参考 zcode-builtin.json, revision=44)。"""
    data = _load()
    if not data:
        return "[不可用] 未找到 zcode-builtin.json (设置 TUAN_ZCODE_BUILTIN_JSON)。"
    catalog = {
        "schemaVersion": data.get("schemaVersion"),
        "revision": data.get("revision"),
        "source": str(_json_path()),
        "capability_keys": _CAPABILITY_KEYS,
        "sections": {name: len(_section(data, name)) for name in _SECTIONS},
    }
    return json.dumps(catalog, ensure_ascii=False, indent=2)


def zcode_model_summary(ctx: ToolContext) -> str:
    """ZCode 模型能力描述符概要 (分区计数 + 能力键覆盖度, 离线校验)。"""
    data = _load()
    if not data:
        return "[不可用] 未找到 zcode-builtin.json。"
    model_rules = _section(data, "modelRules")
    cap_key_coverage = {k: sum(1 for r in model_rules if k in r.get("config", {}))
                        for k in _CAPABILITY_KEYS}
    # 模态覆盖度 (inputFormat)
    input_fmt = {"supportsText": 0, "supportsImage": 0, "supportsVideo": 0,
                 "supportsAudio": 0, "supportsPdf": 0}
    for r in model_rules:
        inp = r.get("config", {}).get("inputFormat", {})
        for k in input_fmt:
            if inp.get(k):
                input_fmt[k] += 1
    templates = {t.get("templateId") for t in _section(data, "templateRules") if t.get("templateId")}
    return json.dumps({
        "revision": data.get("revision"),
        "sections": {name: len(_section(data, name)) for name in _SECTIONS},
        "capability_key_coverage": cap_key_coverage,
        "input_format_coverage": input_fmt,
        "template_ids": sorted(templates),
        "model_rule_regex_count": len(model_rules),
    }, ensure_ascii=False, indent=2)


def zcode_model_query(ctx: ToolContext, model_id: str = "", template_id: str = "",
                      provider_id: str = "") -> str:
    """按模型/模板/供应商查询 ZCode 能力描述符 (正则 modelMatch 匹配)。

    model_id: 模型 id (如 glm-5.3-flash / kimi-k3.1-pro) → 匹配 modelRules + templateModelRules。
    template_id: API 模板 (如 opencode-go-chat) → 匹配 templateModelRules。
    provider_id: 账户计划 (如 account:zai-individual-coding-plan) → 匹配 providerRules +
                 builtinProviderModelRules。
    """
    # 参数校验优先于数据文件探测: 至少要给一个查询维度, 否则无从匹配。
    if not model_id and not template_id and not provider_id:
        return ("[错误] 至少提供 model_id / template_id / provider_id 之一。")
    data = _load()
    if not data:
        return "[不可用] 未找到 zcode-builtin.json。"
    result: dict[str, Any] = {"model_id": model_id, "template_id": template_id,
                              "provider_id": provider_id}
    if model_id:
        # 正则 modelMatch 匹配 (参考 modelRules)
        hits = []
        for r in _section(data, "modelRules"):
            pat = r.get("modelMatch", "")
            if pat and re.search(pat, model_id):
                hits.append({"modelMatch": pat, "config": r.get("config", {})})
        result["model_rule_hits"] = hits[:5]
        result["model_rule_count"] = len(hits)
        ttm = [{"templateId": r.get("templateId"), "modelId": r.get("modelId"),
                "config": r.get("config", {})}
               for r in _section(data, "templateModelRules")
               if r.get("modelId", "").lower() == model_id.lower()]
        result["template_model_hits"] = ttm[:8]
        result["template_model_count"] = len(ttm)
    if template_id:
        ttm = [{"templateId": r.get("templateId"), "modelId": r.get("modelId"),
                "config": r.get("config", {})}
               for r in _section(data, "templateModelRules")
               if r.get("templateId", "").lower() == template_id.lower()]
        result["template_models"] = ttm[:10]
        result["template_model_count"] = len(ttm)
    if provider_id:
        pr = [{"providerId": r.get("providerId"), "config": r.get("config", {})}
              for r in _section(data, "providerRules")
              if r.get("providerId", "").lower() == provider_id.lower()]
        bpm = [{"providerId": r.get("providerId"), "modelId": r.get("modelId"),
                "config": r.get("config", {})}
               for r in _section(data, "builtinProviderModelRules")
               if r.get("providerId", "").lower() == provider_id.lower()]
        result["provider_rule"] = pr[:3]
        result["builtin_models"] = bpm[:12]
        result["builtin_model_count"] = len(bpm)
    if not (model_id or template_id or provider_id):
        return "[错误] 至少提供 model_id / template_id / provider_id 之一。"
    return json.dumps(result, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_model_catalog", zcode_model_catalog,
     "ZCode 模型能力描述符目录 (参考 zcode-builtin.json revision=44): 分区计数 + 能力键。",
     {}),
    ("zcode_model_summary", zcode_model_summary,
     "ZCode 模型能力描述符概要 (分区计数 + 能力键/模态覆盖度 + API 模板清单)。",
     {}),
    ("zcode_model_query", zcode_model_query,
     "按模型/模板/供应商查询 ZCode 能力描述符 (正则 modelMatch 匹配, 参考)。",
     {"model_id": "模型 id (如 glm-5.3-flash)", "template_id": "API 模板 id",
      "provider_id": "账户计划 (如 account:zai-individual-coding-plan)"}),
]


class ZCodeModelCatalogPlugin(Plugin):
    """参考 ZCode 模型能力描述符目录 (zcode-builtin.json, 结构化能力面)。"""

    name = "deep_integration.zcode_model_catalog"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="zcode_model_catalog",
            ))


__all__ = [
    "ZCodeModelCatalogPlugin",
    "zcode_model_catalog", "zcode_model_summary", "zcode_model_query",
]
