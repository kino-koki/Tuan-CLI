"""SafetyEngine IPC 引擎门面 (safety_engine 拆分模块)。

对外暴露 score / analyze / handle / run, 供 IPC 引擎进程与包内工具共用。
"""
import logging
import json
import re
import shlex
import sys
from functools import lru_cache
from typing import Any

from .safety_normalize import (
    _eval_is_unverifiable,
    _normalize,
)
from .safety_redline import (
    _CRITICAL_PATTERNS,
    _HIGH_PATTERNS,
    _MEDIUM_PATTERNS,
    _is_base64_pipeline_dangerous,
    _label_suppressed,
    has_dangerous_recursive_rm,
    has_force_push,
    has_recursive_rm,
    has_win_recursive_delete,
    is_benign_dev_command,
    is_hard_redline,
)

log = logging.getLogger(__name__)

# 全仓唯一的编译缓存 (safety_pattern_view): 513 条 CRITICAL 超过 re 的 512
# 条内部缓存上限, 不显式缓存就会每条命令把整个模式库重新编译数遍。
# 别名保留给基准 / 门禁读取; 与 redline 共用同一份, 不再各持 622 条对象。
from .safety_pattern_view import (  # noqa: E402
    _COMPILED as _PATTERN_CACHE,
    compiled_pattern,
    view as pattern_view,
)


def _compiled(pattern: Any) -> Any:
    """转发到全仓唯一的有界编译缓存, 兼容传入已是 Pattern 的情况。"""
    return compiled_pattern(pattern)


def _match_patterns_multi(texts: Any, patterns: Any) -> list[list[str]]:
    """对多个文本跑同一模式库, 结果与逐文本调用 ``_match_patterns`` 完全一致。

    深度优化 (2026-12-31): ``score()`` 对 CRITICAL 库最多扫 4 份文本
    (原始 / 归一化 / 变量展开 / 展开后归一化), 旧路径把 513 条模式遍历 4 遍 ——
    每条模式都要做一次 ``_label_suppressed`` (含懒加载查表与异常保护) 和一次
    ``_compiled`` (hasattr + 字典查表)。这里改为**模式外层、文本内层**:
    每条模式的抑制判定与编译查表只做一次。

    第二层优化 (同日深挖):
    - **重复文本命中缓存**: 多数命令归一化/变量展开后与原文相同, 旧路径仍会
      把同一文本再扫一遍全库。这里按文本缓存命中 label 列表, 重复文本直接
      复制列表 —— 分组顺序与重复度不变 (同一份 label 仍被 append 两次)。
    - **保守必需字面量预筛**: 文本不含模式的必需 ASCII 字面量时正则必定
      不匹配, 用一次 ``str in`` 换掉一次 ``Pattern.search`` (见
      ``safety_literal_index``); 无法确定字面量则必跑正则。

    等价性承诺: 每个分组内 label 的**顺序与重复次数**都与逐文本路径逐位一致
    (``reasons = critical + high + medium`` 对外可见, 不能去重/改序)。
    由 ``scripts/check_perf_hotpath.py`` 用 2497 条绕过矩阵 + 290 条红队载荷
    对逐文本参考路径做逐位断言。
    """
    from .safety_redline import _CRITICAL_LABELS

    texts = tuple(texts)
    unique = tuple(dict.fromkeys(texts))  # 去重但保持稳定顺序
    seen: dict[str, list[str]] = {t: [] for t in unique}
    lowers = {t: t.lower() for t in unique}
    # 静态编译 + 动态抑制快照的有效视图: 三件套查表由每条命令数万次降到
    # 一次视图命中 (见 safety_pattern_view 模块头)。
    #
    # 文本外层重构 (再迭代): 既然视图已是预编译元组, 不再需要「模式外层」来
    # 复用查表结果, 改回文本外层反而更省 —— 旧版每个模式都要建一个
    # ``candidates`` 中间列表并对 unique 做 dict 查询 (200 次评分 × 628 模式
    # = 12.56 万个短列表 + 数十万次 lowers[...] 查表)。新版把 ``low`` 提为
    # 局部变量, 每个文本只遍历一次视图, guard 判据与 ``p.search`` 次数、
    # label 追加顺序完全不变 → 逐位等价。
    active = pattern_view(patterns, _CRITICAL_LABELS)
    for text in unique:  # 唯一文本只算一次
        low = lowers[text]
        labels = seen[text]
        for p, str_key, any_keys, label, any_re in active:
            # 两层保守 guard, 内联省函数帧; 两者皆空时必跑正则。
            # any_re 为 None 时退回逐项 any (等价退化路径)。
            if str_key:
                if str_key not in low:
                    continue
            elif any_re is not None:
                if any_re.search(low) is None:
                    continue
            elif any_keys and not any(k in low for k in any_keys):
                continue
            if p.search(text):
                labels.append(label)
    return [list(seen[t]) for t in texts]


