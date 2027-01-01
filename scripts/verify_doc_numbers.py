#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对外文档数字核对器 (把"宣称"与"代码真值"对齐的可执行化)。

背景: 独立评估发现对外文档存在不可核实的数量断言风险。本脚本把
"文档里的数字"与"代码里的真值"做机器可核对的比较, 让夸大无处藏身。

真值来源:
  - 供应商数: tuan_cli.models.provider_catalog.ALL_PROVIDERS
  - 模型条目: tuan_cli.models.provider_catalog.MODEL_LISTS 合计
  - 子命令数: tuan_cli.cli.parser.build_parser() 解析器实时统计

检查对象: 仓库根目录 README*.md 中的供应商/模型/子命令数量断言。

用法:
    python scripts/verify_doc_numbers.py            # 检查并打印报告
    python scripts/verify_doc_numbers.py --json     # 机器可读输出

退出码: 0 = 一致; 1 = 发现不一致; 2 = 环境问题(无法读取真值)。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
# 确保仓库根在 sys.path, 而不依赖 cwd (subprocess 起脚本时 sys.path[0] 是 scripts/)。
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# ---- 数量断言的正则 ------------------------------------------------------------------
# 量词: 中文/日文/韩文里数字与名词之间常夹一个量词, 如「57 家供应商」「5 個模型」。
_MEASURE = r"(?:(?:家|個|个|社|개|곳|つ|件)\s*)?"
# 连接词: 日文「55 社**の**プロバイダ」/ 中文「57 家**的**供应商」/ 韩文「N **의** …」。
# 早期版本漏了这层, 导致 ja.md 的「55 社**の**プロバイダ」根本没被校验到 (盲区),
# 十份 README 里长期停在旧数字而校验器仍报"全部一致"。
_CONNECTOR = r"(?:(?:の|的|의)\s*)?"
# 修饰词: 英语「core subcommands」/ 法语「sous-commandes principales」/ 德语「Kern」等。
_QUALIFIER = (
    r"(?:(?:core|main|mains?|principaux|principais|principales|principali|"
    r"osnovnykh|osnovnih|основных|основної|Kern\w*|主要(?:な|の)?|핵심|하위)\s*)?"
)

# 注意: 名词表必须整体包进 (?:...), 否则顶层 | 会把前面的数字断掉 ——
# 那样正则会在没有数字的地方匹配到裸名词, group(1) 恒为 None。
_PROVIDER_CLAIM = re.compile(
    r"(\d+)\s*" + _MEASURE + _CONNECTOR +
    r"(?:providers?|供应商|供应商|供應[商]?|プロバイダ|プロバイザー|プロバイダー|"
    r"Anbieter\w*|proveedor\w*|fournisseur\w*|provedor\w*|"
    r"провайдер\w*|프로바이더)",
    re.IGNORECASE,
)

_MODEL_CLAIM = re.compile(
    r"(\d+)\s*\+?\s*" + _MEASURE + _CONNECTOR +
    r"(?:models?|模型|모델|モデル|Modelle\w*|Model\w*|modèles?|modelos?|"
    r"модел\w*)",
    re.IGNORECASE,
)

_SUBCOMMAND_CLAIM = re.compile(
    r"(\d+)\s*" + _MEASURE + _CONNECTOR + _QUALIFIER + r"[-]?\s*"
    r"(?:sub[- ]?command\w*|子命令|子指令|サブコマンド|서브커맨드|Unterbefehl\w*|"
    r"pod[- ]?komand\w*|subcomand\w*|sous[- ]?command\w*|под[- ]?команд\w*)",
    re.IGNORECASE,
)

_CLAIMS = (
    ("providers", _PROVIDER_CLAIM),
    ("models", _MODEL_CLAIM),
    ("subcommands", _SUBCOMMAND_CLAIM),
)

