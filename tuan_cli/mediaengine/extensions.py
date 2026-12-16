"""自研扩展管理: 节点 / 模板 / 合作后端 / 路由的动态注册与自检。

对标 ComfyUI custom_nodes 与扩展清单的**能力面**, 实现完全自有:
  * Extension 描述一个扩展包 (名称/版本/节点/模板/后端/路由/校验回调)
  * ExtensionManager 真实把节点注入 NodeRegistry、模板注入 TemplateLibrary、
    合作后端注入 PartnerRegistry; 不覆盖已有类型 (拒绝并返回原因)
  * ``self_check()`` 逐项验证节点可执行、模板可提交、后端协议齐备、路由唯一
  * 清单可导出为 JSON, 便于 /extensions 与 /capabilities 消费

不加载 JS、不执行不受控代码、不连接任何扩展市场。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .nodes import NodeRegistry, NodeSpec
from .partner import PartnerBackend, PartnerRegistry
from .templates import TemplateLibrary
from .types import BackendError, Workflow


@dataclass
class Extension:
    name: str
    version: str = "1.0"
    description: str = ""
    node_specs: List[Tuple[NodeSpec, Callable[..., Tuple[Any, ...]]]] = field(default_factory=list)
    templates: Dict[str, Workflow] = field(default_factory=dict)
    partner_backends: List[PartnerBackend] = field(default_factory=list)
    routes: List[Dict[str, str]] = field(default_factory=list)
    check: Optional[Callable[[], Tuple[bool, str]]] = None

    def manifest(self) -> Dict[str, Any]:
        return {"name": self.name, "version": self.version,
                "description": self.description,
                "nodes": [s.ntype for s, _ in self.node_specs],
                "templates": sorted(self.templates),
                "partner_backends": [b.name for b in self.partner_backends],
                "routes": list(self.routes),
                "has_check": self.check is not None}


class ExtensionManager:
    """扩展注册表 (线程安全, 冲突时拒绝而非静默覆盖)。"""
    def __init__(self, *, registry: Optional[NodeRegistry] = None,
                 templates: Optional[TemplateLibrary] = None,
                 partners: Optional[PartnerRegistry] = None) -> None:
        self.registry = registry or NodeRegistry()
        self.templates = templates or TemplateLibrary()
        self.partners = partners or PartnerRegistry()
        self._ext: Dict[str, Extension] = {}
        self._routes: Dict[Tuple[str, str], str] = {}
        self._lock = threading.RLock()
        self.rejections: List[Dict[str, str]] = []

    def register(self, ext: Extension) -> Dict[str, Any]:
        """真实注入所有扩展能力; 返回逐项结果, 冲突项明确拒绝。"""
        if not ext.name or ext.name in self._ext:
            raise BackendError("扩展名非法或已注册: " + str(ext.name))
        result: Dict[str, Any] = {"name": ext.name, "nodes": [], "templates": [],
                                  "backends": [], "routes": [], "ok": True}
        with self._lock:
            for spec, fn in ext.node_specs:
                if self.registry.get(spec.ntype) is not None:
                    reason = "节点类型已存在: " + spec.ntype
                    self.rejections.append({"ext": ext.name, "reason": reason})
                    result["nodes"].append({"ntype": spec.ntype, "ok": False, "reason": reason})
                    result["ok"] = False
                    continue
                self.registry.register(spec, fn)
                result["nodes"].append({"ntype": spec.ntype, "ok": True})
            for name, wf in ext.templates.items():
                try:
                    self.templates.register(name, wf)
                    result["templates"].append({"name": name, "ok": True})
                except Exception as e:
                    reason = "%s: %s" % (type(e).__name__, e)
                    self.rejections.append({"ext": ext.name, "reason": reason})
                    result["templates"].append({"name": name, "ok": False, "reason": reason})
                    result["ok"] = False
            for b in ext.partner_backends:
                if b.name in self.partners.stats()["registered"]:
                    reason = "合作后端已存在: " + b.name
                    self.rejections.append({"ext": ext.name, "reason": reason})
                    result["backends"].append({"name": b.name, "ok": False, "reason": reason})
                    result["ok"] = False
                    continue
                self.partners.register(b)
                result["backends"].append({"name": b.name, "ok": True})
            for r in ext.routes:
                k = (r.get("method", "GET").upper(), r.get("path", ""))
                if not k[1] or k in self._routes:
                    reason = "路由缺失或重复: %s %s" % k
                    self.rejections.append({"ext": ext.name, "reason": reason})
                    result["routes"].append({"route": list(k), "ok": False, "reason": reason})
                    result["ok"] = False
                    continue
                self._routes[k] = ext.name
                result["routes"].append({"route": list(k), "ok": True})
            self._ext[ext.name] = ext
        return result

    def unregister(self, name: str) -> bool:
        """撤销登记 (已注入的节点/模板不回滚, 明确记入 rejections 供审计)。"""
        with self._lock:
            ext = self._ext.pop(name, None)
            if ext is None:
                return False
            for k, v in list(self._routes.items()):
                if v == name:
                    self._routes.pop(k, None)
            self.rejections.append({"ext": name,
                                    "reason": "已撤销登记; 已注入节点/模板不做运行时回滚"})
            return True

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [e.manifest() for e in self._ext.values()]

    def routes(self) -> List[Dict[str, str]]:
        with self._lock:
            return [{"method": k[0], "path": k[1], "ext": v}
                    for k, v in self._routes.items()]

    def self_check(self) -> Dict[str, Any]:
        """逐项自检: 节点可执行 / 模板可提交 / 后端协议齐 / 自定义 check。"""
        from .graph import validate_workflow
        problems: List[str] = []
        checked = 0
        with self._lock:
            exts = list(self._ext.values())
        for e in exts:
            for spec, fn in e.node_specs:
                checked += 1
                if self.registry.get(spec.ntype) is None or self.registry.fn(spec.ntype) is None:
                    problems.append("%s 节点未注册: %s" % (e.name, spec.ntype))
                if len(spec.out_types) != len(spec.outputs):
                    problems.append("%s 节点端口声明不一致: %s" % (e.name, spec.ntype))
            for name, wf in e.templates.items():
                checked += 1
                errs = validate_workflow(wf, self.registry)
                if errs:
                    problems.append("%s 模板 %s 校验失败: %s" % (e.name, name, errs))
            for b in e.partner_backends:
                checked += 1
                missing = [m for m in ("text_to_image", "text_to_video", "image_edit",
                                       "talking_avatar", "video_remix", "llm_text",
                                       "upscale_exact", "sound_effects")
                           if not callable(getattr(b, m, None))]
                if missing:
                    problems.append("%s 后端 %s 缺方法: %s" % (e.name, b.name, missing))
            if e.check:
                checked += 1
                try:
                    ok, msg = e.check()
                    if not ok:
                        problems.append("%s check: %s" % (e.name, msg))
                except Exception as ex:
                    problems.append("%s check 抛错: %s" % (e.name, ex))
        return {"ok": not problems, "extensions": len(exts), "checked": checked,
                "problems": problems, "rejections": list(self.rejections)}

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"extensions": len(self._ext),
                    "nodes": sum(len(e.node_specs) for e in self._ext.values()),
                    "templates": sum(len(e.templates) for e in self._ext.values()),
                    "backends": sum(len(e.partner_backends) for e in self._ext.values()),
                    "routes": len(self._routes), "rejections": len(self.rejections)}
