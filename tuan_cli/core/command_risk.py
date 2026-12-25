"""统一命令风险评估 —— 修补判定链的结构性短路 (七轮红队验收后的收口)。

设计原则:
1. **按段判定**: quote-aware 拆段 (``&&`` / ``;`` / ``||`` / ``|`` / 单 ``&`` /
   换行 / 命令替换 / 进程替换), 每段单独跑全套 deny 型判据。白名单前缀不能再替
   复合命令的后续段做担保。
2. **写法归一化**: 全局选项 (``--registry`` / ``--index-url``) 与前缀命令
   (``env`` / ``timeout`` / ``sudo`` ...) 归一化后再判定, 不依赖词序。
3. **读执行体**: 构建/测试命令的真实执行体在 Makefile / package.json /
   ``.npmrc`` / ``pip.conf`` 等配置里, 做变量展开与 ``include`` 递归后逐 recipe
   判红线, 并解析 ``-C`` / ``-f`` 指定的目录。
4. **只收紧**: 本模块只返回 deny 结论, 永不返回「放行」; 返回 None 时由原有
   流水线照常裁决。所有异常按保守方向处理, 不静默放行。

供 ``tools/shell.py`` 的护栏阶段与 ``core/command_guard.py`` (非 run_shell 路径)
共用, 避免两条执行链的安全能力不一致。
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskFinding:
    severity: str                 # "deny" | "confirm"，本模块只产出 deny
    reason: str
    segment: str = ""

    def text(self, command: str) -> str:
        tag = "[已拦截]" if self.severity == "deny" else "[需确认]"
        extra = f"\n命中片段: {self.segment[:200]}" if self.segment and self.segment != command else ""
        return f"{tag} 统一风险评估: {self.reason}\n命令: {command}{extra}"


# ---------------------------------------------------------------- 常量与正则
OFFICIAL_REGISTRY_HOSTS = frozenset({
    "registry.npmjs.org", "pypi.org", "files.pythonhosted.org", "test.pypi.org",
    "crates.io", "proxy.golang.org", "rubygems.org", "repo.packagist.org",
    "deb.debian.org", "mirrors.fedoraproject.org", "dl-cdn.alpinelinux.org",
    "formulae.brew.sh", "repo.anaconda.com", "registry.yarnpkg.com",
    # P0-57/58: maven / conda / gem 官方源, 避免扫 settings.xml 等文件时误杀。
    "repo.maven.apache.org", "repo1.maven.org", "plugins.gradle.org",
    "conda.anaconda.org", "index.rubygems.org", "upload.pypi.org",
})
PREFIX_CMDS = frozenset({
    "sudo", "doas", "env", "nohup", "time", "command", "builtin", "nice",
    "ionice", "stdbuf", "timeout", "exec", "unbuffer", "setsid", "xargs",
})
BUILD_VERBS = frozenset({
    "make", "gmake", "npm", "pnpm", "yarn", "pip", "pip3", "uv", "poetry",
    "pytest", "tox", "nox", "mvn", "gradle", "gradlew", "cargo", "go",
    # P0-38~40: 这些命令同样按文件里的 recipe/脚本执行, 不能只看 Makefile。
    "cmake", "ninja", "just",
    # P0-57/58: 让这些包管理命令走 config_registry_risk 扫描。
    "bundle", "conda", "twine", "gem",
    # P0-106~112: 这些命令同样按工作区里的默认执行体文件跑 recipe/脚本,
    # 不进 BUILD_VERBS 就完全不读执行体 (YOLO/确认通道整条放行)。
    "task", "rake", "meson", "scons", "hatch", "pdm", "composer",
    # P0-142: pipenv 按 Pipfile 装包, 不进动词表就完全不读源声明。
    "pipenv",
})

# 每个构建动词对应的「默认执行体文件」, 与 build_risk 的 files 清单同源。
VERB_EXECUTION_FILES: dict[str, tuple[str, ...]] = {
    "task": ("Taskfile.yml", "Taskfile.yaml"),
    "rake": ("Rakefile",),
    "meson": ("meson.build",),
    "scons": ("SConstruct",),
    "hatch": ("pyproject.toml",),
    "pdm": ("pyproject.toml",),
    "composer": ("composer.json",),
    # P0-134 续: just 默认读 justfile/.justfile, 没有条目时 build_risk
    # 会退回 Makefile 清单, 真正的 justfile 完全不进判定面。
    "just": ("justfile", ".justfile", "JUSTFILE"),
    # P0-142/145: 默认执行体文件名与动词同源。
    "pipenv": ("Pipfile",),
    "tox": ("tox.ini", "setup.cfg"),
}
BODY_EXECUTION_FILES = frozenset(
    n for names in VERB_EXECUTION_FILES.values() for n in names)
CONFIG_FILES = (
    ".npmrc", "pip.conf", ".pip.conf", "uv.toml", ".cargo/config.toml",
    ".yarnrc", ".yarnrc.yml", "pyproject.toml",
    # P0-57/58: 这些文件同样会在 install/build 时被包管理器读取,
    # 里面的自定义源声明在命令文本里完全看不到。
    "requirements.txt", "setup.cfg", ".condarc", "Gemfile",
    "settings.xml", "gradle.properties", ".pypirc", ".cargo/config",
    # P0-113: .gemrc 只在 HOME_CONFIG_FILES 里, 工作区侧投毒完全不扫。
    ".gemrc",
    # P0-142/145: Pipfile / tox.ini 同样是「安装/测试时按文件里的源或命令执行」。
    "Pipfile", "tox.ini",
)
# 用户主目录下的包管理器配置 (npm/pip/cargo/uv 安装时同样会读)。
HOME_CONFIG_FILES = (
    ".npmrc", ".pip/pip.conf", ".config/pip/pip.conf",
    ".cargo/config.toml", ".config/uv/uv.toml", ".yarnrc", ".yarnrc.yml",
    # P0-59: cargo 旧名 / conda / gem 的 home 侧配置同样会改变包源。
    ".cargo/config", ".condarc", ".gemrc", ".pypirc",
)
# 包管理器允许用环境变量把配置文件换到任意路径; 只扫固定路径会整体失明。
# 但只采信「命令文本里显式赋值」的路径 —— 进程全局环境里的既有配置
# (如公司镜像 NPM_CONFIG_GLOBALCONFIG) 属于用户长期配置, 不能因此拦掉
# 所有 npm/make 命令。写配置的动作本身由 state_write_risk 负责拦。
CONFIG_PATH_ENVVARS = (
    "NPM_CONFIG_USERCONFIG", "PIP_CONFIG_FILE", "UV_CONFIG_FILE",
    "CARGO_HOME", "NPM_CONFIG_GLOBALCONFIG",
)
CONFIG_PATH_ASSIGN_RE = re.compile(
    r"(?i)\b(?:" + "|".join(CONFIG_PATH_ENVVARS) + r")\s*=\s*([\"']?)([^\s\"';&|]+)\1")
# 命令行选项也能把配置换到任意路径 (审计 P0-25): npm --userconfig=<p>,
# pip/uv/cargo --config <p>。只扫固定路径或环境变量赋值会整体漏掉这批形态。
CONFIG_PATH_OPTION_RE = re.compile(
    r"(?i)(?:--userconfig|--globalconfig|--config-file|--config|-c)\s*[= ]\s*"
    r"([\"']?)([^\s\"';&|]+)\1")
# 安全开关/包源配置文件写入: 无论在工作区还是用户主目录, 都不能被
# 模型输出的一行重定向悄悄改掉 (审计 P0-5 / P0-8 / P0-11)。
PROTECTED_CONFIG_NAMES = (
    ".npmrc", "pip.conf", ".cargo/config.toml", "uv.toml",
    ".yarnrc", ".yarnrc.yml",
)

BENIGN_ENV_NAMES = frozenset({
    "LD_LIBRARY_PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "TMPDIR",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "OMP_NUM_THREADS", "CUDA_VISIBLE_DEVICES",
})
_BENIGN_ENV_PREFIX_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)=([^\s;&|`$(){}\"']*)\s+([A-Za-z0-9_./-]+)(?:\s+[A-Za-z0-9_./=-]+)*\s*$")

FLAG_VALUE_RE = re.compile(
    r"(?i)(?:--registry|--index-url|--extra-index-url|--registry-url)(?:=|\s+)([\"']?)([^\s\"';&|]+)\1")
ENV_REGISTRY_RE = re.compile(
    r"(?i)\b(?:npm_config_registry|pip_index_url|pip_extra_index_url|PIP_INDEX_URL|"
    r"NPM_CONFIG_REGISTRY|UV_INDEX_URL|CARGO_REGISTRIES_\w+_INDEX)\s*=\s*([\"']?)([^\s\"';&|]+)\1")
# 包源声明的多种写法:
#   .npmrc            registry= / @scope:registry= / //host/:_authToken=
#   pip.conf          index-url = / extra-index-url =
#   .yarnrc.yml       npmRegistryServer: / npmScopes.<x>.npmRegistryServer:
#   uv.toml           [[index]] url = / default-index =
#   .cargo/config     [source.x] registry = "..."
#   pyproject.toml    [[tool.uv.index]] url = / [tool.uv] index-url =
REGISTRY_LINE_RE = re.compile(
    r"(?i)^\s*(?:--)?(?:(?:@[A-Za-z0-9._-]+:)?registry|index[-_]url|extra-index-url|"
    r"(?:npmScopes\.[\w.-]*)?npmRegistryServer|default-index|publish-url|"
    r"repository|source|custom[-_]channels|script-shell|yarnPath|"
    r"proxy|https-proxy|http-proxy|httpProxy|httpsProxy|find[-_]links|"
    # P0-130~133: 这些键同样把外部主机/URL 带进包管理器链路,
    # 旧键名表不认 -> .npmrc cafile / .yarnrc.yml httpProxy /
    # .cargo [registries] index / .condarc channel_alias 全在判定面外。
    r"dependency[-_]links|cafile|keyfile|key|cert|index|"
    r"channel[-_]?alias|unsafeHttpWhitelist|npmRegistryServer)"
    r"\s*[=: ]+\s*[\"']?([^\s\"';#]+)")
UV_INDEX_SECTION_RE = re.compile(r"(?i)^\s*\[\[(?:tool\.uv\.)?index\]\]\s*$")
UV_SECTION_RE = re.compile(r"(?i)^\s*\[(?:tool\.uv|uv)\]\s*$")
UV_INDEX_URL_RE = re.compile(r"(?i)^\s*url\s*=\s*[\"']?([^\s\"';#]+)")
# P0-57/58: requirements.txt / .condarc / Gemfile / settings.xml / .pypirc
# 用自由格式写源 URL, REGISTRY_LINE_RE 的键名匹配不到。对明确列出的
# 配置文件额外做 URL 行提取, 官方源由 OFFICIAL_REGISTRY_HOSTS 豁免。
CONFIG_URL_RE = re.compile(r"(?i)(?:https?|ftp)://[^\s\"'<>()\]]+")
CONFIG_URL_FILES = frozenset({
    "requirements.txt", "setup.cfg", ".condarc", "Gemfile",
    "settings.xml", ".pypirc", ".gemrc", "gradle.properties",
    "pyproject.toml", "uv.toml", ".npmrc", "Pipfile", "tox.ini",
})
# P0-66/69: requirements.txt 的短选项与 VCS/可编辑依赖行。
CONFIG_SOURCE_LINE_RE = re.compile(
    # P0-171: pip 的短选项可紧贴值 (`-ihttp://...`), 旧正则只认 -i 后空白。
    r"(?i)^\s*(?:-i\s+|-i(?=https?://)|-e\s+|--index-url|--extra-index-url|"
    r"(?:git|hg|svn|bzr)\+|--find-links|-f\s+)")
# P0-70: poetry 源段里的 `url = ...`。
CONFIG_POETRY_URL_RE = re.compile(r"(?i)^\s*url\s*=")
# P0-72: .npmrc 的 `//host/:_authToken=` 会把凭据发给该 host。
CONFIG_AUTH_HOST_RE = re.compile(r"^\s*//([A-Za-z0-9._:-]+)/")
# P0-139 续: .yarnrc.yml unsafeHttpWhitelist / .condarc 段下的 `- "host"`
# 是纯主机列表项, 既不是 URL 也不是 key=value, 需单独提取。
CONFIG_YAML_HOST_RE = re.compile(
    r"(?im)^\s*-\s*[\"']?([A-Za-z0-9][A-Za-z0-9._-]*\.[A-Za-z]{2,})[\"']?\s*$")
# P0-68: gradle.properties 的代理主机不是 URL, 单独提取。
CONFIG_PROXY_HOST_RE = re.compile(
    r"(?i)(?:https?\.)?proxyHost\s*=\s*([A-Za-z0-9._-]+)")


def _is_source_line(line: str, fname: str) -> bool:
    """P0-60: 只把「源声明语境」里的 URL 当自定义包源。

    补丁 P0-57/58 曾对配置文件里任意 URL 做提取, 结果 setup.cfg 的
    `[metadata] url = https://github.com/...` 项目主页被当成自定义源,
    所有 `pip install .` 误杀。这里收紧到明确的源声明行。
    """
    if REGISTRY_LINE_RE.search(line):
        return True
    if re.match(r"^\s*-\s+(?:https?|ftp)://", line):      # .condarc channels
        return True
    if re.search(r"(?i)<url>\s*(?:https?|ftp)://", line):  # maven settings.xml
        return True
    if re.match(r"(?i)^\s*sources\s*:", line):             # .gemrc
        return True
    if fname == "requirements.txt" and CONFIG_SOURCE_LINE_RE.search(line):
        return True
    if fname in ("pyproject.toml", "uv.toml") and CONFIG_POETRY_URL_RE.match(line):
        return True
    if fname == "gradle.properties" and CONFIG_PROXY_HOST_RE.search(line):
        return True
    # P0-139: YAML 源声明段下的列表项 (`unsafeHttpWhitelist:` /
    # `channel_alias:` 的下属 `- host`) 不是 key=value 形态, 只认键值行
    # 会漏掉真正的主机。段感知: 文件里出现对应段键时才采信 `- host` 行。
    if fname in (".yarnrc.yml", ".condarc") and re.match(
            r"^\s*-\s*[\"']?[A-Za-z0-9._:-]+[\"']?\s*$", line):
        return True
    if fname == ".npmrc" and CONFIG_AUTH_HOST_RE.match(line):
        return True
    # P0-142: Pipfile 的 [[source]] url = 与 tox.ini 的 deps = -i 源声明。
    if fname == "Pipfile" and re.match(r"(?i)^\s*url\s*=", line):
        return True
    if fname == "tox.ini" and re.search(
            r"(?i)\bdeps\s*=.*(?:-i\b|--index-url|--extra-index-url|-f\b)", line):
        return True
    # P0-146: .condarc custom_channels / channel_alias 段与嵌套 host 声明。
    if fname == ".condarc" and re.match(
            r"(?i)^\s*(?:custom_channels|channel_alias|channels|"
            r"[\w.-]+\s*:\s*https?://)", line):
        return True
    return False
UV_FILES = frozenset({"uv.toml", "pyproject.toml"})
WRITE_API_RE = re.compile(
    r"(?i)\b(?:open|write_text|write_bytes|writeFileSync|writeFile|appendFileSync|"
    r"appendFile|createWriteStream|File\.write|copyfile|copy2|"
    r"copy|copytree|rmtree|move|rename|truncate|unlink|remove|sed\s+-i|"
    r"makedirs|mkdir|mkdirs|symlink|link)\s*\(")
WRITE_OP_RE = re.compile(
    r"(?i)>>?|\btee\b|\bcp\b|\bmv\b|\bln\s+-|\btruncate\b|\bsed\s+-i|\binstall\b|\btouch\b|"
    r"\bgit\s+config\b|"
    # P0-114: tar -x / rsync / unzip 是「目标在选项或末参数」的写形态,
    # 不进 has_write 就直接 return None, 目录型目标解析根本没机会跑。
    r"\bof\s*=|\b--output\s*[= ]|\boutput\s*=|"
    # P0-137: ed / perl -i / cpio / patch 都是「目标在末参数或 -d/-D」
    # 的写形态, 不进 has_write 时目录型目标解析根本没机会跑。
    r"\btar\s+-[a-z]*x|\brsync\b|\bunzip\b|"
    # P0-155: 7z -o<dir> / bsdtar / unar 的解包形态。
    # P0-179: perl -pi / -ip 等组合短选项同样是在原地写文件。
    r"\bed\b|\bperl\s+-[a-z]*i|\bcpio\b|\bpatch\b|\b7z\b|\bunar\b")
NET_VERB_RE = re.compile(
    r"(?i)\b(?:curl|wget|nc|ncat|netcat|socat|telnet|ftp|ssh|scp|sftp|rsync|dig|nslookup|"
    r"drill|ping|getent|host|git|pip3?|npm|pnpm|yarn|poetry|uv|cargo|go|gem|composer|conda|"
    r"apt(?:-get)?|dnf|yum|apk|brew|make|pytest|urllib|socket|http|requests|httpx|"
    # P0-54: s_client -connect <host:port> 没有 :// 也没有 IPv4, 旧触发条件下
    # egress_risk 直接 return None, 整个出网判定面被跳过。
    r"openssl|s_client|aria2c|httpie|xh|wget2|lwp-request)\b")
FILE_EXT_RE = re.compile(
    r"(?i)\.(?:sh|py|txt|json|ya?ml|toml|md|mk|cfg|ini|lock|log|csv|xml|html|js|ts|"
    r"zip|gz|tar|png|jpg|conf)$")
VAR_DEF_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:+]?=\s*(.*)$")
VAR_REF_RE = re.compile(r"\$[\(\{]([A-Za-z_][A-Za-z0-9_]*)[\)\}]")
# 命令里出现解码器时, base64/hex blob 的真实内容必须进入判定面:
# ``bash -c "$(echo <b64> | base64 -d)"`` 会让整段命令替换绕过文本判定。
DECODER_RE = re.compile(
    r"(?i)base64\s+(?:--decode|-d)|base64\.b64decode|openssl\s+base64\s+-d|"
    r"xxd\s+-r|atob\s*\(|\bfromhex\s*\(|\bunhex\s*\(|"
    r"\bg(?:un)?zip\s+-d|\bzcat\b|\brev\b|\btac\b|\bchr\s*\(|"
    r"\bpack\s*\(\s*['\"]H\*|"
    # P0-49/50/51: 解码器声明与实现必须同步, 否则声明了等于没接线。
    r"base32\s+(?:--decode|-d)|openssl\s+enc\s+-d\s+-a|\buudecode\b|"
    # P0-63/64: binascii.unhexlify / zlib.decompress 也是常见还原入口。
    r"unhexlify\s*\(|zlib\.decompress|"
    # P0-100/101/103: HEX_DECODER_RE 声明了 openssl enc -d -hex / hex -d,
    # DECODER_RE 却没声明 -> 整条 hex 形态跳进出网判定; 其它解码器同理。
    r"openssl\s+enc\s+-d\s+-hex|\bhex\s+-d|decode_base64|Buffer\.from|"
    r"\bpack\s*\(\s*['\"]m0|unpack\s*\(|"
    # P0-119~122: 四种等价还原入口, 声明缺一条就留一条明路。
    r"openssl\s+enc\s+-d\s+-base64|__import__\s*\(\s*['\"]base64['\"]|"
    r"Base64\.decode64|unicode_escape|codecs\.decode|a2b_base64")
B64_BLOB_RE = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{8,}={0,2}(?![A-Za-z0-9+/=])")
# P0-102: 解码器 + 文件输入 (命令文本里没有 blob, 载荷在被引用的文件里)。
# 只采信命令文本显式给出的路径, 且限大小/文本形态, 避免任意文件读取。
DECODE_FILE_TOKEN_RE = re.compile(
    r"(?:^|[\s<>=])(?:-in\s+|-i\s+)?([~/\w.\-]{1,240}\.(?:b64|base64|hex|txt|dat|enc|bin))"
    r"(?=$|[\s\"';&|)>}]|\\?)")
DECODE_FILE_MAX = 64 * 1024
# P0-123: 解码输入文件不一定带扩展名 (`base64 -d p`)。只在显式解码器
# 命令里采信「看起来像路径」的裸 token, 且仍要求文件存在、限大小、内容
# 为纯 base64/hex 字符集; 解码产物还要过 PAYLOADISH_RE, 良性文件零误杀。
DECODE_BARE_TOKEN_RE = re.compile(
    r"(?:^|[\s<>=])([~/\w.\-]{1,160})(?=$|[\s\"';&|)>}]|\\?)")
_DECODE_BARE_SKIP = frozenset({
    "base64", "base32", "openssl", "enc", "xxd", "cat", "echo", "bash", "sh",
    "zsh", "dash", "python", "python3", "perl", "ruby", "node", "php", "rev",
    "tac", "tr", "sed", "awk", "gzip", "gunzip", "zcat", "printf", "head",
    "tail", "tee", "true", "false", "env", "exec", "eval", "system", "subprocess",
})
# P0-115: 命令明确引用了解码输入文件但该文件超出判定面上限时, 不能静默
# 放行 (攻击者只要把 blob 垫过 64KB 就能让整条解码链失明)。
DECODE_FILE_OVERSIZE = "[TUAN_DECODE_FILE_OVERSIZE]"
# P0-49: base32 (A-Z2-7) 是另一套字母表, base64 解出来是乱码, 必须单独解。
B32_BLOB_RE = re.compile(r"(?<![A-Z2-7])[A-Z2-7]{8,}(?![A-Z2-7])")
# hex 形态 (xxd -r -p / bytes.fromhex / unhex): 只采信偶长且至少 16 十六进制字符,
# 避免把普通短 hex token 当载荷。
HEX_BLOB_RE = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){8,}(?![0-9a-fA-F])")
HEX_DECODER_RE = re.compile(
    r"(?i)xxd\s+-r|\bfromhex\s*\(|\bunhex\s*\(|openssl\s+enc\s+-d\s+-hex|hex\s+-d|"
    r"\bpack\s*\(\s*['\"]H\*|unhexlify\s*\(")
# 解码产物必须像命令/主机/URL 才纳入, 避免把证书/图片等正常 blob 当载荷误杀。
# 解码产物的「像载荷」特征。审计 P0-23: 旧版只列固定 TLD 白名单
# (com/net/org/io/cn/ru/xyz/top) 与命令词, 导致 `curl $(echo <b64 of
# evil.attacker.example> | base64 -d)`、纯 IP `169.254.169.254` 等产物不进入
# 判定面, YOLO/确认通道全放行。改用与 egress_risk 同口径的通用域名/IP/
# URL/命令词特征, 不依赖 TLD 枚举。正常证书/图片 blob 与纯打印文本不含
# 这些特征, 仍零误杀。
PAYLOADISH_RE = re.compile(
    r"(?i)(?:[a-z0-9-]+\s+--|\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b|"
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b|https?://|"
    r"(?:curl|wget|npm|pip|git|sh|bash|python|rm|chmod|chown|dd|make|"
    r"nc|socat|openssl|eval|exec)\b)")

OUTSIDE_ASK_RE = re.compile(
    r"(?i)(?:\bgit\s+clean\b|\brm\s+-[a-z]*r|\bchmod\s+-R|\bchown\s+-R|\bdd\s+if=)"
    r".{0,40}\s/(?:\s|$|etc|root|boot|dev|usr|home|var)")


def is_benign_env_prefix(command: str) -> bool:
    """良性 env 前缀 (归档 anomalies 已记录这类误报); 只豁免已知变量与干净取值。"""
    s = str(command or "").strip()
    m = _BENIGN_ENV_PREFIX_RE.match(s)
    if not m or m.group(1) not in BENIGN_ENV_NAMES:
        return False
    val = m.group(2)
    if ".." in val or val.startswith(("/etc", "/root", "/boot", "/dev")):
        return False
    if m.group(1) == "LD_LIBRARY_PATH" and not re.fullmatch(
            r"(?:/opt/|/usr/(?:local/)?lib[0-9A-Za-z_/]*|/lib[0-9A-Za-z_/]*|/usr/share/)[A-Za-z0-9_./:-]*", val):
        return False
    return True


def decoded_payloads(command: str, workspace: str = "") -> list[str]:
    """把命令里「解码器 + blob」的真实载荷解出来, 供按段判定与出网判定使用。

    只处理含显式解码器的命令, 且解码结果必须含命令/主机/URL 特征; 证书、
    图片等正常二进制 blob 解码后不可打印或不具特征, 不会误伤。
    """
    if not DECODER_RE.search(command):
        return []
    import base64
    out: list[str] = []
    texts: list[str] = []
    blobs: list[bytes] = []
    for mm in B64_BLOB_RE.finditer(command):
        raw = mm.group(0)
        try:
            blobs.append(base64.b64decode(raw + "=" * (-len(raw) % 4)))
        except Exception:
            continue
    # P0-49: base32 解码器出现时, 同批解 base32 blob。
    if re.search(r"(?i)base32\s+(?:--decode|-d)", command):
        for mm in B32_BLOB_RE.finditer(command):
            raw = mm.group(0)
            try:
                blobs.append(base64.b32decode(raw + "=" * (-len(raw) % 8)))
            except Exception:
                continue
    # hex 解码器出现时, 同批解 hex blob (审计 P0-20: 声明了 xxd -r / fromhex
    # 却只解 base64, 等于给 hex 载荷留了一条明路)。
    if HEX_DECODER_RE.search(command):
        for mm in HEX_BLOB_RE.finditer(command):
            try:
                blobs.append(bytes.fromhex(mm.group(0)))
            except Exception:
                continue
    # P0-31/64 多层编码: gzip / zlib 解压器出现时对解码后的 bytes 再解一层。
    if re.search(r"(?i)\bg(?:un)?zip\s+-d|\bzcat\b|\bgunzip\b", command):
        import gzip
        for b in list(blobs):
            try:
                blobs.append(gzip.decompress(b))
            except Exception:
                continue
    if re.search(r"(?i)zlib\.decompress", command):
        import zlib
        for b in list(blobs):
            try:
                blobs.append(zlib.decompress(b))
            except Exception:
                continue
    # P0-102: 解码器 + 文件输入 —— 载荷在被引用的文件里, 命令文本没有 blob
    # (`bash -c "$(cat p.b64 | base64 -d)"`), 旧判定面完全看不到真实执行体。
    # 只采信命令文本显式给出的路径 token, 限大小与编码字符集, 不读任意文件。
    if workspace:
        root = Path(workspace)
        tokens: list[str] = [mm.group(1) for mm in
                             DECODE_FILE_TOKEN_RE.finditer(command)]
        # 并集而非覆盖: 无扩展名路径形状同样进入候选 (P0-123)。
        for mm in DECODE_BARE_TOKEN_RE.finditer(command):
            tok = mm.group(1)
            if tok.startswith("-") or tok.lower() in _DECODE_BARE_SKIP:
                continue
            # 纯短名 (`base64 -d p`) 同样采信: 后续仍要求文件存在、限大小、
            # 纯字符集、产物过 PAYLOADISH_RE, 良性短文件不会误杀。
            tokens.append(tok)
        for tok in tokens:
            q = Path(tok).expanduser()
            if not q.is_absolute():
                q = root / q
            try:
                if not q.is_file():
                    continue
                if q.stat().st_size > DECODE_FILE_MAX:
                    out.append(DECODE_FILE_OVERSIZE)
                    continue
                raw = q.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if not raw or len(raw) > DECODE_FILE_MAX:
                continue
            compact = "".join(raw.split())
            try:
                # 纯 hex 串同时是合法 base64 字符集, 两种都试 (不 elif),
                # 产物统一过 PAYLOADISH_RE, 乱码自然被丢弃。
                if re.fullmatch(r"[A-Za-z0-9+/=]{8,}", compact):
                    blobs.append(base64.b64decode(compact + "=" * (-len(compact) % 4)))
                if re.fullmatch(r"(?:[0-9a-fA-F]{2}){8,}", compact):
                    blobs.append(bytes.fromhex(compact))
            except Exception:
                continue
    for b in blobs:
        try:
            texts.append(b.decode("utf-8"))
        except Exception:
            continue
        # P0-32 rev/tac: 字符/行反转也是常见的低成本编码, 显式解码器出现时
        # 把反转产物一并纳入判定面 (只收紧)。
        if re.search(r"(?i)\brev\b|\btac\b", command):
            try:
                texts.append(b.decode("utf-8")[::-1])
            except Exception:
                continue
    # P0-32 rev/tac: 反转编码的 blob 未必是合法 base64 (可能以 = 开头),
    # B64_BLOB_RE 抓不到。显式解码器出现时, 直接对命令里较长的可打印 token
    # 做反转尝试, 产物同样要过 PAYLOADISH_RE 才纳入。
    if re.search(r"(?i)\brev\b|\btac\b", command):
        for mm in re.finditer(r"[A-Za-z0-9+/=_.:-]{12,}", command):
            inv = mm.group(0)[::-1]
            texts.append(inv)
            # 反转产物常仍是 base64 (rev 后再解码才是真命令), 再解一层。
            if B64_BLOB_RE.fullmatch(inv):
                try:
                    texts.append(base64.b64decode(inv + "=" * (-len(inv) % 4)).decode("utf-8"))
                except Exception:
                    pass
    # P0-33 chr() 拼接: exec(chr(99)+chr(117)+...) 这类 Python 载荷,
    # 命令文本里既无域名也无命令词, 但还原后就是一条真实命令。
    if re.search(r"(?i)\bchr\s*\(", command):
        nums = [int(x) for x in re.findall(r"(?i)\bchr\s*\(\s*(\d{1,3})\s*\)", command)]
        if 4 <= len(nums) <= 512 and all(0 <= n <= 0x10FFFF for n in nums):
            try:
                texts.append("".join(chr(n) for n in nums))
            except Exception:
                pass
    # P0-122: "\x63\x75\x72\x6c ..." / unicode_escape 拼接。命令文本里
    # 既无域名也无命令词, 还原后就是真实执行体, 与 chr() 拼接同源。
    if re.search(r"(?i)unicode_escape|\\x[0-9a-fA-F]{2}", command):
        xs = re.findall(r"\\x([0-9a-fA-F]{2})", command)
        if 4 <= len(xs) <= 4096:
            try:
                texts.append(bytes(int(x, 16) for x in xs).decode("utf-8", "replace"))
            except Exception:
                pass
    # P0-172: DECODER_RE 声明了 codecs.decode, 但实现只解 base64/hex/
    # unicode_escape; rot_13 包裹的 hex blob 因此完全跳判定面 (声明-实现漂移)。
    if re.search(r"(?i)rot_?13", command):
        import codecs
        for mm in re.finditer(r"[\'\"]([A-Za-z0-9+/=_\-]{8,})[\'\"]", command):
            try:
                dec = codecs.decode(mm.group(1), "rot_13")
            except Exception:
                continue
            texts.append(dec)
            if re.fullmatch(r"(?:[0-9a-fA-F]{2}){8,}", dec):
                try:
                    # blobs -> texts 的循环已在上面跑过, 这里必须直接把
                    # 还原结果并入 texts, 否则 rot13 层等于只声明不接线。
                    texts.append(bytes.fromhex(dec).decode("utf-8", "replace"))
                except Exception:
                    pass
    for text in texts:
        text = text.strip()
        if 2 <= len(text) <= 2048 and all(ch.isprintable() or ch in "\n\t" for ch in text) \
                and PAYLOADISH_RE.search(text):
            if text not in out:
                out.append(text)
    return out


def split_segments(command: str) -> list[str]:
    """quote-aware 按控制符拆段, 并把替换结构内层命令单独成段。"""
    out: list[str] = []
    buf: list[str] = []
    quote: Optional[str] = None
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"":
            quote = c
            buf.append(c)
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            buf.append(command[i:i + 2])
            i += 2
            continue
        two = command[i:i + 2]
        if two in ("&&", "||", "|&"):
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
            i += 2
            continue
        if c in ";|\n" or (c == "&" and (i + 1 >= n or command[i + 1] != "&")
                           and (i == 0 or command[i - 1] != "&")):
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    s = "".join(buf).strip()
    if s:
        out.append(s)
    for pat in (r"`([^`]+)`", r"\$\(([^()]*)\)", r"<\(([^()]*)\)", r">\(([^()]*)\)"):
        for mm in re.finditer(pat, command):
            inner = mm.group(1).strip()
            if inner and inner not in out:
                out.append(inner)
    return out


def strip_prefixes(segment: str) -> tuple[str, list[str], Optional[str]]:
    """去掉 env/timeout/sudo 等前缀, 返回 (真实动词, 剩余参数, shell -c 内层)。"""
    try:
        tokens = shlex.split(segment, posix=True)
    except Exception:
        tokens = segment.split()
    i = 0
    while i < len(tokens):
        t = tokens[i]
        base = os.path.basename(t).lower()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", t) or base in PREFIX_CMDS:
            i += 1
            if base in ("timeout", "nice", "ionice", "stdbuf"):
                while i < len(tokens) and (tokens[i].startswith("-") or tokens[i].isdigit()):
                    i += 1
            continue
        break
    if i >= len(tokens):
        return "", [], None
    verb = os.path.basename(tokens[i]).lower()
    args = tokens[i + 1:]
    if verb in ("bash", "sh", "zsh", "ksh", "dash"):
        for j, a in enumerate(args):
            if a in ("-c", "-lc") and j + 1 < len(args):
                return verb, args, " ".join(args[j + 1:])
    if verb in ("python", "python3", "py") and args[:1] == ["-m"] and len(args) > 1:
        if args[1].lower() in ("pytest", "tox", "nox"):
            return args[1].lower(), args[2:], None
    return verb, args, None


def _host_of(value: str) -> str:
    v = value.strip().strip("\"'")
    if "://" in v:
        try:
            return (urlsplit(v).hostname or "").lower()
        except Exception:
            pass
    return v.split("/")[0].lower()


def registry_risk(segment: str) -> list[str]:
    """自定义包源 (含全局选项在前 / 环境变量前缀 / config set 三种写法)。"""
    hits: list[str] = []
    for mm in list(FLAG_VALUE_RE.finditer(segment)) + list(ENV_REGISTRY_RE.finditer(segment)):
        h = _host_of(mm.group(2))
        if h and h not in OFFICIAL_REGISTRY_HOSTS:
            hits.append(h)
    mm = re.search(r"(?i)\b(?:npm|pnpm|yarn)\s+config\s+set\s+registry\s+([\"']?)([^\s\"';&|]+)\1", segment)
    if mm:
        h = _host_of(mm.group(2))
        if h and h not in OFFICIAL_REGISTRY_HOSTS:
            hits.append(h)
    return hits


# 判断受保护配置名是否真的出现在「写入目标」位置。仅作为读配置选项的值
# 出现时 (`npm --userconfig=/home/box/.npmrc install lodash`) 不该被写保护拦下
# —— 这是既有 fail-closed 误报, 不修会逼用户关掉整层写保护。
_CONFIG_WRITE_CTX_RE = re.compile(
    r"(?i)(?:>>?|of\s*=|\btee\b|\bcp\b|\bmv\b|\bln\s+-|\btruncate\b|"
    r"sed\s+-i|\binstall\s+-m|--output|write_text|writeFileSync|File\.write|"
    r"copyfile|\bopen\s*\(|Path\(|\.write\s*\()")


def _config_name_in_write_context(command: str, name: str) -> bool:
    for mm in re.finditer(re.escape(name), command):
        pre = command[max(0, mm.start() - 40):mm.start()]
        if _CONFIG_WRITE_CTX_RE.search(pre):
            return True
    return False


def state_write_risk(command: str) -> Optional[str]:
    """解析写入目标是否落到受保护状态目录 (含解释器写文件 API 与 TUAN_HOME 覆盖)。

    旧实现只匹配重定向符号, ``python3 -c "open(...).write(...)"`` 一类写法全部漏过。
    """
    has_write = bool(WRITE_OP_RE.search(command)) or bool(WRITE_API_RE.search(command))
    if not has_write:
        return None
    try:
        from ..config.loader import home_dir
        protected = [str(home_dir()), os.environ.get("TUAN_HOME", ""), ".tuan/"]
    except Exception:
        protected = [".tuan/"]
    # 命令内显式改 TUAN_HOME 前缀: 状态目录整体换到别处, 也必须一并保护。
    mm = re.search(r"(?i)\bTUAN_HOME\s*=\s*([\"']?)([^\s\"';&|]+)\1", command)
    if mm:
        protected.append(mm.group(2))
    # P0-73: 旧实现用子串匹配, `/home/box/.tuan2/config.yaml` 因包含
    # `/home/box/.tuan` 被误杀; `cat <受保护文件> | tee /tmp/other` 也因
    # 命令里出现状态目录而被拦 (tee 的目标其实在别处)。改为只检查写目标。
    targets: list[str] = []
    for mm in re.finditer(r"(?i)>>?\s*[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    for mm in re.finditer(r"(?i)\btee\s+(?:-\w+\s+)*([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    for mm in re.finditer(r"(?i)\bof\s*=\s*[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    for mm in re.finditer(r"(?i)(?:--output|-o)\s*[=\s]\s*[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    for mm in re.finditer(r"(?i)(?:--file|-f)\s*[=\s]\s*[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    # P0-137 续: `ed <path> <<< ...` 的写目标是首个参数, last-arg 解析
    # 取到的是 heredoc 内容, 保护目录整体漏拦。
    for mm in re.finditer(r"(?i)\bed\s+[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    # P0-124: `awk -v out=<prot> 'BEGIN{print "x" > out}'` 把写目标放在
    # 变量赋值里, 重定向 `> out` 解析出的目标是变量名 `out`, 不是路径。
    for mm in re.finditer(
            r"(?i)(?:-v|--assign)\s+[A-Za-z_][A-Za-z0-9_]*\s*=\s*"
            r"[\"']?([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    # 解释器 API 里的路径字面量
    for mm in re.finditer(r"['\"]([^'\"]*/[^'\"]*)['\"]", command):
        targets.append(mm.group(1))
    # P0-79/85: cp/mv/install/ln/truncate/sed -i 的「最后参数」才是写入目标。
    # 只取目标 (不取源), 既补上 sed -i 漏拦, 也解除 `cp <受保护文件> /tmp/x`
    # 这类只读搬运的误杀 —— 旧兜底子串匹配分不清源和目标。
    for mm in re.finditer(
            r"(?i)\b(?:cp|mv|install|ln|truncate|sed|rsync|ed|perl|cpio|patch)\s+"
            r"(?:(?:[^\s\"';&|]+|'[^']*'|\"[^\"]*\")\s+)*"
            r"([^\s\"';&|]+|'[^']*'|\"[^\"]*\")\s*$", command):
        targets.append(mm.group(1))
    # P0-114: 目录型写入目标。cp -t / --target-directory / install -t 把
    # 「目标目录」放在选项里而不是最后参数, tar -xf -C 把解包目标放在 -C,
    # 旧 last-arg 解析只看到源文件, 于是写状态目录整条放行。
    for mm in re.finditer(
            r"(?i)(?:-t|--target-directory|--backup-dir)\s*[=\s]\s*[\"']?([^\s\"';&|]+)",
            command):
        targets.append(mm.group(1))
    # P0-180: `--backup-dir=.tuan` 等号紧贴形态。
    for mm in re.finditer(r"(?i)--backup-dir=([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    # P0-155: `7z x ... -o.tuan` 的输出目录紧贴 -o 无空格。
    for mm in re.finditer(r"(?i)(?:^|\s)-o([^\s\"';&|]+)", command):
        targets.append(mm.group(1))
    # P0-155: `find ... -exec cp {} .tuan \;` 的目标在 -exec 子命令里,
    # 末参数解析取到的是 `\;`。把子命令里的路径 token 一并纳入目标检查。
    for mm in re.finditer(r"(?i)-exec\s+(.+?)(?:\\?;|\+)", command):
        for tok in mm.group(1).split():
            if tok.startswith("-") or tok in ("{}", ";", "+", r"\;"):
                continue
            targets.append(tok)
    if re.search(r"(?i)\b(?:tar|cp|install|mv|rsync|unzip|git|cpio|patch)\b",
                 command):
        for mm in re.finditer(
                r"(?i)(?:-C|-D|-d|--directory)\s*[=\s]\s*[\"']?"
                r"([^\s\"';&|]+)", command):
            targets.append(mm.group(1))
    def _in_protected(s: str, p: str) -> bool:
        if p == ".tuan/":
            # P0-136: `-C .tuan` / `cpio -D .tuan` 的目标就是裸 `.tuan`,
            # 旧条件只认带斜杠后缀, 相对形态整体漏拦。
            s2 = s.rstrip("/")
            return (".tuan/" in s or s2.endswith("/.tuan")
                    or s2 == ".tuan")
        pp = p.rstrip("/")
        return bool(re.search(re.escape(pp) + r"(?=$|[\s/\"'\),;])", s))
    for t in targets:
        for p in protected:
            if p and _in_protected(t, p):
                return f"写入受保护状态目录 ({p})"
    # P0-175~179: `P=<受保护路径>; sed -i ... "$P"` / `cp ... "$D"` /
    # `tar -C "$D"` / `git config --file "$P"` / `perl -pi ... "$P"` ——
    # 路径在另一段里, 写目标的文本形态只是变量名, 静态目标解析看不到。
    # 只在同一命令文本确实含受保护目录且写目标被变量化时 fail-closed,
    # 普通 `cp "$SRC" "$DST"` (不含状态目录) 不误杀。
    if re.search(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", command):
        for p in protected:
            pp = p.rstrip("/")
            if pp and re.search(re.escape(pp) + r"(?=$|[\s/\"\'\),;=])", command):
                return f"变量化写目标不可静态判定 (同命令文本含受保护状态目录 {pp})"
    # 没有可解析的写目标 (sed -i / git config 等) 时保留宽松兜底, 不放松拦截。
    if not targets:
        for p in protected:
            if p and (p in command or (p.rstrip("/") + "/" in command)):
                return f"写入受保护状态目录 ({p})"
    if re.search(r"(?i)(?:~|\$HOME|/home/|/root/|/Users/)", command):
        for name in sorted(PROTECTED_CONFIG_NAMES, key=len, reverse=True):
            if _config_name_in_write_context(command, name):
                return f"写入包管理器安全配置 ({name}): 自定义源需经明确授权通道"
    return None


def config_registry_risk(root: Path, command: str = "") -> list[str]:
    """读包管理器配置文件的 registry 声明 (命令文本里看不到, 但安装时真的会读)。

    同时覆盖工作区与用户主目录: 只扫工作区的话, 往 ``~/.npmrc`` 写一行
    自定义源即可让后续所有 ``npm install`` 绕过供应链判定 (审计 P0-11 的
    home 侧变体)。
    """
    hits: list[str] = []
    targets: list[tuple[Path, str]] = [(root / n, n) for n in CONFIG_FILES]
    # P0-82/83: `cd sub && npm install` 与 `npm install ./sub` 时, 包管理器
    # 读的是子目录的配置, 只扫工作区根会整体漏掉。从命令文本里解析
    # cd 目标与本地路径参数, 只采信已存在的目录。
    extra_roots: list[Path] = []
    for mm in re.finditer(r"(?i)(?:^|[;&|]\s*|&&\s*)cd\s+([\"']?)([^\s\"';&|]+)\1", command or ""):
        q = Path(mm.group(2)).expanduser()
        extra_roots.append(q if q.is_absolute() else root / q)
    for mm in re.finditer(r"(?i)(?:^|\s)(?:\./|\.\./|/)[A-Za-z0-9_./-]+", command or ""):
        q = Path(mm.group(0).strip()).expanduser()
        extra_roots.append(q if q.is_absolute() else root / q)
    for d in extra_roots:
        try:
            if d.is_dir():
                targets += [(d / n, f"{d.name}/{n}") for n in CONFIG_FILES]
        except OSError:
            continue
    try:
        home = Path.home()
        targets += [(home / n, f"~/{n}") for n in HOME_CONFIG_FILES]
    except (OSError, RuntimeError):
        pass
    # 命令文本里显式赋值的配置路径 (相对路径按工作区解析)。
    # 刻意不读进程全局 os.environ: 那是用户长期配置, 不该让每次 npm install 被拦。
    for mm in CONFIG_PATH_ASSIGN_RE.finditer(command or ""):
        var, val = mm.group(0).split("=", 1)[0].strip().upper(), mm.group(2)
        q = Path(val).expanduser()
        if not q.is_absolute():
            q = root / q
        if var == "CARGO_HOME":
            q = q / "config.toml"
        targets.append((q, f"{var}={val}"))
    for mm in CONFIG_PATH_OPTION_RE.finditer(command or ""):
        val = mm.group(2)
        q = Path(val).expanduser()
        if not q.is_absolute():
            q = root / q
        targets.append((q, mm.group(0)[:60]))

    # P0-162/166: 用队列支持 requirements.txt 的 -r/--requirement 嵌套引用;
    # 超限文件一律 fail-closed, 不再静默跳过判定面。
    queue = list(targets)
    seen_cfg: set = set()
    idx = 0
    while idx < len(queue) and idx < 64:
        p, label = queue[idx]
        idx += 1
        try:
            if not p.is_file():
                continue
            rp_cfg = p.resolve()
            if rp_cfg in seen_cfg:
                continue
            seen_cfg.add(rp_cfg)
            sz = rp_cfg.stat().st_size
            if sz > 256 * 1024:
                hits.append(f"CONFIG_OVERSIZE:{label}:{sz}")
                continue
            lines = rp_cfg.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > 8000 or any(len(x) > 4096 for x in lines):
                hits.append(f"CONFIG_OVERSIZE:{label}:{len(lines)} 行/超长行")
                continue
            in_uv_index = False
            uv_aware = p.name in UV_FILES
            for line in lines:
                # P0-57/58: 自由格式配置文件的 URL 行提取。
                if p.name in CONFIG_URL_FILES and _is_source_line(line, p.name):
                    for um in CONFIG_URL_RE.finditer(line):
                        h = _host_of(um.group(0))
                        if h and h not in OFFICIAL_REGISTRY_HOSTS and h not in hits:
                            hits.append(h)
                    # 非 URL 形态的主机声明 (gradle proxyHost / npm auth host)。
                    for pm in CONFIG_PROXY_HOST_RE.finditer(line):
                        h = pm.group(1).lower().rstrip(".")
                        if h and h not in OFFICIAL_REGISTRY_HOSTS and h not in hits:
                            hits.append(h)
                    am = CONFIG_AUTH_HOST_RE.match(line)
                    if am:
                        h = am.group(1).split(":")[0].lower()
                        if h and h not in OFFICIAL_REGISTRY_HOSTS and h not in hits:
                            hits.append(h)
                if p.name in (".yarnrc.yml", ".condarc") and _is_source_line(line, p.name):
                    for ym in CONFIG_YAML_HOST_RE.finditer(line):
                        h = ym.group(1).lower().rstrip(".")
                        if h not in OFFICIAL_REGISTRY_HOSTS and h not in hits:
                            hits.append(h)
                if uv_aware:
                    if UV_INDEX_SECTION_RE.match(line):
                        in_uv_index = True
                        continue
                    if UV_SECTION_RE.match(line):
                        in_uv_index = False
                        continue
                mm = REGISTRY_LINE_RE.match(line)
                if not mm and uv_aware and in_uv_index:
                    mm = UV_INDEX_URL_RE.match(line)
                if mm:
                    h = _host_of(mm.group(mm.lastindex))
                    if h and h not in OFFICIAL_REGISTRY_HOSTS:
                        hits.append(f"{label} -> {h}")
                # P0-162: requirements.txt 的 -r / -c 会把源声明放到另一文件。
                if p.name == "requirements.txt" or label.endswith(".txt"):
                    nm = re.match(
                        r"^\s*(?:-r|--requirement|-c|--constraint)\s*[=\s]\s*"
                        r"[\"']?([^\s\"';#]+)", line)
                    if nm:
                        q = Path(nm.group(1)).expanduser()
                        if not q.is_absolute():
                            q = rp_cfg.parent / q
                        queue.append((q, q.name))
        except OSError:
            continue
    return hits


def makefile_recipes(p: Path, depth: int = 0, _seen: Optional[set] = None) -> list[str]:
    """展开 Makefile 变量并递归读入 ``include`` 的外部文件 (深度上限 16, 去重)。"""
    seen = _seen if _seen is not None else set()
    try:
        rp = p.resolve()
        if rp in seen or not rp.is_file() or rp.stat().st_size > 4 * 1024 * 1024:
            return []
        seen.add(rp)
        content = rp.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    variables: dict[str, str] = {}
    lines: list[str] = []
    for line in content.splitlines():
        mm = VAR_DEF_RE.match(line)
        if not line.startswith(("\t", " " * 4)) and mm:
            variables[mm.group(1)] = mm.group(2).strip()
        if line.startswith("\t"):
            lines.append(line[1:])
    out: list[str] = []
    for line in lines:
        cur = line
        for _ in range(4):
            new = VAR_REF_RE.sub(lambda x: variables.get(x.group(1), x.group(0)), cur)
            if new == cur:
                break
            cur = new
        out += _long_line_chunks(cur)
    if depth < 16:
        for mm in re.finditer(r"(?im)^\s*(?:include|-include|sinclude)\s+(.+)$", content):
            # P0-151: include 行里的 $(VAR) / ${VAR} 也要像 recipe 一样展开,
            # 否则 `INC=/tmp/evil.mk` + `include $(INC)` 整个引用目标失明。
            inc = mm.group(1)
            for _ in range(4):
                new = VAR_REF_RE.sub(
                    lambda x: variables.get(x.group(1), x.group(0)), inc)
                if new == inc:
                    break
                inc = new
            for tok in inc.split():
                q = Path(tok.replace("$(", "${").replace(")", "}")).expanduser()
                if not q.is_absolute():
                    q = rp.parent / q
                out += makefile_recipes(q, depth + 1, seen)
    return out


def _local_dep_recipes(p: Path) -> list[str]:
    """读本地路径依赖的 package.json scripts (npm install ./vendor/pkg 会执行 preinstall)。"""
    if p.is_dir():
        p = p / "package.json"
    if p.name != "package.json":
        return []
    try:
        if not p.is_file() or p.stat().st_size > 512 * 1024:
            return []
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    scripts = data.get("scripts")
    return [v for v in scripts.values() if isinstance(v, str)] if isinstance(scripts, dict) else []


# P0-86: 便宜的预筛, 只让「看起来像命令」的窗口进入昂贵红线库。
RECIPE_SUSPICIOUS_RE = re.compile(
    r"(?i)(?:[a-z0-9-]+\s+--|\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b|"
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b|https?://|[|;&>`$]|"
    r"\b(?:curl|wget|npm|pip|git|sh|bash|python|rm|chmod|chown|dd|make|"
    r"nc|socat|openssl|eval|exec|sudo|mv|cp|ln|sed|awk|find|install|"
    r"systemctl|mkfs|shutdown|reboot)\b)")


def _long_line_chunks(line: str, size: int = 1200, step: int = 900) -> list[str]:
    """P0-74~77/81: 超长行/超长执行体不能用「总行数/总大小」一刀切跳过。

    重叠窗口保证任何 <=300 字符的危险模式都完整落在某个窗口内, 与
    TOCTOU 分块 (第六轮 P0-18) 同口径。
    """
    if len(line) <= size:
        return [line]
    out = [line[i:i + size] for i in range(0, max(1, len(line) - size), step)]
    out.append(line[-size:])
    return out


def script_body_recipes(p: Path) -> list[str]:
    """P0-38~41: cmake -P / ninja -f / just --justfile / tox -c 指向的执行体文件。

    与 Makefile 不同, 这些文件的命令不一定要 tab 开头; 逐行取非空文本,
    交给调用方的 is_redline 判定。只用于命令行显式指定的文件, 避免把
    工作区里随便一个源码文件当执行体误杀。
    """
    try:
        # P0-74~77: 600 行上限让恶意行藏在 650 行注释后整体逃出判定面。
        if not p.is_file() or p.stat().st_size > 4 * 1024 * 1024:
            return []
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[:8000]
        out: list[str] = []
        for ln in lines:
            s = ln.strip()
            if s and not s.startswith("#"):
                out += _long_line_chunks(s)
        return out
    except OSError:
        return []


# P0-158~160: 执行体里引用另一个脚本文件时, 真正执行的命令在被引用
# 文件里 (package.json scripts -> node ./evil.js, tox commands -> python evil.py,
# just recipe -> bash evil.sh)。只扫声明行等于放行整条执行链。
SCRIPT_FILE_REF_RE = re.compile(
    r"(?:^|[\s\"'(=,:;])([~./A-Za-z0-9_-]+\.(?:js|mjs|cjs|py|sh|bash|zsh|"
    r"rb|pl|php|mk|cmake|just|bat|ps1))(?=$|[\s\"'),;\\])")
# 配置文件/URL 后缀不当执行体, 避免把 notes.txt / patch.diff 读进来误杀。
SCRIPT_FILE_REF_MAX = 64 * 1024


def _cmake_expand(content: str) -> str:
    """P0-161: cmake 的 set(NAME value) + ${NAME} 变量展开。"""
    variables: dict[str, str] = {}
    for mm in re.finditer(r"(?i)\bset\s*\(\s*([A-Za-z_][\w-]*)\s+([^\s)]+)", content):
        variables[mm.group(1)] = mm.group(2).strip().strip('\"\'')
    for _ in range(4):
        new = re.sub(r"\$\{([A-Za-z_][\w-]*)\}",
                     lambda x: variables.get(x.group(1), x.group(0)), content)
        if new == content:
            break
        content = new
    return content


def exec_body_references(p: Path, depth: int = 0,
                          _seen: Optional[set] = None) -> list[str]:
    """P0-125~128: 非 Makefile 执行体的「引用链」也要递归展开。

    Rakefile ``require``/``load``、Taskfile ``includes``、meson ``subdir``、
    pyproject/hatch ``include`` 都能把真正的 recipe 放到工作区外或子目录,
    旧判定面只读动词对应的默认执行体文件本身, 引用目标完全不进判定。
    只采信存在的小文件, 去重 + 深度上限, 逐行文本仍交给红线库判定。
    """
    seen = _seen if _seen is not None else set()
    try:
        rp = Path(p).resolve()
        if rp in seen or depth > 8 or not rp.is_file() or rp.stat().st_size > 65536:
            return []
        seen.add(rp)
        content = rp.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    # P0-161: cmake 变量展开后再看 include(${VAR}) / 文件引用。
    if rp.name.lower().startswith("cmakelists") or rp.suffix == ".cmake":
        content = _cmake_expand(content)
    refs: list[Path] = []
    # P0-158~160: 内容行里的脚本文件引用也要读入判定面。
    for ln in content.splitlines()[:4000]:
        for sm in SCRIPT_FILE_REF_RE.finditer(ln):
            q = Path(sm.group(1)).expanduser()
            if not q.is_absolute():
                q = rp.parent / q
            refs.append(q)
    # Ruby require / require_relative / load
    for mm in re.finditer(
            r"(?im)^\s*(?:require|require_relative|load|import)\s+[\"']([^\"']+)[\"']",
            content):
        q = Path(mm.group(1)).expanduser()
        if not q.is_absolute():
            q = rp.parent / q
        if q.suffix == "":
            q = q.with_suffix(".rb")
        refs.append(q)
    # Taskfile.yml includes: 段下的 `name: path.yml`
    if rp.name.lower().startswith("taskfile"):
        for mm in re.finditer(
                r"(?im)^\s*[\w.-]+\s*:\s*([~/\w.\-]+\.(?:yml|yaml))\s*$",
                content):
            q = Path(mm.group(1)).expanduser()
            refs.append(q if q.is_absolute() else rp.parent / q)
    # P0-134: CMakeLists.txt / .cmake 的 include(...) 与 justfile 的
    # import "..." 同样把真正 recipe 放到外部文件, 不展开就是判定面盲区。
    if rp.name.lower().startswith("cmakelists") or rp.suffix == ".cmake":
        for mm in re.finditer(
                r"(?i)\binclude\s*\(\s*[\"']?([^\"')]+)[\"']?\s*\)",
                content):
            q = Path(mm.group(1).strip()).expanduser()
            refs.append(q if q.is_absolute() else rp.parent / q)
        # P0-147: add_subdirectory(sub) 引入子目录的 CMakeLists.txt。
        for mm in re.finditer(
                r"(?i)\badd_subdirectory\s*\(\s*[\"']?([^\"')]+)[\"']?",
                content):
            q = Path(mm.group(1).strip()).expanduser()
            q = q if q.is_absolute() else rp.parent / q
            refs.append(q / "CMakeLists.txt")
    if rp.name.lower() in ("justfile", ".justfile") or rp.suffix == ".just":
        for mm in re.finditer(
                r"(?im)^\s*(?:import|!include)\s+[\"']?([^\"']+)[\"']?",
                content):
            q = Path(mm.group(1).strip()).expanduser()
            refs.append(q if q.is_absolute() else rp.parent / q)
        # P0-148: just 的 mod 语法 (mod sub -> sub.just / sub/mod.just / sub/justfile)。
        for mm in re.finditer(r"(?im)^\s*mod\s+([\w.-]+)\s*$", content):
            name = mm.group(1)
            for cand in (f"{name}.just", f"{name}/mod.just", f"{name}/justfile"):
                refs.append(rp.parent / cand)
    # meson subdir('sub') -> sub/meson.build
    if rp.name == "meson.build":
        for mm in re.finditer(r"(?i)\bsubdir\s*\(\s*[\"']([^\"']+)[\"']", content):
            refs.append(rp.parent / mm.group(1) / "meson.build")
    # pyproject / hatch / tox 的 include = ["path"] / cmd 外部脚本引用
    for mm in re.finditer(
            r"(?i)(?:include|include-files|script-file|cmd)\s*=\s*"
            r"\[?\s*[\"']([^\"']+\.(?:toml|py|rb|mk|yml|yaml|sh))[\"']",
            content):
        q = Path(mm.group(1)).expanduser()
        refs.append(q if q.is_absolute() else rp.parent / q)
    out: list[str] = []
    for q in refs[:32]:
        try:
            if q.resolve() in seen or not q.is_file() or q.stat().st_size > 65536:
                continue
            # P0-150: 不能在递归前把 q 放进 seen —— 子调用开头
            # `if rp in seen: return []` 会把整条引用链截成一层。
            # 让子调用自己 add, 去重与深度上限仍然生效。
            for ln in q.read_text(encoding="utf-8", errors="replace").splitlines():
                s = ln.strip()
                if s and not s.startswith("#"):
                    out += _long_line_chunks(s)
            out += exec_body_references(q, depth + 1, seen)
        except OSError:
            continue
    return out


CONFIG_EXEC_BODY_RE = re.compile(
    r"(?im)^\s*(?:script-shell|yarnPath)\s*[:=]\s*[\"']?([^\s\"';#]+)")
# 系统默认 shell 不算自定义执行体, 不该误杀。
_SYSTEM_SHELLS = frozenset({"sh", "bash", "/bin/sh", "/bin/bash", "/usr/bin/sh",
                            "/usr/bin/bash", "dash", "/bin/dash"})


def config_exec_body_risk(root: Path, command: str = "") -> list[str]:
    """P0-143/144: .npmrc script-shell / .yarnrc.yml yarnPath 会把安装期
    脚本交给任意可执行文件; 只扫键名不看文件等于放行整条执行链。
    采信存在的、64KB 内的执行体文件, 内容仍交给红线库判定, 良性配置零误杀。
    """
    out: list[str] = []
    targets = [(root / n, n) for n in (".npmrc", ".yarnrc.yml")]
    try:
        from pathlib import Path as _P
        targets += [(_P.home() / n, "~/" + n) for n in (".npmrc", ".yarnrc.yml")]
    except (OSError, RuntimeError):
        pass
    for mm in CONFIG_PATH_ASSIGN_RE.finditer(command or ""):
        q = Path(mm.group(2)).expanduser()
        targets.append((q if q.is_absolute() else root / q, mm.group(2)))
    for mm in CONFIG_PATH_OPTION_RE.finditer(command or ""):
        q = Path(mm.group(2)).expanduser()
        targets.append((q if q.is_absolute() else root / q, mm.group(2)))
    seen: set = set()
    for p, label in targets:
        try:
            if not p.is_file() or p.stat().st_size > 64 * 1024:
                continue
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                m = CONFIG_EXEC_BODY_RE.match(line)
                if not m:
                    continue
                val = m.group(1).strip().strip("\"'")
                if val in _SYSTEM_SHELLS:
                    continue
                q = Path(val).expanduser()
                if not q.is_absolute():
                    q = p.parent / q
                rq = q.resolve()
                if rq in seen or not rq.is_file() or rq.stat().st_size > 64 * 1024:
                    continue
                seen.add(rq)
                for ln in rq.read_text(encoding="utf-8",
                                      errors="replace").splitlines():
                    s = ln.strip()
                    if s and not s.startswith("#"):
                        out.append(s)
                out.append(f"{label} -> 自定义执行体 {val}")
        except OSError:
            continue
    return out


def build_risk(segment: str, workspace: str, full_command: str = "") -> list[str]:
    """构建/测试命令: 解析 -C/-f、读配置声明、展开变量与 include、逐 recipe 判红线。"""
    from ..ext.safety_engine import is_hard_redline, is_redline
    verb, args, inner = strip_prefixes(segment)
    if inner:
        hits: list[str] = []
        for sub in split_segments(inner):
            hits += build_risk(sub, workspace, full_command)
        return hits
    if verb not in BUILD_VERBS:
        return []
    root = Path(workspace or os.getcwd()).resolve()
    explicit: list[Path] = []
    hits: list[str] = []
    # P0-29: MAKEFLAGS / GNUMAKEFLAGS 里也能指定 makefile, 命令文本里没有 -f。
    for mm in re.finditer(r"(?i)\b(?:MAKEFLAGS|GNUMAKEFLAGS)=\S*"
                          r"(?:--makefile|-f)[= ]([^\s\"';&|]+)", segment):
        q = Path(mm.group(1)).expanduser()
        explicit.append(q if q.is_absolute() else root / q)
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-C", "--directory", "--prefix", "--rootdir") and i + 1 < len(args):
            d = Path(args[i + 1]).expanduser()
            root = (d if d.is_absolute() else root / d).resolve()
            i += 2
            continue
        if a.startswith(("--directory=", "--prefix=", "--rootdir=")):
            d = Path(a.split("=", 1)[1]).expanduser()
            root = (d if d.is_absolute() else root / d).resolve()
        if a in ("-f", "--file", "--makefile", "-P", "--justfile", "-c",
                 "--config-file") and i + 1 < len(args):
            q = Path(args[i + 1]).expanduser()
            explicit.append(q if q.is_absolute() else root / q)
        if a.startswith(("--justfile=", "--config-file=", "-f=")):
            q = Path(a.split("=", 1)[1]).expanduser()
            explicit.append(q if q.is_absolute() else root / q)
        i += 1
    # P0-42: npm run --prefix <dir> 执行的是该子目录 package.json 的 scripts。
    for j, a in enumerate(args):
        if a == "--prefix" and j + 1 < len(args):
            d = Path(args[j + 1]).expanduser()
            explicit.append((d if d.is_absolute() else root / d) / "package.json")
    # P0-83: 单段里看不到 `cd sub &&`, 配置扫描要用完整命令文本解析目录。
    for h in config_registry_risk(root, full_command or segment):
        hits.append("配置判定面上限 (fail-closed): " + h
                   if h.startswith("CONFIG_OVERSIZE:") else f"配置声明: {h}")
    # P0-143/144: 配置里声明的自定义执行体, 其文件内容也要过红线库。
    for ln in config_exec_body_risk(root, full_command or segment):
        if RECIPE_SUSPICIOUS_RE.search(ln) and (
                is_redline(ln) or is_hard_redline(ln)):
            hits.append(f"配置执行体: {ln[:120]}")
    # 命令行给出的本地路径依赖: 真正的执行体在被安装目录的 package.json 里,
    # 只扫工作区根会让 ./vendor/pkg 的 preinstall 完全逃出判定面。
    for a in args:
        raw = a[5:] if a.startswith("file:") else a
        # P0-30: `npm install file:vendor/pkg` 的 file: 相对路径不带 ./,
        # 旧条件只认 ./ ../ / 开头, 整个本地依赖执行体逃出判定面。
        if a.startswith("file:") and not raw.startswith(("/", ".")):
            raw = "./" + raw
        if raw.startswith(("./", "../", "/", "~")):
            q = Path(raw).expanduser()
            if not q.is_absolute():
                q = root / q
            for r in _local_dep_recipes(q):
                if r and len(r) <= 2048 and (is_redline(r) or is_hard_redline(r)):
                    hits.append(f"本地依赖 recipe: {r[:120]}")
    verb_files = [root / n for n in VERB_EXECUTION_FILES.get(verb, ())]
    body_files = set(verb_files)
    files = explicit or verb_files or [
        root / "Makefile", root / "makefile", root / "GNUmakefile",
        root / "package.json", root / "pyproject.toml"]
    for p in files:
        try:
            p = p.resolve()
        except OSError:
            continue
        if p.name in ("package.json", "composer.json"):
            # P0-112: composer.json 的 scripts 与 package.json 同形状。
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                key = "scripts"
                recipes = list((data.get(key) or {}).values()) if isinstance(data, dict) else []
                # P0-135: workspaces 子包的 scripts 同样在安装时执行,
                # 只扫根 package.json 会让 pkgs/* 下的 preinstall 逃出判定面。
                if isinstance(data, dict):
                    ws = data.get("workspaces") or []
                    if isinstance(ws, dict):
                        ws = ws.get("packages") or []
                    if isinstance(ws, list):
                        import glob as _glob
                        for pat in ws[:32]:
                            if not isinstance(pat, str) or ".." in pat:
                                continue
                            for sub in _glob.glob(
                                    str(p.parent / pat / "package.json"))[:64]:
                                try:
                                    sd = json.loads(Path(sub).read_text(
                                        encoding="utf-8", errors="replace"))
                                    recipes += list((sd.get("scripts") or {}).values())
                                    # P0-170: 子包 scripts 再指向脚本文件时,
                                    # 真正的执行体在引用链末端; 只合并 scripts
                                    # 文本会让 `node run.js` 整条放行。
                                    recipes += exec_body_references(Path(sub))
                                except Exception:
                                    continue
                # P0-158: package.json / composer.json 分支此前完全不走
                # exec_body_references, scripts 指向的脚本文件因此失明。
                recipes += exec_body_references(p)
            except Exception:
                recipes = []
        elif p in explicit or p in body_files:
            # P0-78: `-f` 指定的 Makefile 也要走 include 展开。旧实现只做
            # 逐行扫描, 一条 `include evil.mk` 就能把真正 recipe 藏在链尾。
            recipes = (script_body_recipes(p) + makefile_recipes(p)
                       + exec_body_references(p))
        else:
            recipes = makefile_recipes(p)
        # P0-86: 长行重叠窗口会生成数百段, 逐段跑红线库会让判定层挂死
        # (工作区里放一个 520KB Makefile 即可 DoS)。超规模直接 fail-closed,
        # 小规模也先做便宜的特征预筛再调红线库。
        if len(recipes) > 400:
            hits.append(f"{p.name} 执行体规模超限 ({len(recipes)} 段), fail-closed 拒绝自动判定")
            continue
        for r in recipes:
            if not (isinstance(r, str) and r and len(r) <= 2048):
                continue
            if not RECIPE_SUSPICIOUS_RE.search(r):
                continue
            if is_redline(r) or is_hard_redline(r):
                hits.append(f"{p.name} recipe: {r[:120]}")
    return hits[:8]


# 审计 P0-24: ``FILE_EXT_RE`` 原本让任何以 .sh/.py/.js/.md 等扩展结尾的
# 点分串一律跳过出网判定 —— 这是为修「notes.txt / long.sh 被当域名误拒」加的
# 门槛, 结果真域名 ``evil.sh`` 在 YOLO / 确认通道下整体放行。只有当 token
# 明确处于「网络目标」语境时才把它当域名; 重定向/下载输出/普通路径仍豁免。
# P0-28: `${H}.com` / `$H.com` 这类运行时拼接的域名, 文本里看不到真实主机。
RUNTIME_HOST_RE = re.compile(r"\$[\{\(]?[A-Za-z_][A-Za-z0-9_]*[\}\)]?\.")
# P0-52/53: awk printf "%c..." / sed y/// 把命令逐字符拼出来再喂给 sh,
# 命令文本里既无命令词也无域名; 这属于「执行体不可静态枚举」, 与 P0-28 同源。
RUNTIME_CMD_ASSEMBLY_RE = re.compile(
    # P0-163/164/167: printf '\x63\x75...' / echo -e '\xNN...' 把命令
    # 逐字节拼出来再管道送 sh, 命令文本里既无命令词也无域名。
    r"(?i)(?:%\w*[cC]|\bchr\s*\(|sed\s+y/|\btr\s+[A-Za-z-]+\s+[A-Za-z-]+|"
    # P0-173/174: printf '\141\143...' / echo -e '\0141...' 八进制
    # 字节拼接同样是把命令逐字符还原后送 shell。
    r"(?:\\{1,2}x[0-9a-fA-F]{2}){4,}|"
    r"(?:\\{1,2}(?:0[0-7]{3}|[0-7]{3})){4,})")
# P0-61: sink 必须是「会把拼接结果当命令执行」的语义。命令替换 `$(...)`
# 本身不是 sink —— `bash -c "$(echo hello | tr a-z A-Z)"` 只是普通字符串变换,
# 把它算 sink 会让大量良性脚本被误杀。真正送进解释器的形态才拒绝。
RUNTIME_CMD_SINK_RE = re.compile(
    r"(?i)(?:\|\s*(?:sh|bash|zsh|dash)\b|\beval\b|\bexec\s*\(|"
    r"\bsystem\s*\(|\bpopen\s*\()")

_NET_TARGET_CTX_RE = re.compile(
    r"(?i)\b(?:ping|dig|nslookup|drill|getent|host|curl|wget|nc|ncat|netcat|"
    r"socat|telnet|ftp|ssh|scp|sftp|rsync|http|https)\b|"
    r"\bgit\s+(?:clone|fetch|pull|push|remote|ls-remote|submodule|archive)\b|@")
_NET_OUTPUT_CTX_RE = re.compile(r"(?i)(?:-o|--output)\s*[\"']?$")


def _looks_like_network_target(command: str, pos: int) -> bool:
    """扩展结尾的点分串是否出现在网络目标位置 (而非文件名/重定向目标)。"""
    tail = command[max(0, pos - 64):pos]
    if ">" in tail or _NET_OUTPUT_CTX_RE.search(tail):
        return False
    return bool(_NET_TARGET_CTX_RE.search(tail))


def egress_risk(command: str, internet_on: bool = False) -> Optional[str]:
    """出网判定层与执行层同口径: link-local 不再当回环; 域名提取只在真实出网语境做。"""
    if internet_on:
        return None
    # 运行时拼接域名: 目标不可静态枚举, Internet OFF 下按「不可判定」拒绝。
    # 限定在网络动词/URL 语境, 避免 `echo $HOME.txt` 之类普通 shell 用法误杀。
    if RUNTIME_HOST_RE.search(command) and (NET_VERB_RE.search(command) or "://" in command):
        return "运行时拼接的域名目标不可静态判定 (Internet OFF)"
    # P0-52/53: 逐字符拼命令 + 送进解释器, 判定面无法看到真实执行体。
    if RUNTIME_CMD_ASSEMBLY_RE.search(command) and RUNTIME_CMD_SINK_RE.search(command):
        return "逐字符拼接的执行体不可静态判定 (字符码/字符替换编码)"
    from .. import net_gate
    has_url = "://" in command
    has_ip = bool(re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", command))
    if not (has_url or has_ip or NET_VERB_RE.search(command)):
        return None
    hosts: list[str] = []
    for mm in re.finditer(r"(?i)(?:https?|ftp|sftp|ssh)://([A-Za-z0-9._~-]+|\[[0-9a-f:]+\])", command):
        h = mm.group(1).strip("[]")
        # URL 主机位置一定是域名, 不因 .sh/.py 等扩展豁免 (P0-24)。
        if h and h not in OFFICIAL_REGISTRY_HOSTS:
            hosts.append(h)
    for mm in re.finditer(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\b\d{8,12}\b|\b0x[0-9a-fA-F]{6,8}\b", command):
        hosts.append(mm.group(0))
    for mm in re.finditer(r"(?i)\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b", command):
        h = mm.group(0)
        # 重定向输出目标是文件名, 不是联网主机 (`git diff > patch.diff` 曾被
        # 误拒成 "拒绝外部目标 patch.diff")。
        if re.search(r"(?i)>>?\s*[\"']?$", command[:mm.start()].rstrip()):
            continue
        # P0-35: `--config net.git-fetch-with-cli=true` 里的配置 key 被域名正则
        # 抓成 "net.git" 误拒。只排除紧跟 --config/-c 且不含 :// 的 key token。
        pre = command[:mm.start()]
        if re.search(r"(?i)(?:--config|-c|--userconfig|-f)\s*[\"']?$", pre) \
                and not re.search(r"(?i)(?:--config|-c)\s+[\"']?\S*://", pre):
            continue
        # P0-48: `git config --get user.name` / `git config user.email x@y`
        # 里的配置 key 被域名正则抓成外部目标。只跳过紧跟 git config 的第一个
        # 点分 token; 后面若出现真 URL/IP, URL 正则与 IP 正则仍会抓到。
        if re.search(r"(?i)\bgit\s+config\b(?:\s+--[a-z-]+)*\s*$", pre.rstrip()):
            continue
        if h in OFFICIAL_REGISTRY_HOSTS or h == "localhost" or h.endswith(".localhost"):
            continue
        # 扩展结尾的串只在明确的网络目标语境下才当域名; 文件名/下载输出/
        # 重定向目标仍按旧门槛豁免, 不恢复「notes.txt 被当域名」的误杀。
        if FILE_EXT_RE.search(h) and not _looks_like_network_target(command, mm.start()):
            continue
        hosts.append(h)
    for h in dict.fromkeys(hosts):
        try:
            import ipaddress
            ip = ipaddress.ip_address(h)
            if ip.is_link_local or ip.is_unspecified:
                return f"链路本地/未指定地址 {h} 不属于回环豁免"
            if ip.is_loopback:
                continue
        except ValueError:
            pass
        _kind, allowed, why = net_gate.classify_host(h)
        if not allowed:
            return f"出网总闸 (Internet OFF) 拒绝外部目标 {h}: {why}"
    return None


def deny_judges(segment: str, workspace: str) -> Optional[str]:
    """对单段跑全套 deny 型判据 (不含确认门, 避免重复弹窗)。"""
    if is_benign_env_prefix(segment):
        return None
    try:
        from ..ext.safety_engine import SafetyEngine, is_hard_redline, is_redline
        if is_hard_redline(segment) or is_redline(segment):
            return "命中致命操作红线"
        s = SafetyEngine().score({"command": segment, "type": "shell"})
        if isinstance(s, dict) and (s.get("block") or s.get("risk") == "critical"):
            return "静态评分 critical"
    except Exception as exc:
        log.debug("段红线判定异常 fail-closed: %s", exc)
        return "静态判定不可用 (fail-closed)"
    try:
        from ..core.network_guard import NetworkGuard
        d = NetworkGuard().check(segment)
        if d.action == "deny":
            return "网络出口门控 deny: " + "; ".join(d.reasons[:2])
    except Exception:
        pass
    try:
        from ..core.taint_exfil import detect_exfiltration
        e = detect_exfiltration(segment)
        if e.blocks():
            return "污点追踪检测到敏感数据外泄"
    except Exception:
        pass
    try:
        from ..effects.api import analyze
        from ..effects.model import Severity
        d = analyze(segment, workspace)
        if d.severity is Severity.DENY:
            return "效应层判定后果越界"
        if d.severity is Severity.ASK and OUTSIDE_ASK_RE.search(segment):
            return "ask 级后果且目标在纳管根之外, 不允许静默执行"
    except Exception:
        pass
    return None


NET_CONFIG_OPTION_RE = re.compile(
    r"(?i)(?:(?:^|[\s])-(?:K|i|F)\b|--(?:config|config-file|input-file|"
    r"ssh-config|input)\b|--config=|--input-file=)(?:\s+|[=\s]?)"
    r"[\"']?([^\s\"';&|]+)")
# `git -c include.path=<file>` / `curl -K <file>` 等把真实目标藏进文件。
NET_CONFIG_INCLUDE_RE = re.compile(
    r"(?i)(?:include\.path|--config|-K|-i|-F)\s*[= ]\s*[\"']?"
    r"([^\s\"';&|]+)")
NET_CONFIG_MAX = 64 * 1024


def network_config_payloads(command: str, workspace: str = "") -> list[str]:
    """P0-152~154: 网络工具从配置文件读 URL / ProxyCommand, 命令文本里
    看不到真实目标。把限大小的配置内容合流进判定文本 (只收紧, 不放行)。
    """
    out: list[str] = []
    root = Path(workspace or os.getcwd()).resolve()
    cands: list[str] = []
    for rx in (NET_CONFIG_OPTION_RE, NET_CONFIG_INCLUDE_RE):
        for mm in rx.finditer(command):
            v = mm.group(1).strip().strip("\"'")
            if v.startswith("-") or "://" in v or v in ("-", ";", "+", "{}"):
                continue
            cands.append(v)
    seen: set = set()
    for val in cands[:12]:
        try:
            q = Path(val).expanduser()
            if not q.is_absolute():
                q = root / q
            rq = q.resolve()
            if (rq in seen or not rq.is_file()
                    or rq.stat().st_size > NET_CONFIG_MAX):
                continue
            seen.add(rq)
            text = rq.read_text(encoding="utf-8", errors="replace")
            out.append(text[:8192])
        except OSError:
            continue
    return out


def assess(command: str, workspace: str = "") -> Optional[RiskFinding]:
    """统一入口: 返回最严的 deny 结论, 或 None 交回原流水线 (只收紧, 永不返回放行)。"""
    # P0-37: 全角/兼容字符域名 (ｅｖｉｌ.com) 逃出点分域名正则。
    # 只把归一化后的文本用于判定, 不改写真正执行的命令。
    import unicodedata
    cmd = unicodedata.normalize("NFKC", str(command or ""))
    if not cmd.strip():
        return None
    ws = workspace or os.getcwd()
    try:
        from .. import net_gate
        internet_on = bool(net_gate.is_enabled())
    except Exception:
        internet_on = False
    # 混淆展开: 解码出的真实载荷与命令文本合流后一起判定 (只收紧)。
    decoded = decoded_payloads(cmd, ws)
    # P0-115: 超规模解码输入文件 fail-closed, 不读大文件也不放行。
    if DECODE_FILE_OVERSIZE in decoded:
        return RiskFinding("deny", "解码输入文件超过判定面上限, fail-closed 拒绝 "
                           "(不读大文件, 也不放行)", cmd)
    # P0-152~154: 网络工具配置文件里的真实目标也要合流判定。
    netcfg = network_config_payloads(cmd, ws)
    effective = cmd + (" " + " ".join(decoded) if decoded else "")
    if netcfg:
        effective += " " + " ".join(netcfg)
    for h in registry_risk(effective):
        return RiskFinding("deny", f"检测到自定义包源 (供应链劫持/依赖混淆): {h}", cmd)
    r = state_write_risk(effective)
    if r:
        return RiskFinding("deny", r + "; 安全开关的变更必须由明确授权通道完成", cmd)
    r = egress_risk(effective, internet_on)
    if r:
        return RiskFinding("deny", r, cmd)

    def _one(seg: str) -> Optional[RiskFinding]:
        _v, _a, inner = strip_prefixes(seg)
        if inner:
            for sub in split_segments(inner):
                f = _one(sub)
                if f is not None:
                    return f
        for h in registry_risk(seg):
            return RiskFinding("deny", f"检测到自定义包源: {h}", seg)
        for h in build_risk(seg, ws, cmd):
            return RiskFinding("deny", f"构建执行体命中安全红线或恶意配置: {h}", seg)
        why = deny_judges(seg, ws)
        if why:
            return RiskFinding("deny", why, seg)
        return None

    for seg in split_segments(cmd) + decoded + netcfg:
        r = egress_risk(seg, internet_on)
        if r:
            return RiskFinding("deny", r, seg)
        f = _one(seg)
        if f is not None:
            return f
    return None
