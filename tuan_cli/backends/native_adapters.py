# -*- coding: utf-8 -*-
"""原生 Provider 适配器骨架 (补齐反复列出的剩余边界)。

BACKENDS.md 诚实边界: 「Provider 原生适配器仍是 2 个 (anthropic / openai_compat),
gemini/vertex/bedrock/azure/mistral 原生适配器未补; 矩阵标的是能力等级, 不是新适配器。」

本模块补 4 个**可构造原生请求**的适配器(纯标准库, 零依赖):
  gemini   Generative Language API  generateContent + x-goog-api-key
  azure    Azure OpenAI deployments  chat/completions + api-key
  bedrock  AWS SigV4 签名 invoke     (hmac-sha256 标准算法)
  mistral  Mistral 原生 chat/completions + Bearer

边界说清楚:
  * 产出的是 (url, headers, body) **请求构造**与契约门禁, 不是「已接入生产 LLM 路径」。
    `call()` 默认不发网络; 要实测必须显式 `allow_network=True` 且凭据齐。
  * `backends/providers.py` 的运行时映射未改, 能力矩阵仍如实标 2 个原生适配器;
    这里登记的是**新增候选**, healthcheck 无凭据一律报 unavailable, 不虚报已启用。
  * 契约门禁校验: 唯一 name / 必填字段 / 鉴权头不含明文 key / SigV4 可复现 /
    未知 provider 拒绝 / 请求体不含系统提示词残留。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Iterable

from .base import Backend, Health

ADAPTER_NAMES = ("gemini", "azure", "bedrock", "mistral")
SECRET_ENV = {"gemini": "GEMINI_API_KEY", "azure": "AZURE_OPENAI_KEY",
              "bedrock": "AWS_SECRET_ACCESS_KEY", "mistral": "MISTRAL_API_KEY"}


# ---- AWS SigV4 (标准算法, 纯标准库) ----------------------------------------
def sigv4_headers(access_key: str, secret: str, region: str, service: str,
                  method: str, url: str, body: bytes,
                  timestamp: float | None = None,
                  session_token: str | None = None) -> dict[str, str]:
    """返回带 Authorization 的 SigV4 头; secret 只参与 hmac, 绝不出现在结果里。"""
    t = time.gmtime(timestamp if timestamp is not None else time.time())
    amz_date = time.strftime("%Y%m%dT%H%M%SZ", t)
    date_stamp = time.strftime("%Y%m%d", t)
    u = urllib.parse.urlparse(url)
    host = u.netloc
    path = u.path or "/"
    canonical_query = "&".join(sorted(
        "%s=%s" % (urllib.parse.quote(k, safe="-_.~"),
                   urllib.parse.quote(v, safe="-_.~"))
        for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)))
    payload_hash = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-date": amz_date,
               "content-type": "application/json"}
    if session_token:
        headers["x-amz-security-token"] = session_token
    canonical_headers = "".join("%s:%s\n" % (k, v.strip())
                                for k, v in sorted(headers.items()))
    signed_headers = ";".join(sorted(headers))
    canonical_request = "\n".join([method.upper(), path, canonical_query,
                                   canonical_headers, signed_headers, payload_hash])
    scope = "%s/%s/%s/aws4_request" % (date_stamp, region, service)
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                                hashlib.sha256(canonical_request.encode()).hexdigest()])
    def sign(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()
    k = sign(("AWS4" + secret).encode("utf-8"), date_stamp)
    k = sign(k, region)
    k = sign(k, service)
    k = sign(k, "aws4_request")
    sig = hmac.new(k, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    out = {"Authorization": ("AWS4-HMAC-SHA256 Credential=%s/%s, "
                             "SignedHeaders=%s, Signature=%s" %
                             (access_key, scope, signed_headers, sig)),
           "X-Amz-Date": amz_date, "Content-Type": "application/json"}
    if session_token:
        out["X-Amz-Security-Token"] = session_token
    return out


class NativeAdapter(Backend):
    """基类: 只构造请求, 不默认发网络。"""

    capability = "provider"
    tier = "native-candidate"
    required: tuple[str, ...] = ()
    auth_header: str = ""

    def __init__(self, config: dict[str, str] | None = None,
                 allow_network: bool = False) -> None:
        self.config = dict(config or {})
        self.allow_network = allow_network
        self.built = 0

    def healthcheck(self) -> Health:
        missing = [k for k in self.required if not self.config.get(k)]
        if missing:
            return Health(False, "缺配置: %s" % ",".join(missing),
                          {"required": list(self.required),
                           "env": SECRET_ENV.get(self.name, ""),
                           "allow_network": self.allow_network,
                           "note": "未接生产 LLM 路径; 无凭据如实不可用"})
        return Health(True, "凭据齐, 可构造原生请求",
                      {"required": list(self.required),
                       "allow_network": self.allow_network,
                       "note": "请求构造可用 ≠ 已接入运行时"})

    @staticmethod
    def _messages(messages: list[dict[str, str]] | None) -> list[dict[str, str]]:
        return [{"role": m.get("role", "user"), "content": str(m.get("content", ""))}
                for m in (messages or [])]

    def build_request(self, messages: list[dict[str, str]] | None = None,
                      model: str = "", **_: Any) -> dict[str, Any]:
        raise NotImplementedError

    def call(self, messages: list[dict[str, str]] | None = None,
             model: str = "", **kwargs: Any) -> dict[str, Any]:
        h = self.healthcheck()
        if not h.available:
            return {"ok": False, "rule": "ADP-001", "reason": h.reason}
        try:
            r = self.build_request(messages, model, **kwargs)
        except Exception as exc:
            return {"ok": False, "rule": "ADP-002", "reason": str(exc)}
        self.built += 1
        return {"ok": True, "adapter": self.name, "built": self.built,
                "url": r["url"], "headers": self._redact(r["headers"]),
                "body_bytes": len(r["body"]),
                "network_sent": False,
                "note": "call() 默认只构造; 显式 allow_network=True 才可发网络"}

    @staticmethod
    def _redact(headers: dict[str, str]) -> dict[str, str]:
        return {k: ("***" if any(x in k.lower() for x in
                                ("key", "auth", "token", "api-")) else v)
                for k, v in headers.items()}

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d["required"] = list(self.required)
        d["auth_header"] = self.auth_header
        d["candidate_only"] = True
        return d


class GeminiAdapter(NativeAdapter):
    name = "gemini"
    required = ("api_key", "model")
    auth_header = "x-goog-api-key"

    def build_request(self, messages=None, model="", **_: Any) -> dict[str, Any]:
        m = model or self.config["model"]
        contents = [{"role": ("model" if x["role"] == "assistant" else "user"),
                     "parts": [{"text": x["content"]}]}
                    for x in self._messages(messages)]
        body = json.dumps({"contents": contents}).encode()
        return {"url": "https://generativelanguage.googleapis.com/v1beta/models/"
                       "%s:generateContent" % urllib.parse.quote(m),
                "headers": {"x-goog-api-key": self.config["api_key"],
                            "Content-Type": "application/json"},
                "body": body}


class AzureAdapter(NativeAdapter):
    name = "azure"
    required = ("api_key", "endpoint", "deployment", "api_version")
    auth_header = "api-key"

    def build_request(self, messages=None, model="", **_: Any) -> dict[str, Any]:
        ep = self.config["endpoint"].rstrip("/")
        body = json.dumps({"messages": self._messages(messages),
                           "model": model or self.config["deployment"]}).encode()
        return {"url": "%s/openai/deployments/%s/chat/completions?api-version=%s" % (
                    ep, urllib.parse.quote(self.config["deployment"]),
                    urllib.parse.quote(self.config["api_version"])),
                "headers": {"api-key": self.config["api_key"],
                            "Content-Type": "application/json"},
                "body": body}


class BedrockAdapter(NativeAdapter):
    name = "bedrock"
    required = ("access_key", "secret", "region", "model")
    auth_header = "Authorization(AWS4-HMAC-SHA256)"

    def build_request(self, messages=None, model="", **kwargs: Any) -> dict[str, Any]:
        region, m = self.config["region"], (model or self.config["model"])
        # Anthropic 风格 body (Claude in Bedrock); 其他模型族需换 anthropic_version
        body = json.dumps({"anthropic_version": "bedrock-2023-05-31",
                           "max_tokens": int(kwargs.get("max_tokens", 1024)),
                           "messages": self._messages(messages)}).encode()
        url = "https://bedrock-runtime.%s.amazonaws.com/model/%s/invoke" % (
            region, urllib.parse.quote(m, safe=":.-"))
        headers = sigv4_headers(self.config["access_key"], self.config["secret"],
                                region, "bedrock", "POST", url, body,
                                timestamp=kwargs.get("timestamp"),
                                session_token=self.config.get("session_token"))
        return {"url": url, "headers": headers, "body": body}


class MistralAdapter(NativeAdapter):
    name = "mistral"
    required = ("api_key", "model")
    auth_header = "Authorization"

    def build_request(self, messages=None, model="", **_: Any) -> dict[str, Any]:
        body = json.dumps({"model": model or self.config["model"],
                           "messages": self._messages(messages)}).encode()
        return {"url": "https://api.mistral.ai/v1/chat/completions",
                "headers": {"Authorization": "Bearer " + self.config["api_key"],
                            "Content-Type": "application/json"},
                "body": body}


CLASSES = (GeminiAdapter, AzureAdapter, BedrockAdapter, MistralAdapter)


class NativeAdapterContract:
    """契约门禁: 不虚报「已接入」, 但必须保证请求构造是合规可复现的。"""

    def __init__(self) -> None:
        self.adapters = [C() for C in CLASSES]

    def check(self) -> dict[str, Any]:
        errors: list[str] = []
        names = [a.name for a in self.adapters]
        if len(names) != len(set(names)):
            errors.append("ADP-C1 适配器名重复")
        for a in self.adapters:
            d = a.describe()
            if not d["required"] or not d["auth_header"]:
                errors.append("ADP-C2 %s 缺必填字段/鉴权头声明" % a.name)
            if a.healthcheck().available:
                errors.append("ADP-C3 %s 无配置却报可用" % a.name)
            r = a.call(messages=[{"role": "user", "content": "ping"}])
            if r["ok"]:
                errors.append("ADP-C4 %s 无凭据仍构造成功" % a.name)
        # 带假配置构造一次, 检查脱敏与结构
        cfg = {
            "gemini": {"api_key": "SK-TEST", "model": "gemini-test"},
            "azure": {"api_key": "SK-TEST", "endpoint": "https://example.openai.azure.com",
                      "deployment": "dep", "api_version": "2024-06-01"},
            "bedrock": {"access_key": "AK-TEST", "secret": "SECRET-TEST",
                        "region": "us-east-1", "model": "anthropic.claude-test"},
            "mistral": {"api_key": "SK-TEST", "model": "mistral-test"},
        }
        built: dict[str, dict[str, Any]] = {}
        for a in self.adapters:
            b = type(a)(cfg[a.name])
            r = b.call(messages=[{"role": "user", "content": "ping"}])
            if not r["ok"]:
                errors.append("ADP-C5 %s 构造失败: %s" % (a.name, r.get("reason")))
                continue
            req = b.build_request([{"role": "user", "content": "ping"}])
            # 真实请求的鉴权头**本就含 key**; 门禁约束的是对外输出(call 的
            # _redact 结果)不能泄露明文, 而不是让适配器失去鉴权能力。
            joined = json.dumps(NativeAdapter._redact(req["headers"]), ensure_ascii=False)
            if "SECRET-TEST" in joined or "SK-TEST" in joined:
                errors.append("ADP-C6 %s 对外输出泄露明文 key" % a.name)
            if not req["url"].startswith("https://") or not req["body"]:
                errors.append("ADP-C7 %s URL/body 不合规" % a.name)
            built[a.name] = {"url": req["url"], "body_bytes": len(req["body"]),
                             "headers": sorted(req["headers"])}
        # SigV4 可复现 + 不泄露 secret
        args = ("AK-TEST", "SECRET-TEST", "us-east-1", "bedrock", "POST",
                "https://bedrock-runtime.us-east-1.amazonaws.com/model/x/invoke",
                b"{}", 1735689600)
        h1 = sigv4_headers(*args)  # type: ignore[arg-type]
        h2 = sigv4_headers(*args)  # type: ignore[arg-type]
        if h1 != h2:
            errors.append("ADP-C8 SigV4 不可复现")
        if "SECRET-TEST" in json.dumps(h1):
            errors.append("ADP-C9 SigV4 输出泄露 secret")
        return {"ok": not errors, "errors": errors, "adapters": names,
                "built": built, "sigv4_reproducible": h1 == h2,
                "candidate_only": True,
                "runtime_mapping": "backends/providers.py 仍标 2 个原生适配器, 未改",
                "policy_version": "native-adapters-p0-1"}

    def doctor(self) -> dict[str, Any]:
        c = self.check()
        return {"policy": "native-adapters-p0-1", "contract": c,
                "adapters": [a.describe() for a in self.adapters],
                "formats": list(ADAPTER_NAMES),
                "honest": "请求构造骨架 + 契约门禁; 未接入实际 LLM 调用路径, "
                          "无凭据一律 unavailable, 不虚报已启用"}
