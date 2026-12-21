#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量 MD 文档 ↔ 现实代码 对齐校验器。

真值全部现场从代码/契约快照读取, 不信任文档自述:
  - 版本/包名/入口: pyproject.toml + tuan_cli.version
  - providers / models: tuan_cli.models.provider_catalog
  - 核心/嵌套子命令: tuan_cli.cli.parser.build_parser()
  - 斜杠命令: tuan_cli.cli.cmd_slash.SLASH_COMMAND_NAMES
  - 契约面/端点: bench/api-contract.json
  - 语种: tuan_cli.i18n.LANGUAGES
  - 规模: 目录现场统计

检查对象: 除「历史归档 / 资源数据」外的全部 .md, 逐条匹配数量断言。
历史文档不判红, 但要求带时点声明; 缺声明列为 warn。

用法:
    python scripts/check_doc_alignment.py             # 人读报告, 漂移 exit 1
    python scripts/check_doc_alignment.py --json      # 机器可读
    python scripts/check_doc_alignment.py --emit      # 生成对齐报告 Markdown
"""
from __future__ import annotations
import argparse, json, os, re, sys, tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))

# 明确的历史/过程产物: 数字是当时状态, 不当作现状断言
HISTORICAL = (
    'CHANGELOG.md', 'docs/CHANGELOG-archive', 'docs/archive/',
    'VERSION_POLICY', 'VERSION_FAQ', 'TODO-2026-12-08',
    'docs/parity/', 'docs/CUA_UPGRADE_', 'docs/b3xvi', 'docs/command_consolidation_proposal',
    'docs/deep_integration_report', 'docs/quality_inventory', 'docs/refactor_plan',
    'docs/security_remediation', 'docs/API_FREEZE_REVIEW',
    'docs/slogans/', 'scripts/debug/TUAN_CLI_EVALUATION.md',
    # 对齐修正记录逐条引用「原值 → 新值」, 原值是有意保留的史料, 不是现状断言
    'docs/DOC_ALIGNMENT_FIXES.md',
)
# 数据文件而非叙述文档
DATA = ('tuan_cli/resources/', 'THIRD_PARTY_LICENSES/', 'bench/results/')

def historical(p: str) -> bool: return any(h in p for h in HISTORICAL)
def dataish(p: str) -> bool: return any(d in p for d in DATA)

def ground_truth() -> dict:
    from tuan_cli.models.provider_catalog import ALL_PROVIDERS, MODEL_LISTS
    from tuan_cli.cli.parser import build_parser
    from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES
    from tuan_cli.version import __version__
    from tuan_cli.i18n import LANGUAGES
    top = build_parser()
    sp = next(a for a in top._actions if hasattr(a, '_name_parser_map') and a._name_parser_map)
    core = [n for n in sp._name_parser_map if not n.startswith('__') and n != 'help']
    nested = sum(len(a._name_parser_map) for n in core
                 for a in sp._name_parser_map[n]._actions if hasattr(a, '_name_parser_map'))
    C = json.loads((ROOT / 'bench/api-contract.json').read_text(encoding='utf-8'))
    faces = C['faces']
    def n(v): return sum(len(x) for x in v.values() if isinstance(x, list)) if isinstance(v, dict) else len(v)
    py = [p for p in (ROOT / 'tuan_cli').rglob('*.py')]
    return {
        'version': __version__,
        'package': tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['name'],
        'providers': len(ALL_PROVIDERS),
        'models': sum(len(v) for v in MODEL_LISTS.values()),
        'subcommands': len(core),
        'subcommands_total': len(core) + nested,
        'slash': len(set(SLASH_COMMAND_NAMES)),
        'languages': len(LANGUAGES),
        'endpoints': len(faces['web_api']),
        'contract_faces': len(faces),
        'contract_items': sum(n(v) for v in faces.values()),
        'cli_surface': n(faces['cli_surface']),
        'tool_protocol': n(faces['tool_protocol']),
        'py_files': len(py),
        'py_lines': sum(sum(1 for _ in f.open(encoding='utf-8', errors='replace')) for f in py),
        'test_files': len(list((ROOT / 'tests').rglob('test_*.py'))),
    }

# 数量断言: (类别, 正则, 真值键)
CLAIMS = [
    ('slash', r'(\d[\d,]*)\s*\+?\s*(?:个|条|道)?\s*(?:slash\s*commands?|斜杠命令|スラッシュコマンド)', 'slash'),
    ('subcommands', r'(\d[\d,]*)\s*\+?\s*(?:个|条)?\s*(?:core\s*)?(?:sub[- ]?commands?|子命令|子指令|サブコマンド|Unterbefehl\w*)', 'subcommands'),
    ('providers', r'(\d[\d,]*)\s*\+?\s*(?:家|個|个|社|개|곳|つ)?\s*(?:の|的|의)?\s*(?:providers?|Provider|供应商|供應商|プロバイダ|Anbieter\w*|proveedor\w*|fournisseur\w*|provedor\w*|провайдер\w*|프로바이더)', 'providers'),
    ('models', r'(\d[\d,]*)\s*\+?\s*(?:家|個|个|社|개|곳|つ|条)?\s*(?:の|的|의)?\s*(?:model\s*entries|模型条目|models?|模型|Modelle?\w*|modèles?|modelos?|модел\w*|モデル)', 'models'),
    ('languages', r'(\d[\d,]*)\s*\+?\s*(?:种|個|个)?\s*(?:languages?|语言|語种|语种|locale\w*)', 'languages'),
    ('endpoints', r'(\d[\d,]*)\s*\+?\s*(?:个|条)?\s*(?:API\s*)?(?:endpoints?|端点)', 'endpoints'),
]
COMPILED = [(k, re.compile(p, re.I), t) for k, p, t in CLAIMS]
# 例外: 明显不是全量口径的短语(档位/子池/场景数等)
EXEMPT = re.compile(
    r'(?:core tier|expert tier|20 core|38 expert|tier|档|层|闸门|主循环|内存层|'
    r'切|组|套|场景|事件|用例|文件|行|语种 ×|次|轮|条标语|本地词条|PATCHES|'
    r'模型能力档位|模型自管|collaboration|suite|回归)', re.I)

def docs():
    out = []
    for p in sorted((ROOT).rglob('*.md')):
        rel = p.relative_to(ROOT).as_posix()
        if '.git' in rel or dataish(rel): continue
        out.append(rel)
    return out

def scan(t: dict):
    drift, warn, checked = [], [], 0
    for rel in docs():
        txt = (ROOT / rel).read_text(encoding='utf-8', errors='replace')
        hist = historical(rel)
        for kind, pat, key in COMPILED:
            for m in pat.finditer(txt):
                try: n = int(m.group(1).replace(',', '').replace('.', ''))
                except ValueError: continue
                ctx = txt[max(0, m.start() - 90):m.end() + 90]
                if EXEMPT.search(ctx): continue
                checked += 1
                if n == t[key]: continue
                line = txt[:m.start()].count('\n') + 1
                item = {'file': rel, 'line': line, 'kind': kind, 'claimed': n,
                        'actual': t[key], 'snippet': m.group(0)[:70]}
                (warn if hist else drift).append(item)
        # 历史文档要求带时点/归档声明
        if hist and not re.search(r'(?:快照|归档|历史|当时|评审日期|@ v|2026-\d\d)', txt[:800]):
            warn.append({'file': rel, 'line': 1, 'kind': 'undated_history',
                         'claimed': None, 'actual': None, 'snippet': '历史文档缺时点声明'})
    return drift, warn, checked

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--emit', action='store_true')
    a = ap.parse_args(argv)
    try: t = ground_truth()
    except Exception as e:
        print('无法读取代码真值:', e, file=sys.stderr); return 2
    drift, warn, checked = scan(t)
    if a.emit:
        lines = ['# 文档 ↔ 代码 对齐报告', '',
                 '> 由 `python scripts/check_doc_alignment.py --emit` 生成；`--json` 输出机器可读结果。',
                 '> 真值现场从代码与 `bench/api-contract.json` 读取，历史/过程文档只登记不判红。', '',
                 '## 现场真值', '', '| 指标 | 值 | 来源 |', '|---|---|---|']
        src = {'version':'tuan_cli/version.py','package':'pyproject.toml','providers':'provider_catalog.ALL_PROVIDERS',
               'models':'provider_catalog.MODEL_LISTS','subcommands':'cli.parser.build_parser()',
               'subcommands_total':'build_parser() 含嵌套','slash':'cmd_slash.SLASH_COMMAND_NAMES',
               'languages':'i18n.LANGUAGES','endpoints':'bench/api-contract.json web_api',
               'contract_faces':'api-contract.json faces','contract_items':'api-contract.json 条目合计',
               'cli_surface':'faces.cli_surface','tool_protocol':'faces.tool_protocol',
               'py_files':'tuan_cli/**/*.py','py_lines':'目录现场统计','test_files':'tests/test_*.py'}
        for k, v in t.items(): lines.append(f'| `{k}` | {v} | `{src.get(k,"")}` |')
        lines += ['', f'## 校验覆盖', '', f'- 文档性 MD：{len(docs())} 份（排除 `tuan_cli/resources/` 等数据文件）',
                  f'- 数量断言核对：{checked} 条', f'- 现行文档漂移：**{len(drift)}**',
                  f'- 历史/过程文档登记项：{len(warn)}（不判红，仅要求带时点声明）', '',
                  '## 现行文档漂移', '']
        if drift:
            lines += ['| 文件 | 行 | 类别 | 文档值 | 代码值 |','|---|---|---|---|---|']
            lines += [f'| `{d["file"]}` | {d["line"]} | {d["kind"]} | {d["claimed"]} | {d["actual"]} |' for d in drift]
        else: lines.append('全部一致。')
        out = '\n'.join(lines) + '\n'
        (ROOT / 'docs/DOC_ALIGNMENT.md').write_text(out, encoding='utf-8')
        print('已生成 docs/DOC_ALIGNMENT.md')
    if a.json:
        print(json.dumps({'truth': t, 'checked': checked, 'drift': drift, 'historical_notes': warn}, ensure_ascii=False, indent=2))
    else:
        print('现场真值:', json.dumps(t, ensure_ascii=False))
        print(f'核对 {checked} 条断言 | 现行漂移 {len(drift)} | 历史登记 {len(warn)}')
        for d in drift: print('  DRIFT', d['file'], 'L%d' % d['line'], d['kind'], d['claimed'], '->', d['actual'], '|', d['snippet'])
        for w in warn[:12]: print('  HIST ', w['file'], w['snippet'])
        if not drift: print('全部一致。')
    return 1 if drift else 0

if __name__ == '__main__': raise SystemExit(main())