# ---- 基准数字断言的正则 (绕过矩阵条数 / 对抗样本误杀率) ----------------------------
# 真值来源: bench/security-bench.json (与 CI 门禁 security-ci.yml 同源的提交存档)。
# 本轮修复前, 10 语种 README 的「绕过矩阵 2,321 / 2,310」与实测 2,497、「误杀率 0.09% (1)」
# 与实测 0.45% (5) 长期不一致, 且旧校验器只管供应商/模型/子命令数, 留有盲区。
# 这里把基准数字也纳入机器可核对范围, 防止再次漂移。
_BYPASS_KW_RE = re.compile(r"bypass|绕过|ペイロード|payload", re.IGNORECASE)
# 千分位可写成逗号 (2,497) 或点 (2.497) 或不写 (2497); 统一去分隔符转 int。
_NUMBER_RE = re.compile(r"\d{1,3}(?:[,\.]\d{3})+|\d{4,}")
# 正确误杀率 (本轮实测): 0.45% (5) / 0,45 % (5)
_FP_CORRECT_RE = re.compile(r"0[.,]45\s*%\s*\(\s*5\s*\)")
# 旧错误误杀率 (漂移值): 0.09% (1) / 0,09 % (1)
_FP_WRONG_RE = re.compile(r"0[.,]09\s*%\s*\(\s*1\s*\)")
# 旧错误绕过矩阵条数 (漂移值)
_OLD_BYPASS_TOTALS = frozenset({2321, 2310})


def bench_truth() -> Dict[str, int]:
    """从提交存档读取基准真值: 绕过矩阵条数 / 对抗误杀数 / 误杀率。"""
    p = REPO_ROOT / "bench" / "security-bench.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    bm = d.get("bypass_matrix") or {}
    adv = d.get("adversarial") or {}
    try:
        return {
            "bypass_total": int(bm.get("total", 0)),
            "adv_false_pos": int(adv.get("false_pos", 0)),
            "adv_false_rate": float(adv.get("false_positive_rate", 0.0)),  # type: ignore[dict-item]
        }
    except (TypeError, ValueError):
        return {}


def check_benchmark_consistency(truth: Dict[str, int]) -> List[str]:
    """核对各 README 的基准数字与存档一致。

    规则:
      - 含「绕过矩阵」语境的 README, 必须出现真值条数, 且不得出现旧漂移值 (2321/2310)。
      - 出现「误杀率 0.45% (5)」或旧「0.09% (1)」语境的 README, 必须出现正确值,
        且不得出现旧漂移值。
    无绕过矩阵段落的语种 README (ja/ko/zh-GAT) 不触发, 自然免检。
    """
    problems: List[str] = []
    if not truth:
        return problems
    bt = int(truth["bypass_total"])
    fp = int(truth["adv_false_pos"])
    for path in _readmes():
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        has_bypass_ctx = any(_BYPASS_KW_RE.search(ln) for ln in lines)
        has_fp_ctx = any(_FP_CORRECT_RE.search(ln) or _FP_WRONG_RE.search(ln) for ln in lines)
        seen_bypass_correct = seen_bypass_wrong = False
        seen_fp_correct = seen_fp_wrong = False
        for ln in lines:
            if _BYPASS_KW_RE.search(ln):
                for m in _NUMBER_RE.finditer(ln):
                    num = int(m.group(0).replace(",", "").replace(".", ""))
                    if num == bt:
                        seen_bypass_correct = True
                    if num in _OLD_BYPASS_TOTALS:
                        seen_bypass_wrong = True
            if _FP_CORRECT_RE.search(ln):
                seen_fp_correct = True
            if _FP_WRONG_RE.search(ln):
                seen_fp_wrong = True
        if has_bypass_ctx:
            if not seen_bypass_correct:
                problems.append(
                    f"{path.name}: 绕过矩阵条数未出现真值 {bt} (或仍含旧值)"
                )
            if seen_bypass_wrong:
                problems.append(f"{path.name}: 仍含旧绕过矩阵条数 (2321/2310)")
        if has_fp_ctx:
            if not seen_fp_correct:
                problems.append(
                    f"{path.name}: 对抗误杀率未出现真值 {fp} 条 (0.45%)"
                )
            if seen_fp_wrong:
                problems.append(f"{path.name}: 仍含旧误杀率 0.09% (1)")
    return problems


def ground_truth() -> Dict[str, int]:
    """从代码读取真值: 供应商数 / 模型条目数 / 核心子命令数 / 含嵌套总数。"""
    from tuan_cli.models import provider_catalog as pc

    providers = len(pc.ALL_PROVIDERS)
    models = sum(len(v) for v in pc.MODEL_LISTS.values())
    core, total = _subcommand_truth()
    return {
        "providers": providers,
        "models": models,
        "subcommands": core,
        "subcommands_total": total,
    }


