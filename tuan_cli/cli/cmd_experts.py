"""`tuan experts` —— 专家 Agent 系统 (第 46 个独特功能)。

Claude Code 只有单一 agent, 没有「专家身份」概念。Tuan-CLI 的 expert_agents
(core/expert_agents.py) 在 specialized_roles (能力/工具/质量) + personality
(语气/口头禅) 的基础上, 预置 12 位「有性格、有分工、能协作」的专家 Agent,
融合 DS-Bot (身份路由) 和 ZCode (子运行时 fan-out) 的设计:

    tuan experts list                     # 列出全部专家 (id/名字/角色/人设)
    tuan experts get <id>                 # 查看单个专家详情 (系统提示/擅长/关键词)
    tuan experts suggest <任务>           # 按任务推荐最匹配的专家
    tuan experts team <任务>              # 按任务组建团队 (top-k 专家协作)
    tuan experts list --json              # 机器可读

差异化价值:
- 身份透明: 每个专家都有名字/人设/口头禅/擅长领域, 不只是角色标签。
- 智能路由: suggest 按任务关键词推荐专家 (Claude Code 无此概念)。
- 团队协作: team 命令演示多专家并行协作 + 共享黑板 (CollaborationProtocol)。
- 只读查询, 零副作用; 未来可挂 subagent (专家委派) 复用同一注册表。
"""

from __future__ import annotations

import json
import sys
from typing import Any

from ..ui.plain_console import console


def _expert_brief(e: Any) -> dict[str, Any]:
    """专家 → 摘要 dict (JSON 友好)。"""
    return e.to_dict()  # type: ignore[no-any-return]


def _cmd_experts_list(args: Any, json_mode: bool) -> int:
    """experts list: 列出全部专家。"""
    from ..core.expert_agents import list_experts

    experts = list_experts()
    if json_mode:
        sys.stdout.write(json.dumps(
            {"count": len(experts), "experts": experts},
            ensure_ascii=False, indent=2,
        ) + "\n")
        return 0

    console.print(f"[bold]专家 Agent 系统[/bold] ({len(experts)} 位)\n")
    for e in experts:
        console.print(
            f"  [cyan]{e['expert_id']:<18}[/cyan] {e['name']:<6}  "
            f"[dim]({e['role_name']}, {e['personality_name']})[/dim]"
        )
        console.print(f"    [dim]{e['tagline'][:60]}{'…' if len(e['tagline']) > 60 else ''}[/dim]")
    console.print("\n提示: tuan experts get <id> 看详情; tuan experts suggest <任务> 推荐专家")
    console.print("      tuan experts team <任务> 组建团队")
    return 0


