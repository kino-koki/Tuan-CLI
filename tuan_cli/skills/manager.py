"""技能管理器: 加载 / 保存 / 检索 / 渲染 / 热度追踪 / 多仓库发现。

对标 Claude Code / Codex 的 Skills 子系统:
- 技能 = Markdown + frontmatter (SKILL.md 开放标准), 支持单文件与目录型技能包
- 同名保存 = refine (Hermes 语义): use_count 递增, 内容更新
- 原子写入 (临时文件 + os.replace): 崩溃不损坏磁盘技能
- 检索: 任务关键词 → 语义标签映射 + 名称/描述/内容打分 + 热度加权
- notify_used(): 技能被实际采用时热度自增, 让高频技能自然浮出

多仓库技能发现 (v0.2.017, 对标 Codex/Claude Code 可移植性):
  按优先级从高到低合并多个技能目录, 同名技能高优先级覆盖低优先级:
    1. 项目级: <workspace>/.tuan/skills/, <workspace>/.agents/skills/
       (生态: <workspace>/.claude/skills/, 即 Claude Code 项目技能)
    2. 用户级: <home>/skills/, <home>/.agents/skills/
       (生态: ~/.claude/skills/, ~/.hermes/skills/ 及其 profiles, 随 ecosystem.* 开关)
    3. 额外级: 配置 skills.extra_dirs 列出的目录
    4. 内置级: tuan_cli/resources/skills/builtin/
  写入始终落到用户级 <home>/skills/ (同名 refine 语义不变)。

frontmatter 超集 (v0.2.017, 对齐 Codex/Claude Code 开放标准):
  除 tuan 自有字段外, 识别并存储:
    display_name:                UI 展示名 (区别于文件名 slug)
    short_description:           ≤80 字简短描述 (列表视图)
    default_prompt:              /skill-name 无参数时的默认任务
    policy.allow_implicit_invocation:  是否允许隐式调用 (布尔)
  写入时输出全部字段, 旧文件完全向后兼容。
"""

from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

import logging
log = logging.getLogger(__name__)

_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)

# 内置技能目录 (包内资源)
_BUILTIN_DIR = Path(__file__).resolve().parent.parent / "resources" / "skills" / "builtin"

# 僵尸技能判定: 超过该天数未使用且 use_count=0 视为僵尸
ZOMBIE_DAYS = 30

# always 技能注入正文的**单个**技能行数预算: 常驻守则总量受控, 超限截断并提示。
_ALWAYS_BODY_MAX_LINES = 60

# always 技能注入正文的**全局**行数总预算。
# 早先只有「单个技能 60 行」这一道闸, 而 activation=always 的技能在
# core/prompts.py 里是无条件前置的、不受 skills.inject_limit 约束 —— 于是
# 每加一个 always 技能就往系统提示里永久塞一份正文, 叠加后上下文被吃光
# (表现为「skills 注入极大」)。这里给出总量天花板, 多出来的 always 技能
# 降级成注册表条目(名称+描述), 正文改由 skill_read 按需取, 行为不变。
_ALWAYS_BODY_TOTAL_MAX_LINES = 150


def _cap_lines(text: str, max_lines: int) -> str:
    """截断技能正文到 max_lines 行; 超限附加提示, 保证注入预算可执行。"""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text.strip()
    return "\n".join(lines[:max_lines]) + (
        f"\n…(正文过长已截断至 {max_lines} 行, 完整内容请用 skill_read 读取)")