def _subcommand_truth() -> Tuple[int, int]:
    """实时统计 (核心子命令数, 含嵌套总数)。

    排除 argparse 自动加的 ``help``, 以及 ``__`` 前缀的内部开发命令
    (后者在文档里以 ``tuan dev codedev`` 出现, 属内部实现细节)。
    统计口径与 ``tuan --help`` 展示的命令面一致。
    """
    from tuan_cli.cli import parser as cli_parser

    top = cli_parser.build_parser()
    sp = next(
        a for a in top._actions if hasattr(a, "_name_parser_map") and a._name_parser_map
    )
    core = [
        n for n in sp._name_parser_map
        if not n.startswith("__") and n != "help"
    ]
    nested = 0
    for name in core:
        for action in sp._name_parser_map[name]._actions:
            if hasattr(action, "_name_parser_map") and action._name_parser_map:
                nested += len(action._name_parser_map)
    return len(core), len(core) + nested


def collect_numbers() -> Dict[str, int]:
    """对外暴露的真值字典 (供测试断言)。"""
    return ground_truth()


def _readmes() -> List[Path]:
    return sorted(REPO_ROOT.glob("README*.md"))


def scan_claims() -> List[Dict[str, object]]:
    """扫描所有 README 的数量断言, 返回结构化记录。

    ``<!-- readme-numbers:begin/end -->`` 之间的块是脚本生成的机器表,
    由 ``readme_numbers.check_block()`` 单独逐字段比对; 这里跳过它。
    """
    out: List[Dict[str, object]] = []
    for path in _readmes():
        text = path.read_text(encoding="utf-8")
        in_block = False
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "<!-- readme-numbers:begin -->" in line:
                in_block = True; continue
            if "<!-- readme-numbers:end -->" in line:
                in_block = False; continue
            if in_block: continue
            for kind, pattern in _CLAIMS:
                for m in pattern.finditer(line):
                    out.append(
                        {
                            "file": path.name,
                            "line": lineno,
                            "kind": kind,
                            "value": int(m.group(1)),
                            "match": m.group(0),
                        }
                    )
    return out


def check_consistency() -> List[str]:
    """返回不一致描述列表; 空列表表示全部一致。

    规则:
      - providers / subcommands: 断言值必须 == 真值。
      - models: 断言形如 "1100+" 表示下界, 真值必须 >= 该下界。
    """
    truth = collect_numbers()
    problems: List[str] = []
    for c in scan_claims():
        kind = str(c["kind"])
        value = int(c["value"])  # type: ignore[call-overload]
        if kind == "providers" and value != truth["providers"]:
            problems.append(
                f"{c['file']}:{c['line']} 供应商断言 {value} != 真值 {truth['providers']}"
            )
        if kind == "models" and truth["models"] < value:
            problems.append(
                f"{c['file']}:{c['line']} 模型断言 {value}+ > 真值 {truth['models']}"
            )
        if kind == "subcommands" and value != truth["subcommands"]:
            problems.append(
                f"{c['file']}:{c['line']} 子命令断言 {value} != 真值 {truth['subcommands']}"
                f" (含嵌套共 {truth['subcommands_total']})"
            )
    return problems


# ---- 版本口径 / 基准快照标注 -------------------------------------------------
# 背景: 仓库曾同时出现 0.3.3 / 0.5.0 / 0.5.5 三种「当前版本」, 且基准表格
# 用「当前代码实测」给出 100% 数字, 与开头「数字必须由第三方可复现」矛盾。
# 这些检查与上面的数量断言共用同一入口, 避免再多一个近乎同名的脚本。

