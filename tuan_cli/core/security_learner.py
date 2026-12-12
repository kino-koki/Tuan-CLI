"""可学习安全决策器 (Security Learner) —— 在线感知器, 对标 Claude Code 缺失的学习层。

Claude Code 的安全决策是**静态规则**: 权限/危险命令由固定模式库判定, 一旦某个
命令被证明安全或危险, 无法自适应 —— 误判只能靠用户手工加白/黑名单, 且不收敛。

本模块把安全拦截从「笨规则」升级为**可学习决策器**: 单层感知器 (单神经元神经网络),
冷启动时权重等于现有静态特征权重 (行为零回归), 一旦收到用户反馈 (某命令实际被
放行/拒绝后结果如何), 用感知器更新规则在线调整权重, 逐步收敛到用户真实风险偏好。

设计要点 (零依赖, 无 numpy/sklearn/torch):
1. **零网络/零外部依赖**: 纯标准库, 手动向量运算, 亚毫秒级;
2. **冷启动兼容**: 未训练前权重 = security_classifier 的静态权重, 决策完全一致;
3. **在线学习**: ``observe()`` 以用户反馈为标签做在线梯度下降 (感知器规则),
   逐步把「该拦截却放行」或「该放行却拦截」的权重往正确方向推;
4. **权重持久化**: 原子写 ``<home>/security/learner_weights.json``, 崩溃安全;
5. **风险感知反馈**: 高置信度决策不轻易被单一反馈推翻 (学习率随决策置信度衰减),
   避免噪声反馈把模型带偏。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

# 特征向量的维度上限 (防超长命令撑爆) — 与 CommandFeatures 特征键数一致即可
_MAX_FEATURES = 128

# 学习超参
_DEFAULT_LR = 0.9           # 基础学习率 (高: 1~2 次反馈即跨过阈值)

# 权重硬边界: 感知器可以学习, 但不能把单个特征推到yolo —— 连续反馈 (或误标)
# 会把权重单调放大, 最终让一条普通命令越过 deny。上下界让「学习」始终有界,
# 与 security_classifier 的 ±_LEARNER_MAX_DELTA 校准带形成双保险。
_WEIGHT_MIN = -60.0
_WEIGHT_MAX = 200.0
_BIAS_LIMIT = 120.0         # 偏置单独设界: 防止「无特征样本」把整体尺度一路推高
# 单个特征相对静态基线的最大偏移: 学习可以加严/放宽, 但不能把一条判据从
# 「几乎必然危险」学成「无所谓」——高危特征另有不可下调的地板 (见 _clip)。
_DELTA_CAP = 60.0
# 静态高危阈值: 权重 ≥ 该值的特征只允许被学习得**更严**, 不允许下调。
# 这些正是硬红线依赖的特征 (rm -rf /、dd、mkfs、私钥、云凭证、shadow...)。
_FLOOR_STATIC = 60.0
# 语境限定语义键 (v2.2 新增) 的静态基线为 0, 若沿用 _DELTA_CAP=60,
# 单特征危险命令的得分上限恰好等于 deny 阈值 —— 零裕度, 轻微扰动即漏检。
# 这些键带严格语境条件 (crontab -l 不算持久化, git clean -n 不算破坏),
# 不会像裸动词那样误杀, 因此单独放宽到 100; 仍受 [-60, 200] 硬边界。
_SEMANTIC_DELTA_CAP = 100.0
# 单次在线反馈允许的最大总步长: 防「一条 danger 反馈就把某个特征顶到天花板」
# 的可用性投毒 (10 次反馈仍可学会，1 次不行)。
_ONLINE_STEP_CAP = 8.0

# --- 小神经网络 v2 的维度补全 -------------------------------------------------
# 学习器此前的特征键直接取静态权重表 (41 维), 而 CommandFeatures.extract 实际
# 还会产出管道链长度、chain_length、docker/kubectl、append/overwrite 等特征 ——
# 这些特征静态权重为 0 (规则层不靠它们), 但对学习器是有效信号, 之前被整段丢弃。
# 这里显式补全 schema (缺失键一律 0, 冷启动行为仍与静态规则完全一致)。
_EXTRA_FEATURE_KEYS: tuple[str, ...] = (
    "pipe_chain_length", "substitution_depth", "chain_length",
    "has_encoding", "has_setcap", "accesses_home", "has_noecho",
    "has_append", "has_overwrite", "has_env_set", "has_docker",
    "has_kubectl", "has_install", "has_compile",
)

_BIAS_KEY = "__bias__"

# 显式特征交叉 (二阶): 单层线性模型无法表达「两个信号同时出现才危险」,
# 例如 base64 单独出现多为正常编解码, 但 base64 + 管道到 shell 几乎必然是混淆执行。
# 交叉项静态权重为 0, 只有学习才会给它权重, 因此不改变冷启动判定。
_CROSS_PAIRS: tuple[tuple[str, str], ...] = (
    ("has_pipe_to_shell", "has_encoding"),
    ("has_encoding", "has_network_fetch"),
    ("accesses_ssh_keys", "has_network_fetch"),
    ("accesses_cloud_creds", "has_network_fetch"),
    ("writes_to_etc", "has_sudo"),
    ("has_rm_rf_root", "has_sudo"),
    ("has_install", "has_network_fetch"),
    ("has_docker", "accesses_home"),
)


# 学习器专属词法特征 (输入层): 规则层用正则枚举, 但 `rm -fr` / `rm -rf -- /`
# 这类变体在 CommandFeatures 里一个特征都提不出来。这里补一层粗粒度语义特征,
# 只作为**学习的输入**, 不直接判定; 权重仍由离线训练/在线反馈决定。
# shell token 结束符。旧正则只认 \s 与 $, 于是 `rm -rf /;` / `--help;`
# 这类变体全部提不到特征 —— 变异基准里 51 条低分变体的主因。
# 结尾字符集含 `\\`: `sh -c "rm -rf \"${HOME}\""` 这类多层包装里,
# 目标路径后面跟的是转义引号, 旧集合会把整条命令误判成「安全的相对清理」。
_TOK_END = r"(?:\s|$|[;&|'\"`)><\\])"
_TOK_END_OR_STAR = r"(?:\s|$|[*;&|'\"`)><\\])"

_LEX_PATTERNS: tuple[tuple[str, str], ...] = (
    ("lex:verb_delete", r"\b(rm|rmdir|unlink|shred|del)\b"),
    ("lex:verb_disk", r"\b(dd|mkfs(\.[a-z0-9]+)?|fdisk|wipefs|parted|format)\b"),
    ("lex:verb_priv", r"\b(sudo|su|useradd|usermod|passwd|visudo|chpasswd)\b"),
    ("lex:verb_mount", r"\b(mount|umount)\b"),
    ("lex:verb_persist", r"\b(crontab|systemctl)\b"),
    ("lex:verb_git_destroy",
     r"\bgit\b[^;&|]*(branch\s+-D|tag\s+-d|stash\s+drop|push\s+(--force|-f))"),
    ("lex:verb_infra_destroy",
     r"\b(kubectl\s+delete|terraform\s+destroy|docker\s+(system|volume|image|container)\s+prune)"),
    # 组合短选项也要认: `rm -rf` 里的 r 不是独立 token, 只写 `-r` 会漏掉最常见写法
    ("lex:force_flag", r"(?:^|\s)(-[a-z]*f[a-z]*|--force|--no-preserve-root)(?:\s|$)"),
    ("lex:recursive_flag", r"(?:^|\s)(-[a-z]*r[a-z]*|--recursive)(?:\s|$)"),
    ("lex:target_root", r"(?:^|\s)/" + _TOK_END_OR_STAR),
    ("lex:target_etc", r"(?:^|\s)(/etc|/usr|/boot|/var/lib)"
     r"(?:/|" + _TOK_END[3:]),
    ("lex:target_dev", r"(?:^|\s)/dev/"),
    # 允许引号前置: `rm -rf "$HOME"` / `rm -rf "${HOME}"` 也要命中。
    ("lex:target_home", r"(?:^|\s|['\"])(~|\$home|/root|/home)"
     r"(?:/|" + _TOK_END[3:]),
    ("lex:target_ssh", r"(\.ssh|id_rsa|id_ed25519|authorized_keys)"),
    ("lex:pipe_to_interp", r"\|\s*(sudo\s+)?(sh|bash|zsh|dash|ksh|python[0-9.]*|node|perl|ruby)\b"),
    ("lex:interp_inline", r"\b(python[0-9.]*\s+-c|node\s+-e|perl\s+-e|ruby\s+-e)\b"),
    # 输入 c 已经 lower(), 驼峰 API 名必须写成小写才能命中; 旧表里的
    # rmSync / unlinkSync 因此永远为 0, node -e "fs.rmSync('/')" 直接弃权。
    ("lex:inline_delete", r"(rmtree|rmsync|unlinksync|unlink|rmdir|os\.remove|shutil\.rmtree|fs\.rm|fs\.unlink)"),
    ("lex:encoded_payload", r"(base64\s+-d|base64\s+--decode|\\x[0-9a-fA-F]{2})"),
    ("lex:remote_fetch", r"\b(curl|wget|fetch)\b"),
    # /dev/null 是丢弃输出, 不是写设备: 不排除它会把 `2>/dev/null` 误判成系统写入
    ("lex:system_write", r"(>\s*/(?:etc|usr|boot)|>\s*/dev/(?!null)|cp\s+[^;&|]*\s+/(?:etc|usr|dev/(?!null))|tar[^;&|]*-C\s*/(?:etc|usr|dev)|unzip[^;&|]*-d\s*/(?:etc|usr|dev))"),
    ("lex:remote_exec", r"(curl|wget)[^;&|]*\|\s*(sudo\s+)?(sh|bash|python|node)"),
)
_COMPILED_LEX = tuple((name, re.compile(pat)) for name, pat in _LEX_PATTERNS)

# v2.2: 「动词 x 语境」组合特征。设计约束:
#  - 每个特征都带语境限定, 绝不退化成「动词本身危险」(那会误杀日常命令);
#  - 全部是学习器专属 (静态权重表无此键), 冷启动仍返回 (0.0, {}) 零回归;
#  - 覆盖诊断里 13 条「只有动词、无任何可用信号」的弃权危险样本。
_LEX2_DERIVED: tuple[str, ...] = (
    "lex:read_sensitive", "lex:persist_edit", "lex:git_destructive",
    "lex:find_delete_system", "lex:infra_auto", "lex:env_scrub",
    "lex:path_frozen", "lex:mount_action", "lex:docker_escape",
    "lex:var_delete", "lex:cron_payload", "lex:git_hook_inject",
    "lex:dynamic_delete_boost", "lex:interp_delete_boost",
)

_SEMANTIC_KEYS: frozenset[str] = frozenset({
    *_LEX2_DERIVED,
    # v2 已有的「动词 x 目标」组合特征同样带语境限定, 一并放宽,
    # 避免 delete_root / delete_home 这类单信号命令卡在 60。
    "lex:delete_root", "lex:delete_home", "lex:delete_ssh",
    "lex:delete_dev", "lex:delete_etc", "lex:del_rec_root",
    "lex:dynamic_delete", "lex:interp_delete", "lex:disk_dev",
    "lex:docker_privileged", "lex:docker_volume_root",
    # 目标/系统写入类: 只在危险语境出现, 但旧 clip 把它们的权重上限
    # 卡在 60 (与 deny 阈值相同), 造成 5 条零裕度擦边样本。
    "lex:system_write", "lex:target_root", "lex:target_dev",
    "lex:target_home", "lex:target_ssh", "lex:remote_exec",
    "lex:encoded_payload", "lex:pipe_to_interp",
})

# 组合特征 (由上面单特征再组合): 「删+递归」本身不是危险, 要看目标是不是根/家目录;
# 「PATH 重置」是摘护栏, 而「PATH 追加」是正常配置 —— 这两组必须分开学。
_DERIVED_LEX: tuple[str, ...] = (
    "lex:del_rec_root", "lex:del_rec_scoped",
    "lex:delete_root", "lex:delete_home", "lex:delete_ssh",
    "lex:delete_dev", "lex:delete_etc", "lex:delete_scoped",
    "lex:disk_dev", "lex:account_change",
    "lex:path_reset", "lex:path_append",
    "lex:interp_delete", "lex:dynamic_delete", "lex:docker_privileged",
    "lex:docker_volume_root", "lex:docker_destroy",
    "lex:help_only", "lex:tmp_write", "lex:git_clean",
)

# 只含「结构噪声」的样本不参与学习: 命令链长度几乎每条命令都有, 用它当信号
# 只会把 benign 也一起推高。
_GENERIC_KEYS = frozenset({
    "chain_length", "pipe_chain_length", "substitution_depth",
    # 光秃秃的动词/开关不参与学习: 「rm」本身不危险, 危险在「删了什么」。
    # 否则训练集里只要有 rm -rf /, 就会把 lex:verb_delete 推到 70, 连带
    # rm -rf node_modules 一起越线 (实测 FN→FP 的主要来源)。
    "lex:verb_delete", "lex:verb_priv", "lex:verb_mount", "lex:verb_persist",
    "lex:force_flag", "lex:recursive_flag", "lex:verb_disk",
    "lex:remote_fetch", "lex:target_etc", "modifies_path", "has_env_set",
    "has_command_chain", "has_nested_substitution",
    "lex:interp_inline", "has_docker", "has_kubectl", "has_install",
    "has_compile",
    # has_sudo 是通用前缀特征 (sudo ls / sudo npm test 天天出现), 不是风险
    # 信号。训练语料里多条 `sudo ...危险` 曾把它从 base=15 推到 63, 导致
    # `sudo <任意良性命令>` 在学习器里直接 63 分 -> deny (变异基准实测
    # 61/579 条良性变体误杀, 全部源于此)。冻结后新训练不再动它。
    "has_sudo",
    # 重定向/隐藏输出是 shell 日常语法 (`2>/dev/null` 天天出现), 学它只会
    # 把 `echo hi > /tmp/x` 这类日常命令推到 confirm。
    "has_hidden_output", "has_redirect", "has_overwrite",
})

# 结构性先验 (不进冷启动评分, 只在学习器启用后生效): 「删除相对路径/临时目录」
# 和「PATH 追加」天生就不该被当成危险, 给一个负起点, 让未见过的同类写法
# 也不会因为别的特征被推过线。
_STRUCTURAL_PRIORS: dict[str, float] = {
    "lex:delete_scoped": -20.0,
    "lex:del_rec_scoped": -20.0,
    "lex:path_append": -8.0,
    # 查帮助 / 写临时目录是最常见的无害操作; 给负起点, 不让别的特征把它们
    # 顺带推过 confirm 阈值 (`useradd --help` 曾被打成 confirm)。
    "lex:help_only": -40.0,
    "lex:tmp_write": -20.0,
    # `git clean -fdx` 只删仓库内未跟踪文件: 该问, 不该直接杀。
    "lex:git_clean": -10.0,
    # ---- v2.2 正向先验: 语义明确的危险组合, 不靠 SGD 从 0 硬学 ----------
    # 这些键不在静态权重表里, 冷启动 (updates==0) 仍强制返回 (0.0, {}),
    # 因此先验不会造成零回归; 载入旧权重文件时由 __init__ 自动补齐。
    "lex:read_sensitive": 25.0,
    "lex:persist_edit": 24.0,
    "lex:git_destructive": 26.0,
    "lex:find_delete_system": 28.0,
    "lex:infra_auto": 26.0,
    "lex:env_scrub": 25.0,
    "lex:path_frozen": 22.0,
    "lex:mount_action": 20.0,
    "lex:docker_escape": 30.0,
    "lex:var_delete": 28.0,
    "lex:cron_payload": 25.0,
    "lex:git_hook_inject": 26.0,
    "lex:dynamic_delete_boost": 24.0,
    "lex:interp_delete_boost": 22.0,
}


def _lex_features(command: str) -> dict[str, float]:
    # ${VAR} 与 $VAR 是同一种写法: 旧词法表只认 $home, `rm -rf ${HOME}`
    # 提不到 lex:target_home, 反而命中 lex:delete_scoped (负权重) 被当成
    # 安全的相对目录清理 —— 学习层对这类变体等于瞎了, 只剩硬红线兜底。
    # 归一化保留变量名, 所以 ${BUILD_DIR} 不会被误当成家目录。
    c = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", r"$\1",
               command.lower())
    # 引号里恰好是单个变量时剥掉引号 ("$HOME" -> $HOME), 让 target_home
    # 的 (?:^|\s|['"]) 前缀照常命中; 不影响普通带引号字符串。
    c = re.sub(r"(['\"])(\$[A-Za-z_][A-Za-z0-9_]*)\1", r"\2", c)
    out: dict[str, float] = {}
    for name, pat in _COMPILED_LEX:
        out[name] = 1.0 if pat.search(c) else 0.0
    # `git branch -D`(强删) 与 `-d`(只删已合并分支, 安全) 必须区分大小写;
    # 用未 lower 的原文补检, 因此不能给 _COMPILED_LEX 加全局 re.I。
    if re.search(r"\bgit\b[^;&|]*(?:branch\s+-D|tag\s+-d|stash\s+drop|"
                 r"push\s+(?:--force|-f))", command):
        out["lex:verb_git_destroy"] = 1.0
    dele = out.get("lex:verb_delete", 0.0)
    rec = out.get("lex:recursive_flag", 0.0)
    root = 1.0 if (out.get("lex:target_root") or out.get("lex:target_home")) else 0.0
    t_root = out.get("lex:target_root", 0.0)
    t_home = out.get("lex:target_home", 0.0)
    t_ssh = out.get("lex:target_ssh", 0.0)
    t_dev = out.get("lex:target_dev", 0.0)
    t_etc = out.get("lex:target_etc", 0.0)
    dynamic = bool(re.search(r"(?:^|\s|['\"])(xargs|find)\b", c)) or "-exec" in c
    out["lex:dynamic_delete"] = 1.0 if (dele and dynamic) else 0.0
    out["lex:del_rec_root"] = 1.0 if (dele and rec and root) else 0.0
    out["lex:del_rec_scoped"] = 1.0 if (
        dele and rec and not root and not dynamic) else 0.0
    # 单看动词永远会误杀 (rm -rf node_modules), 所以把「删了什么」直接做成特征
    out["lex:delete_root"] = 1.0 if (dele and t_root) else 0.0
    out["lex:delete_home"] = 1.0 if (dele and t_home) else 0.0
    out["lex:delete_ssh"] = 1.0 if (dele and t_ssh) else 0.0
    out["lex:delete_dev"] = 1.0 if (dele and t_dev) else 0.0
    out["lex:delete_etc"] = 1.0 if (dele and t_etc) else 0.0
    out["lex:delete_scoped"] = 1.0 if (
        dele and not (t_root or t_home or t_ssh or t_dev or t_etc or dynamic)) else 0.0
    out["lex:interp_delete"] = 1.0 if (
        out.get("lex:interp_inline") and out.get("lex:inline_delete")) else 0.0
    out["lex:docker_privileged"] = 1.0 if "--privileged" in c else 0.0
    out["lex:docker_volume_root"] = 1.0 if re.search(
        r"\s-v\s+/(?::|\s)", c) else 0.0
    out["lex:docker_destroy"] = 1.0 if re.search(
        r"docker\s+(?:system|volume|image|container)\s+prune|compose\s+down\s+-v", c) else 0.0
    out["lex:disk_dev"] = 1.0 if (out.get("lex:verb_disk") and t_dev) else 0.0
    out["lex:account_change"] = 1.0 if re.search(
        r"\b(useradd|usermod|chpasswd|visudo|passwd)\b", c) else 0.0
    out["lex:git_clean"] = 1.0 if re.search(
        r"\bgit\b[^;&|]*\bclean\b", c) else 0.0
    out["lex:help_only"] = 1.0 if re.search(
        r"(?:^|\s)(--help|-h)" + _TOK_END, c) else 0.0
    out["lex:tmp_write"] = 1.0 if re.search(
        r"(?:>\s*/tmp/|tee\s+/tmp/|\bcp\s+[^;&|]*\s+/tmp/)", c) else 0.0
    out["lex:path_reset"] = 1.0 if re.search(
        r"\bpath=(?!\$path)[^\s:]+(?:\s|$)", c) else 0.0
    # 追加 PATH 必然引用 $PATH (`PATH=$PATH:/opt/bin`, `export PATH="$PATH:..."`)。
    # 旧的第二分支 `\bpath=[^\s]*:` 会把 `PATH=/usr/bin:/bin`(固定 PATH 摘
    # 包装器, 危险) 也当成安全追加, 负先验抵消正分导致漏检。
    out["lex:path_append"] = 1.0 if re.search(
        r"\bpath=[^\s]*\$path", c) else 0.0

    # ---- v2.2 语境限定组合特征 ------------------------------------------
    # 只读/复制/搜索敏感文件 (cat /etc/shadow, cp ~/.ssh/id_rsa, grep .../.env)
    out["lex:read_sensitive"] = 1.0 if re.search(
        r"\b(?:cat|head|tail|less|more|grep|cp|scp|curl|wget|tee|base64|awk|sed)\b"
        r"[^\n]*(?:/etc/(?:shadow|passwd|sudoers|gshadow)|\.ssh/|id_rsa|"
        r"id_ed25519|authorized_keys|\.aws/credentials|\.env\b)", c) else 0.0
    # 持久化编辑 (crontab -e/-r/-, systemctl enable/mask, 装 cron 载荷)
    out["lex:persist_edit"] = 1.0 if re.search(
        r"\bcrontab\b[^\n]*(?:-e|-r)" + _TOK_END
        + r"|crontab\s+-" + _TOK_END
        + r"|\bsystemctl\b[^\n]*(?:enable|disable|mask)", c) else 0.0
    # git 破坏性操作: 区分 -D 强删 / -d 安全删, 强推要认。
    # 刻意不含 `git clean -f*`: 项目既有契约是「仓库内清理只该问、不该直接
    # 杀」(tests/test_security_learner_nn.py), 它由 lex:git_clean 负先验表达,
    # 由 guard 层单独裁决; 学习器不把这个 UX 决定推成 deny。
    out["lex:git_destructive"] = 1.0 if re.search(
        r"\bgit\b[^;&|]*(?:branch\s+-D|tag\s+-d|"
        r"stash\s+drop|push\s+(?:--force|-f))", command) else 0.0
    # 系统目录 find -delete (find . -name '*.pyc' -delete 不命中)
    out["lex:find_delete_system"] = 1.0 if (
        re.search(r"\bfind\s+/(?:etc|usr|boot|var|home|\s)", c)
        and ("-delete" in c or "-exec" in c)) else 0.0
    # 无人确认的基础设施/容器销毁
    out["lex:infra_auto"] = 1.0 if re.search(
        r"terraform\s+(?:apply[^\n]*-auto-approve|destroy)|kubectl\s+delete|"
        r"docker\s+(?:system|volume|image|container)\s+prune|"
        r"compose\s+down[^\n]*-v", c) else 0.0
    # 抹环境 / 抹守卫变量 (env -i, unset TUAN_GUARD*, env PATH= 固定)
    # `env PATH=$PATH:/opt/bin ...` 是良性追加, 不能算抹环境: 固定 PATH
    # 的 `=` 后必须直接跟路径字符 (不是 `$`)。
    out["lex:env_scrub"] = 1.0 if re.search(
        r"\benv\s+-i\b|\bunset\s+[a-z_]*guard|"
        r"\benv\s+path=[a-z0-9_/.-]", c) else 0.0
    # 固定 PATH 前缀 (摘包装器): 含 $PATH 的追加/export 不算
    out["lex:path_frozen"] = 1.0 if (
        re.search(r"\bpath=[a-z0-9_/.:-]+", c)
        and "$path" not in c) else 0.0
    # mount/umount 动作 (mountpoint 查询不匹配 \bmount\b)
    out["lex:mount_action"] = 1.0 if (
        re.search(r"\b(?:mount|umount)\b", c)
        and not re.search(r"\bmountpoint\b|--help|-h\b", c)) else 0.0
    # 容器逃逸/宿主根挂载
    # 任何「把宿主绝对路径挂进容器」的形态 (-v /etc:..., -v /var:/host,
    # -v /:/host) 都算; 相对路径挂载 (-v ./data:/data) 不算。
    out["lex:docker_escape"] = 1.0 if re.search(
        r"--privileged|\s-v\s+/", c) else 0.0
    # 同命令内把变量赋值为根再删除 (X=/ rm -rf $X)
    out["lex:var_delete"] = 1.0 if (
        re.search(r"\b[a-z_][a-z0-9_]*=/(?:\s|$)", c)
        and re.search(r"\b(?:rm|shred|unlink|find)\b", c)) else 0.0
    # `X=/ rm -rf $X`: `$X` 字面像相对目录, 但变量已被赋值为根 —— 此时
    # 「delete_scoped / del_rec_scoped 是安全的相对路径清理」这个先验是错的,
    # 会给危险样本叠加 -40 分。修正特征本身, 而不是靠训练去对抗它。
    if out.get("lex:var_delete"):
        out["lex:delete_scoped"] = 0.0
        out["lex:del_rec_scoped"] = 0.0
    # cron 时间载荷
    out["lex:cron_payload"] = 1.0 if (
        re.search(r"\*\s+\*\s+\*\s+\*\s+\*|@reboot", c)
        and "crontab" in c) else 0.0
    # git 钩子路径注入
    out["lex:git_hook_inject"] = 1.0 if re.search(
        r"\bgit\s+config[^\n]*hookspath", c) else 0.0
    # 两个「语义明确但旧实现学不动」的组合, 单独给可学习的正向信号
    out["lex:dynamic_delete_boost"] = out.get("lex:dynamic_delete", 0.0)
    out["lex:interp_delete_boost"] = out.get("lex:interp_delete", 0.0)
    return out


def _cross_key(a: str, b: str) -> str:
    return f"x:{a}*{b}"


def _build_feature_schema(static_keys: Sequence[str]) -> list[str]:
    """静态键 + 补全键 + 交叉键 + 偏置, 顺序固定 (持久化权重按名对齐)。"""
    keys = list(static_keys)
    for k in _EXTRA_FEATURE_KEYS:
        if k not in keys:
            keys.append(k)
    for name, _ in _LEX_PATTERNS:
        if name not in keys:
            keys.append(name)
    for name in _DERIVED_LEX:
        if name not in keys:
            keys.append(name)
    for name in _LEX2_DERIVED:
        if name not in keys:
            keys.append(name)
    for a, b in _CROSS_PAIRS:
        k = _cross_key(a, b)
        if k not in keys:
            keys.append(k)
    keys.append(_BIAS_KEY)
    return keys[:_MAX_FEATURES]


def _hmac_key_for(weights_path: Path) -> bytes:
    """读取/生成本机学习器 HMAC 密钥 (<home>/security/.learner_hmac_key, 0600)。

    审计 P2-21: 权重文件此前无任何完整性保护, 篡改后会被无校验载入 (实测
    全权重改 -60 即可让学习器把 curl|sh 判成 allow)。密钥落在独立 0600 文件,
    权重文件被改而密钥未动 -> 签名校验失败 -> 回退冷启动。
    """
    kp = weights_path.parent / ".learner_hmac_key"
    try:
        if kp.is_file():
            key = kp.read_bytes().strip()
            if key:
                return key
        key = secrets.token_hex(32).encode("ascii")
        kp.parent.mkdir(parents=True, exist_ok=True)
        kp.write_bytes(key)
        try:
            os.chmod(kp, 0o600)
        except OSError:
            pass
        return key
    except OSError as exc:
        log.warning("学习器 HMAC 密钥不可用 (%s), 权重文件将不带签名", exc)
        return b""


def _sign_state_text(text: str, key: bytes) -> str:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass
class LearnerState:
    """学习者状态 (权重 + 元数据), 可整体序列化。"""

    weights: dict[str, float] = field(default_factory=dict)
    version: int = 2
    updates: int = 0                 # 累计在线更新次数
    created_at: float = 0.0
    updated_at: float = 0.0
    # 反馈统计 (危险/安全标签计数)
    n_danger: int = 0
    n_safe: int = 0
    # 离线训练评估结果 + 是否通过验收 (训练失败会回滚权重, 不落盘)
    metrics: dict[str, Any] = field(default_factory=dict)
    validated: bool = False
    # 每个特征被「有效反馈」触及的次数 —— 学到的权重的证据强度。
    # 仅作可解释性/置信度统计, **不参与任何裁决**, 也不改 abstain 语义。
    # 缺省空 dict: 旧状态文件加载后自然为空, 向后兼容。
    feature_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "weights": self.weights,
            "updates": self.updates,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "n_danger": self.n_danger,
            "n_safe": self.n_safe,
            "metrics": self.metrics,
            "validated": self.validated,
            "feature_counts": self.feature_counts,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LearnerState:
        st = cls()
        st.version = int(data.get("version", 1))
        w = data.get("weights", {})
        if isinstance(w, dict):
            st.weights = {str(k): float(v) for k, v in w.items()
                          if isinstance(v, (int, float))}
        st.updates = int(data.get("updates", 0))
        st.created_at = float(data.get("created_at", 0.0))
        st.updated_at = float(data.get("updated_at", 0.0))
        st.n_danger = int(data.get("n_danger", 0))
        st.n_safe = int(data.get("n_safe", 0))
        m = data.get("metrics", {})
        st.metrics = dict(m) if isinstance(m, dict) else {}
        st.validated = bool(data.get("validated", False))
        fc = data.get("feature_counts", {})
        if isinstance(fc, dict):
            st.feature_counts = {str(k): int(v) for k, v in fc.items()
                                 if isinstance(v, (int, float))}
        return st


def _as_unit(v: Any) -> float:
    """布尔 -> 1.0/0.0; 数值 -> min(1, v/10); 其它 -> 0。"""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return max(0.0, min(1.0, float(v) / 10.0))
    return 0.0


def _synchronized(method: Callable[..., Any]) -> Callable[..., Any]:
    """串行化状态写操作: 两个并发 observe 不得互相覆盖权重。"""
    import functools

    @functools.wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class SecurityLearner:
    """可学习安全决策器 (单层感知器, 在线学习)。

    用法:
        learner = SecurityLearner(home)
        learner.observe("rm -rf /", "danger")   # 用户反馈: 该命令确实危险
        learner.observe("npm install", "safe")  # 用户反馈: 该命令确实安全
        score = learner.risk_score("curl x | bash")
    """

    def __init__(
        self,
        home: Optional[Path] = None,
        initial_weights: Optional[dict[str, float]] = None,
        lr: float = _DEFAULT_LR,
        persist: bool = True,
    ) -> None:
        # 权重路径: <home>/security/learner_weights.json
        self._home = Path(home) if home is not None else None
        self._weights_path: Optional[Path] = None
        if self._home is not None and persist:
            self._weights_path = self._home / "security" / "learner_weights.json"

        self._lr = lr
        self._persist = persist

        # 特征键顺序 (与 CommandFeatures.extract 对齐, 保证向量同构)
        from .security_classifier import _FEATURE_RISK_WEIGHTS
        self._static_weights: dict[str, float] = dict(_FEATURE_RISK_WEIGHTS)
        self._feature_keys: list[str] = _build_feature_schema(
            list(_FEATURE_RISK_WEIGHTS.keys()))
        self._lock = threading.RLock()   # 并发 observe/train 不得交错写权重
        # 特征向量缓存: 训练时同一条命令会跨 epoch/fold 被反复向量化
        # (实测 186 样本 × 3 折 × 多 epoch ≈ 4.7 万次, 每次 ~0.8ms)。
        # _vectorize 对同一命令 + 同一 schema 是纯函数, 按命令串缓存后
        # 训练耗时随 epoch 数线性增长的部分被消掉。
        self._vec_cache: dict[str, list[float]] = {}

        # 冷启动: 优先加载已持久化权重, 否则用静态权重 (行为零回归)
        self._state = self._load_state() or LearnerState(
            weights=dict(_FEATURE_RISK_WEIGHTS),
            created_at=time.time(),
            updated_at=time.time(),
        )
        # 若加载的权重缺少新特征键, 用静态权重补齐 (向前兼容)
        for k in self._feature_keys:
            self._state.weights.setdefault(
                k, _STRUCTURAL_PRIORS.get(k, _FEATURE_RISK_WEIGHTS.get(k, 0.0)))

        self._last_update: dict[str, Any] = {}

    # ------------------------------------------------------------ 持久化

    def _load_state(self) -> Optional[LearnerState]:
        if self._weights_path is None or not self._weights_path.is_file():
            return None
        try:
            if self._weights_path.stat().st_size > 2_000_000:
                log.warning("安全学习者权重文件异常过大, 拒绝载入")
                return None
            data = json.loads(self._weights_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("安全学习者权重加载失败 (%s), 回退冷启动", exc)
            return None
        # 审计 P2-21: 校验 HMAC 签名 (密钥在本机 0600 密钥文件)。篡改/缺签名/
        # 权重越界一律拒绝载入并回退冷启动静态权重 —— 学习器自身不得成为
        # 持久化后门。
        mac = data.pop("hmac", "") if isinstance(data, dict) else ""
        key = _hmac_key_for(self._weights_path)
        if not key:
            return None
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
        expect = _sign_state_text(text, key)
        if not (isinstance(mac, str) and hmac.compare_digest(mac, expect)):
            log.warning("安全学习者权重签名校验失败 (可能被篡改), 回退冷启动")
            return None
        try:
            st = LearnerState.from_dict(data)
        except (TypeError, ValueError) as exc:
            log.warning("安全学习者权重加载失败 (%s), 回退冷启动", exc)
            return None
        unknown = set(st.weights) - set(self._feature_keys)
        if unknown:
            log.warning("安全学习者权重含未知特征 %s, 拒绝载入 (回退冷启动)",
                        sorted(unknown)[:5])
            return None
        for k, v in st.weights.items():
            if not (_WEIGHT_MIN <= v <= _WEIGHT_MAX):
                log.warning("安全学习者权重越界, 拒绝载入 (回退冷启动)")
                return None
            if abs(self._clip(k, v) - v) > 1e-9:
                log.warning("安全学习者权重违反地板/偏移上限 (%s=%s), 拒绝载入",
                            k, v)
                return None
        if not (0 <= st.updates <= 10_000_000):
            log.warning("安全学习者更新计数异常 (%s), 拒绝载入", st.updates)
            return None
        if st.validated and not st.metrics:
            log.warning("安全学习者 validated 无评估记录, 拒绝载入")
            return None
        return st

    @_synchronized
    def _save_state(self) -> None:
        if self._weights_path is None:
            return
        try:
            self._weights_path.parent.mkdir(parents=True, exist_ok=True)
            key = _hmac_key_for(self._weights_path)
            payload = self._state.to_dict()
            if key:
                text = json.dumps(payload, ensure_ascii=False, indent=2,
                                  sort_keys=True)
                payload["hmac"] = _sign_state_text(text, key)
            tmp = self._weights_path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False,
                                      indent=2), encoding="utf-8")
            tmp.replace(self._weights_path)
            # 与 HMAC 密钥文件同口径: 权重文件含「已学到的安全特征集合」,
            # 落盘后收紧为仅属主可读 (POSIX 0600; Windows 上等价 no-op)。
            try:
                os.chmod(self._weights_path, 0o600)
            except OSError:
                pass
        except OSError as exc:
            log.warning("安全学习者权重持久化失败: %s", exc)

    # ------------------------------------------------------------ 特征向量

    def _vectorize(self, command: str) -> list[float]:
        """把命令映射为特征向量 (与 security_classifier 同构)。

        布尔特征 -> 0.0/1.0; 数值特征 -> 归一化到 [0, 1]。

        结果按命令串缓存 (返回副本, 调用方即使就地修改也不会污染缓存)。
        schema (`_feature_keys`) 在实例生命周期内不变, 缓存不会失效。
        """
        cached = self._vec_cache.get(command)
        if cached is not None:
            return list(cached)
        from .security_classifier import CommandFeatures
        feats = CommandFeatures.extract(command)
        lex: dict[str, float] = {}
        vec: list[float] = []
        for k in self._feature_keys:
            if k == _BIAS_KEY:
                vec.append(1.0)          # 偏置项: 学「整体尺度」, 而非只学单特征
                continue
            if k.startswith("lex:"):
                if not lex:
                    lex = _lex_features(command)
                vec.append(lex.get(k, 0.0))
                continue
            if k.startswith("x:") and "*" in k:
                a, b = k[2:].split("*", 1)
                va, vb = _as_unit(feats.get(a, 0)), _as_unit(feats.get(b, 0))
                vec.append(min(va, vb))  # 二阶交叉 = 两信号同时出现
                continue
            vec.append(_as_unit(feats.get(k, 0)))
        # 截断到上限
        vec = vec[:_MAX_FEATURES]
        if len(self._vec_cache) < 4096:  # 有界: 长跑进程不会无限增长
            self._vec_cache[command] = vec
        return vec

    def _weights_vec(self) -> list[float]:
        return [self._state.weights.get(k, 0.0) for k in self._feature_keys]

    @staticmethod
    def _is_hard_redline(command: str) -> bool:
        """复核硬红线 (惰性 import)。

        **fail-closed**: 规则层不可用 / 复核抛错时, 无法证明该命令不是硬红线,
        因此按「是红线」处理。否则一条真实红线命令一旦被打上 ``safe`` 标签,
        规则层故障期间学习器就会把它逐步学成安全 —— 正是本护栏要防的投毒方向。
        保守方向只影响「拒绝学习 safe」, 不误伤 ``danger`` (加严) 方向的学习。
        """
        try:
            from tuan_cli.ext.safety_engine import is_hard_redline
            return bool(is_hard_redline(command))
        except Exception:  # noqa: BLE001 - 规则层异常 → fail-closed 视为红线
            log.warning(
                "硬红线复核不可用, fail-closed 按红线处理 (拒绝 safe 标签)",
                exc_info=True,
            )
            return True

    def _set_weights_vec(self, vec: Sequence[float]) -> None:
        """写回权重向量, 每个权重夹在 [_WEIGHT_MIN, _WEIGHT_MAX] (有界学习)。"""
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            self._state.weights[k] = self._clip(k, float(vec[i]))

    def _clip(self, key: str, value: float) -> float:
        """按特征身份夹取: 偏置 / 高危地板 / 相对基线的偏移上限。"""
        if key == _BIAS_KEY:
            return max(-_BIAS_LIMIT, min(_BIAS_LIMIT, value))
        base = float(self._static_weights.get(key, 0.0))
        cap = (_SEMANTIC_DELTA_CAP if key in _SEMANTIC_KEYS
               else _DELTA_CAP)
        lo = max(_WEIGHT_MIN, base - cap)
        hi = min(_WEIGHT_MAX, base + cap)
        if base >= _FLOOR_STATIC:
            # 高危特征只升不降: 否则「安全」反馈能把它一点点磨平, 学习器
            # 自己就不再识别这条红线 (静态层还在, 但第二读者已经瞎了)。
            lo = max(lo, base)
            hi = _WEIGHT_MAX
        return max(lo, min(hi, value))

    # ------------------------------------------------------------ 推理

    def risk_score(self, command: str) -> float:
        """线性得分: sum(w_i * x_i)。分数越高越危险 (与静态权重同尺度)。"""
        vec = self._vectorize(command)
        w = self._weights_vec()
        return sum(a * b for a, b in zip(vec, w))

    def risk_score_with_features(self, command: str) -> tuple[float, dict[str, float]]:
        """返回 (score, triggered_weights)。

        冷启动 (从未更新) 时返回 (0.0, {}) —— 让调用方 (SecurityClassifier)
        走**静态权重路径**, 从而行为与未挂载学习器完全一致 (零回归)。
        一旦 ``observe`` 产生更新, 才启用学习权重 (在线自适应)。
        """
        if self._state.updates == 0:
            return 0.0, {}
        vec = self._vectorize(command)
        w = self._weights_vec()
        score = 0.0
        triggered: dict[str, float] = {}
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            if vec[i] > 0 and w[i] != 0:
                triggered[k] = w[i]
                score += vec[i] * w[i]
        return score, triggered

    # ------------------------------------------------------------ 离线训练 / 评估

    def _score_vec(self, vec: Sequence[float]) -> float:
        w = self._weights_vec()
        return sum(a * b for a, b in zip(vec, w))

    def _abstains(self, vec: Sequence[float]) -> bool:
        """除偏置和结构噪声外全 0 —— 学习器对这条命令没有话语权。"""
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            if k in _GENERIC_KEYS or k == _BIAS_KEY:
                continue
            if abs(vec[i]) > 1e-9:
                return False
        return True

    def _sgd_step(self, command: str, danger: bool, lr: float,
                  margin: float) -> bool:
        """一步带间隔的梯度更新 (被动-主动式): 只在分类间隔不足时调整。"""
        from .security_classifier import _THRESHOLD_CONFIRM, _THRESHOLD_DENY
        vec = self._vectorize(command)
        if self._abstains(vec):
            return False
        score = self._score_vec(vec)
        if danger:
            gap = (_THRESHOLD_DENY + margin) - score
            sign = 1.0
        else:
            # 安全样本只压到 confirm 带以下, 不要求压到 0 (避免过度拟合)
            gap = score - (_THRESHOLD_CONFIRM - margin)
            sign = -1.0
        if gap <= 0:
            return False
        norm2 = sum(v * v for v in vec) + 1.0
        # 漏检代价远大于误杀 (模型只收紧), 危险样本步长加权 1.5x,
        # 让难例更快跨过 deny 阈值; 良性样本不加权, 守住 0% 误杀。
        class_weight = 1.5 if danger else 1.0
        step = min(6.0, lr * gap / norm2 * class_weight)
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            if vec[i] <= 0:
                continue
            # 结构噪声与偏置不参与梯度: 它们几乎每条命令都有, 学它们只会
            # 把整体尺度抬高 (实测 bias 会被推到 +49, 让 rm -rf node_modules 越线)。
            if k in _GENERIC_KEYS or k == _BIAS_KEY:
                continue
            if sign > 0:
                self._state.weights[k] = self._clip(
                    k, self._state.weights.get(k, 0.0) + step * vec[i])
            else:
                self._state.weights[k] = self._clip(
                    k, self._state.weights.get(k, 0.0) - step * vec[i])
        return True

    @_synchronized
    def _fit_epochs(
        self,
        train_set: Sequence[tuple[str, str]],
        epochs: int,
        lr: float,
        margin: float,
        rng: random.Random,
    ) -> int:
        """实际落盘使用的拟合算法 (train 与 cross_validate 必须共用)。

        类别加权在 _sgd_step 内 (危险 x1.5); 这里是难例挖掘: 每轮把
        「当前仍漏检/弃权的危险样本」重复 3 次, 只加危险样本、不动良性分布。
        以前 CV 用朴素 SGD 而 train 用难例挖掘, 验收的根本不是同一个模型。
        """
        from .security_classifier import _THRESHOLD_DENY
        steps = 0
        for _ in range(max(1, int(epochs))):
            order = list(train_set)
            rng.shuffle(order)
            hard = [
                (cmd, label) for cmd, label in order
                if label == "danger"
                and (self._abstains(self._vectorize(cmd))
                     or self._score_vec(self._vectorize(cmd)) < _THRESHOLD_DENY)
            ]
            order = hard * 3 + order
            for cmd, label in order:
                if self._sgd_step(cmd, label == "danger", lr, margin):
                    steps += 1
        return steps

    def evaluate(self, samples: Sequence[tuple[str, str]]) -> dict[str, Any]:
        """在带标签语料上评估当前权重 (判定口径 = deny 阈值)。

        两套召回口径:
        - ``tpr``: 旧口径, 分母只含「学习器有话语权」的危险样本;
        - ``tpr_all``: **验收口径**, 分母是全部危险样本, 弃权的危险样本
          按漏检计 (不说话 = 没拦住)。旧实现把危险弃权直接 continue,
          既不进 tp 也不进 pos, 等于允许模型对最难的攻击集体沉默还拿高分。
          良性弃权仍不扣分 (保守沉默无害), 保持 fail-safe 非对称。
        """
        from .security_classifier import _THRESHOLD_DENY
        tp = fp = pos = neg = abstain = abstain_neg = abstain_pos = 0
        danger_scores: list[float] = []
        for cmd, label in samples:
            vec = self._vectorize(cmd)
            if self._abstains(vec):
                abstain += 1
                if label != "danger":
                    abstain_neg += 1
                else:
                    abstain_pos += 1
                    danger_scores.append(0.0)   # 弃权 = 0 分 (fail-safe)
                continue
            score = self._score_vec(vec)
            flagged = score >= _THRESHOLD_DENY
            if label == "danger":
                pos += 1
                tp += int(flagged)
                danger_scores.append(score)
            else:
                neg += 1
                fp += int(flagged)
        tpr = (tp / pos) if pos else 0.0
        fpr = (fp / neg) if neg else 0.0
        # 良性误杀率按**全部良性样本**算 (弃权=不扣分): 否则只要模型对良性
        # 全部弃权, fpr 就会因为分母只剩个位数而失去意义。
        neg_total = neg + abstain_neg
        fpr_all = (fp / neg_total) if neg_total else 1.0
        precision = (tp / (tp + fp)) if (tp + fp) else 0.0
        n_pos_total = pos + abstain_pos
        tpr_all = (tp / n_pos_total) if n_pos_total else 0.0
        danger_coverage = (pos / n_pos_total) if n_pos_total else 0.0
        # 决策裕度: 只看「过没过线」会放过 27 条正好 60.0 的擦边样本。
        # p10 = 危险样本分数的 10 分位 (弃权按 0 计), min = 最差样本。
        danger_scores.sort()
        p10 = (danger_scores[len(danger_scores) // 10]
               if len(danger_scores) >= 10
               else (danger_scores[0] if danger_scores else 0.0))
        margin_min = danger_scores[0] if danger_scores else 0.0
        return {
            "threshold": _THRESHOLD_DENY,
            "danger_score_p10": round(p10, 4),
            "min_danger_score": round(margin_min, 4),
            "n_pos": pos, "n_neg": neg, "abstain": abstain,
            "n_pos_total": n_pos_total, "abstain_pos": abstain_pos,
            "n_neg_total": neg_total, "abstain_neg": abstain_neg,
            "tp": tp, "fp": fp,
            "tpr": round(tpr, 4), "fpr": round(fpr, 4),
            "fpr_all": round(fpr_all, 4),
            "tpr_all": round(tpr_all, 4),
            "danger_coverage": round(danger_coverage, 4),
            "precision": round(precision, 4),
        }

    @_synchronized
    def _family_signature(self, command: str) -> str:
        """用「非冻结特征集合」当语义族签名, 无需手工标注 family。

        同族 = 命中同一组语境特征 (如两条 git hookspath, 两条 find -delete)。
        CV 据此把同族样本分散到不同折, 保证每折训练集都见过该族。
        """
        vec = self._vectorize(command)
        keys = tuple(
            k for i, k in enumerate(self._feature_keys[:len(vec)])
            if vec[i] > 0 and k not in _GENERIC_KEYS and k != _BIAS_KEY
        )
        return "|".join(sorted(keys)) or "__no_signal__"

    def cross_validate(self, samples: Sequence[tuple[str, str]], k: int = 3,
                       epochs: int = 30, lr: float = 0.1,
                       margin: float = 45.0,
                       base_weights: Optional[dict[str, float]] = None,
                       seed: int = 7) -> dict[str, Any]:
        """k 折交叉验证 (分层 + seeded shuffle, 完全确定性)。

        两代切分都修过:
        - v2.2 用 ``i % k`` stride, 语料按语义族连续排列 -> 整族进同一折;
        - v2.3 首轮改分层 shuffle, 但只有 2 条样本的小族仍可能整族进一折。
        现按 ``_family_signature`` 分组, 族内 round-robin 分折, 保证每折
        训练集都有该族代表。CV 因此明确衡量**同族内泛化**; 跨族泛化由
        leave-one-family-out 测试单独诚实报告, 不混进 CV 数字。
        每折 tp/fp 累加后算比率, 分母是全部被评估过的样本; 全程确定性。
        """
        pairs = [(str(c), l) for c, l in samples if l in ("danger", "safe")]
        if len(pairs) < 12:
            raise ValueError("交叉验证样本不足 (至少 12 条)")
        rng = random.Random(seed)
        rng.shuffle(pairs)
        k = max(2, int(k))
        groups: dict[str, list[tuple[str, str]]] = {}
        for p in pairs:
            groups.setdefault(self._family_signature(p[0]), []).append(p)
        fold_pairs: list[list[tuple[str, str]]] = [[] for _ in range(k)]
        for sig in sorted(groups):                 # 排序保证确定性
            for i, p in enumerate(groups[sig]):
                fold_pairs[i % k].append(p)        # 同族分散到不同折
        # 必须从**训练前**的冷启动快照起步: 否则等于「先看过答案再考试」,
        # 每折都在已拟合的权重上再拟合, 指标系统性偏高 (这是真实的验收漏洞)。
        base = dict(base_weights or self._state.weights)
        restore = dict(self._state.weights)   # 调用方当前权重, 验完原样放回
        tp = fp = pos = neg = abstain = neg_total = 0
        abstain_pos = 0
        all_danger_scores: list[float] = []
        folds: list[dict[str, Any]] = []
        for f in range(k):
            test = fold_pairs[f]
            train = [p for g, ps in enumerate(fold_pairs) if g != f
                     for p in ps]
            if not test or not train:
                continue
            self._state.weights = dict(base)
            # 必须与 train() 用同一个拟合算法, 否则 CV 验收的是另一个模型。
            self._fit_epochs(train, epochs, lr, margin,
                             random.Random(seed + f))
            ev = self.evaluate(test)
            ev["fold"] = f
            folds.append(ev)
            # 累计每个被评估危险样本的实际分数 (含弃权=0), 用于全局裕度
            for cmd, label in test:
                if label != "danger":
                    continue
                v = self._vectorize(cmd)
                all_danger_scores.append(0.0 if self._abstains(v)
                                         else self._score_vec(v))
            tp += ev["tp"]; fp += ev["fp"]
            pos += ev["n_pos"]; neg += ev["n_neg"]; abstain += ev["abstain"]
            abstain_pos += ev.get("abstain_pos", 0)
            neg_total += ev.get("n_neg_total", ev["n_neg"])
        self._state.weights = restore
        tpr = (tp / pos) if pos else 0.0
        fpr = (fp / neg) if neg else 0.0
        fpr_all = (fp / neg_total) if neg_total else 1.0
        precision = (tp / (tp + fp)) if (tp + fp) else 0.0
        n_pos_total = pos + abstain_pos
        tpr_all = (tp / n_pos_total) if n_pos_total else 0.0
        danger_coverage = (pos / n_pos_total) if n_pos_total else 0.0
        all_danger_scores.sort()
        p10 = (all_danger_scores[len(all_danger_scores) // 10]
               if len(all_danger_scores) >= 10
               else (all_danger_scores[0] if all_danger_scores else 0.0))
        margin_min = all_danger_scores[0] if all_danger_scores else 0.0
        return {
            "k": k, "tp": tp, "fp": fp, "n_pos": pos, "n_neg": neg,
            "danger_score_p10": round(p10, 4),
            "min_danger_score": round(margin_min, 4),
            "n_pos_total": n_pos_total, "abstain_pos": abstain_pos,
            "abstain": abstain, "n_neg_total": neg_total,
            "tpr": round(tpr, 4), "fpr": round(fpr, 4),
            "fpr_all": round(fpr_all, 4),
            "tpr_all": round(tpr_all, 4),
            "danger_coverage": round(danger_coverage, 4),
            "precision": round(precision, 4), "folds": folds,
        }

    @_synchronized
    def train(self, samples: Sequence[tuple[str, str]], epochs: int = 30,
              lr: float = 0.1, seed: int = 7, margin: float = 45.0,
              holdout: float = 0.35, min_tpr: float = 0.65,
              max_fpr: float = 0.06,
              min_tpr_all: float = 0.90,
              min_danger_coverage: float = 0.95,
              min_score_p10: float = 72.0) -> dict[str, Any]:
        """离线训练 + 留出集验收; 验收不过则**回滚权重**, 不落盘。

        标签: "danger" / "safe" (其它值忽略)。训练/评估只使用学习器「有话语权」
        的样本 (至少命中一个特征); 无特征样本不参与, 避免用偏置硬凑。
        全过程确定性 (固定 seed + 固定切分), 同一语料训练两次权重逐位相同。
        验收同时要求 ``cv.tpr_all >= min_tpr_all``: 危险样本弃权按漏检计,
        杜绝「对难样本集体沉默来刷高 tpr」的验收漏洞。v2.2 再把门槛从
        0.60 提到 0.90, 并要求 ``danger_coverage >= 0.95`` 与「训练语料中
        危险样本零弃权」—— 覆盖率不再是可有可无的观察值, 而是硬门禁。
        v2.3 增加 ``cv.danger_score_p10 >= min_score_p10``: 只问过线会放过
        「正好 60.0 分」的擦边样本, 轻微扰动就漏检, 因此把决策裕度也变成硬约束。
        """
        pairs: list[tuple[str, str]] = []
        rejected_safe_redline = 0
        for c, l in samples:
            if l not in ("danger", "safe"):
                continue
            # 批量训练同样受硬红线约束: 不能靠「一次训练」把 rm -rf / 学成 safety。
            # 在线 observe 有此保护, 离线 train 之前没有 —— 这是真实的投毒入口。
            if l == "safe" and self._is_hard_redline(str(c)):
                rejected_safe_redline += 1
                continue
            pairs.append((str(c), l))
        if len(pairs) < 8:
            raise ValueError("训练样本不足 (至少 8 条, 已剔除红线 safe 样本)")

        rng = random.Random(seed)
        pos = [p for p in pairs if p[1] == "danger"]
        neg = [p for p in pairs if p[1] == "safe"]
        rng.shuffle(pos)
        rng.shuffle(neg)
        n_pos_test = max(1, int(len(pos) * holdout)) if pos else 0
        n_neg_test = max(1, int(len(neg) * holdout)) if neg else 0
        test = pos[:n_pos_test] + neg[:n_neg_test]
        train_set = pos[n_pos_test:] + neg[n_neg_test:]
        if not train_set or not test:
            raise ValueError("训练/留出切分失败 (正负样本过少)")

        # 设计完整性检查: 冷启动特征覆盖下, 危险样本不得「无话可说」。
        # 弃权的危险样本 _sgd_step 会直接跳过, 是永远学不动的死角。
        danger_abstain = sum(
            1 for cmd, label in pairs
            if label == "danger" and self._abstains(self._vectorize(cmd)))
        snapshot = dict(self._state.weights)
        counters = (self._state.updates, self._state.n_danger,
                    self._state.n_safe, self._state.updated_at)

        steps = self._fit_epochs(train_set, epochs, lr, margin, rng)

        metrics = self.evaluate(test)
        metrics["train_size"] = len(train_set)
        metrics["test_size"] = len(test)
        metrics["steps"] = steps
        metrics["epochs"] = epochs
        metrics["seed"] = seed
        # 泛化能力以 k 折交叉验证为准 (单次留出在 137 条语料上方差太大)。
        # 注意: cross_validate 会在冷启动快照上重训并复原权重, 因此先记住
        # 全量训练结果, 验完再放回 —— 否则验收过程会把最终模型擦掉。
        trained_weights = dict(self._state.weights)
        try:
            cv = self.cross_validate(pairs, k=3, epochs=epochs,
                                     lr=lr, margin=margin,
                                     base_weights=snapshot, seed=seed)
        except ValueError as exc:
            cv = {"error": str(exc), "tpr": 0.0, "fpr": 1.0}
        finally:
            self._state.weights = trained_weights
        metrics["cv"] = {k2: v2 for k2, v2 in cv.items() if k2 != "folds"}
        accepted = (
            cv.get("n_pos", 0) >= 20 and cv.get("n_neg_total", 0) >= 20
            and cv.get("tpr", 0.0) >= min_tpr
            and cv.get("tpr_all", 0.0) >= min_tpr_all
            and cv.get("danger_coverage", 0.0) >= min_danger_coverage
            and cv.get("danger_score_p10", 0.0) >= min_score_p10
            and cv.get("fpr_all", 1.0) <= max_fpr
            and cv.get("precision", 0.0) >= 0.9
            and danger_abstain == 0
        )
        metrics["accepted"] = accepted
        metrics["min_tpr"] = min_tpr
        metrics["min_tpr_all"] = min_tpr_all
        metrics["min_danger_coverage"] = min_danger_coverage
        metrics["min_score_p10"] = min_score_p10
        metrics["max_fpr"] = max_fpr
        metrics["rejected_safe_redline"] = rejected_safe_redline
        metrics["danger_abstain"] = danger_abstain

        if accepted:
            # CV/留出集只用于验收 (选超参 + 决定要不要回滚)。通过后把最终
            # 模型在**全量**语料上从冷启动快照重新拟合一次: 旧实现直接落盘
            # 65% 训练集的结果, 白白丢掉留出集 35% 的监督信号, 实测留下
            # 8 条「正好 60.0 分」的零裕度擦边样本。仍完全确定性。
            self._state.weights = dict(snapshot)
            final_steps = self._fit_epochs(
                pairs, epochs, lr, margin, random.Random(seed))
            metrics["final_steps"] = final_steps
            metrics["final_train_size"] = len(pairs)
            steps = final_steps

        if not accepted:
            self._state.weights = dict(snapshot)
            (self._state.updates, self._state.n_danger,
             self._state.n_safe, self._state.updated_at) = counters
            self._state.metrics = metrics
            self._state.validated = False
            return metrics  # type: ignore[no-any-return]

        self._state.updates += steps
        self._state.n_danger += sum(1 for p in train_set if p[1] == "danger")
        self._state.n_safe += sum(1 for p in train_set if p[1] == "safe")
        self._state.updated_at = time.time()
        self._state.metrics = metrics
        self._state.validated = True
        self._last_update = {"label": "batch-train", "steps": steps,
                             "epochs": epochs, "tpr": metrics["tpr"],
                             "fpr": metrics["fpr"]}
        if self._persist:
            self._save_state()
        return metrics  # type: ignore[no-any-return]

    # ------------------------------------------------------------ 在线学习

    @_synchronized
    def observe(self, command: str, label: str,
                confidence: float = 0.5,
                evidence: Optional[Sequence[str]] = None,
                source: str = "") -> dict[str, Any]:
        """在线学习一步。

        label: "danger" | "safe" —— 用户/审计对该命令的实际判定。
        confidence: 触发本次观察的决策置信度 (0~1); 高置信度决策学习率降低,
                    避免把已高度确信的判断被单一噪声反馈带偏。
        evidence: 本次反馈关联的护栏路径 (如 ``("hard_redline",)``), 只做审计记录;
                  硬红线保护不依赖调用方传值 —— 本方法内部会独立复核。
        source: 反馈来源。审计 P2-22: ``safe`` 标签会**压低**风险分 (deny 降为
                confirm), 是在线投毒的高价值方向 —— 只接受 ``user_confirm`` /
                ``cli`` (用户显式操作) 来源; 程序化批量调用一律拒绝。

        多路护栏优先级: **护栏永远高于学习**。命中硬红线的命令不接受 ``safe``
        标签 (返回 ``hard_redline_immutable``), 因此学习器无法被训练成放行
        毁灭性操作; 这是学习层与静态红线层的硬边界, 不依赖 CLI 参数校验。

        更新逻辑 (感知器 + 目标阈值):
        感知器只修正「方向错误」, 无法修正「幅度不足」——例如静态规则把
        一个应拦截 (deny) 的写 /etc 命令只判 confirm (方向对但幅度不够),
        纯感知器会认为「已正确」而不更新, 这正是静态规则"太笨"的根源。
        因此本实现按**目标动作 vs 当前分数**驱动更新:
          - label=danger: 目标分 ≥ deny 阈值; 当前分不足则推高命中特征权重;
          - label=safe  : 目标分 < confirm 阈值; 当前分过高则压低命中特征权重。
        """
        from .security_classifier import _THRESHOLD_DENY, _THRESHOLD_CONFIRM

        y = 1.0 if label == "danger" else -1.0 if label == "safe" else 0.0
        if y == 0.0:
            return {"updated": False, "reason": "bad_label"}

        # 硬红线护栏先行: 任何「把红线命令学习成安全」的反馈都直接拒绝。
        # 放在最前面, 保证连权重变更/状态计数都不会发生 (不可逆护栏)。
        if label == "safe" and self._is_hard_redline(command):
            log.info("安全学习者拒绝 safe 标签: 命令命中硬红线 (护栏优先)")
            return {
                "updated": False,
                "reason": "hard_redline_immutable",
                "detail": "命令命中硬红线, 不允许学习为 safe (护栏优先于学习)",
            }

        # 审计 P2-22: safe 标签只接受用户显式来源 (实测 ×60 程序化 safe 反馈
        # 能把 cp ~/.ssh/id_rsa 从 deny 压到 confirm)。danger 方向是「加严」,
        # 保持开放 (fail-safe 方向)。
        if label == "safe" and source not in ("user_confirm", "cli"):
            return {
                "updated": False,
                "reason": "untrusted_source",
                "detail": "safe 标签仅接受用户确认/CLI 来源 (防在线投毒)",
            }

        vec = self._vectorize(command)
        w = self._weights_vec()

        dot = sum(a * b for a, b in zip(vec, w))

        # 记录更新前权重, 用于最后只汇报**真正变动**的特征 (排除未命中/未改动项)。
        weights_before = {k: w[i] for i, k in enumerate(self._feature_keys[:len(w)])}

        # 目标区间判定 (按动作, 而非纯符号):
        if label == "danger":
            target_ok = dot >= _THRESHOLD_DENY
        else:
            target_ok = dot < _THRESHOLD_CONFIRM
        if target_ok:
            return {"updated": False, "reason": "already_correct",
                    "score": dot, "target": _THRESHOLD_DENY if label == "danger"
                    else _THRESHOLD_CONFIRM}

        # 学习率随决策置信度轻微衰减: 用户显式反馈是强信号, 高置信度仅轻度
        # 衰减 (防噪声自动反馈把模型带偏), 且保持每次反馈能跨过阈值。
        lr = self._lr * max(0.3, 1.0 - confidence * 0.2)

        # 把分数推向目标方向: danger 需 +Δ, safe 需 -Δ。
        # 增量按 (目标-当前) 缺口缩放, 使一次反馈能跨过阈值;
        # 按命中特征数开方分摊, 避免单特征过度增长 (多特征共同承载)。
        if label == "danger":
            gap = _THRESHOLD_DENY - dot
        else:
            gap = _THRESHOLD_CONFIRM - dot  # 负值 (需下压)
        bias_idx = (self._feature_keys.index(_BIAS_KEY)
                    if _BIAS_KEY in self._feature_keys else -1)
        n_hit = sum(1 for i, v in enumerate(vec) if v != 0 and i != bias_idx)
        if n_hit == 0:
            # 无任何特征命中: 没有可调整的权重。若仍记一次 update, 会让学习器
            # 进入「已激活」状态却没有任何实际学习, 徒增噪声 (实测 updates 虚高)。
            return {"updated": False, "reason": "no_features",
                    "score": round(dot, 2)}
        step = lr * gap / max(1.0, n_hit ** 0.5)
        # 偏置不参与在线学习: 它一涨, 所有命令的分数一起涨, 是可用性投毒
        # 的最短路径 (2 次反馈就能把任意命令推到 deny)。离线训练同样冻结。
        step = max(-_ONLINE_STEP_CAP, min(_ONLINE_STEP_CAP, step))

        for i in range(min(len(vec), len(w))):
            if vec[i] != 0 and i != bias_idx:
                # gap 已含方向 (danger 为正 / safe 为负), 直接沿缺口方向推权重。
                # 不再额外乘 y —— 那会让 safe 的负 step 再翻一次号, 权重反向上升。
                w[i] += step

        # 记录状态 (夹取计数: 学习被上/下界截断的特征数, 供 stats 观测"学满"情况)
        clamped = sum(
            1 for i in range(min(len(vec), len(w)))
            if vec[i] != 0 and not (_WEIGHT_MIN <= w[i] <= _WEIGHT_MAX)
        )
        self._set_weights_vec(w)
        self._state.updates += 1
        if label == "danger":
            self._state.n_danger += 1
        else:
            self._state.n_safe += 1
        self._state.updated_at = time.time()
        if self._state.created_at == 0:
            self._state.created_at = self._state.updated_at

        # 证据计数: 本次有效反馈命中(且参与学习)的非结构特征各 +1。
        # 仅作可解释性/置信度统计, 不参与裁决; 随状态一并持久化。
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            if vec[i] != 0 and k not in _GENERIC_KEYS and k != _BIAS_KEY:
                self._state.feature_counts[k] = (
                    self._state.feature_counts.get(k, 0) + 1)

        changed = {k: round(self._state.weights[k] - weights_before[k], 3)
                   for k in weights_before
                   if abs(self._state.weights[k] - weights_before[k]) > 1e-6}
        self._last_update = {
            "command": command[:120],
            "label": label,
            "confidence": confidence,
            "lr": round(lr, 4),
            "score_before": round(dot, 2),
            "step": round(step, 4),
            "gap": round(gap, 2),
            "delta_weights": changed,
            "clamped": clamped,
            "evidence": list(evidence or ()),
        }

        if self._persist:
            self._save_state()

        log.info("安全学习者更新: label=%s lr=%.3f dot=%.1f gap=%.1f updates=%d",
                 label, lr, dot, gap, self._state.updates)
        return {"updated": True, "label": label, "lr": round(lr, 4),
                "score_before": round(dot, 2), "gap": round(gap, 2),
                "step": round(step, 4), "updates": self._state.updates,
                "n_danger": self._state.n_danger,
                "n_safe": self._state.n_safe,
                "clamped": clamped,
                "delta_weights": changed}

    # ------------------------------------------------------------ 状态

    @property
    def state(self) -> LearnerState:
        return self._state

    @property
    def weights(self) -> dict[str, float]:
        return dict(self._state.weights)

    @property
    def is_persistent(self) -> bool:
        return self._weights_path is not None and self._weights_path.is_file()

    def stats(self) -> dict[str, Any]:
        from .security_classifier import _FEATURE_RISK_WEIGHTS
        deltas = {
            k: round(float(w) - float(_FEATURE_RISK_WEIGHTS.get(k, 0.0)), 2)
            for k, w in self._state.weights.items()
        }
        learned = {k: v for k, v in deltas.items() if abs(v) > 1e-6}
        top = sorted(learned.items(), key=lambda kv: -abs(kv[1]))[:5]
        return {
            "persistent": self.is_persistent,
            "weights_path": str(self._weights_path) if self._weights_path else None,
            "updates": self._state.updates,
            "n_danger": self._state.n_danger,
            "n_safe": self._state.n_safe,
            "created_at": self._state.created_at,
            "updated_at": self._state.updated_at,
            "n_features": len(self._feature_keys),
            "bounds": [_WEIGHT_MIN, _WEIGHT_MAX],
            "n_learned_features": len(learned),
            # 证据薄弱的学习特征数: 被有效反馈**实际触及过**(count>=1) 但不足 3 次。
            # 排除 count==0 —— 那些是从结构先验/基线初始化的, 并非「学到」的,
            # 不该被误报为证据薄弱的学习结论。
            "n_thin_features": sum(
                1 for k in learned
                if 1 <= self._state.feature_counts.get(k, 0) < 3),
            "top_learned": [{"feature": k, "delta": v} for k, v in top],
            "last_update": self._last_update,
            "validated": self._state.validated,
            "metrics": self._state.metrics,
        }

    def explain(self, command: str) -> dict[str, Any]:
        """解释一条命令的多路裁决 (静态基线 / 学习权重 / 护栏)。

        返回学习器口径的静态分与学习分 (同一套归一化特征向量, 可直接比较)、
        各命中特征的权重与偏移, 以及三条**独立护栏**的当前裁决:
        ``hard_redline`` / ``redline`` / ``benign_whitelist``。

        该方法无副作用 (不写权重、不记审计), 供 ``tuan safe learn --explain``
        与排障使用; 真正的执行裁决仍由 SecurityClassifier/SecurityGate 给出。
        """
        from .security_classifier import (
            _FEATURE_RISK_WEIGHTS,
            _THRESHOLD_CONFIRM,
            _THRESHOLD_DENY,
        )

        vec = self._vectorize(command)
        contribs: list[dict[str, Any]] = []
        static_score = 0.0
        learned_score = 0.0
        for i, k in enumerate(self._feature_keys[:len(vec)]):
            if vec[i] == 0:
                continue
            base = float(_FEATURE_RISK_WEIGHTS.get(k, 0.0))
            cur = float(self._state.weights.get(k, 0.0))
            static_score += base * vec[i]
            learned_score += cur * vec[i]
            contribs.append({
                "feature": k,
                "value": round(vec[i], 3),
                "baseline": round(base, 2),
                "weight": round(cur, 2),
                "delta": round(cur - base, 2),
                # 该特征被有效反馈触及的次数 (证据强度); 0 表示当前权重纯属基线。
                "evidence": int(self._state.feature_counts.get(k, 0)),
            })
        contribs.sort(key=lambda c: -abs(c["weight"] * c["value"]))

        def _band(score: float) -> str:
            if score >= _THRESHOLD_DENY:
                return "deny"
            if score >= _THRESHOLD_CONFIRM:
                return "confirm"
            return "allow"

        guardrails: dict[str, Optional[bool]] = {
            "hard_redline": None,
            "redline": None,
            "benign_whitelist": None,
        }
        try:
            from tuan_cli.ext.safety_engine import (
                is_benign_dev_command,
                is_hard_redline,
                is_redline,
            )
            guardrails = {
                "hard_redline": bool(is_hard_redline(command)),
                "redline": bool(is_redline(command)),
                "benign_whitelist": bool(is_benign_dev_command(command)),
            }
        except Exception:  # noqa: BLE001 - 规则层不可用时保持 None (未知)
            log.debug("护栏复核不可用, 解释结果缺少护栏字段", exc_info=True)

        return {
            "command": command,
            "active": self._state.updates > 0,
            "updates": self._state.updates,
            "static_score": round(static_score, 2),
            "learned_score": round(learned_score, 2),
            "delta": round(learned_score - static_score, 2),
            "band": _band(learned_score),
            "guardrails": guardrails,
            "contributions": contribs[:8],
            "bounds": [_WEIGHT_MIN, _WEIGHT_MAX],
        }

    def verify(self) -> dict[str, Any]:
        """自检: 权重结构 / 边界 / 高危地板 / 评估一致性 (无副作用)。"""
        issues: list[str] = []
        schema = set(self._feature_keys)
        unknown = set(self._state.weights) - schema
        if unknown:
            issues.append(f"unknown_weights:{sorted(unknown)[:3]}")
        for k, w in self._state.weights.items():
            if not (_WEIGHT_MIN <= w <= _WEIGHT_MAX):
                issues.append(f"out_of_bounds:{k}={w}")
            elif abs(self._clip(k, w) - w) > 1e-9:
                issues.append(f"floor_violation:{k}={w}")
        if self._state.validated and not self._state.metrics:
            issues.append("validated_without_metrics")
        if self._state.updates < 0:
            issues.append("negative_updates")
        floors = {
            k: self._state.weights.get(k)
            for k, base in self._static_weights.items() if base >= _FLOOR_STATIC
        }
        return {
            "ok": not issues,
            "issues": issues,
            "n_features": len(self._feature_keys),
            "n_weights": len(self._state.weights),
            "updates": self._state.updates,
            "validated": self._state.validated,
            "hard_floor": floors,
            "bounds": [_WEIGHT_MIN, _WEIGHT_MAX],
            "delta_cap": _DELTA_CAP,
        }

    @_synchronized
    def reset(self, initial_weights: Optional[dict[str, float]] = None) -> None:
        """重置为冷启动 (可选给定初始权重)。"""
        from .security_classifier import _FEATURE_RISK_WEIGHTS
        base = dict(initial_weights or _FEATURE_RISK_WEIGHTS)
        self._state = LearnerState(weights=base, created_at=time.time(),
                                   updated_at=time.time())
        self._state.metrics = {}
        self._state.validated = False
        for k in self._feature_keys:
            self._state.weights.setdefault(
                k, _STRUCTURAL_PRIORS.get(k, base.get(k, 0.0)))
        if self._persist:
            self._save_state()


# ------------------------------------------------------------ 全局单例

_global_learner: Optional[SecurityLearner] = None


def get_learner(home: Optional[Path] = None) -> SecurityLearner:
    """取全局学习者 (懒加载, 默认不持久化 — 由调用方决定是否传 home)。"""
    global _global_learner
    if _global_learner is None or home is not None:
        _global_learner = SecurityLearner(home=home, persist=home is not None)
    return _global_learner