def _cmd_experts_get(args: Any, json_mode: bool) -> int:
    """experts get: 查看单个专家详情。"""
    from ..core.expert_agents import EXPERT_ROSTER

    expert_id = getattr(args, "expert_id", "") or ""
    e = EXPERT_ROSTER.get(expert_id)
    if e is None:
        avail = ", ".join(x.expert_id for x in EXPERT_ROSTER.list_all())
        console.print(f"[red]未找到专家: {expert_id}[/red] (可用: {avail})")
        return 1

    if json_mode:
        sys.stdout.write(json.dumps(_expert_brief(e), ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print(f"[bold]{e.name}[/bold] ([cyan]{e.expert_id}[/cyan])")
    console.print(f"  定位: {e.tagline}")
    console.print(f"  角色: {e.role.name} ([dim]{e.role_id}[/dim])")
    console.print(f"  人设: {e.personality.name} ([dim]{e.personality_key}[/dim])")
    console.print("\n[bold]系统提示[/bold]:")
    for line in e.system_prompt().splitlines():
        console.print(f"  {line}")
    if e.handles_keywords:
        console.print(f"\n[bold]擅长领域[/bold]: {', '.join(e.handles_keywords)}")
    if e.preferred_languages:
        console.print(f"[bold]技术栈[/bold]: {', '.join(e.preferred_languages)}")
    return 0


def _cmd_experts_suggest(args: Any, json_mode: bool) -> int:
    """experts suggest: 按任务推荐专家。"""
    from ..core.expert_agents import suggest_expert

    task = getattr(args, "task", "") or ""
    if not task.strip():
        console.print("[dim]请提供任务描述: tuan experts suggest <任务>[/dim]")
        return 1

    expert = suggest_expert(task)
    if json_mode:
        sys.stdout.write(json.dumps({
            "task": task,
            "suggested_expert": expert.expert_id,
            "name": expert.name,
            "role": expert.role.name,
            "tagline": expert.tagline,
        }, ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print(f"任务: [dim]{task}[/dim]")
    console.print(
        f"推荐专家: [bold cyan]{expert.name}[/bold cyan] "
        f"([cyan]{expert.expert_id}[/cyan])"
    )
    console.print(f"  [dim]{expert.tagline}[/dim]")
    console.print(f"  角色: {expert.role.name} | 人设: {expert.personality.name}")
    return 0


def _cmd_experts_team(args: Any, json_mode: bool) -> int:
    """experts team: 按任务组建专家团队。"""
    from ..core.expert_agents import EXPERT_ROSTER, ExpertTeam

    task = getattr(args, "task", "") or ""
    if not task.strip():
        console.print("[dim]请提供任务描述: tuan experts team <任务>[/dim]")
        return 1

    max_n = int(getattr(args, "max_experts", 3) or 3)
    team = ExpertTeam.from_task(task, roster=EXPERT_ROSTER, max_experts=max_n)

    # dry-run (不真正执行, 只展示团队分配)
    dry = bool(getattr(args, "dry_run", False))
    execute = bool(getattr(args, "execute", False)) and not dry
    assignments = team.list_assignments()

    if json_mode:
        payload = {
            "task": task,
            "max_experts": max_n,
            "dry_run": dry,
            "execute": execute,
            "team": [
                {
                    "expert_id": t.expert_id,
                    "name": EXPERT_ROSTER.get(t.expert_id).name,  # type: ignore[union-attr]
                    "role": EXPERT_ROSTER.get(t.expert_id).role.name,  # type: ignore[union-attr]
                    "priority": t.priority,
                }
                for t in assignments
            ],
        }
        if not dry:
            payload["summary"] = team.summary()
            payload["executed"] = False
            payload["execution_backend"] = "subagent_pool" if execute else "none"
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print(f"任务: [bold]{task}[/bold]")
    console.print(f"组建团队 ({len(assignments)} 位专家):\n")
    for t in assignments:
        e = EXPERT_ROSTER.get(t.expert_id)
        console.print(
            f"  [cyan]{e.expert_id:<18}[/cyan] {e.name:<6} "  # type: ignore[union-attr]
            f"[dim]({e.role.name} / {e.personality.name}, 优先级 {t.priority:+d})[/dim]"  # type: ignore[union-attr]
        )

    if dry:
        console.print("\n[dim](dry-run 模式, 仅展示分配, 不执行)[/dim]")
        return 0

    # 旧实现用一个返回 "✓ 完成" 字符串的 mock_dispatch 冒充专家执行结果。
    # ExpertTeam.run 本身是真实的 (拓扑调度/黑板/依赖/异常结构化), 缺的是
    # 真正的 dispatch_fn。现在只有显式 --execute 才接 SubAgentPool 真实派发;
    # 否则如实说明未执行, 绝不伪造成功。
    if not execute:
        console.print("\n[bold]执行结果[/bold]: [yellow]未执行[/yellow] "
                      "(默认只组建团队, 不模拟专家输出)")
        console.print("[dim]真实派发请加 --execute (走 SubAgentPool 子 Agent 运行时); "
                      "失败会如实记为 failed[/dim]")
        console.print(f"[dim]黑板 keys: {team.summary()['board_stats']['keys']}[/dim]")
        return 0

    try:
        dispatch = _make_subagent_dispatch()
    except Exception as exc:  # noqa: BLE001
        console.print(f"\n[red]真实执行后端不可用: {exc}[/red]")
        console.print("[dim]请检查模型配置 (tuan models / tuan doctor --compact); "
                      "未执行的团队不会被记成已执行[/dim]")
        return 1

    console.print("\n[bold]执行结果[/bold] (SubAgentPool 真实派发):")
    results = team.run(dispatch)
    for r in results:
        status_icon = "✓" if r.status == "ok" else ("⚠" if r.status == "skipped" else "✗")
        console.print(f"  {status_icon} {r.expert_name}: {r.output or r.error}")
    console.print(f"\n[dim]黑板 keys: {team.summary()['board_stats']['keys']}[/dim]")
    failed = [r for r in results if r.status != "ok"]
    return 1 if failed and not any(r.status == "ok" for r in results) else 0


def _make_subagent_dispatch():
    """构造真实 dispatch_fn: 每位专家一个隔离子 Agent 任务, 失败即抛。

    ExpertTeam.run 会把抛出的异常记成 failed 并跳过依赖它的下游任务,
    所以这里绝不吞异常、绝不返回占位成功文本。
    """
    import os
    from ..app import build_kernel
    from ..core.subagents import SubAgentPool, SubTask

    kernel = build_kernel()
    config = kernel.require("config")
    pool = SubAgentPool(kernel=kernel, config=config, workspace=os.getcwd())

    def dispatch(expert, prompt, ctx):
        # 把专家人设与目标/依赖结果一起交给子 Agent, 不伪造任何输出
        header = f"[专家 {expert.name} / {expert.role.name}] "
        body = f"{prompt}\n\n团队目标: {ctx.get('goal', '')}"
        deps = ctx.get("depends_results") or {}
        if deps:
            body += "\n\n前序专家产出:\n" + "\n".join(
                f"- {k}: {str(v)[:500]}" for k, v in deps.items())
        task = SubTask(
            task_id=f"expert-{expert.expert_id}",
            prompt=header + body,
            meta={"expert_id": expert.expert_id},
        )
        results = pool.dispatch([task])
        r = results[0] if results else None
        if r is None or not r.ok:
            raise RuntimeError(f"专家子任务失败: {(r.error if r else '无结果')}")
        return r.output

    return dispatch


def cmd_experts(args: Any) -> int:
    """`tuan experts` 入口: 专家 Agent 系统查询。"""
    sub = getattr(args, "experts_cmd", None) or "list"
    json_mode = bool(getattr(args, "json", False))

    if sub == "get":
        return _cmd_experts_get(args, json_mode)
    if sub == "suggest":
        return _cmd_experts_suggest(args, json_mode)
    if sub == "team":
        return _cmd_experts_team(args, json_mode)
    # 默认 list
    return _cmd_experts_list(args, json_mode)


# 注册本模块的命令函数到全局注册表
from .parser import _register_command  # noqa: E402

_register_command("cmd_experts", ".cmd_experts")