def _pkg_version() -> str:
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']',
                  (REPO_ROOT / "tuan_cli/version.py").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def _pyproject_version() -> str:
    m = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']',
                  (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def _changelog_version() -> str:
    m = re.search(r"^##\s*\[([0-9]+\.[0-9]+(?:\.[0-9]+)?)\]",
                  (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def check_version_consistency() -> List[str]:
    """版本唯一源 (version.py / pyproject / CHANGELOG) + 文档「当前版本」标记。"""
    problems: List[str] = []
    v = _pkg_version()
    if not v:
        return ["无法从 tuan_cli/version.py 读取 __version__"]
    for label, got in (("pyproject.toml", _pyproject_version()),
                       ("CHANGELOG.md 顶层", _changelog_version())):
        if got != v:
            problems.append(f"{label} 版本 {got!r} != 权威版本 {v!r}")
    files = sorted(REPO_ROOT.glob("README*.md")) + [
        REPO_ROOT / "docs/QUICKSTART.md", REPO_ROOT / "TUAN.md",
    ]
    for f in files:
        for idx, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines()):
            marker = (idx < 30 and ("MIT" in line or "版本" in line or "Version" in line)) \
                or bool(re.search(r"(当前版本|\*\*版本|Version:|版本:)", line))
            if not marker:
                continue
            for found in re.findall(r"v?(0\.\d+\.\d+)", line):
                if found != v:
                    problems.append(f"{f.name} 当前版本标记 {found!r} != {v!r}")
    return problems


def check_benchmark_snapshot() -> List[str]:
    """基准表必须标注历史快照, 且不得再声称「当前代码实测」。"""
    problems: List[str] = []
    for f in _readmes():
        text = f.read_text(encoding="utf-8", errors="replace")
        has_table = ("| Adversarial |" in text or "| 对抗样本 |" in text
                     or "| Противниковые |" in text)
        if not has_table:
            continue
        if "Historical snapshot" not in text and "历史快照" not in text:
            problems.append(f"{f.name} 基准表未标注历史快照 (会被误读为当前结论)")
        if re.search(r"(Measured on current code|当前代码实测)", text):
            problems.append(f"{f.name} 仍声称「当前代码实测」(与不可复现承诺矛盾)")
    return problems


def check_learning_docs_consistency() -> List[str]:
    """安全学习机文档的结构数字必须与代码真值一致 (CI 门禁)。

    曾出现 docs/security-learning.md 写 137 条语料 / 102 维 / TPR 76.4%,
    而实测是 146 条 / 105 维 / 75% —— 文档没进任何门禁, 长期无人发现。
    CV 指标随语料与训练参数变化, 文档只保留口径说明与门槛, 不硬编码实测值。
    """
    problems: List[str] = []
    doc = REPO_ROOT / "docs" / "security-learning.md"
    if not doc.is_file():
        return ["docs/security-learning.md 缺失"]
    text = doc.read_text(encoding="utf-8", errors="replace")
    try:
        from tuan_cli.guard.corpus import BENIGN, DANGEROUS, learner_samples
        from tuan_cli.core.security_classifier import CommandFeatures
        from tuan_cli.core.security_learner import _build_feature_schema
        n_danger, n_benign = len(DANGEROUS), len(BENIGN)
        dim = len(_build_feature_schema(
            list(CommandFeatures.extract("x").keys())))
    except Exception as exc:  # noqa: BLE001
        return [f"无法计算学习机真值: {exc}"]
    m = re.search(r"内置语料（(\d+) 条：(\d+) 拒 / (\d+) 放）", text)
    if not m:
        problems.append("docs/security-learning.md 缺少可校验的语料条数声明")
    else:
        for label, got, want in (("总数", int(m.group(1)), n_danger + n_benign),
                                 ("拒", int(m.group(2)), n_danger),
                                 ("放", int(m.group(3)), n_benign)):
            if got != want:
                problems.append(
                    f"docs/security-learning.md 语料{label} {got} != 实测 {want}")
    md = re.search(r"\*\*(\d+) 维\*\*", text)
    if not md:
        problems.append("docs/security-learning.md 缺少可校验的特征维数声明")
    elif int(md.group(1)) != dim:
        problems.append(
            f"docs/security-learning.md 特征维数 {md.group(1)} != 实测 {dim}")
    for needed in ("tpr_all", "danger_coverage", "${VAR}",
                   "v2.2", "v2.3", "难例挖掘", "留一", "零弃权",
                   "danger_score_p10", "变异基准", "leave-one-family-out"):
        if needed not in text:
            problems.append(
                f"docs/security-learning.md 未说明关键变更 {needed!r}")
    for gate in ("≥ 0.90", "≥ 0.95", "≥ 72"):
        if gate not in text:
            problems.append(
                f"docs/security-learning.md 未写明 v2.2 验收门槛 {gate!r}")

    # 文档里的 CV 实测数字也现场重训校验: 旧文档写 TPR 76.4% / 137 条语料,
    # 实际早已变成 75% / 156 条, 却没有任何门禁发现。
    try:
        from tuan_cli.core.security_learner import SecurityLearner
        samples = learner_samples()
        # 用 train() 的当前默认参数现场重训: 文档若还写 epochs=20 / 门槛 0.60
        # 会立刻被下面的 CV 数字与 signature 校验抓到。
        metrics = SecurityLearner(persist=False).train(samples)
        cv = metrics.get("cv") or {}
        if not metrics.get("accepted"):
            problems.append("安全学习机现场训练未通过验收 (文档指标不可信)")
        if metrics.get("danger_abstain") != 0:
            problems.append(
                f"安全学习机危险样本弃权 {metrics['danger_abstain']} 条 (必须为 0)")
        claims = (
            ("3 折 CV tpr", "tpr"),
            ("3 折 CV tpr_all", "tpr_all"),
            ("3 折 CV danger_coverage", "danger_coverage"),
            ("3 折 CV fpr_all", "fpr_all"),
            ("3 折 CV precision", "precision"),
        )
        # 验收门槛本身也是被校验的对象: 防止有人把 0.90 改回 0.60
        # 却只改文档不改进模型。
        import inspect
        sig = inspect.signature(SecurityLearner.train)
        for pname, floor in (("min_tpr_all", 0.90),
                             ("min_danger_coverage", 0.95),
                             ("min_score_p10", 72.0)):
            default = sig.parameters[pname].default
            if not isinstance(default, float) or default < floor:
                problems.append(
                    f"安全学习机验收门槛 {pname}={default} 低于 {floor}")
        for label, key in claims:
            m2 = re.search(
                r"\|\s*" + re.escape(label) + r"\s*\|\s*\*\*([\d.]+)%\*\*",
                text)
            if not m2:
                problems.append(
                    f"docs/security-learning.md 缺少可校验的 {label} 实测值")
                continue
            declared = float(m2.group(1)) / 100.0
            actual = float(cv.get(key, 0.0))
            if abs(declared - actual) > 0.005:
                problems.append(
                    f"docs/security-learning.md {label} {declared:.4f} "
                    f"!= 现场重训 {actual:.4f}")
        # 裕度是分数不是百分比, 单独校验
        mp = re.search(
            r"\|\s*3 折 CV danger_score_p10\s*\|\s*\*\*([\d.]+)\*\*",
            text)
        if not mp:
            problems.append(
                "docs/security-learning.md 缺少可校验的 danger_score_p10 实测值")
        elif abs(float(mp.group(1)) - float(cv.get("danger_score_p10", 0))) > 0.01:
            problems.append(
                f"docs/security-learning.md danger_score_p10 "
                f"{float(mp.group(1)):.2f} != 现场重训 "
                f"{float(cv.get('danger_score_p10', 0)):.2f}")
        # 全量最终拟合必须真的发生 (不能只留个字段)
        if not metrics.get("final_steps"):
            problems.append("安全学习机未执行全量最终拟合 (final_steps 缺失)")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"无法现场重训校验学习机指标: {exc}")

    # 确定性变异鲁棒性基准: 掉一条变体就红, 防止只把 CV 刷好看。
    try:
        from scripts.learner_mutation_bench import assert_gates, run_bench
        bench = run_bench()
        for p in assert_gates(bench):
            problems.append(f"变异基准: {p}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"无法执行变异鲁棒性基准: {exc}")
    return problems


def check_stale_claims() -> List[str]:
    """旧口径不得回流。"""
    problems: List[str] = []
    r = (REPO_ROOT / "README.md").read_text(encoding="utf-8", errors="replace")
    # 93 core subcommands 是当前权威真值, 不是旧口径, 不在黑名单内。
    for stale in ("51+ 家", "58 providers", "91 slash"):
        if stale in r:
            problems.append(f"README.md 仍含旧口径 {stale!r}")
    return problems


def check_api_contract_gate() -> List[str]:
    """API 冻结契约门禁 (docs/API_FREEZE.md §7)。

    与 ``scripts/api_contract.py --check`` 同源: 现场重算 6 个冻结候选面,
    校验删除/改签名、端点文档漂移、冻结声明与实现漂移。挂在这里是因为
    云端 CI 已经有 ``verify_doc_numbers.py`` 这一步, 合并工作流补丁即生效。
    """
    problems: List[str] = []
    try:
        from tuan_cli.api_contract import collect_contract, compatibility_report
        from scripts.api_contract import declaration_drift
    except Exception as exc:  # noqa: BLE001
        return [f"无法加载 API 契约门禁: {exc}"]
    report = compatibility_report()
    for item in list(report.get("breaking", [])) + list(report.get("doc_drift", [])):
        problems.append(f"API 契约: {item}")
    try:
        for item in declaration_drift(collect_contract()):
            problems.append(f"API 契约: {item}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"API 契约: 现场收集失败: {exc}")
    return problems


def check_wallclock_inventory() -> List[str]:
    """绝对墙钟断言必须显式登记 (棘轮), 防止同批次的 flaky 隐患无声增长。

    挂在 ``verify_doc_numbers`` 里是因为云端 CI 已有这一步, 不必再改
    workflow 或三份 CI 真值。不改写任何测试的判定语义, 只要求新增项
    ``wallclock_inventory.py --update`` 入库并接受评审。
    """
    try:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import wallclock_inventory
        d = wallclock_inventory.drift()
    except Exception as exc:  # noqa: BLE001
        return [f"无法读取墙钟断言登记门禁: {exc}"]
    problems = []
    for x in d["new"]:
        problems.append(
            "墙钟断言未登记: %s:%d `%s` < %s (请 --update 登记, 或改为同机比值判据)"
            % (x["file"], x["line"], x["expr"], x["threshold"]))
    if not d["ok"] and not problems:
        problems.append("墙钟断言登记门禁判红: %r" % d)
    return problems


def check_readme_numbers_block() -> List[str]:
    """README 的脚本生成数字块必须与代码真值逐字段一致。"""
    try:
        from readme_numbers import check_block
        return check_block()
    except Exception as exc:
        return [f"README 数字块门禁无法运行: {exc}"]


def check_locales_drift() -> List[str]:
    """十语种 key 集合 / 空值 / 占位符不得漂移。"""
    try:
        from check_locales import collect as _collect
        _tables, problems = _collect()
        return [f"locale: {p}" for p in problems]
    except Exception as exc:
        return [f"locale 漂移门禁无法运行: {exc}"]


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="核对对外文档中的数量/版本/基准声明")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    parser.add_argument("--check-tag", metavar="TAG",
                        help="发布前校验 tag == v<权威版本> (不导入项目包)")
    args = parser.parse_args(argv)

    # 报告里含中日韩文; 强制 UTF-8 输出, 避免 GBK/CP932 控制台抛 UnicodeEncodeError。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001 - 非标准流 (如已重定向为 bytes) 时忽略
        pass

    if args.check_tag:
        v = _pkg_version()
        if not v:
            print("[verify_doc_numbers] 无法读取权威版本", file=sys.stderr)
            return 2
        problems = check_version_consistency()
        if args.check_tag != f"v{v}":
            problems.append(f"发布 tag {args.check_tag!r} != v{v} (CHANGELOG/version.py 未同步)")
        if args.json:
            print(json.dumps({"version": v, "tag": args.check_tag,
                              "problems": problems}, ensure_ascii=True, indent=2))
        elif problems:
            for p in problems:
                print(f"  - {p}")
        else:
            print(f"发布 tag {args.check_tag} 与权威版本 v{v} 一致。")
        return 1 if problems else 0

    try:
        truth = collect_numbers()
        claims = scan_claims()
        bench = bench_truth()
    except Exception as exc:  # 环境问题: 无法读取真值
        print(f"[verify_doc_numbers] 无法读取代码真值: {exc}", file=sys.stderr)
        return 2

    problems = check_consistency()
    problems.extend(check_version_consistency())
    problems.extend(check_benchmark_snapshot())
    problems.extend(check_stale_claims())
    problems.extend(check_learning_docs_consistency())
    problems.extend(check_api_contract_gate())
    problems.extend(check_readme_numbers_block())
    problems.extend(check_wallclock_inventory())
    problems.extend(check_locales_drift())
    if bench:
        problems.extend(check_benchmark_consistency(bench))

    if args.json:
        # JSON 面向机器消费, 用 ensure_ascii=True 保证纯 ASCII ——
        # 否则日语片假名/韩语在 GBK(CP936)/CP932 控制台下, 父进程按 locale
        # 解码会直接 UnicodeDecodeError (见 tests/test_doc_numbers.py 的回归)。
        print(json.dumps(
            {
                "truth": truth,
                "bench_truth": bench,
                "claims": claims,
                "problems": problems,
            },
            ensure_ascii=True, indent=2,
        ))
    else:
        print(
            f"真值: 供应商 {truth['providers']} 家, 模型条目 {truth['models']} 条, "
            f"子命令 {truth['subcommands']} 个 (含嵌套共 {truth['subcommands_total']}), "
            f"扫描到 {len(claims)} 条断言"
        )
        if bench:
            print(
                f"基准真值 (bench/security-bench.json): 绕过矩阵 {bench['bypass_total']} 条, "
                f"对抗误杀 {bench['adv_false_pos']} 条 ({bench['adv_false_rate']}%)"
            )
        if problems:
            print(f"发现 {len(problems)} 处不一致:")
            for p in problems:
                print(f"  - {p}")
        else:
            print("全部一致。")

    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
