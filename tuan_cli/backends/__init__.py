# -*- coding: utf-8 -*-
"""统一后端层 (tuan_cli.backends)。

把散落的后端收编成同一套可插拔契约, 并补齐上一轮承认的缺口:
    workflow    8 类 handler 全接真实后端(原 llm/plugin/knowledge 是占位)
    execution   ctypes Landlock/Job Object 真调用 + 四档降级链 + 三源证据采集
    audit       DENY/ISOLATE fail-closed, audit_failures>0 拒绝 YOLO
    providers   能力矩阵由 provider_catalog 代码生成 + 一致性契约
    crypto      缺 cryptography 一律拒绝, 除非显式降级开关+理由
    api         统一路由, 所有端点由真实模块产出, 未注册返回 404

另有 tuan_cli.space.orchestration(调度后端迁 SQLite) 与
tuan_cli.space.vault(KeyRing 凭证语义合并) 补齐协作空间的后端级缺口。

opt-in; 不改 core/*、workflow/*、ECS/Space 既有裁决路径, 不触碰 API 契约
快照 / README 机器生成数字 / 十语种 key 零漂移门禁。
"""
from __future__ import annotations

from typing import Any

from .base import Backend, BackendRegistry, BackendResult, Health, POLICY_VERSION
from .workflow import (LLMHTTPBackend, EchoLLMBackend, PluginBackend,
                       KnowledgeBackend, CodeBackend, DatabaseBackend,
                       AgentBackend, ChatflowBackend, LoopBackend,
                       build_all_backends)
from .execution import (LandlockBackend, JobObjectBackend, StaticSandboxBackend,
                        COWBackend, MicroVMBackend, EvidenceCollector,
                        ExecSpec, register_execution_chain)
from .audit import AuditBackend
from .providers import ProviderMatrixBackend
from .crypto import CryptoBackend
from .api import APIBackend


def build_everything(db_path: str | None = None, space=None,
                     allow_crypto_fallback: bool = False,
                     fallback_reason: str = "",
                     api_fallback=None) -> dict[str, Any]:
    """一次装齐所有后端, 返回统一门面。"""
    reg = BackendRegistry()
    wf = build_all_backends(reg, db_path=db_path, space=space)
    register_execution_chain(reg)
    audit = reg.register(AuditBackend())
    providers = reg.register(ProviderMatrixBackend())
    crypto = reg.register(CryptoBackend(allow_crypto_fallback, fallback_reason))
    import tempfile, os
    ecs = None
    try:
        from tuan_cli.ecs import ECS
        ecs = ECS(session="backends", workspace=db_path or tempfile.mkdtemp(prefix="ecs-be-"))
        ecs.register_tool("shell", ["command"],
                          ["exec", "read", "write", "delete", "net", "persist"])
    except Exception:
        pass
    api = reg.register(APIBackend(registry=reg, ecs=ecs, space=space, audit=audit,
                                  crypto=crypto, providers=providers,
                                  fallback=api_fallback))
    return {"registry": reg, "workflow": wf, "execution_chain": reg.chain("execution"),
            "audit": audit, "providers": providers, "crypto": crypto,
            "api": api, "ecs": ecs, "space": space}


def doctor(bundle: dict[str, Any] | None = None) -> dict[str, Any]:
    b = bundle or build_everything()
    d = b["registry"].doctor()
    d["workflow_handlers"] = sorted(b["workflow"]["handlers"])
    d["offline_llm"] = b["workflow"]["offline_llm"]
    d["audit"] = b["audit"].doctor()
    d["crypto"] = b["crypto"].doctor()
    d["api"] = b["api"].doctor()
    d["providers_contract"] = b["providers"].contract_check()
    if b.get("space"):
        try:
            d["space_orchestration"] = {"available": True,
                                        "vault": __import__(
                                            "tuan_cli.space.vault", fromlist=["x"]).KeyRingVault(
                                            b["space"].db, b["space"].sid).doctor()}
        except Exception as exc:
            d["space_orchestration"] = {"available": False, "error": str(exc)}
    d["honest_boundary"] = (
        "Landlock/Job Object 真调用只在子进程 preexec/assign 生效, 不锁主进程; "
        "MicroVM 未安装如实不可达; Office 区域定位、TeamGroup 改名、Orchestrator "
        "原 JSON 语义仍保留; 安全 backlog P0 三件事(默认出网/三平台基准/undo 口径)未改默认值")
    report: dict[str, Any] = d
    return report


__all__ = ["Backend", "BackendRegistry", "BackendResult", "Health", "POLICY_VERSION",
           "LLMHTTPBackend", "EchoLLMBackend", "PluginBackend", "KnowledgeBackend",
           "CodeBackend", "DatabaseBackend", "AgentBackend", "ChatflowBackend",
           "LoopBackend", "build_all_backends", "LandlockBackend", "JobObjectBackend",
           "StaticSandboxBackend", "COWBackend", "MicroVMBackend", "EvidenceCollector",
           "ExecSpec", "register_execution_chain", "AuditBackend",
           "ProviderMatrixBackend", "CryptoBackend", "APIBackend",
           "build_everything", "doctor"]
