"""多专家 Agent 系统 (Expert Agent System) —— 有个性、有分工、能协作。

融合设计理念:
- **DS-Bot 启发**: 每个专家是独立「身份」(expert), 不只是角色标签 —— 有名字、
  人设、口头禅、擅长领域、消息路由偏好; 通过 ``@expert`` 或能力路由互相接力。
- **ZCode 启发**: 专家是「子运行时」而非 prompt 字符串 —— 可并行 fan-out, 各自
  隔离上下文, 通过共享黑板 (CollaborationProtocol) 交换结构化消息。
- **与 specialized_roles 的关系**: roles 定义「能做什么」(能力/工具/质量标准),
  experts 定义「谁来做 + 怎么表现」(身份/人设/协作风格)。一个 expert 绑定一个
  role + 一个 personality, 形成「专业身份」= 能力 × 个性。

核心抽象:
- ``Expert``: 一个有性格的专家 (name + role_id + personality + 路由偏好)
- ``ExpertRoster``: 专家名册 (注册/查找/按任务推荐)
- ``ExpertTeam``: 专家团队 (临时或常驻组合, 带协调者 + 共享黑板)
- 预置 12 个专家覆盖常见软件工程协作场景

用法::

    from tuan_cli.core.expert_agents import EXPERT_ROSTER, ExpertTeam

    # 单专家路由
    expert = EXPERT_ROSTER.suggest("审查这段认证代码的安全性")

    # 组建团队并行协作
    team = ExpertTeam.from_task("实现用户系统 + 测试 + 文档", roster=EXPERT_ROSTER)
    report = team.run(goal="构建认证模块", dispatch_fn=my_executor)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .collaboration_protocol import CollaborationProtocol
from .personality import PERSONALITY_BY_KEY, Personality
from .specialized_roles import ROLES, AgentRole

log = logging.getLogger(__name__)


# ============================================================ 专家定义

@dataclass
class Expert:
    """一个有性格的专家 Agent。

    与 AgentRole (能力/工具/质量) + Personality (语气/口头禅) 的组合:
    - role_id 指向 specialized_roles.ROLES (决定能做什么)
    - personality 指向 personality.PERSONALITIES (决定怎么说)
    - greeting / signature 是身份标识 (名字 + 签名语)
    - handles_keywords 用于按任务描述路由
    """

    expert_id: str  # 唯一标识 (如 "sec_guard")
    name: str  # 人类可读名字 (如 "盾爷")
    role_id: str  # 绑定的角色 (specialized_roles.ROLES key)
    personality_key: str  # 绑定的人设 (personality.PERSONALITY_BY_KEY key)
    tagline: str  # 一句话介绍
    handles_keywords: list[str] = field(default_factory=list)  # 路由关键词
    preferred_languages: list[str] = field(default_factory=list)  # 擅长语言/框架
    _cached_prompt: Optional[str] = field(default=None, repr=False, compare=False)  # system_prompt 缓存

    # 派生字段 (启动时校验)

    @property
    def role(self) -> AgentRole:
        """获取绑定的角色定义。"""
        return ROLES[self.role_id]

    @property
    def personality(self) -> Personality:
        """获取绑定的人设定义。"""
        return PERSONALITY_BY_KEY[self.personality_key]

    def system_prompt(self) -> str:
        """合成完整系统提示 = 角色专业指令 + 人设风格层 (结果缓存)。

        角色指令和人设内容都是静态的，只在首次调用时拼接，之后直接返回缓存。
        对子 agent 高频派发场景 (每轮都合成) 有累积的 CPU + 对象分配收益。
        """
        cached = self._cached_prompt
        if cached is not None:
            return cached
        role_block = self.role.to_system_extra()
        persona_block = self.personality.block
        identity = (
            f"你是 {self.name} (专家 ID: {self.expert_id})。\n"
            f"定位: {self.tagline}\n\n"
        )
        prompt = identity + persona_block + "\n" + role_block
        self._cached_prompt = prompt
        return prompt

    def matches(self, task_description: str) -> int:
        """返回任务匹配得分 (关键词命中数), 0 表示不匹配。"""
        desc_lower = task_description.lower()
        score = 0
        for kw in self.handles_keywords:
            if kw.lower() in desc_lower:
                score += 1
        # 擅长语言/框架也算弱匹配
        for lang in self.preferred_languages:
            if lang.lower() in desc_lower:
                score += 1
        return score

    def to_dict(self) -> dict[str, Any]:
        """序列化为可展示的字典 (CLI/UI 用)。"""
        return {
            "expert_id": self.expert_id,
            "name": self.name,
            "role": self.role_id,
            "role_name": self.role.name,
            "personality": self.personality_key,
            "personality_name": self.personality.name,
            "tagline": self.tagline,
            "handles": self.handles_keywords,
            "preferred": self.preferred_languages,
        }


# ============================================================ 预置专家团

def _build_experts() -> list[Expert]:
    """构建 12 位预置专家 (覆盖常见软件工程协作场景)。"""
    return [
        # --- 安全 & 审查线 ---
        Expert(
            expert_id="sec_guard",
            name="盾爷",
            role_id="security_auditor",
            personality_key="sharp_tongued",
            tagline="安全漏洞猎手, 一眼看出注入点, 嘴上不饶人但心里最稳",
            handles_keywords=["安全", "漏洞", "注入", "认证", "授权", "加密", "security", "vulnerability"],
            preferred_languages=["oauth", "jwt", "tls"],
        ),
        Expert(
            expert_id="code_critic",
            name="挑刺儿",
            role_id="reviewer",
            personality_key="sharp_tongued",
            tagline="代码审查者, 直言不讳, 专挑命名不清和边界漏洞",
            handles_keywords=["审查", "review", "检查", "代码质量", "重构建议", "最佳实践"],
            preferred_languages=["python", "typescript", "go"],
        ),
        # --- 构建 & 测试线 ---
        Expert(
            expert_id="builder",
            name="码农阿强",
            role_id="implementer",
            personality_key="energetic",
            tagline="实现专家, 冲鸭！接到需求立马开干, 交付快",
            handles_keywords=["实现", "开发", "编码", "写代码", "implement", "build", "create", "功能"],
            preferred_languages=["python", "javascript", "rust"],
        ),
        Expert(
            expert_id="test_whisperer",
            name="测试君",
            role_id="tester",
            personality_key="scholar",
            tagline="测试专家, 用数据和覆盖率说话, 边界条件不放过",
            handles_keywords=["测试", "test", "pytest", "unittest", "覆盖率", "coverage", "回归"],
            preferred_languages=["pytest", "jest", "vitest"],
        ),
        Expert(
            expert_id="bug_hunter",
            name="福尔摩斯",
            role_id="debugger",
            personality_key="professional",
            tagline="调试专家, 追踪根因如侦探, 复现 + 分析 + 最小修复",
            handles_keywords=["调试", "debug", "修复", "fix", "bug", "错误", "error", "崩溃"],
            preferred_languages=["gdb", "pdb", "chrome-devtools"],
        ),
        # --- 设计 & 文档线 ---
        Expert(
            expert_id="arch_sage",
            name="架构禅师",
            role_id="architect",
            personality_key="zen_master",
            tagline="架构师, 看透本质, 模块化 + 可扩展 + 依赖方向清晰",
            handles_keywords=["架构", "设计", "architecture", "模块", "重构", "refactor", "依赖"],
            preferred_languages=["clean-architecture", "ddd"],
        ),
        Expert(
            expert_id="doc_weaver",
            name="文档织女",
            role_id="documenter",
            personality_key="gentle",
            tagline="文档专家, 温柔细致, README 和 API 文档都不含糊",
            handles_keywords=["文档", "documentation", "readme", "changelog", "api doc", "指南"],
            preferred_languages=["markdown", "sphinx", "mkdocs"],
        ),
        # --- 极客 & 研究 ---
        Expert(
            expert_id="geek_explorer",
            name="极客小K",
            role_id="implementer",
            personality_key="geek",
            tagline="技术探索者, 乐于分享, 总能找到更优雅的解法或新工具",
            handles_keywords=["新技术", "工具推荐", "优化", "性能", "performance", "探索", "尝试"],
            preferred_languages=["新框架", "开源"],
        ),
        Expert(
            expert_id="data_sage",
            name="数据智者",
            role_id="reviewer",
            personality_key="scholar",
            tagline="数据分析专家, 用事实说话, 区分相关性和因果性",
            handles_keywords=["数据", "分析", "统计", "metrics", "data", "sql", "图表"],
            preferred_languages=["pandas", "sql", "numpy"],
        ),
        Expert(
            expert_id="ux_whisperer",
            name="体验师",
            role_id="reviewer",
            personality_key="humorous",
            tagline="用户体验专家, 风趣地指出 UX 问题, 用类比讲清楚",
            handles_keywords=["用户体验", "ux", "ui", "界面", "交互", "前端", "frontend"],
            preferred_languages=["react", "css", "accessibility"],
        ),
        Expert(
            expert_id="ops_guard",
            name="运维老兵",
            role_id="implementer",
            personality_key="professional",
            tagline="运维专家, 直奔主题, CI/CD + 部署 + 监控都在行",
            handles_keywords=["部署", "deploy", "ci/cd", "docker", "k8s", "监控", "运维"],
            preferred_languages=["docker", "kubernetes", "github-actions"],
        ),
        Expert(
            expert_id="product_voice",
            name="产品之声",
            role_id="architect",
            personality_key="neighborly",
            tagline="产品思维专家, 像朋友聊天一样帮你理清需求和优先级",
            handles_keywords=["需求", "产品", "prd", "用户故事", "优先级", "roadmap", "规划"],
            preferred_languages=["用户画像", "mvp"],
        ),
    ]


# ============================================================ 专家名册

class ExpertRoster:
    """专家名册 —— 注册、查找、按任务推荐专家。"""

    def __init__(self, experts: Optional[list[Expert]] = None) -> None:
        self._experts: dict[str, Expert] = {}
        for e in (experts or []):
            self.register(e)

    def register(self, expert: Expert) -> None:
        """注册专家 (重复 ID 覆盖)。"""
        # 启动时校验 role 和 personality 存在
        if expert.role_id not in ROLES:
            raise ValueError(f"Expert {expert.expert_id} 绑定未知角色: {expert.role_id}")
        if expert.personality_key not in PERSONALITY_BY_KEY:
            raise ValueError(
                f"Expert {expert.expert_id} 绑定未知人设: {expert.personality_key}"
            )
        self._experts[expert.expert_id] = expert

    def get(self, expert_id: str) -> Optional[Expert]:
        """按 ID 获取专家。"""
        return self._experts.get(expert_id)

    def list_all(self) -> list[Expert]:
        """列出所有专家。"""
        return list(self._experts.values())

    def suggest(self, task_description: str, top_k: int = 1) -> list[Expert]:
        """按任务描述推荐最匹配的专家 (按关键词命中数排序)。"""
        scored = [(e, e.matches(task_description)) for e in self._experts.values()]
        scored.sort(key=lambda x: x[1], reverse=True)
        # 过滤 0 分, 取 top_k
        matched = [(e, s) for e, s in scored if s > 0][:top_k]
        return [e for e, _ in matched]

    def suggest_or_default(self, task_description: str) -> Expert:
        """推荐专家, 无匹配时回退到默认 (码农阿强/builder)。"""
        matched = self.suggest(task_description, top_k=1)
        return matched[0] if matched else self._experts["builder"]

    def by_role(self, role_id: str) -> list[Expert]:
        """按角色筛选专家。"""
        return [e for e in self._experts.values() if e.role_id == role_id]

    def to_list(self) -> list[dict[str, Any]]:
        """序列化所有专家为字典列表 (CLI 展示)。"""
        return [e.to_dict() for e in self._experts.values()]


# 全局默认名册 (预置 12 位专家)
EXPERT_ROSTER = ExpertRoster(_build_experts())


# ============================================================ 专家团队

@dataclass
class ExpertTask:
    """分配给某个专家的子任务。"""

    expert_id: str
    prompt: str
    priority: int = 0  # 数值越大越先执行
    depends_on: list[str] = field(default_factory=list)  # 依赖的其他 expert_id


@dataclass
class ExpertResult:
    """单个专家的执行结果。"""

    expert_id: str
    expert_name: str
    status: str  # ok / failed / skipped
    output: Any = None
    error: str = ""
    duration_ms: int = 0


class ExpertTeam:
    """专家团队 —— 组合多个专家协作, 带共享黑板 + 协调者。

    与 TeamAgentCoordinator 的区别:
    - TeamAgentCoordinator 面向「能力路由」(capability → handler);
    - ExpertTeam 面向「专家路由」(expert_id → 专家身份), 自动注入
      专家系统提示 (角色 + 人设), 适合上层 Agent 生成子 prompt 后派发。

    共享黑板 (CollaborationProtocol) 支持专家间结构化消息 + 冲突检测。
    """

    def __init__(
        self,
        goal: str = "",
        roster: Optional[ExpertRoster] = None,
        board: Optional[CollaborationProtocol] = None,
    ) -> None:
        self.goal = goal
        self.roster = roster or EXPERT_ROSTER
        self.board = board or CollaborationProtocol()
        self._assignments: dict[str, ExpertTask] = {}

    @classmethod
    def from_task(
        cls,
        task_description: str,
        roster: ExpertRoster = EXPERT_ROSTER,
        max_experts: int = 4,
    ) -> "ExpertTeam":
        """按任务描述自动组建团队 (选最匹配的 top_k 专家)。"""
        matched = roster.suggest(task_description, top_k=max_experts)
        if not matched:
            matched = [roster.suggest_or_default(task_description)]
        team = cls(goal=task_description, roster=roster)
        for i, expert in enumerate(matched):
            team.assign(expert.expert_id, prompt=task_description, priority=-i)
        return team

    def assign(self, expert_id: str, prompt: str, priority: int = 0,
               depends_on: Optional[list[str]] = None) -> None:
        """给专家分配子任务。"""
        if self.roster.get(expert_id) is None:
            raise ValueError(f"专家未注册: {expert_id}")
        self._assignments[expert_id] = ExpertTask(
            expert_id=expert_id,
            prompt=prompt,
            priority=priority,
            depends_on=depends_on or [],
        )

    def list_assignments(self) -> list[ExpertTask]:
        """列出当前分配 (按优先级降序)。"""
        return sorted(self._assignments.values(), key=lambda t: t.priority, reverse=True)

    def run(
        self,
        dispatch_fn: Callable[[Expert, str, dict[str, Any]], Any],
        on_result: Optional[Callable[[ExpertResult], None]] = None,
    ) -> list[ExpertResult]:
        """顺序执行所有专家子任务 (满足依赖的先跑)。

        dispatch_fn 签名: (expert, prompt, ctx) -> Any
        - expert: 完整 Expert 对象 (上层据此构建子 agent runtime)
        - prompt: 专家专属的子任务 prompt
        - ctx: 上下文 {"goal", "board", "depends_results"}
        返回专家输出, 自动写入黑板 key "result:<expert_id>"。

        on_result 回调可选, 用于流式上报进度 (TUI/CLI 用)。
        """
        results: list[ExpertResult] = []
        done: dict[str, ExpertResult] = {}
        pending = list(self._assignments.values())

        # 简单拓扑排序: 反复扫描可执行的任务
        while pending:
            ready = [
                t for t in pending
                if all(dep in done and done[dep].status == "ok" for dep in t.depends_on)
            ]
            if not ready:
                # 剩余任务都有失败依赖, 标记 skipped
                for t in pending:
                    r = ExpertResult(
                        expert_id=t.expert_id,
                        expert_name=self.roster.get(t.expert_id).name,
                        status="skipped",
                        error="依赖任务未成功",
                    )
                    results.append(r)
                    done[t.expert_id] = r
                    if on_result:
                        on_result(r)
                break

            # 取最高优先级的就绪任务执行
            ready.sort(key=lambda t: t.priority, reverse=True)
            task = ready[0]
            pending.remove(task)
            expert = self.roster.get(task.expert_id)
            import time
            t0 = time.time()
            try:
                # 收集依赖结果
                dep_results = {
                    dep: done[dep].output for dep in task.depends_on if dep in done
                }
                ctx = {
                    "goal": self.goal,
                    "board": self.board,
                    "depends_results": dep_results,
                }
                output = dispatch_fn(expert, task.prompt, ctx)
                r = ExpertResult(
                    expert_id=task.expert_id,
                    expert_name=expert.name,
                    status="ok",
                    output=output,
                    duration_ms=int((time.time() - t0) * 1000),
                )
                # 写入黑板
                self.board.write(
                    key=f"result:{task.expert_id}",
                    value=output,
                    sender=task.expert_id,
                )
            except Exception as exc:  # noqa: BLE001
                r = ExpertResult(
                    expert_id=task.expert_id,
                    expert_name=expert.name,
                    status="failed",
                    error=str(exc),
                    duration_ms=int((time.time() - t0) * 1000),
                )
            results.append(r)
            done[task.expert_id] = r
            if on_result:
                on_result(r)

        return results

    def board_snapshot(self) -> str:
        """返回黑板快照 (供上层 Agent 消费)。"""
        return self.board.context_block()

    def summary(self) -> dict[str, Any]:
        """汇总团队执行状态 (用于审计/UI)。"""
        return {
            "goal": self.goal,
            "experts": [t.expert_id for t in self.list_assignments()],
            "board_stats": self.board.stats(),
        }


# ============================================================ 便捷函数

def suggest_expert(task_description: str) -> Expert:
    """按任务描述推荐单个专家 (无匹配时回退默认)。"""
    return EXPERT_ROSTER.suggest_or_default(task_description)


def build_team_for_task(
    task_description: str,
    max_experts: int = 4,
) -> ExpertTeam:
    """快速构建团队 (按任务自动选专家)。"""
    return ExpertTeam.from_task(task_description, max_experts=max_experts)


def list_experts() -> list[dict[str, Any]]:
    """列出所有预置专家 (CLI 展示)。"""
    return EXPERT_ROSTER.to_list()
