"""增强技能架构 —— 借鉴 Claude Code「提到才激活」但更强。

Claude Code 的 SKILL.md 是「提到才激活」: 用户/Agent 提到某个 skill 名字时,
系统把 SKILL.md 内容注入 prompt。这很轻量, 但有三个局限:
  1. 被动: 必须有人提到才能激活, 无法根据任务上下文主动注入
  2. 无依赖: 多个 skill 之间不能声明依赖关系
  3. 无条件: 不区分语言/项目类型/文件类型

青小团增强架构:
  四种激活模式 (activation):
    lazy    — 仅当显式提到 skill 名时激活 (对标 CC)
    auto    — 任务上下文匹配 triggers 时自动注入 (CC 没有)
    always  — 始终注入系统提示 (如安全规则)
    proactive — 上下文分析后主动注入, 甚至不需要用户提到 (更强)

  声明式 frontmatter:
    ---
    name: test-healer
    version: 2
    description: 自动修复测试失败
    activation: auto           # lazy | auto | always | proactive
    triggers:                  # auto/proactive 模式的匹配条件
      - pytest
      - test fail
      - tests broken
    provides:                  # 本 skill 提供的能力 (供依赖图)
      - test-repair
      - error-diagnosis
    requires:                  # 需要的能力 (自动注入依赖 skill)
      - error-diagnosis
    conditions:                # 附加激活条件
      languages: [python]     # 仅 Python 项目
      file_types: [*.py]      # 仅含 .py 文件时
      project_types: [pytest] # 仅 pytest 项目
    priority: 80               # 0-100, 越高越先注入
    scope: session             # session | project | global
    ---

  依赖图解析:
    1. 收集所有候选 skill (匹配 triggers 或 explicit mention)
    2. 解析 requires → 自动注入被依赖的 skill (递归)
    3. 拓扑排序 + priority 排序
    4. 去重后注入系统提示

  条件评估:
    - languages: 检测工作区中的文件扩展名 (.py→python, .ts→typescript 等)
    - file_types: glob 匹配工作区文件
    - project_types: 检测项目标记文件 (package.json→node, pyproject.toml→python 等)
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set

import logging
log = logging.getLogger(__name__)

_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _safe_int(val: Any, default: int = 1) -> int:
    """安全地解析整数, 支持语义化版本 (如 '1.0.0' → 1) 和带引号的字符串。"""
    if isinstance(val, int):
        return val
    s = str(val).strip().strip("'\"")
    if not s:
        return default
    # 语义化版本: 取主版本号
    if "." in s:
        s = s.split(".")[0]
    try:
        return int(s)
    except (ValueError, TypeError):
        return default

# 语言标记 → 文件扩展名映射
_LANG_EXTS = {
    "python": {".py"},
    "typescript": {".ts", ".tsx"},
    "javascript": {".js", ".jsx"},
    "go": {".go"},
    "rust": {".rs"},
    "java": {".java"},
    "c": {".c", ".h"},
    "cpp": {".cpp", ".hpp", ".cc"},
    "ruby": {".rb"},
    "php": {".php"},
    "shell": {".sh", ".bash", ".zsh"},
}

# 项目标记文件 → project_type 映射
_PROJECT_MARKERS = {
    "pyproject.toml": "python",
    "setup.py": "python",
    "requirements.txt": "python",
    "package.json": "node",
    "tsconfig.json": "node",
    "Cargo.toml": "rust",
    "go.mod": "go",
    "Gemfile": "ruby",
    "composer.json": "php",
    "Makefile": "make",
    "CMakeLists.txt": "cmake",
}


@dataclass
class SkillMeta:
    """增强 Skill 元数据: 声明式 frontmatter 解析结果。"""

    name: str
    description: str = ""
    body: str = ""
    path: Optional[Path] = None
    version: int = 1
    activation: str = "lazy"  # lazy | auto | always | proactive
    triggers: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)
    suggests: list[str] = field(default_factory=list)  # 交叉引用: 相关技能 slug
    priority: int = 50  # 0-100
    scope: str = "session"  # session | project | global
    use_count: int = 0
    updated_at: float = 0.0

    # 条件
    languages: list[str] = field(default_factory=list)
    file_types: list[str] = field(default_factory=list)
    project_types: list[str] = field(default_factory=list)

    @property
    def is_auto(self) -> bool:
        return self.activation in ("auto", "proactive")

    @property
    def is_always(self) -> bool:
        return self.activation == "always"

    @property
    def is_proactive(self) -> bool:
        return self.activation == "proactive"


@dataclass
class ActivationContext:
    """激活上下文: 评估 skill 激活条件所需的信息。"""

    task_text: str = ""
    workspace: str = "."
    mentioned_skills: set[str] = field(default_factory=set)
    detected_languages: set[str] = field(default_factory=set)
    detected_project_types: set[str] = field(default_factory=set)
    detected_files: list[str] = field(default_factory=list)


class EnhancedSkillManager:
    """增强技能管理器: 声明式能力 + 依赖图 + 条件激活。

    向后兼容旧版 SkillManager 的 save/load/list_all/search 方法,
    同时提供:
      - activate_skills(): 按上下文激活 skill 并解析依赖
      - resolve_dependencies(): 依赖图拓扑排序
      - evaluate_conditions(): 条件评估
    """

    def __init__(self, home: Path, memory_store: Any = None) -> None:
        self.dir = home / "skills"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.memory = memory_store
        self._cache: dict[str, SkillMeta] = {}
        self._cache_time: float = 0

    # ============================================================ 读写 (兼容旧版)

    def save(self, name: str, description: str, body: str, **kwargs: Any) -> SkillMeta:
        """保存技能。同名覆盖 + use_count 递增。"""
        from .manager import SkillManager
        slug = re.sub(r"[^a-z0-9\-]+", "-", name.lower()).strip("-") or "skill"
        path = self.dir / f"{slug}.md"
        old = self.load(slug)
        use_count = (old.use_count + 1) if old else 0

        # 生成增强 frontmatter
        activation = kwargs.get("activation", "lazy")
        triggers = kwargs.get("triggers", [])
        provides = kwargs.get("provides", [])
        requires = kwargs.get("requires", [])
        suggests = kwargs.get("suggests", [])
        priority = kwargs.get("priority", 50)
        scope = kwargs.get("scope", "session")
        languages = kwargs.get("languages", [])
        file_types = kwargs.get("file_types", [])
        project_types = kwargs.get("project_types", [])

        # 如果没有显式 triggers, 从 description 自动提取关键词
        if not triggers and activation in ("auto", "proactive"):
            triggers = self._extract_triggers(description + " " + body)

        text = (
            "---\n"
            f"name: {name}\n"
            f"description: {description}\n"
            f"version: {old.version + 1 if old else 1}\n"
            f"activation: {activation}\n"
            f"triggers: {triggers}\n"
            f"provides: {provides}\n"
            f"requires: {requires}\n"
            f"suggests: {suggests}\n"
            f"priority: {priority}\n"
            f"scope: {scope}\n"
            f"use_count: {use_count}\n"
            f"updated_at: {int(time.time())}\n"
        )
        if languages:
            text += f"languages: {languages}\n"
        if file_types:
            text += f"file_types: {file_types}\n"
        if project_types:
            text += f"project_types: {project_types}\n"
        text += "---\n\n" + body.strip() + "\n"

        path.write_text(text, encoding="utf-8")
        self._invalidate_cache()
        if self.memory:
            self.memory.index("skill", f"{name}: {description}\n{body}", source=path.name)
        return self.load(slug) or SkillMeta(name=name, description=description, body=body.strip(), path=path)

    def load(self, slug: str) -> Optional[SkillMeta]:
        path = self.dir / f"{slug}.md"
        if not path.exists():
            return None
        return self._parse(path)

    def _parse(self, path: Path) -> SkillMeta:
        text = path.read_text(encoding="utf-8")
        meta: dict[str, Any] = {}
        m = _FRONT_RE.match(text)
        body = text
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            body = text[m.end():]

        # 解析列表字段 (YAML 简单列表: "[a, b]" 或 "a, b")
        def _parse_list(val: str) -> list[str]:
            if not val:
                return []
            val = val.strip()
            if val.startswith("[") and val.endswith("]"):
                return [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
            return [x.strip() for x in val.split(",") if x.strip()]

        return SkillMeta(
            name=meta.get("name", path.stem),
            description=meta.get("description", ""),
            body=body.strip(),
            path=path,
            version=_safe_int(meta.get("version", "1")),
            activation=meta.get("activation", "lazy"),
            triggers=_parse_list(meta.get("triggers", "")),
            provides=_parse_list(meta.get("provides", "")),
            requires=_parse_list(meta.get("requires", "")),
            suggests=_parse_list(meta.get("suggests", "")),
            priority=_safe_int(meta.get("priority", "50"), 50),
            scope=meta.get("scope", "session"),
            use_count=_safe_int(meta.get("use_count", "0"), 0),
            updated_at=float(meta.get("updated_at", 0) or 0),
            languages=_parse_list(meta.get("languages", "")),
            file_types=_parse_list(meta.get("file_types", "")),
            project_types=_parse_list(meta.get("project_types", "")),
        )

    def list_all(self) -> list[SkillMeta]:
        now = time.monotonic()
        if self._cache and now - self._cache_time < 10.0:
            return list(self._cache.values())
        skills = {}
        for p in sorted(self.dir.glob("*.md")):
            try:
                s = self._parse(p)
                skills[s.name] = s
            except Exception as exc:
                log.warning("EnhancedSkillManager.list_all(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        self._cache = skills
        self._cache_time = now
        return list(skills.values())

    def _invalidate_cache(self) -> None:
        self._cache.clear()
        self._cache_time = 0

    # ============================================================ 激活 (新增核心)

    def activate_skills(
        self,
        ctx: ActivationContext,
        explicit_mentions: Optional[list[str]] = None,
    ) -> list[SkillMeta]:
        """根据上下文激活 skill, 解析依赖, 返回最终注入列表。

        激活流程:
        1. 收集候选 skill:
           - always: 始终激活
           - lazy: 仅当 explicit_mentions 包含 skill 名
           - auto: triggers 匹配 task_text
           - proactive: triggers 匹配 + 条件满足
        2. 交叉引用: 已激活技能的 suggests 列表 (触发词匹配时注入)
        3. 解析 requires 依赖 (递归注入被依赖 skill)
        4. 计算相关性分数并排序
        5. 去重
        """
        all_skills = {s.name: s for s in self.list_all()}
        mentions = set(explicit_mentions or ctx.mentioned_skills)
        activated: dict[str, SkillMeta] = {}

        # Phase 1: 基础激活
        for name, skill in all_skills.items():
            if skill.is_always:
                activated[name] = skill
                continue
            if name in mentions:
                activated[name] = skill
                continue
            if skill.activation in ("auto", "proactive"):
                if self._triggers_match(skill.triggers, ctx.task_text):
                    if self._evaluate_conditions(skill, ctx):
                        activated[name] = skill
                        continue
            if skill.is_proactive:
                if self._evaluate_conditions(skill, ctx):
                    activated[name] = skill

        # Phase 2: 依赖解析 (递归) + 交叉引用 (suggests)
        resolved = set()
        queue = list(activated.keys())
        while queue:
            name = queue.pop(0)
            if name in resolved:
                continue
            resolved.add(name)
            dep_skill = all_skills.get(name)
            if dep_skill is None:
                continue
            # 硬依赖: requires (递归注入)
            for req in dep_skill.requires:
                if req not in resolved:
                    provider = self._find_provider(req, all_skills)
                    if provider and provider.name not in activated:
                        activated[provider.name] = provider
                        queue.append(provider.name)
            # 软引用: suggests (触发词匹配时注入, 不强制)
            if dep_skill.suggests and ctx.task_text:
                for suggest_name in dep_skill.suggests:
                    if suggest_name in all_skills and suggest_name not in activated:
                        sug_skill = all_skills[suggest_name]
                        if self._triggers_match(sug_skill.triggers, ctx.task_text):
                            if self._evaluate_conditions(sug_skill, ctx):
                                activated[suggest_name] = sug_skill
                                queue.append(suggest_name)

        # Phase 3: 相关性评分排序 (relevance score desc, 然后 priority desc, 然后 name asc)
        def _sort_key(s: SkillMeta) -> tuple:
            relevance = self.score_skill_relevance(s, ctx.task_text) if ctx.task_text else 0.0
            return (-relevance, -s.priority, s.name)

        result = sorted(activated.values(), key=_sort_key)
        return result

    def _triggers_match(self, triggers: list[str], task_text: str) -> bool:
        """检查 triggers 是否匹配任务文本。

        支持:
        - 子串匹配 (中文天然支持)
        - 英文模糊匹配 (词干 + 部分词匹配, 如 "design" 匹配 "designing", "redesign")
        - 否定模式: trigger 以 "!" 开头表示排除 (如 "!debug" 在 "debug" 出现时不激活)
        - 复合触发: trigger 含 "+" 表示 AND 语义 (如 "设计+视频" 需两者同时出现)
        """
        if not triggers:
            return False
        task_lower = task_text.lower()

        positive_hits = 0
        negative_hits = 0
        for t in triggers:
            if t.startswith("!"):
                # 否定模式: 如果匹配到则标记为负面
                neg_term = t[1:].lower()
                if neg_term in task_lower:
                    negative_hits += 1
            else:
                term = t.lower()
                # 复合触发: AND 语义
                if "+" in term:
                    parts = [p.strip() for p in term.split("+")]
                    if all(p in task_lower for p in parts):
                        positive_hits += 1
                    continue
                # 中文: 子串匹配
                if term in task_lower:
                    positive_hits += 1
                    continue
                # 英文: 模糊匹配 (词干、部分词、复数)
                if self._fuzzy_en_match(term, task_lower):
                    positive_hits += 1

        # 如果有否定命中, 降低匹配权重
        if negative_hits > 0:
            return positive_hits > 0 and positive_hits > negative_hits
        return positive_hits > 0

    @staticmethod
    def _fuzzy_en_match(term: str, text: str) -> bool:
        """英文模糊匹配: 支持词干、复数、进行时等变体。

        匹配策略 (按优先级):
        1. 精确子串
        2. 词干匹配 (design → designing, design)
        3. 复数匹配 (skill → skills)
        4. 部分词匹配 (设计 → design, 但仅对英文)
        """
        if not term or not text:
            return False
        # 精确子串 (已由调用方处理)
        if term in text:
            return True
        # 去掉常见后缀进行词干匹配
        # 注: 用 removesuffix 而非 rstrip —— rstrip 会把后缀里的字符当集合逐个剥离
        # (如 "singing".rstrip("ing") → "sc"), 削出无意义词干; removesuffix 只摘字面后缀。
        stems = {
            term.removesuffix("s"),  # design → designs → design
            term.removesuffix("ing"),  # designing → design
            term.removesuffix("ed"),  # designed → design
            term.removesuffix("ment"),  # development → develop
            term.removesuffix("tion"),  # creation → create
            term.removesuffix("ness"),  # happiness → happy
        }
        for stem in stems:
            if len(stem) >= 3 and stem in text:
                return True
        # 反向: text 中的词以 term 开头
        for word in text.split():
            if word.startswith(term) or term.startswith(word) and len(word) >= 4:
                return True
        return False

    def score_skill_relevance(self, skill: SkillMeta, task_text: str) -> float:
        """计算技能与任务文本的相关性分数 (0.0-1.0)。

        评分因子:
        - 精确触发词匹配: +0.5
        - 模糊触发词匹配: +0.3
        - 否定触发词命中: -0.8
        - 复合触发全命中: +0.7
        - 多个触发词命中: 递增加权
        - proactive 技能: +0.1 基础分
        """
        if not skill.triggers:
            return 0.0
        task_lower = task_text.lower()
        score = 0.0

        for t in skill.triggers:
            if t.startswith("!"):
                neg_term = t[1:].lower()
                if neg_term in task_lower:
                    score -= 0.8
                continue

            term = t.lower()
            if "+" in term:
                parts = [p.strip() for p in term.split("+")]
                matched = all(p in task_lower for p in parts)
                if matched:
                    score += 0.7
                continue

            # 精确匹配
            if term in task_lower:
                score += 0.5
                continue

            # 模糊匹配
            if self._fuzzy_en_match(term, task_lower):
                score += 0.3

        # proactive 基础分
        if skill.is_proactive:
            score += 0.1

        # 多个触发词递增加权 (最多 +0.3)
        hit_count = sum(1 for t in skill.triggers
                       if not t.startswith("!") and t.lower() in task_lower)
        score += min(hit_count * 0.1, 0.3)

        return max(0.0, min(score, 1.0))

    def _evaluate_conditions(self, skill: SkillMeta, ctx: ActivationContext) -> bool:
        """评估 skill 的附加条件。"""
        # 语言条件
        if skill.languages:
            if not any(lang in ctx.detected_languages for lang in skill.languages):
                return False
        # 项目类型条件
        if skill.project_types:
            if not any(pt in ctx.detected_project_types for pt in skill.project_types):
                return False
        # 文件类型条件 (glob 匹配)
        if skill.file_types:
            import fnmatch
            matched = any(
                fnmatch.fnmatch(f, pat)
                for f in ctx.detected_files
                for pat in skill.file_types
            )
            if not matched:
                return False
        return True

    def _find_provider(self, capability: str, skills: dict[str, SkillMeta]) -> Optional[SkillMeta]:
        """查找提供指定能力的 skill (按 priority 排序取最高的)。"""
        providers = [
            s for s in skills.values()
            if capability in s.provides
        ]
        if not providers:
            return None
        providers.sort(key=lambda s: -s.priority)
        return providers[0]

    # ============================================================ 上下文检测

    def detect_context(self, workspace: str) -> ActivationContext:
        """自动检测工作区上下文: 语言、项目类型、文件列表。"""
        ctx = ActivationContext(workspace=workspace)

        # 检测项目标记文件
        for marker, project_type in _PROJECT_MARKERS.items():
            if (Path(workspace) / marker).exists():
                ctx.detected_project_types.add(project_type)

        # 检测语言 (通过文件扩展名)
        try:
            import subprocess
            result = subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                capture_output=True, text=True, timeout=3, cwd=workspace,
            )
            files = result.stdout.strip().splitlines() if result.returncode == 0 else []
        except Exception:
            files = []
            try:
                for root, dirs, fnames in os.walk(workspace):
                    dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
                    for f in fnames:
                        files.append(os.path.relpath(os.path.join(root, f), workspace))
                        if len(files) >= 200:
                            break
                    if len(files) >= 200:
                        break
            except Exception as exc:
                log.warning("EnhancedSkillManager.detect_context(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

        ctx.detected_files = files[:200]
        for f in files:
            ext = Path(f).suffix.lower()
            for lang, exts in _LANG_EXTS.items():
                if ext in exts:
                    ctx.detected_languages.add(lang)

        return ctx

    # ============================================================ 触发词提取

    @staticmethod
    def _extract_triggers(text: str) -> list[str]:
        """从文本中自动提取触发关键词。"""
        # 简单 TF 提取: 长度 > 3 的词, 去停用词
        stops = {
            "the", "and", "for", "that", "this", "with", "from", "are", "was",
            "have", "has", "can", "will", "not", "but", "all", "any", "its",
            "的", "是", "在", "了", "有", "不", "这", "个", "就", "也",
            "一个", "我们", "可以", "使用", "进行", "通过",
        }
        words = re.findall(r"[\w\u4e00-\u9fff]{3,}", text.lower())
        freq: dict[str, int] = {}
        for w in words:
            if w not in stops:
                freq[w] = freq.get(w, 0) + 1
        # 取频率最高的 5 个词作为 triggers
        top = sorted(freq.items(), key=lambda x: -x[1])[:5]
        return [w for w, _ in top]

    # ============================================================ 渲染

    def render_for_prompt(self, skills: list[SkillMeta], task_text: str = "") -> str:
        """把激活的 skill 渲染为系统提示注入文本。

        按相关性分组显示:
        1. 核心技能 (高相关性, 优先执行)
        2. 参考技能 (中低相关性, 按需查阅)
        每个技能标注: 激活模式、相关性分数、提供能力、依赖关系。
        """
        if not skills:
            return ""
        parts = ["## 已激活技能 (来自过往经验, 优先复用并按需改进)"]

        # 按相关性分组
        core_skills = []
        reference_skills = []
        for s in skills:
            relevance = self.score_skill_relevance(s, task_text) if task_text else 0.0
            if relevance >= 0.4 or s.is_always or s.is_proactive:
                core_skills.append((s, relevance))
            else:
                reference_skills.append((s, relevance))

        for label, group in [("核心技能", core_skills), ("参考技能", reference_skills)]:
            if not group:
                continue
            parts.append(f"\n### {label}")
            for s, rel in group:
                tags = f"[{s.activation}]"
                rel_str = f" 🔥{rel:.0%}" if rel > 0 else ""
                parts.append(f"**{s.name}** {tags}{rel_str}")
                if s.description:
                    parts.append(f"  {s.description}")
                if s.provides:
                    parts.append(f"  提供: {', '.join(s.provides[:5])}")
                if s.requires:
                    parts.append(f"  需要: {', '.join(s.requires[:5])}")
                if s.suggests:
                    parts.append(f"  关联: {', '.join(s.suggests[:5])}")
                parts.append("")
                # 正文注入: always/proactive 注入正文, auto 只注入描述
                if s.activation in ("always", "proactive") and s.body:
                    parts.append(s.body[:2000])
                    if len(s.body) > 2000:
                        parts.append("…(内容已截断, 用 skill_read 读取完整步骤)")
                    parts.append("")

        # 决策规则
        parts.append(
            "决策规则: proactive/always 技能正文已注入, 直接执行无需再读; "
            "auto 技能按需 skill_read 读取全文; 无关技能一律不读。"
        )
        return "\n".join(parts)

    def render_catalog(self) -> str:
        """渲染所有 skill 的目录 (供 /skills 命令使用)。

        显示: 技能名、激活模式、优先级、触发词、依赖关系、交叉引用、使用次数。
        """
        skills = self.list_all()
        if not skills:
            return "暂无技能。使用 skill_save 工具保存可复用的方法。"
        lines = ["可用技能:\n"]
        for s in sorted(skills, key=lambda x: (-x.priority, x.name)):
            act_tag = f" [{s.activation}]" if s.activation != "lazy" else ""
            pri = f" P{s.priority}" if s.priority != 50 else ""
            deps = f" ← 需要: {', '.join(s.requires)}" if s.requires else ""
            provides = f" → 提供: {', '.join(s.provides)}" if s.provides else ""
            suggests = f" ≈ 关联: {', '.join(s.suggests)}" if s.suggests else ""
            uses = f" (已用 {s.use_count} 次)" if s.use_count > 0 else ""
            lines.append(f"  {s.name}{act_tag}{pri}{uses} — {s.description}{deps}{provides}{suggests}")
        return "\n".join(lines)
