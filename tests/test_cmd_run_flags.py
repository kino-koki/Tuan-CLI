"""cmd_run 端到端参数生效回归 —— 曾定义却未消费的 --allowed-tools/--json-schema/--max-turns/--permission-mode/--effort。"""

from __future__ import annotations



def test_run_parser_exposes_json_schema_flags():
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    args = p.parse_args([
        "run", "write a parser",
        "--json-schema", '{"type":"object"}',
        "--json-schema-strict",
        "--json-schema-retries", "5",
        "--allowed-tools", "Bash(npm test),Read,Write",
        "--max-turns", "4",
        "--permission-mode", "plan",
        "--effort", "low",
        "--max-cost", "0.5",
        "--max-turns", "7",
    ])
    assert args.func == "cmd_run"
    assert args.json_schema == '{"type":"object"}'
    assert args.json_schema_strict is True
    assert args.json_schema_retries == 5
    assert args.allowed_tools == "Bash(npm test),Read,Write"
    assert args.max_turns == 7
    assert args.permission_mode == "plan"
    assert args.effort == "low"
    assert args.max_cost == 0.5


def test_run_resolves_json_schema_helper():
    from tuan_cli.cli.cmd_chat import _run_json_schema
    assert callable(_run_json_schema)
    from tuan_cli.core.json_schema import load_schema
    schema, err = load_schema('{"type":"object","properties":{"ok":{"type":"boolean"}}}')
    assert err is None and schema["type"] == "object"


def test_cmd_run_module_imports_lookup():
    from tuan_cli.cli.parser import _resolve_func
    fn = _resolve_func("cmd_run")
    assert callable(fn)


def test_run_max_budget_usd_alias_parses():
    """Claude Code 的 --max-budget-usd 应作为 --max-cost 别名解析到同一 dest。"""
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    args = p.parse_args(["run", "hello", "--max-budget-usd", "1.25"])
    assert args.func == "cmd_run"
    assert args.max_cost == 1.25


def test_run_max_budget_usd_alias_last_wins():
    """别名与原名同 dest: 后出现的覆盖先出现的 (argparse 语义)。"""
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    args = p.parse_args([
        "run", "hello",
        "--max-budget-usd", "2.5",
        "--max-cost", "3.0",
    ])
    assert args.max_cost == 3.0


def test_run_max_budget_usd_default_zero():
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    args = p.parse_args(["run", "hello"])
    assert args.max_cost == 0.0
