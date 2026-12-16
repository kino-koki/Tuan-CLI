# -*- coding: utf-8 -*-
"""可插拔流式规划器：把任意模型接成「逐行吐命令」的 planner。

统一协议：`stream(prompt, context) -> Iterator[str]`，每个 chunk 是模型吐出的
一小段文本（可跨行、可不完整），由 LineStreamParser 切行。
支持 OpenAI 兼容 SSE（含 Ollama / LM Studio / vLLM / OpenRouter）、
Codex/Claude Code CLI 子进程、以及脚本化 planner（测试与离线）。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Protocol


SYSTEM_PROMPT = """你是桌面操作 Agent 的规划器。只输出逐行命令，每行一条，不要 JSON、不要解释、不要 Markdown。

可用命令（坐标为截图像素）：
  move X Y / click X Y / dblclick X Y / rightclick X Y
  drag X1 Y1 X2 Y2 / scroll DELTA
  type "文本" / press KEY / hotkey "cmd+c"
  open "应用名" / say "给用户的话" / mark X Y "标签"
  wait MS / observe / stop / done

规则：
- 一行写完就立刻有效，规划器不必等整段生成完；先输出最有把握的第一步。
- 完成输出 done；不确定就输出 observe；遇到危险操作输出 stop。
- 严禁输出 shell 命令、密钥、密码、curl|sh、rm -rf 等危险文本。
- 每次根据最新屏幕状态决定下一步，不要假设上一步已成功。
"""

def build_prompt(task: str, context: Any = None) -> str:
    parts = [SYSTEM_PROMPT, f"\n任务：{task}\n"]
    if context is not None:
        ax = getattr(context, "ax_tree", []) or []
        ocr = getattr(context, "ocr", []) or []
        if ax:
            parts.append("无障碍树（优先命中，不要猜坐标）：\n")
            for it in ax[:40]:
                parts.append(f"- {it.get('name','')} {it.get('box','')}\n")
        if ocr:
            parts.append("OCR 文本：\n")
            for it in ocr[:40]:
                parts.append(f"- {it.get('text','')} {it.get('box','')}\n")
        fr = getattr(context, "frame", None)
        if fr is not None:
            parts.append(f"当前帧：{getattr(fr,'width',0)}x{getattr(fr,'height',0)}\n")
    parts.append("\n只输出命令行：\n")
    return "".join(parts)

@dataclass
class PlannerStats:
    requests: int = 0
    chunks: int = 0
    chars: int = 0
    errors: int = 0
    first_chunk_ms: float = 0.0
    total_ms: float = 0.0

class Planner(Protocol):
    name: str
    def stream(self, prompt: str, context: Any = None) -> Iterator[str]: ...

class ScriptedPlanner:
    """脚本化 planner：按给定块序列流式吐出，可模拟逐块延迟。"""
    name = "scripted"
    def __init__(self, chunks: Iterable[str], delay_per_chunk: float = 0.0,
                 lazy: bool = False) -> None:
        # lazy=True 保留 generator 惰性：模拟「模型每步才生成一步」，
        # 否则 list() 会在构造时把全部延迟提前消耗，基准失真。
        self.chunks = chunks if lazy else list(chunks)
        self.delay = delay_per_chunk
        self.stats = PlannerStats()
    def stream(self, prompt: str, context: Any = None) -> Iterator[str]:
        self.stats.requests += 1
        t0 = time.monotonic(); first = True
        for c in self.chunks:
            if self.delay:
                time.sleep(self.delay)
            if first:
                self.stats.first_chunk_ms = (time.monotonic()-t0)*1000
                first = False
            self.stats.chunks += 1; self.stats.chars += len(c)
            yield c
        self.stats.total_ms = (time.monotonic()-t0)*1000

class OpenAICompatibleStreamPlanner:
    """OpenAI 兼容 /chat/completions SSE 流式；provider 无关。"""
    name = "openai_compatible"
    def __init__(self, base_url: str, model: str, api_key: str = "",
                 timeout: float = 30.0, max_tokens: int = 1024,
                 retries: int = 1, token_budget: int = 20000,
                 client: Any = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.timeout, self.max_tokens, self.retries = timeout, max_tokens, retries
        self.token_budget = token_budget
        self._client = client
        self.stats = PlannerStats()

    def _payload(self, prompt: str) -> dict:
        return {"model": self.model, "stream": True, "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}]}

    def stream(self, prompt: str, context: Any = None) -> Iterator[str]:
        self.stats.requests += 1
        t0 = time.monotonic(); first = True
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        for attempt in range(self.retries + 1):
            try:
                import httpx
                with httpx.stream("POST", self.base_url + "/chat/completions",
                                  json=self._payload(prompt), headers=headers,
                                  timeout=self.timeout) as r:
                    r.raise_for_status()
                    for line in r.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                            delta = obj["choices"][0].get("delta", {}).get("content", "")
                        except Exception:
                            continue
                        if not delta:
                            continue
                        if first:
                            self.stats.first_chunk_ms = (time.monotonic()-t0)*1000
                            first = False
                        self.stats.chunks += 1; self.stats.chars += len(delta)
                        yield delta
                        if self.stats.chars > self.token_budget * 3:
                            yield "\nstop\n"
                            break
                self.stats.total_ms = (time.monotonic()-t0)*1000
                return
            except Exception:
                self.stats.errors += 1
                if attempt >= self.retries:
                    self.stats.total_ms = (time.monotonic()-t0)*1000
                    yield "stop\n"
                    return
                time.sleep(0.2 * (attempt + 1))

class OllamaPlanner(OpenAICompatibleStreamPlanner):
    name = "ollama"
    def __init__(self, model: str = "qwen2.5", base_url: str = "http://127.0.0.1:11434/v1", **kw):
        super().__init__(base_url, model, **kw)

class CodexCLIPlanner:
    """复用已登录的 Codex/Claude Code CLI，子进程逐行读 stdout。"""
    name = "codex_cli"
    def __init__(self, cmd: list[str] | None = None, timeout: float = 60.0) -> None:
        self.cmd = cmd or ["codex", "exec", "--skip-git-repo-check"]
        self.timeout = timeout
        self.stats = PlannerStats()
    def stream(self, prompt: str, context: Any = None) -> Iterator[str]:
        self.stats.requests += 1
        t0 = time.monotonic(); first = True
        try:
            p = subprocess.Popen(self.cmd + [prompt], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, bufsize=1)
            assert p.stdout is not None
            for line in p.stdout:
                if first:
                    self.stats.first_chunk_ms = (time.monotonic()-t0)*1000
                    first = False
                self.stats.chunks += 1; self.stats.chars += len(line)
                yield line
            p.wait(timeout=self.timeout)
        except Exception:
            self.stats.errors += 1
            yield "stop\n"
        self.stats.total_ms = (time.monotonic()-t0)*1000

class PlannerRouter:
    """按可用性依次降级：主 planner 出错时切到备用，最后保守 stop。"""
    def __init__(self, planners: list[Planner]) -> None:
        self.planners = planners
        self.used: list[str] = []
    def stream(self, prompt: str, context: Any = None) -> Iterator[str]:
        for i, p in enumerate(self.planners):
            got = False
            try:
                for c in p.stream(prompt, context):
                    got = True
                    yield c
                if got:
                    self.used.append(p.name)
                    return
            except Exception:
                continue
        self.used.append("fallback_stop")
        yield "stop\n"
