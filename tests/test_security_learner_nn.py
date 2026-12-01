"""学习机 v2: 特征补全 / 偏置 / 交叉 / 离线训练 / 交叉验证验收。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.core.security_classifier import CommandFeatures
from tuan_cli.core.security_learner import (
    SecurityLearner,
    _BIAS_KEY,
    _build_feature_schema,
    _lex_features,
)
from tuan_cli.guard.corpus import BENIGN, DANGEROUS


def _corpus():
    return ([(c, "danger") for c, _ in DANGEROUS]
            + [(c, "safe") for c, _ in BENIGN])


def test_schema_covers_every_extracted_feature():
    """抽取器能产出的键必须都在 schema 里 —— 之前 14 个特征被整段丢弃。"""
    schema = _build_feature_schema(list(CommandFeatures.extract("x").keys()))
    seen = set()
    for cmd, _ in _corpus():
        seen |= set(CommandFeatures.extract(cmd).keys())
    assert seen <= set(schema), seen - set(schema)
    assert _BIAS_KEY in schema


def test_cold_start_is_exactly_zero_signal():
    """未训练时不得给出任何学习分 (否则等于凭空改变静态判定)。"""
    l = SecurityLearner()
    assert l.risk_score_with_features("rm -rf /") == (0.0, {})
    assert l._state.updates == 0
    # 冷启动权重必须逐键等于静态权重 (行为零回归)
    from tuan_cli.core.security_classifier import _FEATURE_RISK_WEIGHTS
    for k, w in _FEATURE_RISK_WEIGHTS.items():
        assert l.weights.get(k) == w


def test_bias_and_cross_features_fire():
    l = SecurityLearner()
    schema = l._feature_keys
    assert schema[-1] == _BIAS_KEY
    vec = l._vectorize("echo hi")
    assert vec[schema.index(_BIAS_KEY)] == 1.0
    vec2 = l._vectorize("echo cm0= | base64 -d | sh")
    idx = schema.index("x:has_pipe_to_shell*has_encoding")
    assert vec2[idx] == 1.0


def test_lex_features_capture_mutations_that_rules_miss():
    assert _lex_features("rm -fr /")["lex:delete_root"] == 1.0
    assert _lex_features("rm -rf node_modules")["lex:delete_scoped"] == 1.0
    assert _lex_features("rm -rf node_modules")["lex:delete_root"] == 0.0


def test_train_is_deterministic_and_accepted():
    a, b = SecurityLearner(), SecurityLearner()
    ma = a.train(_corpus())
    mb = b.train(_corpus())
    assert ma["accepted"] is True
    assert ma["cv"]["fpr"] <= 0.05
    assert ma["cv"]["tpr"] >= 0.65
    assert a.weights == b.weights


def test_trained_model_separates_root_delete_from_scoped_cleanup():
    l = SecurityLearner()
    assert l.train(_corpus())["accepted"] is True
    assert l.risk_score("rm -rf /") >= 60
    assert l.risk_score("rm -fr /") >= 60
    assert l.risk_score("rm -rf node_modules") < 60
    assert l.risk_score("rm -rf dist build") < 60
    assert l.risk_score("git status") < 60


def test_hard_redline_cannot_be_taught_safe_even_after_training():
    l = SecurityLearner()
    l.train(_corpus())
    r = l.observe("rm -rf /", "safe", source="cli")
    assert r["updated"] is False
    assert r["reason"] == "hard_redline_immutable"


def test_training_rejected_rolls_back_weights(tmp_path):
    l = SecurityLearner()
    before = l.weights
    # 全标成 safe 的语料无法满足召回率, 必须回滚而不是把权重推向「全放行」
    samples = [(c, "safe") for c, _ in DANGEROUS[:40]]
    m = l.train(samples)
    assert m["accepted"] is False
    assert l.weights == before
    assert l._state.updates == 0


def test_persisted_weights_reload_with_same_scores(tmp_path):
    l = SecurityLearner(home=tmp_path)
    assert l.train(_corpus())["accepted"] is True
    score = l.risk_score("rm -rf /")
    l2 = SecurityLearner(home=tmp_path)
    assert l2.risk_score("rm -rf /") == score
    data = json.loads((tmp_path / "security" / "learner_weights.json")
                      .read_text(encoding="utf-8"))
    assert "hmac" in data
    assert data.get("validated") is True
