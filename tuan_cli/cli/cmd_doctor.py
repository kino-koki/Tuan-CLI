"""`tuan doctor` —— 环境健康诊断。

设计要点:

- **插件容器 / 零重依赖**: 本模块不构建完整 kernel, 只做"文件系统 + 环境 + 配置文件"
  的轻量自检, 启动快、可在 CI / 容器里跑; 重依赖 (模型连通/引擎健康) 仍由
  ``cmd_chat.cmd_doctor`` 的完整链路承担 (旧测试与旧行为不受影响)。
- **结构化 findings**: ``run_checks()`` 返回纯数据 (list[dict]), 不直接 print,
  便于 ``--json`` 脚本消费与单测断言。
- **分级退出码**: 0 = 全部通过; 1 = 仅有警告; 2 = 有错误。
- **--fix**: 只修"安全且可逆"的问题 (建目录、补 frontmatter 占位字段), 不碰密钥。

诊断项 (category):
    config    配置文件 config.yaml 语法 / 必填字段 / 未知字段 / 版本兼容
    skills    技能 frontmatter 合法性 (name/description 必填, 正文非空, 无重复 slug)
    project   TUAN.md / AGENTS.md / CLAUDE.md 可读性 / 体积 / 编码
    env       Python 版本 / git / 工作区可写 / venv 检测
    cache     system prompt 稳定段哈希 / 记忆存储可读写
    network   (--network) API endpoint 可达性
"""

from __future__ import annotations
from ..paths import default_workspace

import hashlib
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import __version__
from ..config import home_dir

import logging
log = logging.getLogger(__name__)

# frontmatter 正则: 与 skills/manager.py 保持一致 (^---\n ... \n---\n)
_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)

# 项目指令文件体积上限 (对标 Codex project_doc_max_bytes ≈ 32KiB)
_PROJECT_DOC_MAX = 32 * 1024

# 项目指令候选文件名 (三读: tuan 优先, 回退 AGENTS / CLAUDE; QXT.md 为旧名兼容)
_PROJECT_DOC_NAMES = ("TUAN.md", "QXT.md", "AGENTS.md", "CLAUDE.md")