def _safe_int(value: Any, default: int = 1) -> int:
    """宽容解析整数: 兼容版本字段的非整数形态 (如 `version: "1.1"` / `"0.2.0"`)。

    生态导入 (Claude Code / Codex / ZCode / WorkBuddy 等) 的技能 frontmatter 常带
    字符串或浮点版本号; 旧逻辑 `int(...)` 直接抛 ValueError, 导致 list_all 静默跳过
    该技能。这里先试 int, 再试 float→int, 失败则回退默认值, 保证导入技能可解析。
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


@dataclass
class Skill:
    """一个可复用技能: frontmatter 元数据 + Markdown 正文。"""

    name: str
    description: str
    body: str
    path: Path
    updated_at: float = 0.0
    use_count: int = 0
    tags: list[str] = field(default_factory=list)   # 语义标签: ["debugging", "python"]
    priority: int = 0                                # 越高越先注入
    # 扩展元数据 (向后兼容: 旧文件缺省即默认值)
    version: int = 1
    activation: str = "lazy"                         # lazy | auto | always | proactive
    triggers: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)  # 本技能提供的能力
    requires: list[str] = field(default_factory=list)  # 需要的能力 (依赖)
    suggests: list[str] = field(default_factory=list)  # 交叉引用: 关联技能 slug
    source: str = "manual"                           # manual | self-improve | auto-distill
    # ---- frontmatter 超集 (Codex/Claude Code 开放标准) ----
    display_name: str = ""                            # UI 展示名
    short_description: str = ""                        # 列表视图简短描述
    default_prompt: str = ""                         # 无参数斜杠命令时的默认任务
    allow_implicit: bool = False                     # policy.allow_implicit_invocation
    # ---- B4 权限域声明 + 完整性签名 ----
    # 技能自述允许使用的工具白名单 (frontmatter ``allowed-tools``, 空格分隔)。
    # 为空表示"未声明权限域" —— 由 skills/integrity 的策略层决定这算
    # 全权还是拒权, 不在此处臆断。
    allowed_tools: list[str] = field(default_factory=list)
    # 签名相关 frontmatter 字段原样保留 (x-signature / x-signature-alg /
    # x-signature-scope / x-signature-ver), 供完整性校验读取。缺失即未签名。
    signature: dict[str, str] = field(default_factory=dict)
    # B4 完整性校验结果 (不写盘, 仅内存标注): 加载时由 _parse 填充。
    # 类型用 Any 避免运行时循环导入 (skills.integrity 依赖本模块)。
    integrity: Any = None
    # ---- 多仓库来源 (不写入 frontmatter, 仅内存标注) ----
    origin: str = "user"                              # project | user | builtin | extra

    @property
    def slug(self) -> str:
        """技能 slug (取文件名 stem; 目录型技能包取目录名)。"""
        if self.path.name == "SKILL.md":
            return self.path.parent.name
        return self.path.stem

    @property
    def ui_name(self) -> str:
        """UI 展示名: display_name 优先, 否则 name。"""
        return self.display_name or self.name

    @property
    def ui_description(self) -> str:
        """列表/注册表描述: short_description 优先, 否则 description。"""
        return self.short_description or self.description


class SkillManager:
    """基础技能管理器: 磁盘读写 + 语义检索 + 多仓库发现。"""

    def __init__(self, home: Path, memory_store: Any = None,
                 workspace: Optional[Path] = None,
                 config: Any = None) -> None:
        self.home = Path(home)
        self.dir = self.home / "skills"          # 写入目标: 用户级
        self.dir.mkdir(parents=True, exist_ok=True)
        self.memory = memory_store                # 可选: 同步进 FTS 索引
        self.workspace = Path(workspace) if workspace else None
        self.config = config
        self._search_dirs = self._build_search_dirs()

    # ------------------------------------------------------------- 多仓库目录

    def _build_search_dirs(self) -> list[tuple[Path, str]]:
        """按优先级从高到低构建技能搜索目录列表: [(path, origin), ...]。"""
        dirs: list[tuple[Path, str]] = []
        # 1. 项目级 (最高优先级)
        if self.workspace is not None:
            dirs.append((self.workspace / ".tuan" / "skills", "project"))
            dirs.append((self.workspace / ".agents" / "skills", "project"))
        # 2. 用户级 (写入目标也在这一层)
        dirs.append((self.home / "skills", "user"))
        dirs.append((self.home / ".agents" / "skills", "user"))
        # 2.5 生态级: Claude Code / Hermes Agent 本机技能 (随 ecosystem.* 开关发现;
        #     目录不存在时 _discover 自动跳过 —— 这是"直接使用对方生态积累"的运行时通道)
        cc_enabled, hermes_enabled, hermes_home = True, True, ""
        if self.config is not None:
            try:
                cc_enabled = bool(self.config.get("ecosystem.claude_code.enabled", True))
                hermes_enabled = bool(self.config.get("ecosystem.hermes.enabled", True))
                hermes_home = str(self.config.get("ecosystem.hermes.home", "") or "")
            except Exception as exc:  # noqa: BLE001 - 配置损坏时按默认开启
                log.warning("SkillManager._build_search_dirs(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        if cc_enabled:
            if self.workspace is not None:
                dirs.append((self.workspace / ".claude" / "skills", "project"))
            dirs.append((Path.home() / ".claude" / "skills", "user"))
        if hermes_enabled:
            if not hermes_home:
                hermes_home = os.environ.get("HERMES_HOME", "")
            hh = Path(hermes_home).expanduser() if hermes_home else Path.home() / ".hermes"
            dirs.append((hh / "skills", "user"))
            prof = hh / "profiles"
            if prof.is_dir():
                for prof_dir in sorted(prof.iterdir()):
                    if prof_dir.is_dir():
                        dirs.append((prof_dir / "skills", "user"))
        # 3. 额外级 (配置 skills.extra_dirs)
        extra: list[str] = []
        if self.config is not None:
            try:
                val = self.config.get("skills.extra_dirs", [])
                if isinstance(val, (list, tuple)):
                    extra = [str(p) for p in val]
            except Exception:
                extra = []
        for extra_str in extra:
            dirs.append((Path(extra_str), "extra"))
        # 3.5 插件技能 (DSH 0.2 兼容): 经 PluginManager.inject_skills_to_skill_manager
        # 统一注入 <plugin>/skills 子目录 + 声明式绝对路径技能的共同祖先根。
        # 该方法把插件目录插到 builtin 之前 (plugin > builtin), 保证同名技能不被
        # builtin 抢占。tuan-skills-bundle 这类 DSH 原生插件的技能根在插件目录外
        # (如 G:/Tuan-CLI-Official/skills), 只有经此注入才能被 _discover 发现。
        try:
            from .plugin_sdk import PluginManager

            plugins_dir = self.home / "plugins"
            if plugins_dir.is_dir():
                pm = PluginManager(plugins_dir)
                injected = pm.inject_skills_to_skill_manager(self, dirs)
                if injected:
                    log.debug(
                        "SkillManager._build_search_dirs(): 注入插件技能目录 %d 个",
                        injected,
                    )
        except Exception as exc:  # noqa: BLE001
            log.debug(
                "SkillManager._build_search_dirs(): 插件技能注入跳过: %s", exc,
            )
        # 4. 内置级 (最低优先级)
        if _BUILTIN_DIR.exists():
            dirs.append((_BUILTIN_DIR, "builtin"))
        return dirs

    def reload_dirs(self) -> None:
        """重新计算搜索目录 (工作区/配置变化后调用)。"""
        self._search_dirs = self._build_search_dirs()

    def _discover(self) -> dict[str, tuple[Path, str]]:
        """扫描所有搜索目录, 返回 slug → (path, origin) 的映射。

        同名技能按目录优先级取最高者 (先扫描的目录优先)。
        支持两种技能形态:
          - 单文件: <dir>/<slug>.md
          - 目录型技能包: <dir>/<slug>/SKILL.md (目录内可含脚本/资源)
        """
        found: dict[str, tuple[Path, str]] = {}
        for dpath, origin in self._search_dirs:
            if not dpath.is_dir():
                continue
            # 单文件技能
            for md in sorted(dpath.glob("*.md")):
                slug = self.slugify(md.stem)
                if slug not in found:
                    found[slug] = (md, origin)
            # 目录型技能包: <slug>/SKILL.md
            for child in sorted(dpath.iterdir()):
                if not child.is_dir():
                    continue
                if child.name.startswith("."):
                    continue  # 隐藏目录 (如 Claude 安装暂存 .xxx-stage-*) 不是技能包
                skill_md = child / "SKILL.md"
                if skill_md.exists():
                    slug = self.slugify(child.name)
                    if slug not in found:
                        found[slug] = (skill_md, origin)
        return found

    # ------------------------------------------------------------- 工具

    @staticmethod
    def slugify(name: str) -> str:
        """技能名 → 文件名 slug (与旧版规则完全一致)。"""
        return re.sub(r"[^a-z0-9\-]+", "-", name.lower()).strip("-") or "skill"

    # ------------------------------------------------------------- 读写

    def save(self, name: str, description: str, body: str, **kwargs: Any) -> Skill:
        """保存 (或改进) 一个技能。同名覆盖 = refine 语义, use_count 递增。

        始终写入用户级 <home>/skills/<slug>.md。
        """
        slug = self.slugify(name)
        path = self.dir / f"{slug}.md"
        old = self.load(slug)
        use_count = (old.use_count + 1) if old else 0
        skill = Skill(
            name=name, description=description, body=body.strip(),
            path=path, updated_at=time.time(), use_count=use_count,
            tags=list(old.tags) if old else [],
            priority=old.priority if old else 0,
            version=(old.version + 1) if old else 1,
            activation=old.activation if old else "lazy",
            triggers=list(old.triggers) if old else [],
            provides=list(getattr(old, "provides", [])) if old else [],
            requires=list(getattr(old, "requires", [])) if old else [],
            suggests=list(getattr(old, "suggests", [])) if old else [],
            source=old.source if old else "manual",
            display_name=old.display_name if old else "",
            short_description=old.short_description if old else "",
            default_prompt=old.default_prompt if old else "",
            allow_implicit=old.allow_implicit if old else False,
            allowed_tools=list(getattr(old, "allowed_tools", [])) if old else [],
            signature=dict(getattr(old, "signature", {})) if old else {},
            origin="user",
        )
        # kwargs 可覆盖超集字段 (蒸馏器/导入器使用)
        for k in ("display_name", "short_description", "default_prompt", "activation",
                  "triggers", "provides", "requires", "suggests", "tags", "priority", "source",
                  "allowed_tools", "signature"):
            if k in kwargs:
                setattr(skill, k, kwargs[k])
        self._write(skill)
        if self.memory:
            self.memory.index("skill", f"{name}: {description}\n{body}", source=path.name)
        return skill

    def notify_used(self, slug: str) -> Optional[Skill]:
        """标记技能被实际采用: 热度自增并落盘 (对标 CC 的 use 计数)。

        注意: 内置/项目级技能只读, 热度计数仅在内存对象上递增, 不落盘。
        """
        skill = self.load(slug)
        if skill is None:
            return None
        skill.use_count += 1
        skill.updated_at = time.time()
        if skill.origin == "user":
            self._write(skill)
        return skill

    # ------------------------------------------------------------- B4 完整性签名

    def _signature_seed(self) -> str:
        """当前签名密钥种子 (配置 ``skills.signature.key``, 空则用机器指纹派生)。"""
        try:
            from . import integrity as _integrity
            return str(_integrity.policy(self.config).get("key", ""))
        except Exception as exc:  # noqa: BLE001
            log.debug("skills.manager: 取签名种子失败, 回落空: %s", exc)
            return ""

    @staticmethod
    def _signature_meta(skill: "Skill") -> dict[str, Any]:
        """构造完整性签名用的规范化元数据 (签名与校验共用同一口径)。

        关键两点, 缺一则签名永不匹配:
          1. ``allowed-tools`` 以**解析后的列表**传入, 与 ``_parse`` 传给
             ``verify_skill`` 的口径完全一致 (否则字符串 vs 列表不匹配);
          2. **原样合并签名字段** (``x-signature`` 等) —— 缺这一条时
             ``verify_skill`` 读不到签名, 任何已签名技能都恒报 unsigned。
        """
        meta: dict[str, Any] = {
            "name": skill.name,
            "description": skill.description,
            "allowed-tools": list(getattr(skill, "allowed_tools", []) or []),
            "activation": skill.activation,
            "tags": list(getattr(skill, "tags", []) or []),
            "version": str(getattr(skill, "version", 1)),
        }
        meta.update(getattr(skill, "signature", {}) or {})
        return meta

    def renew_signature(self, slug: str, write: bool = True) -> Optional[Skill]:
        """为一个技能生成/更新完整性签名。

        签名覆盖白名单元数据 (**含 allowed-tools**) 与正文, 因此任何权限域
        改动或正文改动都会使旧签名失效 —— 这是「技能不可悄悄扩权」的
        可验证形态: 要么签名匹配, 要么校验明确报 tampered。

        Args:
            slug: 技能 slug。
            write: True 时把签名字段写回技能文件 (仅对可写的用户级技能)。

        Returns:
            签名后的 Skill; 技能不存在或只读且 write=True 时返回 None。

        设计约束: 内置/项目级技能是只读的 (origin != 'user'), 不为其
        签名也不会改盘; 调用方可只读校验而不签。
        """
        skill = self.load(slug)
        if skill is None:
            return None
        if write and skill.origin != "user":
            return None
        try:
            from . import integrity as _integrity
            meta = self._signature_meta(skill)
            fields = _integrity.sign_skill(meta, skill.body, seed=self._signature_seed())
        except Exception as exc:  # noqa: BLE001
            log.warning("SkillManager.renew_signature(): 非致命异常已忽略(设计内降级): %s", exc)
            return None
        skill.signature.update(fields)
        if write:
            self._write(skill)
        return skill

    def _write(self, skill: Skill) -> None:
        """原子写入: 临时文件 + os.replace, 崩溃/中断不损坏原技能。

        输出 frontmatter 超集全部字段 (有值才写), 旧字段完全向后兼容。
        """
        lines = [
            "---",
            f"name: {skill.name}",
            f"description: {skill.description}",
            f"updated_at: {int(skill.updated_at)}",
            f"use_count: {skill.use_count}",
            f"version: {skill.version}",
            f"activation: {skill.activation}",
            f"priority: {skill.priority}",
            f"tags: {', '.join(skill.tags)}",
        ]
        if skill.triggers:
            lines.append(f"triggers: {', '.join(skill.triggers)}")
        if skill.provides:
            lines.append(f"provides: {', '.join(skill.provides)}")
        if skill.requires:
            lines.append(f"requires: {', '.join(skill.requires)}")
        if skill.suggests:
            lines.append(f"suggests: {', '.join(skill.suggests)}")
        if skill.source and skill.source != "manual":
            lines.append(f"source: {skill.source}")
        # ---- B4 权限域声明 (allowed-tools, 空格分隔) ----
        if skill.allowed_tools:
            lines.append(f"allowed-tools: {' '.join(skill.allowed_tools)}")
        # ---- B4 完整性签名字段 (原样回写, 不重新计算; 签名由 integrity 层生成) ----
        for k in ("x-signature", "x-signature-alg", "x-signature-scope", "x-signature-ver"):
            v = skill.signature.get(k)
            if v:
                lines.append(f"{k}: {v}")
        # ---- frontmatter 超集 (有值才输出) ----
        if skill.display_name:
            lines.append(f"display_name: {skill.display_name}")
        if skill.short_description:
            lines.append(f"short_description: {skill.short_description}")
        if skill.default_prompt:
            lines.append(f"default_prompt: {skill.default_prompt}")
        if skill.allow_implicit:
            lines.append("policy.allow_implicit_invocation: true")
        lines.append("---")
        lines.append("")
        text = "\n".join(lines) + f"{skill.body.strip()}\n"
        tmp = skill.path.with_name(skill.path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, skill.path)

    def load(self, slug: str) -> Optional[Skill]:
        """按优先级从高到低查找技能, 返回第一个命中的。"""
        slug = self.slugify(slug)
        for dpath, origin in self._search_dirs:
            # 单文件
            f = dpath / f"{slug}.md"
            if f.exists():
                return self._parse(f, origin=origin)
            # 目录型技能包
            pkg = dpath / slug / "SKILL.md"
            if pkg.exists():
                return self._parse(pkg, origin=origin)
        return None

    def _parse(self, path: Path, origin: str = "user") -> Skill:
        text = path.read_text(encoding="utf-8")
        meta: dict[str, str] = {}
        body = text
        m = _FRONT_RE.match(text)
        if m:
            raw_meta = m.group(1)
            # 先按行解析简单 key: value; 嵌套 policy.xxx 也按点号键直接收
            for line in raw_meta.splitlines():
                if ":" in line and not line.startswith(" "):
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            body = text[m.end():]
        tags_raw = meta.get("tags", "")
        if tags_raw.startswith("["):
            # YAML 列表格式: ["tag1", "tag2"]
            tags = [t.strip().strip('"').strip("'") for t in tags_raw.strip("[]").split(",")]
        else:
            tags = [t.strip() for t in tags_raw.split(",") if t.strip()]
        triggers_raw = meta.get("triggers", "")
        triggers = [t.strip().strip('"').strip("'")
                    for t in re.split(r"[,\[\]\"']+", triggers_raw) if t.strip()]
        provides_raw = meta.get("provides", "")
        provides = [t.strip().strip('"').strip("'")
                    for t in re.split(r"[,\[\]\"']+", provides_raw) if t.strip()]
        requires_raw = meta.get("requires", "")
        requires = [t.strip().strip('"').strip("'")
                    for t in re.split(r"[,\[\]\"']+", requires_raw) if t.strip()]
        suggests_raw = meta.get("suggests", "")
        suggests = [t.strip().strip('"').strip("'")
                    for t in re.split(r"[,\[\]\"']+", suggests_raw) if t.strip()]
        # policy.allow_implicit_invocation (Codex 风格点号键)
        implicit_raw = meta.get("policy.allow_implicit_invocation", "").lower()
        allow_implicit = implicit_raw in ("true", "1", "yes", "on")
        # B4 权限域声明: ``allowed-tools: Read Write Edit`` (空格分隔, CC 约定)。
        # 兼容 YAML 列表写法 ``allowed-tools: [Read, Write]``。
        tools_raw = meta.get("allowed-tools", "")
        if tools_raw.startswith("["):
            allowed_tools = [t.strip().strip('"').strip("'")
                             for t in tools_raw.strip("[]").split(",") if t.strip()]
        else:
            allowed_tools = [t for t in tools_raw.split() if t]
        # B4 完整性签名: x-signature / x-signature-alg / -scope / -ver
        signature = {
            k: meta[k] for k in
            ("x-signature", "x-signature-alg", "x-signature-scope", "x-signature-ver")
            if k in meta
        }
        skill = Skill(
            name=meta.get("name", path.stem),
            description=meta.get("description", ""),
            body=body.strip(),
            path=path,
            updated_at=float(meta.get("updated_at", 0) or 0),
            use_count=_safe_int(meta.get("use_count", 0) or 0, default=0),
            tags=tags,
            priority=_safe_int(meta.get("priority", 0) or 0, default=0),
            version=_safe_int(meta.get("version", 1) or 1, default=1),
            activation=meta.get("activation", "lazy"),
            triggers=triggers,
            provides=provides,
            requires=requires,
            suggests=suggests,
            source=meta.get("source", "manual"),
            display_name=meta.get("display_name", ""),
            short_description=meta.get("short_description", ""),
            default_prompt=meta.get("default_prompt", ""),
            allow_implicit=allow_implicit,
            allowed_tools=allowed_tools,
            signature=cast("dict[str, str]", signature),  # type: ignore[redundant-cast]
            origin=origin,
        )
        # B4 完整性校验 (只读, 不写盘): 任何加载路径都能看到校验结果。
        # 延迟导入避免循环依赖; 校验失败只标注不抛异常 (策略层决定是否拒绝)。
        try:
            from . import integrity as _integrity
            skill.integrity = _integrity.verify_skill(
                self._signature_meta(skill), body, seed=self._signature_seed())
        except Exception as exc:  # noqa: BLE001 - 非致命: 校验失败只标注
            log.debug("SkillManager._parse(): 完整性校验非致命异常已忽略: %s", exc)
        return skill

    def list_all(self) -> list[Skill]:
        """合并所有搜索目录的技能, 同名取最高优先级, 按热度/时间排序。"""
        skills: list[Skill] = []
        for slug, (path, origin) in self._discover().items():
            try:
                skills.append(self._parse(path, origin=origin))
            except Exception as exc:
                log.debug("SkillManager.list_all(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                continue
        return sorted(skills, key=lambda s: (s.use_count, s.updated_at), reverse=True)

    # ------------------------------------------------------------- 导入

    def import_skill(self, src: Path) -> Optional[Skill]:
        """从 Claude Code/Codex 技能目录或单个 SKILL.md 导入到用户级 skills/。

        src 可以是:
          - 一个 SKILL.md 文件 (或任意 .md 技能文件)
          - 一个目录型技能包 (内含 SKILL.md), 整个目录复制到 <home>/skills/<slug>/
        返回导入后的 Skill; 失败返回 None。
        """
        src = Path(src)
        if not src.exists():
            return None
        if src.is_dir():
            skill_md = src / "SKILL.md"
            if not skill_md.exists():
                return None
            meta = self._parse(skill_md, origin="import")
            slug = self.slugify(meta.name or src.name)
            dst_dir = self.dir / slug
            if dst_dir.exists():
                import shutil
                shutil.rmtree(dst_dir, ignore_errors=True)
            import shutil
            shutil.copytree(src, dst_dir)
            # 目录型技能包落到 <home>/skills/<slug>/SKILL.md
            return self._parse(dst_dir / "SKILL.md", origin="user")
        else:
            # 单文件: 读取 frontmatter 后走 save 写入
            meta = self._parse(src, origin="import")
            return self.save(meta.name, meta.description, meta.body,
                             display_name=meta.display_name,
                             short_description=meta.short_description,
                             default_prompt=meta.default_prompt,
                             tags=meta.tags, triggers=meta.triggers)

    # ------------------------------------------------------------- 语义检索 (提到才读)

    # 任务关键词 → 技能标签 的语义映射表
    # 当用户任务包含左侧关键词时, 右侧标签的技能被激活
    _TASK_TAG_MAP = {
        # 调试
        "bug": ["debugging", "troubleshooting"],
        "fix": ["debugging", "troubleshooting"],
        "error": ["debugging", "troubleshooting"],
        "crash": ["debugging"],
        "exception": ["debugging"],
        "调试": ["debugging"],
        "修复": ["debugging", "troubleshooting"],
        # 重构
        "refactor": ["refactoring", "clean-code"],
        "重构": ["refactoring", "clean-code"],
        "clean": ["refactoring", "clean-code"],
        "restructure": ["refactoring"],
        # 测试
        "test": ["testing", "tdd"],
        "测试": ["testing", "tdd"],
        "coverage": ["testing"],
        "pytest": ["testing"],
        "unittest": ["testing"],
        # 架构
        "architecture": ["architecture", "design-pattern"],
        "架构": ["architecture", "design-pattern"],
        "design": ["architecture", "design-pattern"],
        "设计": ["frontend-design", "architecture", "design-pattern"],
        "module": ["architecture"],
        "模块": ["architecture"],
        # 代码编辑
        "edit": ["code-editing", "precise-edit"],
        "编辑": ["code-editing"],
        "修改": ["code-editing"],
        "改代码": ["code-editing"],
        "write code": ["code-editing"],
        # 性能
        "performance": ["performance", "optimization"],
        "性能": ["performance", "optimization"],
        "优化": ["performance", "optimization"],
        "slow": ["performance"],
        "内存": ["performance", "memory"],
        "memory": ["performance", "memory"],
        # 安全
        "security": ["security", "hardening"],
        "安全": ["security", "hardening"],
        "vulnerability": ["security"],
        "注入": ["security"],
        "injection": ["security"],
        # API
        "api": ["api-design", "rest"],
        "接口": ["api-design"],
        "endpoint": ["api-design"],
        "路由": ["api-design", "routing"],
        # 数据库
        "database": ["database", "sql"],
        "数据库": ["database", "sql"],
        "sql": ["database", "sql"],
        "migration": ["database"],
        # Git
        "git": ["git", "version-control"],
        "commit": ["git"],
        "branch": ["git"],
        "merge": ["git"],
        "rebase": ["git"],
        # 前端设计 (设计语言先行: 先定设计语言再做独特视觉决策)
        "界面": ["frontend-design", "ui"],
        "页面": ["frontend-design", "ui"],
        "布局": ["frontend-design", "ui"],
        "视觉": ["frontend-design", "aesthetics"],
        "网站": ["frontend-design"],
        "网页": ["frontend-design"],
        "海报": ["frontend-design", "aesthetics"],
        "落地页": ["frontend-design"],
        "仪表盘": ["frontend-design", "ui"],
        "调色": ["frontend-design", "aesthetics"],
        "配色": ["frontend-design", "aesthetics"],
        "字体": ["frontend-design", "aesthetics"],
        "landing": ["frontend-design"],
        "ui design": ["frontend-design"],
        "dashboard": ["frontend-design", "ui"],
        # 前端
        "frontend": ["frontend", "ui"],
        "前端": ["frontend", "ui"],
        "react": ["frontend", "react"],
        "vue": ["frontend", "vue"],
        "css": ["frontend", "css"],
        "html": ["frontend"],
        # DevOps
        "deploy": ["devops", "deployment"],
        "部署": ["devops", "deployment"],
        "ci": ["devops", "ci-cd"],
        "cd": ["devops", "ci-cd"],
        "docker": ["devops", "container"],
        "kubernetes": ["devops", "k8s"],
        # 文档
        "document": ["documentation"],
        "文档": ["documentation"],
        "readme": ["documentation"],
        "docstring": ["documentation"],
        # 类型
        "type": ["typing", "type-safety"],
        "类型": ["typing"],
        "mypy": ["typing"],
        # 日志
        "log": ["logging", "observability"],
        "日志": ["logging"],
        "monitor": ["observability"],
    }

    def search(self, query: str, limit: int = 5) -> list[Skill]:
        """语义匹配检索: 任务描述 → 标签映射 + 关键词打分, 返回最相关的技能。

        匹配策略 (提到才读):
        1. 从任务描述中提取关键词, 通过 _TASK_TAG_MAP 映射到语义标签
        2. 标签匹配的技能获得高权重
        3. 名称/描述/内容的关键词匹配作为补充
        4. 优先级 (priority) 与使用频率作为加分项
        """
        terms = [t.lower() for t in re.split(r"\s+", query) if len(t) > 1]
        if not terms:
            return []

        # 1. 从任务描述提取语义标签
        task_tags: set = set()
        for term in terms:
            task_tags.update(self._TASK_TAG_MAP.get(term, []))
        # 也检查多词组合 (如 "code review" → review tag)
        # CJK 双字词 (设计/前端/界面...) 有实义, 允许子串命中;
        # ASCII 双字词 (ci/cd/ui) 仍按 len>=3 子串匹配, 避免误伤 build/guide 等词。
        query_lower = query.lower()

        def _substring_key_ok(k: str) -> bool:
            if len(k) >= 3:
                return True
            if len(k) >= 2 and any("一" <= ch <= "鿿" for ch in k):
                return True
            return False

        for key, tags in self._TASK_TAG_MAP.items():
            if _substring_key_ok(key) and key in query_lower:
                task_tags.update(tags)

        scored = []
        for skill in self.list_all():
            score = 0.0

            # 标签匹配 (最高权重: 5 分/命中) —— 语义相关是检索的主导信号
            if task_tags and skill.tags:
                tag_hits = task_tags.intersection(set(skill.tags))
                score += len(tag_hits) * 5.0

            # 名称/描述匹配 (3 分/命中) —— 超集: short_description 也参与
            hay = f"{skill.name} {skill.description} {skill.short_description}".lower()
            score += sum(3.0 for t in terms if t in hay)

            # 内容匹配 (1 分/命中)
            body = skill.body.lower()
            score += sum(1.0 for t in terms if t in body)

            # 优先级作为平局打破的次要信号 (0.05/点): 纯优先级最高 95*0.05≈4.75,
            # 低于一次标签命中 (5 分), 避免无关内置高优先级技能单纯靠优先级霸榜。
            score += skill.priority * 0.05

            # 使用频率加分 (对数缩放, 避免高频技能永远霸榜)
            score += math.log1p(skill.use_count) * 0.3

            if score > 0:
                scored.append((score, skill))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [s for _, s in scored[:limit]]

    def activate_for_task(self, task_hint: str, limit: int = 5) -> list[Skill]:
        """为特定任务激活最相关的技能 (提到才读的核心入口)。

        与 search() 的区别:
        - 如果任务与任何技能都不相关, 返回空列表 (不注入无关技能)
        - 标签匹配的技能优先于纯关键词匹配
        """
        results = self.search(task_hint, limit=limit)
        if not results and task_hint.strip():
            # 无匹配: 不注入无关技能 (避免 system prompt 膨胀)
            return []
        return results

    def render_for_prompt(self, skills: list[Skill], full_body: bool = False) -> str:
        """渲染技能上下文 —— 注册表模式 (提到才读, 防上下文膨胀)。

        - activation=always 的技能: 渲染完整正文 (始终需要的操作守则),
          正文总量受 _ALWAYS_BODY_MAX_LINES 行数预算约束 (超限截断并提示);
        - activation=proactive 的技能: 渲染完整正文 (关键词匹配时自动激活),
          标注「自动激活」让 agent 知道直接执行;
        - 其余 (auto/lazy): 默认只渲染注册表条目
          (名称 + 激活档 + 描述 + 触发词 + 关系标注), 正文按需 skill_read 加载;
          full_body=True 时 (显式加载场景, 如子代理预加载指定技能) 渲染完整正文。
        - 交叉引用: 显示 requires / provides / suggests 关系, 帮助 agent 理解技能图谱。
        - proactive 技能: 标注「自动激活」, agent 知道关键词匹配时直接执行。
        - 尾部固定一行决策规则: 明确「何时读全文 / always 无需再读 / proactive 直接执行」。
        """
        if not skills:
            return ""
        parts = ["## 可复用技能 (按需加载: 相关技能先用 skill_read 读取完整步骤再执行)"]
        budget = 0 if full_body else _ALWAYS_BODY_TOTAL_MAX_LINES
        demoted: list[str] = []
        for s in skills:
            desc = s.short_description or s.description
            # 构建关系标注
            rel_parts = []
            if getattr(s, "requires", None):
                rel_parts.append(f"需要: {', '.join(s.requires[:3])}")
            if getattr(s, "provides", None):
                rel_parts.append(f"提供: {', '.join(s.provides[:3])}")
            if getattr(s, "suggests", None):
                rel_parts.append(f"关联: {', '.join(s.suggests[:3])}")
            rel_hint = f" [{'; '.join(rel_parts)}]" if rel_parts else ""

            if s.activation == "always" and not full_body:
                if budget <= 0:
                    demoted.append(s.ui_name)
                    parts.append(
                        f"- **{s.ui_name}** ({s.slug}, {s.activation}): {desc}"
                        f"  [常驻正文预算已用尽, 用 skill_read 读取完整步骤]"
                    )
                    continue
                allow = min(_ALWAYS_BODY_MAX_LINES, budget)
                body = _cap_lines(s.body, allow)
                budget -= min(len(s.body.splitlines()), allow)
                entry = (
                    f"- **{s.ui_name}** ({s.slug}, {s.activation}): {desc}"
                    f"  [正文已注入]\n\n{body}"
                )
                parts.append(entry)
            elif full_body:
                body = _cap_lines(s.body, _ALWAYS_BODY_MAX_LINES)
                entry = (
                    f"- **{s.ui_name}** ({s.slug}, {s.activation}): {desc}"
                    f"  [正文已注入]\n\n{body}"
                )
                parts.append(entry)
            else:
                entry = f"- **{s.ui_name}** ({s.slug}, {s.activation}): {desc}{rel_hint}"
                if s.triggers:
                    entry += f" 触发: {', '.join(s.triggers[:6])}"
                if s.activation == "proactive":
                    entry += " [自动激活: 关键词匹配时优先调用]"
                parts.append(entry)
        rule = (
            "决策规则: 任务相关时才 skill_read 读取全文并按其步骤执行; "
            "always 技能正文已注入, 直接遵守无需再读; "
            "proactive 技能自动激活, 相关时直接按步骤执行; "
            "无关技能一律不读。"
        )
        if demoted:
            rule += (
                f" (注: {'、'.join(demoted)} 的正文因常驻预算上限未注入, "
                "相关时用 skill_read 读取。)"
            )
        parts.append(rule)
        return "\n\n".join(parts)
