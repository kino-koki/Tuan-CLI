"""Coze 式工作流数据模型（Python 重写）。

反编译来源: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 的
Coze web 应用 (coze.cn) 中的 workflow/chatflow 图模型。压缩 bundle 中可检索到
"start"/"end"/"plugin"/"code"/"condition"/"question"/"answer"/"database"/"agent"
等节点标识，以及 "agent_id"/"bot_id"/"conversation_id"/"knowledge"/"workflow" 等
领域字符串。此处按 Coze 公开数据模型 + 观察结果重写为 Python dataclass。

节点类型 (ntype):
  start      —— 工作流入口，声明输入变量
  end        —— 工作流出口，声明输出变量
  llm        —— 大模型调用（多轮/流式）
  plugin     —— 插件/工具调用（OpenAPI / MCP，Coze "plugin" 节点）
  knowledge  —— 知识库检索（RAG）
  condition  —— 条件分支（多分支 case）
  code       —— 内联代码执行（python/js）
  database   —— 数据库操作（select/insert/update/delete）
  variable   —— 变量聚合/赋值（Variable Aggregator）
  agent      —— 子智能体调用（多 Agent 编排）
  chatflow   —— 子工作流调用
  question   —— 向用户提问并等待输入（中断/恢复）
  answer     —— 回答输出（流式文本）
  loop       —— 循环/迭代执行子图
  template   —— 文本模板插值
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# 节点类型常量（与 Coze 对应）
NT_START = "start"
NT_END = "end"
NT_LLM = "llm"
NT_PLUGIN = "plugin"
NT_KNOWLEDGE = "knowledge"
NT_CONDITION = "condition"
NT_CODE = "code"
NT_DATABASE = "database"
NT_VARIABLE = "variable"
NT_AGENT = "agent"
NT_CHATFLOW = "chatflow"
NT_QUESTION = "question"
NT_ANSWER = "answer"
NT_LOOP = "loop"
NT_TEMPLATE = "template"

NODE_TYPES = frozenset({
    NT_START, NT_END, NT_LLM, NT_PLUGIN, NT_KNOWLEDGE, NT_CONDITION,
    NT_CODE, NT_DATABASE, NT_VARIABLE, NT_AGENT, NT_CHATFLOW, NT_QUESTION,
    NT_ANSWER, NT_LOOP, NT_TEMPLATE,
})


@dataclass
class Variable:
    """工作流变量（全局 / 节点输出 / 局部）。"""
    name: str
    type: str = "string"          # string | number | boolean | object | array
    value: Any = None
    description: str = ""
    scope: str = "global"          # global | node | local


@dataclass
class Node:
    """工作流图节点。"""
    id: str
    ntype: str
    data: Dict[str, Any] = field(default_factory=dict)
    label: str = ""

    def __post_init__(self) -> None:
        if self.ntype not in NODE_TYPES:
            raise ValueError(f"未知节点类型: {self.ntype}")


@dataclass
class Edge:
    """有向边（端口级）。"""
    source: str
    target: str
    source_port: str = "output"    # 条件分支用分支名
    target_port: str = "input"


@dataclass
class Workflow:
    """完整工作流定义。"""
    id: str
    name: str = ""
    description: str = ""
    nodes: List[Node] = field(default_factory=list)
    edges: List[Edge] = field(default_factory=list)
    variables: List[Variable] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def node(self, node_id: str) -> Optional[Node]:
        for n in self.nodes:
            if n.id == node_id:
                return n
        return None

    def outgoing(self, node_id: str, port: str = "output") -> List[Edge]:
        return [e for e in self.edges if e.source == node_id and e.source_port == port]

    def node_by_type(self, ntype: str) -> Optional[Node]:
        """按节点类型查找第一个匹配节点（Coze 图的 id 并非固定为 "start"/"end"）。"""
        for n in self.nodes:
            if n.ntype == ntype:
                return n
        return None

    def start_node(self) -> Optional[Node]:
        return self.node_by_type(NT_START)

    def end_node(self) -> Optional[Node]:
        return self.node_by_type(NT_END)


# ---------- JSON 序列化（兼容 Coze graph JSON） ----------

def workflow_from_dict(d: Dict[str, Any]) -> Workflow:
    """从 Coze 风格 JSON 构建 Workflow。

    兼容两种形状：
      { "graph": {"nodes": [...], "edges": [...]}, "variables": [...] }
      { "nodes": [...], "edges": [...], "variables": [...] }
    """
    graph = d.get("graph", d)
    nodes = []
    for n in graph.get("nodes", []):
        # 节点可能把类型放 "type" 或 "ntype"，data 放 "data" 或直接内联
        ntype = n.get("ntype") or n.get("type") or ""
        data = n.get("data", {k: v for k, v in n.items() if k not in
                              ("id", "type", "ntype", "label", "data")})
        nodes.append(Node(id=n.get("id") or n.get("node_id", ""),
                          ntype=str(ntype).lower(),
                          data=data or {},
                          label=n.get("label", "")))
    edges = []
    for e in graph.get("edges", []):
        edges.append(Edge(source=e.get("source") or e.get("src_node", ""),
                          target=e.get("target") or e.get("dst_node", ""),
                          source_port=e.get("source_port", e.get("src_port", "output")),
                          target_port=e.get("target_port", e.get("dst_port", "input"))))
    variables = [Variable(**v) if isinstance(v, dict) else Variable(name=str(v))
                 for v in d.get("variables", [])]
    return Workflow(id=d.get("id", d.get("workflow_id", "")),
                    name=d.get("name", ""),
                    description=d.get("description", ""),
                    nodes=nodes, edges=edges, variables=variables,
                    metadata=d.get("metadata", {}))


def workflow_to_dict(wf: Workflow) -> Dict[str, Any]:
    """序列化为 Coze 风格 graph JSON。"""
    return {
        "id": wf.id,
        "name": wf.name,
        "description": wf.description,
        "graph": {
            "nodes": [
                {"id": n.id, "ntype": n.ntype, "label": n.label, "data": n.data}
                for n in wf.nodes
            ],
            "edges": [
                {"source": e.source, "target": e.target,
                 "source_port": e.source_port, "target_port": e.target_port}
                for e in wf.edges
            ],
        },
        "variables": [
            {"name": v.name, "type": v.type, "value": v.value,
             "description": v.description, "scope": v.scope}
            for v in wf.variables
        ],
        "metadata": wf.metadata,
    }