# 配置文件里允许出现的顶层键 (未知键 -> 警告而非错误)
def _known_top_keys() -> set:
    """配置里合法的顶层段 = DEFAULT_CONFIG 的键 + 一批历史/兼容段。

    早先这里是一份手抄白名单, 长期没跟 defaults.py 同步 —— 于是把用户**按官方
    文档写的** agent/context/logging/loop/router 等段误报成「未知顶层字段/
    拼写错误」, 而真正的历史兼容段反而漏检。现改为以 defaults 为权威来源自动
    取键, 再并上兼容段, 新增配置段不会再漂移。
    """
    keys = set()
    try:
        from ..config.defaults import DEFAULT_CONFIG

        keys |= set(DEFAULT_CONFIG.keys())
    except Exception as exc:  # noqa: BLE001 - 导入失败退回兼容段
        log.warning("_known_top_keys(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return keys | _LEGACY_TOP_KEYS


# defaults.py 未声明但历史版本接受、且被文档提及过的顶层段。
_LEGACY_TOP_KEYS = {
    "acp",
    "fusion",
    "logging",
    "onboarding",
    "version",
}

_KNOWN_TOP_KEYS = _known_top_keys()


# ------------------------------------------------------------------ finding 构造


def _f(
    category: str,
    status: str,
    message: str,
    *,
    detail: str = "",
    fixable: bool = False,
    fixed: bool = False,
    path: str = "",
) -> dict[str, Any]:
    """构造一条结构化 finding。status ∈ {"ok","warn","error"}。"""
    return {
        "category": category,
        "status": status,
        "message": message,
        "detail": detail,
        "fixable": fixable,
        "fixed": fixed,
        "path": path,
    }


# ------------------------------------------------------------------ 配置检查


def _check_config(home: Path, fix: bool) -> list[dict[str, Any]]:
    """检查 ~/.tuan/config.yaml 语法 / 必填字段 / 未知字段 / 版本。"""
    findings: list[dict[str, Any]] = []
    cfg_path = home / "config.yaml"
    if not cfg_path.exists():
        findings.append(
            _f(
                "config",
                "warn",
                "未找到用户配置文件 config.yaml",
                detail="首次运行属正常; 运行 `tuan setup` 或 `tuan onboarding` 初始化。",
                path=str(cfg_path),
            )
        )
        return findings

    raw = cfg_path.read_text(encoding="utf-8", errors="replace")

    from .. import _yaml as yaml

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        # 提取行号, 给用户可定位的错误信息
        line = getattr(exc, "problem_mark", None)
        line_no = line.line + 1 if line is not None else None
        loc = f"第 {line_no} 行" if line_no else "未知位置"
        findings.append(
            _f(
                "config",
                "error",
                f"config.yaml 语法错误 ({loc})",
                detail=str(exc).splitlines()[0] if str(exc) else "",
                path=str(cfg_path),
            )
        )
        return findings

    if data is None:
        data = {}
    if not isinstance(data, dict):
        findings.append(
            _f(
                "config",
                "error",
                "config.yaml 顶层必须是键值映射 (mapping)",
                path=str(cfg_path),
            )
        )
        return findings

    findings.append(_f("config", "ok", "config.yaml 语法合法", path=str(cfg_path)))

    # ---- 必填字段 (仅当文件存在且非空时才要求, 避免对全新安装误报) ----
    model = data.get("model") or {}
    if not isinstance(model, dict):
        findings.append(
            _f("config", "error", "config.model 必须是映射", path=str(cfg_path))
        )
    else:
        if not model.get("provider"):
            findings.append(
                _f(
                    "config",
                    "warn",
                    "config.model.provider 未设置",
                    detail="运行 `tuan models set <provider> <model>` 选择供应商。",
                    path=str(cfg_path),
                )
            )
        if not model.get("model"):
            findings.append(
                _f(
                    "config",
                    "warn",
                    "config.model.model 未设置",
                    detail="运行 `tuan models set <provider> <model>` 选择模型。",
                    path=str(cfg_path),
                )
            )

    # ---- 未知顶层字段 (警告, 不阻塞) ----
    unknown = sorted(k for k in data.keys() if k not in _known_top_keys())
    if unknown:
        findings.append(
            _f(
                "config",
                "warn",
                f"config.yaml 含未知顶层字段: {', '.join(unknown)}",
                detail="拼写错误或废弃配置; tuan 会忽略它们。",
                path=str(cfg_path),
            )
        )

    # ---- 版本兼容性: config 里若带 version 字段, 不应高于当前运行版本 ----
    cfg_ver = data.get("version")
    if isinstance(cfg_ver, str) and cfg_ver:
        try:
            from packaging.version import Version

            if Version(cfg_ver) > Version(__version__):
                findings.append(
                    _f(
                        "config",
                        "warn",
                        f"配置版本 {cfg_ver} 高于当前 tuan {__version__}",
                        detail="可能来自更新版本; 建议 `tuan upgrade` 或降级配置。",
                        path=str(cfg_path),
                    )
                )
        except Exception as exc:  # noqa: BLE001 - packaging 可选 / 版本号解析失败
            log.warning("_check_config(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    return findings


# ------------------------------------------------------------------ 技能检查


def _parse_frontmatter(path: Path) -> tuple[dict[str, Any], str, Optional[str]]:
    """读取技能文件, 返回 (meta_dict, body, error)。error 非 None 表示解析失败。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {}, "", f"读取失败: {exc}"
    m = _FRONT_RE.match(text)
    if not m:
        return {}, text, "缺少 YAML frontmatter (开头应为 --- )"
    fm_text = m.group(1)
    body = text[m.end() :]
    from .. import _yaml as yaml

    try:
        meta = yaml.safe_load(fm_text) or {}
    except yaml.YAMLError as exc:
        return {}, body, f"frontmatter YAML 语法错误: {str(exc).splitlines()[0]}"
    if not isinstance(meta, dict):
        return {}, body, "frontmatter 顶层必须是映射"
    return meta, body, None


def _check_skills(home: Path, workspace: Path, fix: bool) -> list[dict[str, Any]]:
    """扫描用户级 + 项目级技能目录, 校验每个 SKILL.md / *.md 技能的 frontmatter。"""
    findings: list[dict[str, Any]] = []
    skill_dirs: list[Path] = [
        home / "skills",
        home / ".agents" / "skills",
        workspace / ".tuan" / "skills",
        workspace / ".agents" / "skills",
    ]
    seen_slugs: dict[str, Path] = {}
    scanned = 0
    for d in skill_dirs:
        if not d.is_dir():
            continue
        # 单文件技能: <dir>/<slug>.md
        for md in sorted(d.glob("*.md")):
            scanned += 1
            findings.extend(_check_one_skill(md, seen_slugs, fix))
        # 目录型技能包: <dir>/<slug>/SKILL.md
        for child in sorted(p for p in d.iterdir() if p.is_dir()):
            sk = child / "SKILL.md"
            if sk.exists():
                scanned += 1
                findings.extend(_check_one_skill(sk, seen_slugs, fix))

    if scanned == 0:
        findings.append(
            _f("skills", "ok", "未发现用户/项目技能 (正常, 可后续用 / 蒸馏沉淀)")
        )
    else:
        findings.append(_f("skills", "ok", f"共扫描 {scanned} 个技能文件"))
    return findings


def _check_one_skill(
    path: Path, seen_slugs: dict[str, Path], fix: bool
) -> list[dict[str, Any]]:
    """校验单个技能文件: name/description 必填, 正文非空, slug 不重复。"""
    out: list[dict[str, Any]] = []
    slug = path.parent.name if path.name == "SKILL.md" else path.stem
    meta, body, err = _parse_frontmatter(path)
    rel = str(path)

    if err:
        out.append(_f("skills", "error", f"技能 {slug}: {err}", path=rel))
        return out

    # 重复 slug
    if slug in seen_slugs:
        out.append(
            _f(
                "skills",
                "warn",
                f"技能 slug 重复: {slug}",
                detail=f"{seen_slugs[slug]} 与 {rel} 同名, 后者被忽略。",
                path=rel,
            )
        )
    else:
        seen_slugs[slug] = path

    missing = [k for k in ("name", "description") if not str(meta.get(k, "")).strip()]
    if missing:
        out.append(
            _f(
                "skills",
                "error",
                f"技能 {slug}: frontmatter 缺少必填字段 {', '.join(missing)}",
                detail="必填: name, description。",
                path=rel,
                fixable=True,
            )
        )
        if fix:
            fixed = _fix_skill_frontmatter(path, meta, missing)
            if fixed:
                out[-1] = {
                    **out[-1],
                    "status": "warn",
                    "fixed": True,
                    "message": f"技能 {slug}: 已补占位字段 {', '.join(missing)} (请改成真实内容)",
                }
    elif not body.strip():
        out.append(_f("skills", "warn", f"技能 {slug}: 正文为空", path=rel))
    else:
        out.append(_f("skills", "ok", f"技能 {slug}: frontmatter 合法", path=rel))
    return out


def _fix_skill_frontmatter(
    path: Path, meta: dict[str, Any], missing: list[str]
) -> bool:
    """给缺字段的技能 frontmatter 补占位值 (安全可逆: 仅追加行, 不改正文)。"""
    try:
        text = path.read_text(encoding="utf-8")
        m = _FRONT_RE.match(text)
        if not m:
            return False
        lines = m.group(1).splitlines()
        for key in missing:
            placeholder = f"TODO-{key}"
            lines.append(f"{key}: {placeholder}")
        new_fm = "\n".join(lines)
        new_text = text[: m.start(1)] + new_fm + text[m.end(1) :]
        path.write_text(new_text, encoding="utf-8")
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ 项目指令检查


def _check_project_docs(workspace: Path) -> list[dict[str, Any]]:
    """检查 TUAN.md / AGENTS.md / CLAUDE.md 可读性 / 体积 / 编码。"""
    findings: list[dict[str, Any]] = []
    found_any = False
    for name in _PROJECT_DOC_NAMES:
        p = workspace / name
        if not p.exists():
            continue
        found_any = True
        try:
            raw = p.read_bytes()
        except OSError as exc:
            findings.append(
                _f("project", "error", f"{name}: 无法读取 ({exc})", path=str(p))
            )
            continue
        size = len(raw)
        # 编码检测: 严格 UTF-8 解码, 失败即警告
        try:
            raw.decode("utf-8")
            enc_ok = True
        except UnicodeDecodeError:
            enc_ok = False
        item = _f("project", "ok", f"{name}: 可读 ({size} 字节)", path=str(p))
        if not enc_ok:
            item = _f(
                "project",
                "warn",
                f"{name}: 非 UTF-8 编码",
                detail="建议转存为 UTF-8 (无 BOM), 否则 Agent 可能误读。",
                path=str(p),
            )
        elif size > _PROJECT_DOC_MAX:
            item = _f(
                "project",
                "warn",
                f"{name}: 体积 {size // 1024}KB 超过 32KB 建议上限",
                detail="过长会占用上下文; 建议拆分或精简。",
                path=str(p),
            )
        findings.append(item)
    if not found_any:
        findings.append(
            _f(
                "project",
                "ok",
                "未发现 TUAN.md / AGENTS.md / CLAUDE.md (可用 /init 生成)",
                path=str(workspace),
            )
        )
    return findings


# ------------------------------------------------------------------ 环境检查


def _check_env(home: Path, workspace: Path, fix: bool) -> list[dict[str, Any]]:
    """Python 版本 / git / 工作区可写 / venv 检测。"""
    findings: list[dict[str, Any]] = []

    # Python 版本 >= 3.10
    v = sys.version_info
    if v >= (3, 10):
        findings.append(
            _f("env", "ok", f"Python {v.major}.{v.minor}.{v.micro} (≥3.10)")
        )
    else:
        findings.append(
            _f(
                "env",
                "error",
                f"Python {v.major}.{v.minor} 过低",
                detail="tuan 需要 Python ≥ 3.10, 请升级解释器。",
            )
        )

    # git 可用性
    import shutil

    git_path = shutil.which("git")
    if git_path:
        findings.append(_f("env", "ok", f"git 可用 ({git_path})"))
    else:
        findings.append(
            _f(
                "env",
                "warn",
                "未检测到 git",
                detail="版本感知 / /diff / /undo 等功能需要 git; 建议安装 Git for Windows。",
            )
        )

    # 工作区可写
    probe = workspace / ".tuan_write_probe"
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        findings.append(_f("env", "ok", f"工作区可写 ({workspace})"))
    except OSError as exc:
        findings.append(_f("env", "error", f"工作区不可写: {exc}", path=str(workspace)))

    # venv 检测
    in_venv = bool(os.environ.get("VIRTUAL_ENV"))
    if in_venv:
        findings.append(
            _f("env", "ok", f"运行于虚拟环境 ({os.environ['VIRTUAL_ENV']})")
        )
    else:
        findings.append(
            _f(
                "env",
                "warn",
                "未检测到虚拟环境 (VIRTUAL_ENV 未设置)",
                detail="建议在项目 venv 内运行, 避免污染全局解释器。",
            )
        )

    # --fix: 确保 home 与 skills 目录存在
    if fix:
        created = []
        for d in (home, home / "skills", home / ".agents"):
            if not d.exists():
                try:
                    d.mkdir(parents=True, exist_ok=True)
                    created.append(str(d))
                except OSError:
                    pass
        if created:
            findings.append(
                _f(
                    "env",
                    "ok",
                    f"--fix: 已创建缺失目录 {len(created)} 个",
                    detail="; ".join(created),
                )
            )
    return findings


# ------------------------------------------------------------------ 缓存自检


def _check_cache(home: Path) -> list[dict[str, Any]]:
    """system prompt 稳定段哈希 + 记忆存储可读写。"""
    findings: list[dict[str, Any]] = []

    # system prompt 稳定段哈希: 取 prompts 模块里"稳定前缀"的可导入入口;
    # 若 prompts.py 尚未显式分段 (差距分析 A1), 则退化为对整个 prompts 源码做哈希,
    # 仅证明它可被导入且哈希稳定, 不报错。
    try:
        from ..core import prompts as _prompts  # noqa: PLC0415

        src = getattr(_prompts, "__file__", None)
        if src and Path(src).exists():
            digest = hashlib.sha256(Path(src).read_bytes()).hexdigest()[:12]
            findings.append(
                _f(
                    "cache",
                    "ok",
                    f"system prompt 模块可导入 (sha256:{digest})",
                    detail="稳定段缓存边界见 docs/gap_analysis (A1)。",
                )
            )
        else:
            findings.append(_f("cache", "ok", "system prompt 模块可导入"))
    except Exception as exc:  # noqa: BLE001
        findings.append(_f("cache", "warn", f"system prompt 模块导入失败: {exc}"))

    # 记忆存储可读写: 在 home 下写一个探针文件
    mem_dir = home / "memory"
    probe = mem_dir / ".doctor_probe"
    try:
        mem_dir.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        back = probe.read_text(encoding="utf-8")
        probe.unlink()
        if back == "ok":
            findings.append(_f("cache", "ok", f"记忆存储可读写 ({mem_dir})"))
        else:
            findings.append(
                _f("cache", "error", "记忆存储读写不一致", path=str(mem_dir))
            )
    except OSError as exc:
        findings.append(
            _f("cache", "error", f"记忆存储不可写: {exc}", path=str(mem_dir))
        )
    return findings


# ------------------------------------------------------------------ 网络检查 (可选)


def _check_network(home: Path) -> list[dict[str, Any]]:
    """--network: 探测已配置 API endpoint 的可达性。"""
    findings: list[dict[str, Any]] = []
    cfg_path = home / "config.yaml"
    base_url = ""
    if cfg_path.exists():
        from .. import _yaml as yaml

        try:
            data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            model = data.get("model") or {}
            base_url = model.get("base_url") or ""
        except Exception as exc:  # noqa: BLE001
            log.warning("_check_network(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    if not base_url:
        findings.append(_f("network", "warn", "未配置 model.base_url, 跳过网络探测"))
        return findings
    try:
        import ssl
        import urllib.request

        t0 = time.time()
        req = urllib.request.Request(base_url, method="HEAD")
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=4, context=ctx) as resp:
            resp.read()
        ms = (time.time() - t0) * 1000
        findings.append(_f("network", "ok", f"{base_url} 可达 ({ms:.0f}ms)"))
    except Exception as exc:  # noqa: BLE001
        findings.append(
            _f(
                "network",
                "warn",
                f"{base_url} 不可达: {exc}",
                detail="检查代理 / --offline / 网络连接。",
            )
        )
    return findings


# ------------------------------------------------------------------ DSH 原生插件


def _check_dsh_plugins() -> list[dict[str, Any]]:
    """DSH 0.2 原生插件系统自检: 官方 bundle 是否可识别/describe/apply 全链路。

    category = plugins. 缺 bundle 时 warn (非故障, 官方生态可能未部署);
    bundle 存在但加载/契约失败时 error (真实缺口, 需修复)。
    """
    findings: list[dict[str, Any]] = []
    bundle = Path(r"G:\Tuan-CLI-Official\plugins\tuan-skills-bundle")
    entry = bundle / "lib" / "index.js"
    if not entry.exists():
        findings.append(
            _f(
                "plugins",
                "warn",
                "未找到 tuan-skills-bundle (DSH 原生插件), 跳过",
                detail="部署官方生态后 `tuan doctor` 将验证 DSH 原生插件全链路。",
            )
        )
        return findings
    try:
        from ..skills.plugin_sdk import DshPluginLoader

        loader = DshPluginLoader(timeout=30)
        if not loader.is_dsh_native(bundle):
            findings.append(
                _f("plugins", "error", "tuan-skills-bundle 未被识别为 DSH 原生插件")
            )
            return findings
        # bundle 的 npm 依赖是否已安装: 未 `npm install` 时 describe 会
        # ERR_MODULE_NOT_FOUND —— 属环境缺依赖, 报 warn 而非 error。
        try:
            import json as _json
            deps = _json.loads((bundle / "package.json").read_text(encoding="utf-8")) \
                .get("dependencies") or {}
        except (OSError, ValueError):
            deps = {}
        roots = [bundle, bundle.parent, bundle.parent.parent]
        missing = [n for n in deps
                   if not any((r / "node_modules" / n).exists() for r in roots)]
        if missing:
            findings.append(
                _f("plugins", "warn",
                   f"tuan-skills-bundle 缺少 npm 依赖 {len(missing)} 个 (先在其目录 npm install)",
                   detail="缺依赖: " + ", ".join(missing[:5]))
            )
            return findings
        meta = loader.describe(bundle)
        if not meta.get("name"):
            findings.append(
                _f("plugins", "error", "DSH 原生插件 describe 失败",
                   detail=meta.get("error", "无契约"))
            )
            return findings
        # inject 依赖全部可解析?
        inject_res = meta.get("injectResolved") or []
        unresolved = [it for it in inject_res if not it.get("resolved")]
        # Config schema 字段?
        fields = meta.get("configFields") or {}
        # apply 运行时执行?
        applied = loader.apply_plugin(bundle, {"providerName": "tuan-skills", "rank": 300})
        skill_count = len(applied.get("skills", [])) if applied.get("applied") else 0
        # get 契约: 完整定义含 content (DSH /skill 命令实际加载路径)
        get_skills = loader.get_skills(bundle)
        get_count = len(get_skills)
        get_with_content = sum(1 for s in get_skills if s.get("content"))
        get_ok = get_count >= 1 and get_with_content == get_count
        # observeHostMutation 接线: fs/observed 事件派发是否转调 host mutation 观测
        mut = loader.emit_mutation(bundle, actor="edit")
        mut_count = mut.get("mutationCount", 0)
        mut_ok = mut_count >= 1
        status = "ok" if (not unresolved and fields and skill_count >= 1 and get_ok and mut_ok) else "warn"
        detail = (
            f"契约: {meta.get('name')} | inject={len(inject_res)} "
            f"(未解析 {len(unresolved)}) | Config 字段 {len(fields)} | "
            f"apply 技能 {skill_count} | get 定义 {get_count} (含正文 {get_with_content}) | "
            f"host mutation {mut_count}"
        )
        findings.append(_f("plugins", status, detail))
    except Exception as exc:  # noqa: BLE001
        findings.append(_f("plugins", "error", f"DSH 原生插件自检异常: {exc}"))
    return findings


# ------------------------------------------------------------------ 主编排


def _check_api_contract() -> list[dict[str, Any]]:
    """API 冻结契约兼容性体检 (ROADMAP 阶段二 / docs/API_FREEZE.md §7)。

    现场重算 6 个冻结候选面并与 ``bench/api-contract.json`` 比对:
    删除/改签名/文档漂移 = error, 新增 = ok 提示, 契约工具自身不可用 = warn
    (不让工具故障把整条体检误判成用户环境错误)。
    """
    try:
        from ..api_contract import BASELINE, compatibility_report
        report = compatibility_report()
    except Exception as exc:  # noqa: BLE001 - doctor 不能因契约工具崩掉
        # 审计链要求: 宽 except 必须留日志或重抛, 不能静默吞掉。
        log.warning("_check_api_contract(): 契约体检未完成: %s", exc)
        return [_f("api_contract", "warn",
                   f"API 契约体检未完成: {exc}")]
    problems = (list(report.get("breaking", []))
                + list(report.get("doc_drift", [])))
    if problems:
        return [_f("api_contract", "error",
                   "API 契约与冻结基线不兼容 (删除/改签名需走 deprecation window)",
                   detail="; ".join(problems[:8]), path=BASELINE)]
    additions = list(report.get("additions", []))
    faces = report.get("faces", {})
    total = sum(v for v in faces.values() if isinstance(v, int))
    top = len({k.split(".")[0] for k in faces})
    face_detail = ", ".join(f"{k}={v}" for k, v in sorted(faces.items()))
    detail = (f"{top} 个契约面 (摊平 {len(faces)} 组) / {total} 条"
              f" [{face_detail}]"
              + (f" · 新增 {len(additions)} 条 (只增不改, 允许)" if additions else ""))
    return [_f("api_contract", "ok", "API 契约与冻结基线兼容",
               detail=detail, path=BASELINE)]


def _check_runtime_posture() -> list[dict[str, Any]]:
    """T08/T09/T10: 把三条最容易被误解的出厂默认值显式化。只读, 不改裁决。"""
    from ..core.runtime_posture import posture
    try:
        p = posture()
    except Exception as exc:
        log.debug("运行姿态探测失败: %s", exc)
        return [_f("runtime", "warn",
                   "运行姿态探测失败: %s" % type(exc).__name__,
                   detail="用 `tuan safe baseline strict` / 配置显式确认安全默认值。")]
    backend, available = str(p["isolation_backend"]), bool(p["isolation_available"])
    prefer, deny, fails = str(p["isolation_prefer"]), bool(p["network_deny_default"]), int(p["audit_failures"])
    out: list[dict[str, Any]] = []
    if backend == "local":
        out.append(_f("runtime", "warn", "isolation backend: local (configured: %s)" % prefer,
            detail="WARN: local 无 OS 级隔离, 仅静态滤网兜底; 强隔离不可用时会 fail-closed 拒绝。"
                   "用 `tuan safe baseline strict` 或显式配置 sandbox.backend。"))
    elif backend == "unknown" or not available:
        out.append(_f("runtime", "warn",
            "isolation backend: %s (configured: %s, 探测未通过)" % (backend, prefer),
            detail="指定的强后端不可用, 上层应 fail-closed 拒绝; 不要以为已在沙箱里。"))
    else:
        out.append(_f("runtime", "ok", "isolation backend: %s (configured: %s)" % (backend, prefer),
            detail="当前生效的是该强隔离后端; `tuan safe baseline strict` 可切换严格预设。"))
    out.append(_f("runtime", "ok" if deny else "warn",
        "network default: %s" % ("deny" if deny else "allow"),
        detail=("deny_network_by_default=true: 默认禁网。" if deny else
                "deny_network_by_default=false: **默认允许出网**; 气隙运行请执行 "
                "`tuan safe baseline strict` 或显式开启该配置。")))
    replayed, dropped = int(p.get("audit_replayed", 0)), int(p.get("audit_dropped", 0))
    audit_detail = ("审计写入失败按设计不反噬主流程; 失败行进入待补写队列, "
                    "下次写入成功时按原序补回。检查 ~/.tuan/audit 目录权限与磁盘空间。"
                    if fails else
                    "本进程暂无审计写入失败; 失败时会计数并在退出时打一行摘要。")
    if replayed or dropped:
        audit_detail += (" 本进程: 已补写 %d 行, 队列超限丢弃 %d 行"
                         " (丢弃行无法恢复, 如实记账)。" % (replayed, dropped))
    out.append(_f("runtime", "ok" if fails == 0 else "warn", "audit failures: %d" % fails,
        detail=audit_detail))
    return out


def _check_fusion_posture() -> list[dict[str, Any]]:
    """融合编译点诊断 (独立于 3 条 runtime posture 契约, 便于单独断言)。

    选中的后端名不一定是真正执行面; 内核缺层也要如实可见。
    """
    out: list[dict[str, Any]] = []
    try:
        from ..core.runtime_posture import fusion_posture
        fp = fusion_posture()
        exec_backend = str(fp["execution_backend"])
        fused = bool(fp["fused_enabled"])
        missing = list(fp["missing_kernel_layers"])
        if fused and exec_backend == "claude-codex-fused":
            out.append(_f("runtime", "ok",
                "execution backend: claude-codex-fused (融合编译点生效)",
                detail=("选中的 bwrap-hardened 后端经 FusedKernel 单一编译点执行, "
                        "双轴策略/密钥遮蔽/逐层自检证据可在 "
                        "`tuan sandbox fused --json` 查看。")))
        else:
            out.append(_f("runtime", "warn",
                "execution backend: %s (融合未生效)" % exec_backend,
                detail=("执行面不是融合内核, 无双轴证据; "
                        "检查 sandbox.fusion.enabled / 内核强制后端可用性。")))
        if not fp["arch_supported"]:
            out.append(_f("runtime", "warn",
                "kernel arch unsupported: %s" % fp["audit_arch"],
                detail=("%s; syscall 编号表与架构不匹配, 内核强制后端 "
                        "fail-closed 拒绝执行 (见 docs/kernel-guard.md)。"
                        % fp["arch_detail"])))
        if missing:
            out.append(_f("runtime", "warn",
                "kernel layers unavailable: %s" % ", ".join(missing),
                detail=("landlock_abi=%s; 拿不到的内核原语如实标注, 由其余层等价承担, "
                        "不冒充已启用 (见 docs/fused-sandbox.md)。" % fp["landlock_abi"])))
        if not fp["hide_host_secrets"]:
            out.append(_f("runtime", "warn",
                "host secret hiding: off (只读根不挡读)",
                detail="沙箱内可枚举宿主 ~/.ssh / ~/.tuan 等敏感目录; "
                       "建议开启 sandbox.fusion.hide_host_secrets。"))
    except Exception as exc:  # noqa: BLE001 - 诊断项绝不反噬 doctor
        log.debug("融合姿态诊断降级: %s", exc)
    return out


def run_checks(
    workspace: Optional[Path] = None,
    *,
    fix: bool = False,
    network: bool = False,
    home: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """运行全部诊断, 返回结构化 findings (纯函数, 不打印)。"""
    home = Path(home) if home else home_dir()
    workspace = Path(workspace) if workspace else Path.cwd()
    findings: list[dict[str, Any]] = []
    findings += _check_config(home, fix)
    findings += _check_skills(home, workspace, fix)
    findings += _check_project_docs(workspace)
    findings += _check_env(home, workspace, fix)
    findings += _check_cache(home)
    findings += _check_dsh_plugins()
    findings += _check_api_contract()
    findings += _check_runtime_posture()
    findings += _check_fusion_posture()
    if network:
        findings += _check_network(home)
    return findings


def _exit_code(findings: list[dict[str, Any]]) -> int:
    """0=通过或仅有提示性警告, 2=有错误。
    警告类型 (config 未配置 / 技能缺字段等) 不算故障,
    脚本化集成 tuan doctor && ... 不应因提示而失败;
    警告详情仍可从 rich 输出 / JSON summary 获取。"""
    if any(f["status"] == "error" for f in findings):
        return 2
    return 0


# ------------------------------------------------------------------ 输出渲染

_MARK = {"ok": ("✅", "green"), "warn": ("⚠️", "yellow"), "error": ("❌", "red")}


def _render_rich(findings: list[dict[str, Any]]) -> None:
    """用 rich 表格 + 颜色标记打印报告。"""
    from rich.console import Console
    from rich.table import Table

    console = Console(highlight=False)
    console.print(f"\n[bold]青小团 doctor 诊断报告[/bold]  (tuan {__version__})")
    table = Table(show_header=True, header_style="bold", expand=True)
    table.add_column("状态", justify="center", width=4)
    table.add_column("分类", width=10)
    table.add_column("说明")
    table.add_column("路径", ratio=1, style="dim")
    for f in findings:
        mark, color = _MARK[f["status"]]
        text = f["message"]
        if f.get("fixed"):
            text += " [bold](已自动修复)[/bold]"
        elif f.get("detail"):
            text += f"\n  └─ {f['detail']}"
        table.add_row(
            f"[{color}]{mark}[/{color}]",
            f["category"],
            text,
            f.get("path", ""),
        )
    console.print(table)
    errs = sum(1 for f in findings if f["status"] == "error")
    warns = sum(1 for f in findings if f["status"] == "warn")
    if errs:
        console.print(f"\n[red]发现 {errs} 个错误, {warns} 个警告[/red]")
    elif warns:
        console.print(f"\n[yellow]发现 {warns} 个警告, 无错误[/yellow]")
    else:
        console.print("\n[green]全部通过 ✅[/green]")


def _render_json(findings: list[dict[str, Any]]) -> int:
    import json

    payload: dict[str, Any] = {
        "version": __version__,
        "exit_code": _exit_code(findings),
        "summary": {
            "ok": sum(1 for f in findings if f["status"] == "ok"),
            "warn": sum(1 for f in findings if f["status"] == "warn"),
            "error": sum(1 for f in findings if f["status"] == "error"),
        },
        "findings": findings,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return int(payload["exit_code"])


# ------------------------------------------------------------------ CLI 入口


def cmd_doctor(args: Any) -> int:
    """`tuan doctor` 入口: 运行诊断, 按 --json/--fix/--network/--compact 分发。"""
    fix = bool(getattr(args, "fix", False))
    as_json = bool(getattr(args, "json", False))
    network = bool(getattr(args, "network", False))
    compact = bool(getattr(args, "compact", False))
    workspace = getattr(args, "workspace", None) or default_workspace()

    findings = run_checks(Path(workspace), fix=fix, network=network)
    exit_code = _exit_code(findings)
    if as_json:
        return _render_json(findings)
    _render_rich(findings)
    # --compact: 追加上下文压缩存活自检报告 (原 `tuan compact --verify`, 已并入 doctor)。
    # 只读: 不执行压缩, 只检查哪些状态能从磁盘/服务重建。
    if compact:
        # 纯文本、无 ANSI: `tuan doctor --compact | grep -i isolation/network/audit`
        from ..core.runtime_posture import summary_lines as _posture_lines
        from ..core.runtime_posture import fusion_lines as _fusion_lines
        from ..core.runtime_posture import internet_lines as _internet_lines
        from ..core.runtime_posture import setup_lines as _setup_lines
        from ..core.runtime_posture import os_boundary_lines as _boundary_lines
        from ..core.runtime_posture import managed_dropin_lines as _dropin_lines
        from ..core.runtime_posture import whole_process_lines as _whole_lines
        for _line in _posture_lines():
            print(_line)
        for _line in _internet_lines():
            print(_line)
        for _line in _setup_lines():
            print(_line)
        for _line in _fusion_lines():
            print(_line)
        for _line in _boundary_lines():
            print(_line)
        for _line in _dropin_lines():
            print(_line)
        for _line in _whole_lines():
            print(_line)
        from ..runtime.session.compact_survival import build_survival_report
        from ..config.loader import Config as _Cfg

        cfg = _Cfg()
        report = build_survival_report(
            home=cfg.home,
            workspace=str(Path(workspace).resolve()),
            config=cfg,
            memory_store=None,
            skill_manager=None,
        )
        print("\n" + report)
    return exit_code