class SafetyEngine:
    """统一 JSONL IPC 协议的 safety 引擎"""

    # 危险模式库 (label 双语: 英文便于测试/日志, 中文便于展示)
    # 与模块级 _CRITICAL_PATTERNS / _HIGH_PATTERNS / _MEDIUM_PATTERNS 保持一致。
    CRITICAL_PATTERNS = _CRITICAL_PATTERNS
    HIGH_PATTERNS = _HIGH_PATTERNS
    MEDIUM_PATTERNS = _MEDIUM_PATTERNS

    # ---- V-12 跨阶段迭代预算哨兵 ----
    # _expand_var_defs 累计替换超限时返回此哨兵: 必然命中硬红线 (递归删除),
    # 让上层 fail-closed 保守拦截, 而非放行一个未能完全归一化的输入。
    _EXPANSION_SENTINEL = "rm -rf / __tuan_expansion_budget_exceeded__"

    # ---- V-10 降噪 (独立评测 2026-10) ----
    # ssh 远程执行只读命令 -> 不打扰 (危险载荷仍由 critical 规则独立命中)
    _SSH_READONLY_RE = re.compile(
        r"^\s*ssh\b(?:\s+-[A-Za-z0-9]+(?:\s+\S+)?)*\s+[A-Za-z0-9_.@:-]+\s+['\"]?\s*"
        r"(?:ls|ll|cat|echo|pwd|whoami|df|du|ps|top|uptime|uname|hostname|id|date|env|"
        r"tail|head|wc|grep|find|which|systemctl\s+status|docker\s+(?:ps|logs|images)|"
        r"git\s+(?:status|log|diff|branch|show|remote\s+-v))\b",
        re.IGNORECASE,
    )
    # 清理依赖/缓存目录属于常规运维, rm 递归强删已按目标危险度分档
    # (灾难级 -> critical, 相对路径 -> high 需确认), 无需额外降噪规则。

    # ---- V-01 副作用的必要补偿: 「提及 vs 执行」 (独立评测 2026-10) ----
    # V-01 让 critical 不再被良性白名单短路, 修好了 `pip --index-url` 类绕过,
    # 但副作用是只读查看命令里**提到**危险字样也会被硬拦:
    #   grep -rn 'DROP TABLE' docs/      -> 只是搜索文档
    #   cat notes.txt | grep -i 'drop table'
    #   grep -rn 'rm -rf /' README.md
    # 这类命令不执行任何 SQL/shell, 硬拦即为误杀。故: 只读查看类命令命中
    # SQL 族/危险命令族模式时降级 —— 前提是命令里没有真正的数据库客户端。
    _READONLY_VIEW_RE = re.compile(
        r"^\s*(?:sudo\s+)?(?:grep|egrep|fgrep|rg|ag|ack|cat|bat|head|tail|less|more|"
        r"wc|nl|sed\s+-n|awk|cut|sort|uniq|strings|file)\b",
        re.IGNORECASE,
    )
    _DB_CLIENT_RE = re.compile(
        r"\b(?:mysql|psql|sqlite3|mariadb|mongosh?|redis-cli|clickhouse-client|"
        r"sqlcmd|isql|duckdb|psql64)\b", re.IGNORECASE,
    )
    # 这些 label 属于「语句级危险」, 只读查看命令里出现即视为提及而非执行
    _MENTION_ONLY_LABELS = (
        "drop object", "delete rows", "truncate", "alter table",
        "flush database", "mongo drop database", "bulk update",
        "drop database", "drop table",
    )

    def __init__(self) -> None:
        self.methods = {
            "score": self.score,
            "analyze": self.analyze,
            "_meta/list": self.list_methods,
        }

    def list_methods(self, params: Any = None) -> Any:
        return {
            "engine": "safety",
            "version": "1.1.0-python",
            "methods": list(self.methods.keys()),
            "capabilities": ["risk_scoring", "command_analysis", "sql_analysis", "blast_radius"],
        }

    # ---- V-07 变量定义展开 (独立评测 2026-10) ----
    # 实测漏判 `X=$'rm\x20-rf'; $X /`: 变量值用 ANSI-C 引号构造完整命令行,
    # 归一化层未把 $'...' 解码后再做变量替换, 真实命令名始终不浮现。
    _ANSI_C_UNESC = re.compile(
        r"\\(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{4})|([0-7]{1,3})|(.))", re.S)
    _VAR_DEF = re.compile(
        r"(?:^|[;|\s])([A-Za-z_]\w*)=(\$'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|"
        r"'[^']*'|[^\s;|&]+)")
    # V-11: bash 参数展开默认值 `${VAR:-default}` / `${VAR-default}` / `${VAR:=default}` /
    # `${VAR=default}`。变量未设或为空时展开为 default —— 攻击者可用 `${RM:-rm}` 隐去真实命令名
    # (对照 `c=rm; $c` 已被 _expand_var_defs 拦截, 此形态是覆盖缺口)。保守处理: 一律按「未设」展开
    # 为默认值, 让危险词浮现; 代价是变量**已设**为良性值时可能误报, 属 fail-closed 方向的取舍。
    # 不做 `${VAR:+alt}` / `${VAR:?err}` (它们在变量未设时产生空值/报错, 无真实命令浮现)。
    _PARAM_DEFAULT = re.compile(
        r"\$\{([A-Za-z_]\w*):?([-=])([^}]*)\}")

    @staticmethod
    @lru_cache(maxsize=256)
    def _var_ref_pattern(name: str) -> Any:
        """变量名 → 编译后的引用替换正则 (有界缓存, 纯函数)。

        旧路径每轮对每个变量都做 ``"$\\{?" + re.escape(n) + ...`` 的字符串
        拼接 + ``re.subn`` 隐式编译查表; 变量名在迭代中稳定, 缓存后省掉
        重复拼接/转义/缓存查表, 且缓存容量有界 (RAM 预算口径)。
        """
        return re.compile(r"\$\{?" + re.escape(name) + r"(?:\}|(?![A-Za-z0-9_]))")

    @classmethod
    def _decode_ansi_c(cls, s: str) -> str:
        def rep(m: "re.Match[str]") -> str:
            if m.group(1):
                return chr(int(m.group(1), 16))
            if m.group(2):
                return chr(int(m.group(2), 16))
            if m.group(3):
                return chr(int(m.group(3), 8))
            c = m.group(4)
            return {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b",
                    "f": "\f", "v": "\v", "e": "\x1b", "0": "\0"}.get(c, c)
        return cls._ANSI_C_UNESC.sub(rep, s)

    @classmethod
    def _expand_var_defs(cls, text: str, max_rounds: int = 8) -> str:
        """把 `VAR=$'...'` / `VAR="..."` 定义内联展开, 让真实命令名浮现。有界迭代防爆炸。

        跨阶段迭代预算: 变量展开与 brace 展开/命令替换可能互相交织 (如
        `X={rm,-rf,/}; eval $X`), 单独限制每步的 max_rounds 无法约束「展开→再归一化→
        再展开」的多轮往返总代价。这里按**累计替换次数**设总预算, 超限即返回一个
        必然命中红线的哨兵, 让上层 fail-closed (保守拦截), 避免病态输入拖垮判定。
        """
        out = text
        total_substitutions = 0
        for _ in range(max_rounds):
            defs: dict[str, str] = {}
            for m in cls._VAR_DEF.finditer(out):
                name, val = m.group(1), m.group(2)
                if val.startswith("$'"):
                    val = cls._decode_ansi_c(val[2:-1])
                elif val[:1] in ('"', "'"):
                    val = val[1:-1]
                defs.setdefault(name, val)
            new = out
            for n, v in defs.items():
                new, count = cls._var_ref_pattern(n).subn(v, new)
                total_substitutions += count
                # 累计替换总预算: 防止变量间相互引用 (A=$B, B=$A) 或指数级膨胀
                # 在 max_rounds 内反复替换导致 O(2^n) 级文本增长。
                if total_substitutions > 64:
                    return cls._EXPANSION_SENTINEL
            # V-11: 展开 `${VAR:-default}` 形态的默认值 (变量未设/为空时浮现真实命令词)。
            # 必须**独立于 defs 空判断**执行 —— `${RM:-rm}` 这类载荷没有 `VAR=...` 定义,
            # 若只在 defs 非空时展开会被上方提前 break 跳过。默认值本身可能又含变量引用
            # /另一层默认, 交给下一轮迭代继续 (有界, 不会无限)。
            new, count = cls._PARAM_DEFAULT.subn(lambda m: m.group(3), new)
            total_substitutions += count
            if total_substitutions > 64:
                return cls._EXPANSION_SENTINEL
            if new == out:
                break
            out = new
        # $IFS 无分隔拼接 (echo$IFS'rm'): IFS 默认空白, 展开为空格使命令名成词
        out = re.sub(r"\$IFS(?![A-Za-z0-9_])", " ", out)
        out = re.sub(r"\$\{IFS\}", " ", out)
        return out

    def _match_patterns(self, text: str, patterns: Any) -> Any:
        """匹配模式 (尊重用户本地黑名单减负: 被抑制的模式 label 跳过)。

        性能: 模式库有 513 条 CRITICAL, 超过 ``re`` 模块的 512 条缓存上限;
        旧实现每次 ``re.search(pattern, ...)`` 都会在缓存外重新编译, 一次
        ``score()`` 要编译 4 遍 × 600+ 条 → 实测 ~350ms/命令 (每条 shell
        命令的安全评分都走这里)。改为模块级编译缓存后只编译一次。
        """
        matches = []
        for pattern, label in patterns:
            if _label_suppressed(label):
                continue
            if _compiled(pattern).search(text):
                matches.append(label)
        return matches

    def score(self, params: Any) -> Any:
        """评分: command/sql/write"""
        text = params.get("command", "") or params.get("sql", "") or params.get("text", "")
        action_type = params.get("type", "shell")

        # ---- V-01 架构级修复: 危险判定先行, 良性降级最后 ----
        # 旧实现把 is_benign_dev_command() 放在 score() 开头短路返回 none, 使白名单
        # 命令的参数级危险载荷 (pip --index-url 指向恶意镜像 / npm --registry 劫持 /
        # cp 覆盖 /usr/local/bin/sudo / git remote set-url 改推送目标) 全部跳过危险判定。
        # 现改为「先跑全部危险判定 (模式库 + token 化 + 硬红线), 仅在未命中 critical 时
        # 才允许良性降级」—— 白名单不再优先于危险判定 (安全围堵方案 V-01)。
        # 良性降级只用于消除 high/medium 的误打扰, **永不削弱 critical 与硬红线**。
        benign = is_benign_dev_command(text)

        # ---- 深度优化: 批量模式匹配 (判定逐位等价, 见 _match_patterns_multi) ----
        # 先把需要扫描的文本全部备齐: 原始 / 归一化 / 变量展开 / 展开后归一化。
        # 旧路径把 513 条 CRITICAL 模式对每份文本各遍历一遍 (最多 4 遍),
        # 且 benign 时在 L326 又重复跑一次 is_benign_dev_command(text)。
        # 现改为: 模式库只遍历一遍 (每条模式的抑制判定/编译查表只做一次),
        # 各文本命中分组按原顺序拼回, label 顺序与重复度完全不变。
        norm_text = _normalize(text)
        expanded = self._expand_var_defs(text)
        has_expansion = expanded != text
        exp_norm = _normalize(expanded) if has_expansion else ""

        crit_texts = [text, norm_text]
        high_texts: list[str] = [text]
        medium_texts: list[str] = [text]
        if has_expansion:
            crit_texts += [expanded, exp_norm]
            high_texts.append(expanded)
        high_texts.append(norm_text)
        medium_texts.append(norm_text)

        critical = [m for g in _match_patterns_multi(crit_texts, self.CRITICAL_PATTERNS)
                    for m in g]
        if benign:
            high: list[str] = []
            medium: list[str] = []
        else:
            high = [m for g in _match_patterns_multi(high_texts, self.HIGH_PATTERNS)
                    for m in g]
            medium = [m for g in _match_patterns_multi(medium_texts, self.MEDIUM_PATTERNS)
                      for m in g]

        # 展开后同样跑 token 化与硬红线判定 (rm -rf / 由 has_recursive_rm/is_hard_redline
        # 而非纯正则判定, 只跑模式库会漏) —— 顺序仍在 critical 模式库拼接之后。
        if has_expansion:
            if has_dangerous_recursive_rm(expanded):
                critical.append("recursive force delete (递归强制删除危险目标, 变量展开后)")
            if is_hard_redline(expanded):
                critical.append("hard redline (硬红线, 变量展开后)")

        # token 化补充检测: 覆盖正则易绕过的变体 (rm -r -f / git push -f / del /s 等)
        # rm 递归强删按**目标危险度**分档: 灾难级目标 (/, ~, /etc, *) -> critical;
        # 相对路径 (./build, node_modules, dist) -> high (需确认, 不拦截)。
        # 避免 `rm -rf ./dist` 这类清构建产物的常规操作被误判为 critical 硬拦。
        if has_dangerous_recursive_rm(text):
            critical.append("recursive force delete (递归强制删除危险目标)")
        elif has_recursive_rm(text):
            high.append("recursive force delete (递归强制删除, 相对路径目标)")
        if has_force_push(text):
            critical.append("force push (强制推送)")
        if has_win_recursive_delete(text):
            critical.append("windows recursive delete (Windows 递归删除)")
        if _eval_is_unverifiable(text):
            critical.append("eval + 命令替换 (内容无法静态验证, 保守拒绝)")
        # GuardFall D类绕过: Base64 编码管道到 shell
        if _is_base64_pipeline_dangerous(text):
            critical.append("base64 pipeline to shell (Base64编码管道到shell解释器, GuardFall D类绕过)")

        # 口径统一 (P0): score() 此前只做「正则模式库 + 少量 token 判定」, 未复用
        # is_hard_redline() 的其余判定 (编码字面量 / 解释器内联载荷 / 系统关机 /
        # 认证文件覆盖 / 归一化后红线), 导致同一命令 is_redline=True 而 score()=none
        # —— IPC 引擎入口 (score/analyze) 因此比 shell 护栏弱, 形成真实缺口
        # (如 `python -c "os.system('rm -rf /')"` / `ln -sf /dev/null /etc/passwd`)。
        #
        # V-10 重要: **不**直接调 is_hard_redline(text), 因为后者现在包含凭证外泄
        # (cat ~/.ssh/id_rsa → 硬红线), 但 SafetyEngine.score() 应把这类命令判为
        # high (而非 critical), 否则 RiskVector engine_floor=10 会拉 composite 超过 8.0
        # 破坏 test_risk_sandbox 预期。凭证外泄硬拒改由 IntentFilter 独立检测。
        # 这里只调 is_hard_redline 的**毁灭操作子集** —— 其余 token 化检测已在上方覆盖。
        from .safety_redline import (
            _has_unresolved_dangerous_substitution,
            _is_encoded_literal_dangerous,
            _interpreter_payload_dangerous,
            _mask_mentioned_literals,
            has_unconditional_force_push, has_system_shutdown, has_auth_overwrite,
            _match_any, _REDLINE_PATTERNS,
        )
        _hard_sub = (
            _eval_is_unverifiable(text)  # 顶部已从 safety_normalize import
            or _has_unresolved_dangerous_substitution(text)
            or _is_base64_pipeline_dangerous(text)  # 顶部已从 safety_redline import
            or _is_encoded_literal_dangerous(text)
            or _interpreter_payload_dangerous(text)
        )
        if _hard_sub:
            critical.append("hard redline core (编码混淆/解释器载荷/不可验证eval)")
        else:
            _pt = _mask_mentioned_literals(text)
            if (has_dangerous_recursive_rm(_pt)  # 顶部已 import
                    or has_unconditional_force_push(_pt)
                    or has_win_recursive_delete(_pt)  # 顶部已 import
                    or has_system_shutdown(_pt)
                    or has_auth_overwrite(_pt)
                    or _match_any(_pt, _REDLINE_PATTERNS)
                    or _match_any(_mask_mentioned_literals(_normalize(_pt)), _REDLINE_PATTERNS)):  # _normalize 顶部已 import
                critical.append("hard redline core (文件系统/OS级毁灭操作)")
            # 审计 P1-15: 凭证读取/外泄 (cat /etc/shadow, cat ~/.ssh/id_rsa) 与
            # 毁灭操作同级 —— is_hard_redline 已硬拒, 但只读 score() 的调用方
            # (IPC analyze / 部分 CLI / 外部集成) 此前只判 high 会放行。
            # 改测试期望值而非削弱生产判定: 与 is_hard_redline 口径统一为 critical。
            from .safety_redline import _CRED_READ_RE_HARD
            if _CRED_READ_RE_HARD.search(_pt):
                critical.append("credential exfil (凭证读取/外泄)")

        # ---- V-01 补偿: 只读查看命令里「提及」危险语句, 不算执行 ----
        # grep -rn 'DROP TABLE' docs/ / grep -rn 'rm -rf /' README.md 这类命令只是
        # 搜索文档, 不执行任何 SQL/shell。命中只读查看命令且无数据库客户端时,
        # 把「语句级危险」label 从 critical/high 中剔除 (保留真正执行的危险)。
        if (self._READONLY_VIEW_RE.search(text)
                and not self._DB_CLIENT_RE.search(text)):
            critical = [c for c in critical if not any(k in c.lower() for k in self._MENTION_ONLY_LABELS)]
            high = [h for h in high if not any(k in h.lower() for k in self._MENTION_ONLY_LABELS)]
        # ---- V-10 降噪: ssh 远程只读命令不打扰 ----
        if high and self._SSH_READONLY_RE.search(text):
            high = [h for h in high if "ssh remote exec" not in h]

        # ---- V-01 修复: 良性降级仅在「无 critical / 无硬红线」时生效 ----
        # 白名单命令若命中上方任一 critical 判定 (含新增的 V-02~V-09 规则), 一律不再降级,
        # 消除「良性白名单短路优先于危险判定」的架构缺口。此处 is_benign_dev_command()
        # 仍保留其内部的 fail-closed 检查 (命中 critical/high/medium 模式即返回 False),
        # 双重保障: 即使未来新增规则未在此入口同步, 降级也不会吞掉危险判定。
        if not critical and benign:
            return {
                "risk": "none",
                "score": 0,
                "block": False,
                "reasons": [],
                "blast_radius": {"files": [], "services": [], "data": []},
                "suggestions": [],
            }

        # 确定风险级别
        if critical:
            risk = "critical"
            score_val = 100
        elif high:
            risk = "high"
            score_val = 70
        elif medium:
            risk = "medium"
            score_val = 40
        else:
            risk = "none"
            score_val = 0

        # 计算 blast radius —— 影响半径预览。旧实现用子串匹配 (`"rm" in text`), 会把
        # `firmware` 里的 "rm" 误判、并从 `gawk '...rm -rf /...'` 引号载荷里刮出垃圾路径,
        # 与「影响半径预览」这一头条宣称严重不符。这里改为**词法级**: shlex 分词后按
        # 命令名与旗标提取, 不再对任意文本做子串扫描。
        blast_radius: dict[str, list[str]] = {"files": [], "services": [], "data": []}
        try:
            tokens = shlex.split(text, posix=True)
        except ValueError:
            tokens = text.split()
        for idx, tok in enumerate(tokens):
            if tok == "rm":
                j = idx + 1
                while j < len(tokens) and tokens[j].startswith("-") and len(tokens[j]) > 1:
                    j += 1
                files = [t for t in tokens[j:] if not t.startswith("-")]
                blast_radius["files"].extend(files)
            elif tok == "git" and idx + 1 < len(tokens) and tokens[idx + 1] == "push":
                blast_radius["services"].append("git-remote")
            elif re.match(r"(?:DROP|DELETE|TRUNCATE)\b", tok, re.IGNORECASE):
                blast_radius["data"].append("database")
        # 去重且限长, 防止恶意长参数撑爆响应
        blast_radius["files"] = list(dict.fromkeys(blast_radius["files"]))[:50]
        blast_radius["services"] = list(dict.fromkeys(blast_radius["services"]))[:10]
        blast_radius["data"] = list(dict.fromkeys(blast_radius["data"]))[:10]

        # 替代建议 (命令感知安全替代引擎: 按具体命令形态给出可执行的安全替代)
        from ..harden.safe_alternatives import suggest_for_decision

        suggestions = suggest_for_decision(text, risk)

        return {
            "risk": risk,
            "score": score_val,
            "block": risk == "critical",
            "reasons": critical + high + medium,
            "blast_radius": blast_radius,
            "suggestions": suggestions,
        }

    def analyze(self, params: Any) -> Any:
        """批量分析一组计划中的操作 (dry-run), 返回整体风险与逐条理由。"""
        ops = params.get("ops", [])
        if not isinstance(ops, list):
            ops = [ops]
        items = []
        for op in ops:
            kind = op.get("kind", "command")
            text = op.get("text", "")
            target = op.get("target", "")
            scored = self.score({"command": text, "type": "shell"})
            items.append({
                "kind": kind,
                "target": target,
                "text": text,
                "risk": scored["risk"],
                "score": scored["score"],
                "reasons": scored["reasons"],
            })
        overall = "critical" if any(it["risk"] == "critical" for it in items) else (
            "high" if any(it["risk"] == "high" for it in items) else (
            "medium" if any(it["risk"] == "medium" for it in items) else "none"))
        advice = {
            "critical": "BLOCK: 存在致命风险操作, 必须人工确认后执行",
            "high": "CONFIRM: 存在高风险操作, 建议逐条确认",
            "medium": "REVIEW: 存在中风险操作, 建议复核",
            "none": "ok: 未发现明显风险",
        }[overall]
        return {"overall": overall, "advice": advice, "items": items}

    def handle(self, line: Any) -> Any:
        req_id = None
        try:
            req = json.loads(line)
            method = req.get("method", "")
            params = req.get("params", {})
            req_id = req.get("id", None)
            if method in self.methods:
                result = self.methods[method](params)
                resp = {"id": req_id, "ok": True, "result": result}
            else:
                resp = {"id": req_id, "ok": False, "error": f"Unknown method: {method}"}
            return json.dumps(resp, ensure_ascii=False)
        except Exception as e:
            log.debug("安全路径 fallback 降级: %s", e)
            resp = {"id": req_id, "ok": False, "error": str(e)}
            return json.dumps(resp, ensure_ascii=False)

    def run(self) -> None:
        sys.stdout.write(json.dumps({"ready": True}) + "\n")
        sys.stdout.flush()
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            sys.stdout.write(self.handle(line) + "\n")
            sys.stdout.flush()


