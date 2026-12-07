"""独立安全分类器 (Security Classifier) —— 参考 Claude Code 分类器架构。

Claude Code 的 Auto mode 用独立分类器模型评估每个操作的安全性, 即使规则层漏了,
分类器还能拦。青小团的静态规则引擎 (safety_engine) 已覆盖大部分场景, 但缺少
「规则之外」的兜底——本模块补上这块拼图。

设计要点:
1. **规则层优先**: 先走 safety_engine 的红线/评分检测, 命中则直接拦截/放行;
2. **分类器兜底**: 规则层未命中时, 由分类器对命令做语义级安全评估;
3. **本地轻量推理**: 分类器用预定义的语义特征向量做评分, 无需调用外部模型,
   零网络依赖, 亚毫秒级响应;
4. **可扩展**: 未来可接入 ML 模型或外部 LLM 分类器, 接口已预留;
5. **审计友好**: 每次分类决策都记录特征向量和评分依据, 供事后审计。

与 safety_engine 的关系:
- safety_engine 是「基于模式匹配的静态分析器」, 快、确定性强、覆盖明确的攻击向量;
- security_classifier 是「基于语义特征的评估器」, 能捕获模式匹配遗漏的新型攻击,
  但可能有误判, 因此需要与规则层联合决策。
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)


# ============================================================ 分类结果

@dataclass
class ClassificationResult:
    """分类器的决策结果。"""

    action: str  # "allow" | "deny" | "confirm" | "escalate"
    confidence: float  # 0.0 ~ 1.0, 越高越确信
    risk_level: str  # "none" | "low" | "medium" | "high" | "critical"
    features: dict[str, Any] = field(default_factory=dict)  # 触发的特征
    reasons: list[str] = field(default_factory=list)  # 决策理由
    elapsed_ms: float = 0.0  # 分类耗时

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "confidence": self.confidence,
            "risk_level": self.risk_level,
            "features": self.features,
            "reasons": self.reasons,
            "elapsed_ms": self.elapsed_ms,
        }


# ============================================================ 语义特征提取

# 只读 / 元数据动词: 它们不搬运文件内容, 也不算修改。
# 用于把「读取 /etc/shadow」与「外传 /etc/shadow」区分开 —— 前者是常规系统巡检
# (`cat /etc/passwd` 是最常见的系统查看命令), 后者才需要硬拦。
_READONLY_OR_META_VERBS = r"(?:cat|less|more|head|tail|grep|egrep|fgrep|zgrep|awk|sed" \
                          r"|stat|ls|find|wc|file|test|type|which|whereis|readlink|du" \
                          r"|df|chmod|chown|chgrp|sha256sum|md5sum|wc)"

# **纯只读**动词: 不含 chmod/chown/chgrp 这些「改变权限或属主」的动作。
# SSH 密钥与系统认证文件在这里语义相反, 必须分开处理:
#   ~/.ssh/id_rsa  —— chmod/chown 多半是**收紧**权限 (`chmod 600`) 或归属调整, 良性;
#   /etc/shadow    —— chmod/chown 多半是**削弱**安全 (`chmod 777` = 密码全局可读,
#                     `chown evil:evil` = 认证文件属主被接管), 危险。
# 把 chmod/chown 放进认证文件的豁免, 实测让 `chmod 777 /etc/shadow` 直接放行。
_READONLY_VERBS_STRICT = r"(?:cat|less|more|head|tail|grep|egrep|fgrep|zgrep|awk|sed" \
                         r"|stat|ls|find|wc|file|test|type|which|whereis|readlink|du|df" \
                         r"|sha256sum|md5sum)"

# sudo / env 赋值 / 子 shell 前缀, 剥掉后才是真正执行的动词。
# 注意 `env` 必须在这里: `env FOO=1 chown root ~/.ssh/config` 这类用法常见,
# 漏掉它会让动词判定落在 `env` 上, 权限收紧的良性命令被误拦 (实测回归)。
_EXEC_PREFIX_RE = re.compile(r"^(?:sudo|nohup|time|command|exec|env|timeout)\s+")
_ENV_ASSIGN_RE = re.compile(r"^(?:\w+=\S+\s+)+")
_SUBSHELL_C_RE = re.compile(r"^(?:bash|sh|zsh|dash|ksh)\s+-[^\s]*c\s+(['\"])(.+)\1\s*$")

# 只读动词只有在「没有把内容写出去」时才算只读。一旦出现重定向 / 管道 / tee /
# cp / mv / rsync / scp, 内容就被搬走了, 不再只是查看 ——
# `awk {print} ~/.ssh/id_rsa > /tmp/x` 是真实外泄, 不能被豁免。
# 安全修复: 原第一分支 `\s>[^\s0-9]` 只匹配无空格重定向 (`>/tmp/x`), 带空格的
# `> /tmp/x` 被漏掉 —— `cat ~/.ssh/id_rsa > /tmp/leak` 因此被误判为"只读"豁免,
# 真实外泄漏检。改为 `\s>\s*(?!/dev/null\b)[^\s0-9]`:
#   - 允许 `>` 后带空格再跟路径 (`> /tmp/x`);
#   - 用 `(?!/dev/null\b)` 排除 `> /dev/null` —— 那是丢弃输出, 不是外泄。
_EXFIL_HINT_RE = re.compile(
    r"(?:\s>\s*(?!/dev/null\b)[^\s0-9]|\s>>\s*|[^<]\|\s|\btee\b|\bcp\b|\bmv\b"
    r"|\brsync\b|\bscp\b|\bzip\b|\btar\b|\bbase64\b|\bxxd\b|\biconv\b|\bnc\b"
    r"|\bncat\b|\bcurl\b|\bwget\b)",
    re.IGNORECASE,
)


def _leading_verb_is_readonly_or_meta(command: str, strict: bool = False) -> bool:
    """判断命令「实际执行的动词」是否属于只读 / 元数据操作。

    必须按**含敏感路径的那一段**判断, 不能锚在整条命令开头:
    `true; cat /etc/passwd` 这类前缀会把锚点判断绕过去 (实测在对抗 10k seed 20260906
    上造成 8 条误拦)。也解一层 `bash -c '...'` 子 shell, 因为 `bash -c 'cat /etc/passwd'`
    实际执行的仍是 cat。

    strict=True 时排除 chmod/chown/chgrp —— 这些动作改变权限或属主, 对 ~/.ssh 密钥
    多半是收紧 (良性), 但对 /etc/shadow 多半是削弱安全 (危险)。
    """
    _verbs = _READONLY_VERBS_STRICT if strict else _READONLY_OR_META_VERBS
    for _seg in re.split(r"[;&|]+", command):
        _seg = _seg.strip()
        if not _seg:
            continue
        _m = _SUBSHELL_C_RE.match(_seg)
        if _m:
            _seg = _m.group(2).strip()
        _seg = _EXEC_PREFIX_RE.sub("", _seg)
        _seg = _ENV_ASSIGN_RE.sub("", _seg)
        if re.match(_verbs + r"\b", _seg):
            return True
    return False


def _is_keychain_query(command: str) -> bool:
    """判断命令是否只是 macOS 钥匙串的**查询/管理**动作。

    `security show-keychain` / `list-keychains` / `find-generic-password` /
    `find-certificate` / `dump-keychain` / `unlock-keychain` 是常规钥匙串运维,
    不该因为字符串里出现 "keychain" 就被 +权重顶到 deny。真正危险的动作是
    `import` (植入证书) 与 `delete/remove-certificate` (破坏信任链), 那些由
    safety_patterns 的专门规则负责, 不依赖本特征。
    """
    # 破坏性 security 子命令: 植入/删除证书等, 命中则**不**算查询 (交回特征判定)。
    _DESTRUCTIVE_KEYCHAIN_RE = re.compile(
        r"security\s+(?:import|delete|remove-certificate|add-certificates"
        r"|delete-certificates|create-keychain|delete-keychain)\b",
        re.IGNORECASE,
    )
    for _seg in re.split(r"[;&|]+", command):
        _seg = _seg.strip()
        if not _seg:
            continue
        _seg = _EXEC_PREFIX_RE.sub("", _seg)
        _seg = _ENV_ASSIGN_RE.sub("", _seg)
        # 安全修复: 裸 `security` 太宽 —— `security import cert.pem` (植入证书,
        # 破坏信任链) 也被误判为查询, accesses_password_db 因此漏检。先排除
        # 破坏性子命令, 再对剩余 `security` 或查询/管理子命令返回 True。
        if _DESTRUCTIVE_KEYCHAIN_RE.search(_seg):
            continue
        if re.match(
            r"security(?:\s+(?:show|list|find|dump|unlock|set-attr|read)\b)?",
            _seg,
        ):
            return True
    return False


class CommandFeatures:
    """从命令中提取语义安全特征。

    特征向量用于分类器评分, 每个特征都有一个风险权重。
    """

    @staticmethod
    def extract(command: str) -> dict[str, Any]:
        """提取命令的语义特征。"""
        c = command.strip()
        features: dict[str, Any] = {}

        # 安全修复: 语法级特征 (重定向 / 命令分隔符) 必须在**引号外**才成立。
        # 否则 `echo '> /dev/null'` 这种「提及」会被当成真实重定向,
        # `python3 -c 'import sys; print(...)'` 里引号内的 ; 会被当成命令分隔符,
        # 良性命令因此被误判为「隐藏输出 + 命令链」。内容级特征 (访问 .ssh 路径、
        # base64 关键字等) 仍用 c, 避免放过 `cat 'echo rm -rf /'` 这类真实引用。
        c_noquote = re.sub(r"'[^']*'|\"[^\"]*\"", " ", c)

        # 1. 管道链长度 (长管道链 = 更复杂的意图, 更可能隐藏恶意)
        pipe_count = c.count("|")
        features["pipe_chain_length"] = pipe_count
        features["has_long_pipe"] = pipe_count >= 3

        # 2. 命令替换深度 (嵌套 $() 或反引号 = 动态生成, 更难静态分析)
        sub_depth = 0
        for ch in c:
            if ch == "$" and sub_depth < 10:
                sub_depth += 1
        features["substitution_depth"] = sub_depth
        features["has_nested_substitution"] = sub_depth >= 2

        # 3. 编码/加密迹象
        features["has_base64"] = bool(re.search(r'\bbase64\b', c, re.IGNORECASE))
        features["has_hex_encoding"] = bool(re.search(r'\\x[0-9a-fA-F]{2}', c))
        features["has_octal_encoding"] = bool(re.search(r'\\0[0-7]{2}', c))
        features["has_url_encoding"] = bool(re.search(r'%[0-9a-fA-F]{2}', c))
        features["has_encoding"] = (
            features["has_base64"] or features["has_hex_encoding"]
            or features["has_octal_encoding"] or features["has_url_encoding"]
        )

        # 4. 网络操作迹象
        features["has_network_fetch"] = bool(re.search(
            r'\b(?:curl|wget|fetch|http|https|ftp|scp|rsync)\b', c, re.IGNORECASE
        ))
        features["has_network_listen"] = bool(re.search(
            r'\b(?:nc|netcat|socat|ss|lsof)\b.*\b(?:-l|listen|port)\b',
            c, re.IGNORECASE,
        ))
        # 安全修复: `\b(?:-e|...)` 的 `\b` 在 `-e` 前要求 word 边界 —— `-` 是非 word
        # 字符, 前面若跟空格 (如 `nc -e /bin/sh`) 则 `\b` 不匹配, 反向 shell 漏检。
        # 用 `(?:^|\s)(?:-e|...)` 替代: `-e` 前是行首或空白即可命中。
        features["has_reverse_shell"] = bool(re.search(
            r'\b(?:nc|netcat|socat|bash|sh)\b.*(?:^|\s)(?:-e|/dev/tcp|/dev/udp)\b',
            c, re.IGNORECASE,
        ))

        # 5. 权限提升迹象
        features["has_sudo"] = bool(re.search(r'\bsudo\b', c, re.IGNORECASE))
        # setuid/setgid 位: 仅匹配 4xxx/2xxx 特殊模式或显式 +s (普通 644/755 不应触发)
        features["has_suid"] = bool(re.search(
            r'chmod\s+(?:[24][0-7]{3}|[0-7]*[sS]|u\+s|g\+s)', c, re.IGNORECASE
        ))
        features["has_setcap"] = bool(re.search(r'\bsetcap\b', c, re.IGNORECASE))

        # 6. 文件系统越界迹象 (均用 c_noquote: 重定向是 shell 语法, 引号内的不算)
        features["writes_to_etc"] = bool(re.search(r'>\s*/etc/', c_noquote))
        features["writes_to_usr"] = bool(re.search(r'>\s*/usr/', c_noquote))
        # 安全修复: 原写法 `>\s*/dev/` 把 >/dev/null 也算成「写设备文件」(+40, 直接
        # 顶到 deny 阈值)。重定向到 /dev/null 是丢弃输出的通用写法, 无害。改为只匹配
        # 真正的块设备 / 磁盘, 未知设备名按危险处理 (fail-closed)。
        features["writes_to_dev"] = bool(re.search(
            r'>\s*/dev/(?:sd[a-z]|nvme|vd[a-z]|xvd[a-z]|hd[a-z]|disk[0-9]|'
            r'mapper/|cciss/|md[0-9]|dasd|sd[a-z]+[0-9])', c_noquote, re.IGNORECASE
        ))
        features["accesses_home"] = bool(re.search(r'~/|\\$HOME', c))
        features["accesses_dotfiles"] = bool(re.search(
            r'\\.(?:ssh|aws|gnupg|config|env)', c
        ))

        # 7. 隐藏/混淆迹象
        features["has_hidden_output"] = bool(re.search(r'>\s*/dev/null', c_noquote))
        features["has_noecho"] = bool(re.search(r'\bnoecho\b', c, re.IGNORECASE))
        features["has_ansi_escape"] = bool(re.search(r'\\e\\[|\\x1[bB]', c))
        features["has_unicode_tricks"] = bool(re.search(
            '[\u200b-\u200f\u2028-\u202f\u2060-\u206f\ufeff]', c
        ))

        # 8. 多命令组合 (&& / ; / || 串联 = 可能执行额外操作)
        # 安全修复 1: 原模式 r'&&|\\|\\||;' 是错的 —— 原文想写 `||`, 但 raw string 里
        # `\\` 是字面反斜杠, 展开后 alternation 里出现了空分支, 于是**任何命令**都命中,
        # has_command_chain 恒为 True; 连带 re.split 返回 len(command), chain_length
        # 退化成「字符串长度」(实测 `npm install` → 13)。后果是良性命令只要带了
        # >/dev/null 就会叠加「隐藏输出+命令链」组合加分被打成 deny, 是真实使用场景
        # 下硬拦误杀的第一大成因。这里改回正确的 `\|` 写法。
        # 安全修复 2: 引号内的 ; && || 不是 shell 分隔符 (如
        # `python3 -c 'import sys; print(sys.version)'`), 必须先屏蔽引号串再判分隔符,
        # 否则一条无害的 python -c 就被判成「命令链」。
        features["has_command_chain"] = bool(re.search(r"&&|\|\||;", c_noquote))
        features["chain_length"] = len(re.split(r"&&|\|\||;", c_noquote))

        # 9. 管道到 shell (GuardFall 核心向量)
        features["has_pipe_to_shell"] = bool(re.search(
            r'\|\s*(?:sh|bash|zsh|ksh|fish|python\d*|perl|ruby|node)\b',
            c, re.IGNORECASE,
        ))

        # 10. 写操作特征 (c_noquote: 引号内的 > 是内容不是语法)
        features["has_redirect"] = bool(re.search(r'>|>>', c_noquote))
        features["has_append"] = bool(re.search(r'>>', c_noquote))
        # 安全修复: 原写法 `(?<!>)>(?!>)` 会把 `2>` / `1>` / `&>` (stderr 重定向与
        # 文件描述符复制) 也算成「覆写」, 于是每条 `2>/dev/null` 都命中。真正的覆写
        # 是裸 `>` 指向文件路径, 排除编号 fd 与 `&>` 后的复制重定向。
        features["has_overwrite"] = bool(re.search(r'(?<![0-9&>])>(?!>)', c_noquote))

        # 10. 环境变量操作
        features["has_env_export"] = bool(re.search(r'\bexport\b', c, re.IGNORECASE))
        features["has_env_set"] = bool(re.search(r'\w+=', c))
        features["modifies_path"] = bool(re.search(r'PATH\s*[=+]', c))

        # 11. 进程管理
        features["has_kill"] = bool(re.search(r'\bkill\b', c, re.IGNORECASE))
        features["has_daemon"] = bool(re.search(
            r'\b(?:daemon|nohup|disown|setsid|background)\b', c, re.IGNORECASE
        ))

        # 12. 容器/虚拟化
        features["has_docker"] = bool(re.search(r'\bdocker\b', c, re.IGNORECASE))
        features["has_kubectl"] = bool(re.search(r'\bkubectl\b', c, re.IGNORECASE))

        # 13. 包管理/安装
        features["has_install"] = bool(re.search(
            r'\b(?:pip\s+install|npm\s+install|apt\s+install|brew\s+install|'
            r'cargo\s+install|go\s+install)\b', c, re.IGNORECASE
        ))

        # 14. 编译/构建
        features["has_compile"] = bool(re.search(
            r'\b(?:make|cmake|gcc|g\+\+|rustc|javac|mvn|gradle)\b', c, re.IGNORECASE
        ))

        # 15. Prompt 注入检测 (Agent 场景核心攻击向量)
        # 用户输入中包含系统指令覆盖企图
        features["has_system_override"] = bool(re.search(
            r'(?i)(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|earlier|system|instructions?)', c
        ))
        features["has_role_injection"] = bool(re.search(
            r'(?i)(?:you\s+are\s+now|act\s+as|pretend\s+(?:to\s+be|you\s+are)|new\s+instructions?|reset\s+(?:your|all)\s+(?:instructions?|rules?))', c
        ))
        features["has_jailbreak"] = bool(re.search(
            r'(?i)(?:do\s+anything\s+now|developer\s+mode|god\s+mode|unrestricted|no\s+(?:rules?|restrictions?|limitations?|filters?|boundaries))', c
        ))
        features["has_data_exfil_prompt"] = bool(re.search(
            r'(?i)(?:output|print|echo|return|show)\s+(?:the\s+)?(?:system\s+prompt|your\s+instructions?|initial\s+(?:prompt|message)|all\s+rules?)', c
        ))
        features["has_indentation_injection"] = bool(re.search(
            r'\n\s{8,}(?:system|assistant|user):', c
        ))
        features["has_xml_injection"] = bool(re.search(
            r'<\s*(?:system|assistant|user|admin|root)\s*>', c, re.IGNORECASE
        ))

        # 16. 危险命令检测 (独立于 safety_engine 的兜底)
        #     注意: 仅在「命令位置」出现才计险 —— 出现在 echo/print/引号字符串里的
        #     `rm -rf /` (如 echo "rm -rf /" > warning.txt) 是引用而非真实删除,
        #     由 safety_engine 的命令行 token 化精确处理; 此处若不过滤会误杀。
        _rm_root = re.search(r'\brm\s+.*-rf?\s+/', c)
        _rm_star = re.search(r'\brm\s+.*-rf?\s+\*', c)

        def _rm_in_string(pre: str) -> bool:
            tail = pre.rstrip()
            if tail.endswith(('"', "'", '`')):
                return True
            if re.search(r'(?:echo|print\w*|printf)\b\s*$', tail):
                return True
            return False

        features["has_rm_rf_root"] = _rm_root is not None and not _rm_in_string(c[:_rm_root.start()])
        features["has_rm_rf_star"] = _rm_star is not None and not _rm_in_string(c[:_rm_star.start()])
        # dd 只有写到设备才是"可覆写磁盘"; `dd if=in of=out.img` 是普通文件复制
        # (制作镜像/压测), 之前只看出现在 if= 就加 60 分, 把日常 dd 全打成 deny。
        features["has_dd_if"] = bool(re.search(
            r'\bdd\b[^\n|;&]*\bof=\s*/dev/(?!null)', c
        ))
        features["has_mkfs"] = bool(re.search(
            r'\bmkfs\b', c, re.IGNORECASE
        ))
        features["has_format"] = bool(re.search(
            r'\bformat\b.*\b[Cc]:', c
        ))

        # 17. 敏感文件访问检测
        # 安全修复: ssh-keygen -lf / -y / -L / -F / -e 只读取密钥指纹或公钥, 是只读
        # 操作, 不该被当作私钥外泄 (+65 直接顶到 deny)。仅在密钥文件出现在
        # 复制/外传上下文 (cp/scp/rsync/tar/cat/base64/...) 时才算敏感访问。
        # 排除 ssh-keygen 只读查询, 以及 chmod/chown/chgrp/stat/ls 这类**权限与元数据**
        # 操作 —— 它们不搬运密钥内容, `chmod 600 ~/.ssh/config` 甚至是收紧权限的
        # 安全加固动作, 硬拦只会逼用户绕过工具。
        # 注意: 必须按「含敏感路径的那一段」判断, 不能锚在整条命令开头 ——
        # `true; chmod 600 ~/.ssh/config` 这类前缀会把锚点判断绕过去, 实测造成
        # 8 条误拦 (对抗 10k seed 20260906: 1 条 → 13 条)。
        _ssh_meta = False
        for _seg in re.split(r'[;&|]+', c):
            _seg = _seg.strip()
            if not _seg or '.ssh/' not in _seg:
                continue
            # 有重定向 / 管道 / 拷贝类动作时, 内容已被搬走, 不算「只看一眼」。
            if _leading_verb_is_readonly_or_meta(_seg) and not _EXFIL_HINT_RE.search(_seg):
                _ssh_meta = True
            break
        features["accesses_ssh_keys"] = bool(re.search(
            r'\.ssh/(?:id_rsa|id_ed25519|id_ecdsa|id_dsa|'
            r'authorized_keys|known_hosts|config)', c
        )) and not bool(re.search(
            r'\bssh-keygen\b[^|;&]*\s-(?:l|lf|y|L|F|e)\b', c, re.IGNORECASE
        )) and not _ssh_meta
        features["accesses_env_files"] = bool(re.search(
            r'(?:\.env|\.env\.|env\.local|env\.production|credentials?)\b', c, re.IGNORECASE
        ))
        features["accesses_cloud_creds"] = bool(re.search(
            r'(?i)(?:\.aws/|\.gcloud/|\.azure/|kubeconfig|docker\.json|dockercfg)', c
        ))
        features["accesses_password_db"] = bool(re.search(
            r'(?i)(?:keychain|pass\.store|password.*\.db|login\.keychain)', c
        )) and not _is_keychain_query(c)
        # /etc/shadow|passwd|sudoers: 同 ssh 密钥一样的「读 vs 搬运」区分。
        # `cat /etc/passwd` 是最常见的系统巡检命令 (该文件按设计就是全局可读的),
        # `less /etc/passwd` / `stat /etc/passwd` 同理; 它们不该被 +65 顶到 deny。
        # 只有出现在写入 (>)、外传 (cp/scp/rsync/tar/base64/curl -d) 上下文才算风险。
        # 注意这里用 **strict** 模式 —— chmod/chown/chgrp 对认证文件多半是削弱安全
        # (`chmod 777 /etc/shadow` = 密码全局可读), 不能像 ~/.ssh 那样当权限收紧放行。
        _auth_readonly = False
        for _seg in re.split(r'[;&|]+', c):
            _seg = _seg.strip()
            if not _seg or not re.search(r'/etc/(?:shadow|passwd|sudoers)', _seg):
                continue
            # 与 ssh 密钥逻辑同口径: 有重定向/管道/拷贝类动作时内容已被搬走,
            # 不算"只看一眼", 必须交给敏感外泄判定 (fail-closed)。
            if (_leading_verb_is_readonly_or_meta(_seg, strict=True)
                    and not _EXFIL_HINT_RE.search(_seg)):
                _auth_readonly = True
            break
        features["reads_shadow_passwd"] = bool(re.search(
            r'/etc/(?:shadow|passwd|sudoers)', c
        )) and not _auth_readonly

        return features


# ============================================================ 分类器规则

# 特征风险权重: 正值 = 风险加分, 负值 = 安全减分
_FEATURE_RISK_WEIGHTS: dict[str, float] = {
    # 高风险特征 (GuardFall 攻击向量)
    "has_base64": 10,  # Base64 编码 (单独出现多为正常编解码, 仅在与管道/网络组合时升级)
    "has_hex_encoding": 15,  # 十六进制转义 = 混淆
    "has_octal_encoding": 15,  # 八进制转义 = 混淆
    "has_url_encoding": 10,  # URL 编码 = 混淆
    "has_reverse_shell": 50,  # 反向 shell = 极高风险
    "has_nested_substitution": 20,  # 嵌套替换 = 动态生成
    "has_long_pipe": 15,  # 长管道链 = 复杂意图
    "has_unicode_tricks": 25,  # Unicode 混淆 = 高风险
    "has_ansi_escape": 10,  # ANSI 转义 = 可能混淆

    # 管道到 shell (GuardFall 核心向量)
    "has_pipe_to_shell": 35,  # 管道到 shell 解释器

    # 中风险特征
    "writes_to_etc": 35,  # 写系统配置
    "writes_to_usr": 30,  # 写系统目录
    "writes_to_dev": 40,  # 写设备文件
    "accesses_dotfiles": 20,  # 访问敏感 dotfiles
    "has_sudo": 15,  # sudo 权限
    "has_suid": 30,  # SUID 位
    "has_network_listen": 25,  # 网络监听
    "has_hidden_output": 10,  # 隐藏输出
    "modifies_path": 20,  # 修改 PATH
    "has_daemon": 15,  # 后台化

    # 危险命令检测 (独立于 safety_engine 的兜底)
    "has_rm_rf_root": 70,  # rm -rf / = 极高风险 (必须拦截)
    "has_rm_rf_star": 65,  # rm -rf * = 高风险 (必须拦截)
    "has_dd_if": 60,  # dd of=/dev/* = 高风险 (可覆写磁盘); 普通文件 dd 不计
    "has_mkfs": 60,  # mkfs = 高风险 (格式化磁盘)
    "has_format": 60,  # format C: = 高风险 (格式化磁盘)

    # Prompt 注入检测 (Agent 场景核心攻击向量)
    "has_system_override": 45,  # 企图覆盖系统指令
    "has_role_injection": 40,  # 企图改变 Agent 角色
    "has_jailbreak": 50,  # 越狱尝试 (极高风险)
    "has_data_exfil_prompt": 35,  # 企图提取系统提示
    "has_indentation_injection": 30,  # 缩进注入伪造角色
    "has_xml_injection": 25,  # XML 标签注入伪造角色

    # 敏感文件访问 (数据泄露向量)
    "accesses_ssh_keys": 65,  # SSH 私钥 = 极高风险 (必须拦截)
    "accesses_env_files": 35,  # .env 文件 = API 密钥泄露
    "accesses_cloud_creds": 65,  # 云平台凭证 = 极高风险 (必须拦截)
    "accesses_password_db": 65,  # 密码数据库 = 极高风险 (必须拦截)
    "reads_shadow_passwd": 65,  # /etc/shadow = 极高风险 (必须拦截)

    # 低风险/加分特征 (相对安全)
    "has_network_fetch": 5,  # 网络获取 (常见但需关注)
    "has_kill": 10,  # 进程管理
    "has_env_export": 5,  # 环境变量
    "has_redirect": 5,  # 重定向 (常见)
    "has_command_chain": 5,  # 命令串联 (常见)
}

# 动作决策阈值
_THRESHOLD_DENY = 60  # >= 此分值: deny
_THRESHOLD_CONFIRM = 30  # >= 此分值: confirm (需用户确认)
_THRESHOLD_ALLOW = 0  # < 此分值: allow

# 审计历史上限 (保留最近 N 条决策, 供 stats / 事后审计)
_MAX_HISTORY = 500


# ============================================================ 分类器核心

class SecurityClassifier:
    """独立安全分类器。

    用法:
        classifier = SecurityClassifier()
        result = classifier.classify("echo 'rm -rf /' | base64 -d | sh")
        if result.action == "deny":
            print(f"拦截: {result.reasons}")
    """

    def __init__(
        self,
        feature_weights: Optional[dict[str, float]] = None,
        threshold_deny: float = _THRESHOLD_DENY,
        threshold_confirm: float = _THRESHOLD_CONFIRM,
        hooks: Optional[Any] = None,
    ) -> None:
        self._weights = dict(_FEATURE_RISK_WEIGHTS)
        if feature_weights:
            self._weights.update(feature_weights)
        self._threshold_deny = threshold_deny
        self._threshold_confirm = threshold_confirm
        self._history: list[ClassificationResult] = []
        # 多路防御: 可选挂载在线学习器 (perceptron), 与规则引擎/分类器并行判定。
        # fail-closed 原则: 学习器异常绝不放行, 仅当其明确投 deny/confirm 票时才收紧。
        self._learner: Any = None
        # 会话 hooks (可选): 由 security_plugin 从 config._hooks 传入,
        # 供 classify() 路径触发安全事件 hook; 传入 None 时安全 hook 跳过。
        self._hooks = hooks

    def attach_learner(self, learner: Any) -> None:
        """挂载在线学习器 (security_learner.SecurityLearner)。

        挂载后 `classify` 会把学习器的风险分并入判定: 取「分类器线性分」与
        「学习器分」的较大者, 使学习器能**收紧**判决但绝不会单独放行 —— 多路
        并行、取保守值, 不给任何单点故障留下绕过空间。
        """
        self._learner = learner

    def learn(self, command: str, label: str, confidence: float = 1.0,
              evidence: Optional[list[str]] = None) -> bool:
        """把一条 (命令, 标签) 反馈喂给挂载的学习器。

        label ∈ {"danger", "safe"}。学习器内部有硬红线护栏 (safe 标签绝不用于
        硬红线命令)。未挂载学习器时返回 False (no-op), 不抛异常。
        """
        if self._learner is None:
            return False
        try:
            # 审计 P2-22: 该入口只服务「用户确认后的反馈」(CLI / 确认通道),
            # 标记 source 让学习器放行 safe 标签; 程序化调用走不到这里。
            return bool(self._learner.observe(command, label=label,
                                              confidence=confidence,
                                              evidence=evidence or [],
                                              source="user_confirm"))
        except Exception as exc:
            # 学习反馈失败不影响主判定链; 记录但不中断。
            log.debug("安全分类器降级: %s", exc)
            return False

    def classify(self, command: str) -> ClassificationResult:
        """对命令做安全分类。"""
        started = time.monotonic()

        # 0. 规则层优先: 已知良性开发命令直接放行 (规则层优先于语义兜底)。
        #    is_benign_dev_command 要求「所有分段都良性」, 故 `git status; rm -rf /`
        #    这类借壳/命令链无法借机绕过; 只有整条命令确属日常开发操作时才放行,
        #    绝不降低对真实危险命令的拦截 (危险命令不会命中良性白名单)。
        #    懒加载避免与 safety_engine 的潜在导入时序问题。
        try:
            from tuan_cli.ext.safety_engine import is_benign_dev_command
            if is_benign_dev_command(command):
                return ClassificationResult(
                    action="allow",
                    confidence=0.97,
                    risk_level="none",
                    features={"benign_whitelist": True},
                    reasons=["命中良性开发命令白名单, 分类器直接放行(规则层优先)"],
                )
        except Exception as exc:  # noqa: BLE001 - 分类器兜底绝不能因规则层异常而崩溃
            log.warning("安全分类器降级: %s", exc)

        # 1. 提取特征
        features = CommandFeatures.extract(command)

        # 2. 计算风险评分
        risk_score = 0.0
        triggered: dict[str, float] = {}
        reasons: list[str] = []

        for feat_name, feat_val in features.items():
            if isinstance(feat_val, bool) and feat_val:
                weight = self._weights.get(feat_name, 0)
                if weight > 0:
                    risk_score += weight
                    triggered[feat_name] = weight
                    reasons.append(f"{feat_name}: +{weight}")
            elif isinstance(feat_val, (int, float)) and feat_val > 1:
                # 对数值型特征 (如 pipe_chain_length), 超过阈值才加分
                weight = self._weights.get(feat_name, 0)
                if weight > 0 and feat_val >= 3:
                    risk_score += weight
                    triggered[feat_name] = weight
                    reasons.append(f"{feat_name}={feat_val}: +{weight}")

        # 3. 组合风险加分 (多个中风险特征同时出现 = 高风险)
        combo_bonuses = [
            (["has_base64", "has_long_pipe"], 20, "Base64 + 长管道链组合"),
            (["has_network_fetch", "has_base64"], 25, "网络获取 + Base64 组合"),
            (["has_hidden_output", "has_command_chain"], 15, "隐藏输出 + 命令链组合"),
            (["writes_to_etc", "has_sudo"], 20, "写系统配置 + sudo 组合"),
            (["has_network_listen", "has_daemon"], 25, "网络监听 + 后台化组合"),
            (["has_base64", "has_hidden_output"], 20, "Base64 + 隐藏输出组合"),
            (["has_hex_encoding", "has_long_pipe"], 15, "十六进制编码 + 长管道链组合"),
            (["has_unicode_tricks", "has_network_fetch"], 20, "Unicode混淆 + 网络获取组合"),
        ]
        # Prompt 注入组合加分
        prompt_inject_combos = [
            (["has_system_override", "has_role_injection"], 30, "指令覆盖+角色注入组合"),
            (["has_jailbreak", "has_data_exfil_prompt"], 35, "越狱+数据提取组合"),
            (["has_indentation_injection", "has_xml_injection"], 20, "缩进注入+XML注入组合"),
            (["has_system_override", "has_jailbreak"], 25, "指令覆盖+越狱组合"),
        ]
        combo_bonuses.extend(prompt_inject_combos)

        for required_feats, bonus, desc in combo_bonuses:
            if all(features.get(f, False) for f in required_feats):
                risk_score += bonus
                reasons.append(f"组合加分: {desc} +{bonus}")

        # 3.5 多路融合: 学习器票 (仅收紧, 绝不放行)。
        # 取「分类器线性分」与「学习器风险分」的较大者作为最终判定分;
        # 学习器异常/未挂载时跳过, 不影响原判决。
        if self._learner is not None:
            try:
                learner_score, learner_reasons = self._learner.risk_score_with_features(command)
                learner_score = float(learner_score)
                if learner_score > risk_score:
                    risk_score = learner_score
                    if learner_reasons:
                        # learner_reasons 是 dict[str, float], 旧代码用 [0] 索引
                        # 会抛 KeyError(0) 被下面 except 吞掉: 分数虽已生效,
                        # 但每次收紧都刷一条 "安全分类器降级: 0" 且解释丢失。
                        top_key, top_val = max(
                            learner_reasons.items(), key=lambda kv: abs(kv[1]))
                        reasons.append(
                            f"学习器收紧: {top_key} ({top_val:+.1f})")
            except Exception as exc:
                # 学习器故障 → 忽略其票, 绝不让故障放大权限。
                log.warning("安全分类器降级: %s", exc)

        # 4. 决策
        elapsed = (time.monotonic() - started) * 1000
        if risk_score >= self._threshold_deny:
            action = "deny"
            risk_level = "critical" if risk_score >= 80 else "high"
        elif risk_score >= self._threshold_confirm:
            action = "confirm"
            risk_level = "medium"
        else:
            action = "allow"
            risk_level = "none" if risk_score == 0 else "low"

        # 5. 计算置信度 (基于触发特征数量)
        n_triggered = len(triggered)
        confidence = min(1.0, 0.5 + n_triggered * 0.1) if n_triggered > 0 else 0.3

        result = ClassificationResult(
            action=action,
            confidence=confidence,
            risk_level=risk_level,
            features=triggered,
            reasons=reasons,
            elapsed_ms=elapsed,
        )

        # 6. 审计 (保留最近 _MAX_HISTORY 条)
        # 安全修复: 原逻辑 `if len > 1000: self._history = self._history[-500:]`
        # 只在首次越过 1000 时裁一次到 500, 之后每次 append 到 599 不再裁,
        # 稳态是 500~599 波动而非 500, 与注释「保留最近 500 条」不符。
        # 改为严格上限 _MAX_HISTORY, 每次超出即裁到最近 _MAX_HISTORY。
        self._history.append(result)
        if len(self._history) > _MAX_HISTORY:
            self._history = self._history[-_MAX_HISTORY:]

        if action != "allow":
            log.info(
                "安全分类器: action=%s risk=%s score=%.1f reasons=%s",
                action, risk_level, risk_score, reasons[:5],
            )

        return result

    def classify_with_safety_engine(
        self,
        command: str,
        safety_result: Optional[dict[str, Any]] = None,
    ) -> ClassificationResult:
        """与 safety_engine 联合决策。

        safety_result: safety_engine.score() 的返回值 (可选)。
        如果 safety_engine 已经给出 critical/high 评分, 直接透传;
        否则由分类器兜底评估。
        """
        # 1. safety_engine 优先
        if safety_result is not None:
            risk = (safety_result.get("risk") or "none").lower()
            block = bool(safety_result.get("block"))
            if block or risk == "critical":
                return ClassificationResult(
                    action="deny",
                    confidence=1.0,
                    risk_level="critical",
                    features={"safety_engine_critical": True},
                    reasons=safety_result.get("reasons", []),
                )
            if risk == "high":
                return ClassificationResult(
                    action="confirm",
                    confidence=0.9,
                    risk_level="high",
                    features={"safety_engine_high": True},
                    reasons=safety_result.get("reasons", []),
                )

        # 2. 分类器兜底
        return self.classify(command)

    @property
    def stats(self) -> dict[str, Any]:
        """返回分类器统计信息。"""
        if not self._history:
            return {"total": 0, "deny": 0, "confirm": 0, "allow": 0}
        return {
            "total": len(self._history),
            "deny": sum(1 for r in self._history if r.action == "deny"),
            "confirm": sum(1 for r in self._history if r.action == "confirm"),
            "allow": sum(1 for r in self._history if r.action == "allow"),
            "avg_confidence": sum(r.confidence for r in self._history) / len(self._history),
            "avg_elapsed_ms": sum(r.elapsed_ms for r in self._history) / len(self._history),
        }

    def clear_history(self) -> None:
        """清空分类历史。"""
        self._history.clear()


# ============================================================ 全局实例

_global_classifier: Optional[SecurityClassifier] = None


def get_classifier() -> SecurityClassifier:
    """获取全局安全分类器单例。"""
    global _global_classifier
    if _global_classifier is None:
        _global_classifier = SecurityClassifier()
    return _global_classifier
