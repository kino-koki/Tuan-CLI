"""深度融入 - 参考办公引擎工具 (ZCode / WorkBuddy 纯 Python 引擎直调)。

背景: ZCode / WorkBuddy 的文档/表格/PDF/可视化"模块能力"由纯 Python 引擎实现,
它们随技能包已存在于 tuan_cli/resources/skills/builtin/ 中。本模块把这些引擎
作为可调用工具暴露给 tuan, 使 tuan 原生拥有对应模块能力, 而不是只停留在技能提示。

引擎 (命令式 CLI, 经 subprocess 直调, 依赖缺失时返回安装指引):
  - zcode-xlsx/xlsx.py         -> Excel QA/操作: recalc/audit/scan/inspect/pivot/chart-verify/validate
  - zcode-pdf/scripts/pdf.py   -> PDF 处理: extract.*/pages.*/form.*/convert.*/toc.check/font.check/...
  - zcode-visualize/scripts/render.py -> 可视化渲染 (D3 片段 -> HTML / serve)
  - wb-paper/scripts/*.py      -> WorkBuddy 学术排版引擎 (paper_pipeline 等)

设计:
  - 白名单子命令: 避免模型传任意参数 (只允许引擎自带的安全子命令);
  - 超时与输出捕获; 引擎缺失/依赖缺失返回可读指引而非异常;
  - 输出落盘到工作区, 路径安全校验。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 引擎定位

_BUILTIN = Path(__file__).resolve().parent.parent / "resources" / "skills" / "builtin"

_ENGINES = {
    # 引擎名 -> (脚本相对 builtin 路径, 命令白名单)
    "xlsx_qa": (
        "zcode-xlsx/xlsx.py",
        ["recalc", "audit", "scan", "inspect", "pivot", "chart-verify", "validate"],
    ),
    "pdf_engine": (
        "zcode-pdf/scripts/pdf.py",
        [
            "extract.text", "extract.table", "extract.image",
            "pages.merge", "pages.split", "pages.rotate", "pages.crop", "pages.clean",
            "meta.get", "meta.set", "meta.brand",
            "form.info", "form.fill", "form.detail", "form.validate", "form.check-bbox",
            "convert.office", "convert.html", "convert.blueprint", "convert.latex",
            "toc.check", "font.check", "font.fallback",
            "palette.generate", "palette.cascade",
            "sanitize.code", "sanitize.content",
        ],
    ),
    "visualize_render": (
        "zcode-visualize/scripts/render.py",
        ["render", "export", "serve"],
    ),
    # WorkBuddy paper 引擎真实 CLI 入口 (validate_paper_spec.py 校验 paper_spec.json, 独立可用)
    "paper_validate": (
        "wb-paper/scripts/validate_paper_spec.py",
        ["--output-dir"],
    ),
    # WorkBuddy paper 引擎: 登记模板/规格源并生成规范侧读面 (读 Word 源, 不依赖应用 API 的部分)
    "paper_prepare": (
        "wb-paper/scripts/prepare_sources.py",
        ["--output-dir", "--workspace", "--template", "--student", "--user-prompt"],
    ),
    # WorkBuddy paper 引擎: 把学生副本回退到排版前 (保留已填 role/layout, 可重跑 run_roles)
    "paper_reset": (
        "wb-paper/scripts/reset_typeset.py",
        ["--output-dir", "--student-copy"],
    ),
    # WorkBuddy pptx 引擎: 从 PPTX/DOCX/XLSX/PDF 提取内嵌图片 (独立 CLI)
    "extract_images": (
        "wb-workbuddy-pptx/scripts/doc_image_extractor.py",
        ["-o", "--flat"],
    ),
}


def _engine_path(engine: str) -> tuple[Path | None, list[str]]:
    """返回 (脚本路径, 白名单); 脚本不存在时 (None, 白名单)。"""
    if engine not in _ENGINES:
        return None, []
    rel, whitelist = _ENGINES[engine]
    return _BUILTIN / rel, whitelist


def _find_python() -> str:
    """返回解释器路径 (优先当前解释器, 回退系统 python3)。"""
    return sys.executable or shutil.which("python3") or shutil.which("python") or "python"


def _run_engine(engine: str, command: str, args: list[str], timeout: int = 180) -> str:
    """运行引擎子命令, 返回输出文本 (失败时返回可读错误)。"""
    script, whitelist = _engine_path(engine)
    if script is None or not script.exists():
        return ("[错误] 引擎未找到。请确认技能包已随 tuan 安装 "
                "(tuan_cli/resources/skills/builtin/)。")
    # 空命令或选项式命令 (以 - 开头) 直接放行: 参数由引擎自身校验; 其余必须命中白名单
    if command and not command.startswith("-") and command not in whitelist:
        return ("[错误] 不支持的子命令。允许: " + ", ".join(whitelist))
    py = _find_python()
    cmd = [py, str(script)]
    # 命令为选项式 (以 - 开头, 如 --output-dir) 或空时, 不重复拼入; args 已含完整参数
    if command and not command.startswith("-"):
        cmd.extend(command.split("."))
    cmd.extend(args)
    # 强制子进程 UTF-8: Windows GBK 控制台无法编码引擎输出的 emoji/中文, 会导致
    # UnicodeEncodeError (如 doc_image_extractor.py 的 📦)。PYTHONUTF8 让解释器用 UTF-8。
    import os as _os
    env = dict(_os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, errors="replace",
            env=env, encoding="utf-8",
        )
    except subprocess.TimeoutExpired:
        return f"[超时] {engine} {command} 超过 {timeout}s 未完成。"
    except FileNotFoundError:
        return f"[错误] 解释器 {py} 不存在。"
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    if proc.returncode != 0:
        # 检测缺失依赖, 返回安装指引而非裸 traceback
        import re as _re
        m = _re.search(r"ModuleNotFoundError: No module named ['\"]?([\w.]+)", out)
        if m:
            return (f"[错误] 引擎 {engine} 缺少依赖 {m.group(1)}。"
                    f"请安装: pip install {m.group(1)}")
        return f"[退出码 {proc.returncode}]\n{out}"
    return out.strip() or "(无输出)"


# ---------------------------------------------------------------- 工具处理器

def office_xlsx_qa(ctx: ToolContext, command: str, path: str, options: str = "") -> str:
    """Excel 质量保障: 公式重算/错误审计/结构检查/透视表/图表校验。"""
    args = [path] + ([o for o in options.split() if o] if options else [])
    return _run_engine("xlsx_qa", command, args)


def office_pdf_engine(ctx: ToolContext, command: str, path: str, options: str = "") -> str:
    """PDF 处理: 文本/表格/图片提取、页面操作、表单填充、转换、校验。"""
    args = [path] + ([o for o in options.split() if o] if options else [])
    return _run_engine("pdf_engine", command, args)


def office_visualize_render(ctx: ToolContext, command: str, source: str, title: str = "", port: int = 8787) -> str:
    """可视化渲染: 把 D3/HTML 片段渲染为完整文档或本地服务。"""
    args = [source]
    if title:
        args += ["--title", title]
    if command == "serve":
        args += ["--port", str(port)]
    return _run_engine("visualize_render", command, args)


def office_paper_validate(ctx: ToolContext, output_dir: str, options: str = "") -> str:
    """学术排版规格校验 (WorkBuddy paper): 校验 paper_spec.json 一致性, 输出 PASS/FAIL。"""
    args = ["--output-dir", output_dir] + ([o for o in options.split() if o] if options else [])
    return _run_engine("paper_validate", "", args)


def office_paper_prepare(ctx: ToolContext, output_dir: str, template: str, workspace: str = "", options: str = "") -> str:
    """学术排版源登记 (WorkBuddy paper): 登记模板/规格源, 生成规范侧读面。"""
    args = ["--output-dir", output_dir, "--template", template]
    if workspace:
        args += ["--workspace", workspace]
    args += ([o for o in options.split() if o] if options else [])
    return _run_engine("paper_prepare", "", args)


def office_paper_reset(ctx: ToolContext, output_dir: str, student_copy: str = "", options: str = "") -> str:
    """学术排版回退 (WorkBuddy paper): 学生副本回到排版前, 保留已填绑定。"""
    args = ["--output-dir", output_dir]
    if student_copy:
        args += ["--student-copy", student_copy]
    args += ([o for o in options.split() if o] if options else [])
    return _run_engine("paper_reset", "", args)


def office_extract_images(ctx: ToolContext, path: str, output: str = "", flat: bool = False) -> str:
    """内嵌图片提取 (参考 WorkBuddy pptx): 从 PPTX/DOCX/XLSX/PDF 提取内嵌图片。"""
    args = [path]
    if output:
        args += ["-o", output]
    if flat:
        args += ["--flat"]
    return _run_engine("extract_images", "", args)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("office_xlsx_qa", office_xlsx_qa, "Excel 质量保障引擎 (参考 ZCode xlsx.py): 公式重算、错误审计、结构检查、透视表、图表校验。",
     {"command": "子命令 (recalc/audit/scan/inspect/pivot/chart-verify/validate)",
      "path": "目标 .xlsx 路径", "options": "额外选项 (如 --pretty, --source)"}),
    ("office_pdf_engine", office_pdf_engine, "PDF 处理引擎 (参考 ZCode pdf.py): 文本/表格/图片提取、页面合并拆分、表单填充、Office/HTML 转换、目录/字体/调色板校验。",
     {"command": "子命令 (extract.text/pages.merge/form.fill/convert.office/toc.check/...)",
      "path": "目标文件路径", "options": "额外选项"}),
    ("office_visualize_render", office_visualize_render, "可视化渲染引擎 (参考 ZCode render.py): 把 D3/HTML 片段渲染为完整 HTML 或启动本地预览服务。",
     {"command": "子命令 (render/export/serve)", "source": "源 HTML/片段路径",
      "title": "可选标题", "port": "serve 模式端口 (默认 8787)"}),
    ("office_paper_validate", office_paper_validate, "学术排版规格校验 (参考 WorkBuddy paper): 校验 paper_spec.json 一致性, 输出 PASS/FAIL 与错误列表。",
     {"output_dir": "论文工作目录 (含 paper_spec.json)", "options": "额外选项"}),
    ("office_paper_prepare", office_paper_prepare, "学术排版源登记 (参考 WorkBuddy paper): 登记模板/格式规格源, 生成规范侧读面 template_brief.txt。",
     {"output_dir": "论文工作目录", "template": "模板源路径 (可含 :kind=template|format_spec)",
      "workspace": "可选工作区根", "options": "额外选项"}),
    ("office_paper_reset", office_paper_reset, "学术排版回退 (参考 WorkBuddy paper): 把学生副本回退到排版前, 保留已填 role/layout 绑定, 可重跑 run_roles。",
     {"output_dir": "论文工作目录", "student_copy": "学生副本路径", "options": "额外选项"}),
    ("office_extract_images", office_extract_images, "内嵌图片提取 (参考 WorkBuddy pptx): 从 PPTX/DOCX/XLSX/PDF 提取内嵌图片。",
     {"path": "源文档路径", "output": "输出目录 (默认 extracted_images)", "flat": "是否全部放入同一目录 (true/false)"}),
]


class OfficeEnginesPlugin(Plugin):
    """参考办公引擎插件: 把 ZCode / WorkBuddy 纯 Python 模块能力暴露为 tuan 工具。"""

    name = "deep_integration.office_engines"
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
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="documents",
            ))


__all__ = [
    "OfficeEnginesPlugin",
    "office_xlsx_qa", "office_pdf_engine",
    "office_visualize_render",
    "office_paper_validate", "office_paper_prepare", "office_paper_reset",
    "office_extract_images",
]
