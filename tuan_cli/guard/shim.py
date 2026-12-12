"""shell 侧钩子: 让每一条命令都先问一句 Tuan, 哪怕命令是子 agent 起的。

做法 (bash): ``BASH_ENV`` 指向本文件 → 非交互 bash 启动时先 source 它 →
装一个 ``DEBUG`` trap。``shopt -s extdebug`` 让 trap 返回非零时**跳过该命令**
(bash 官方语义), 于是"拒绝了"就真的不执行, 而不是只打印一句警告。

三点必须说清楚, 否则这套东西会变成新的坑:
1) 只覆盖 bash (``sh``/``dash`` 不读 BASH_ENV, zsh 只对交互读 ZDOTDIR)。
   覆盖不到的语言层由进程级措施兜底 (见 docs/guard-inheritance.md 的"边界")。
2) 钩子自己不能无限递归: 内部命令会再次触发 DEBUG, 所以用 ``_TUAN_G_IN`` 上锁。
3) 代理连不上时**默认拒绝** (``TUAN_GUARD_FAILCLOSED=1``); 要"连不上就放行"
   必须显式改这个变量 —— 默认值不能是可被环境打破的那一边。
"""

from __future__ import annotations

import os
from pathlib import Path

SHIM_VERSION = "6"


SHIM_TEMPLATE = r"""# tuan-guard shim v__VERSION__  (由 `tuan guard shim` 生成, 手改会被覆盖)
# 目标: 子 agent 起的每一条 bash 命令, 都先过 Tuan 的确定性裁决。

if [ -n "$TUAN_GUARD_PORT" ] && [ -n "$TUAN_GUARD_TOKEN" ]; then
  : "${TUAN_GUARD_DIR:=/tmp/tuan-guard-$(id -u)}"
  export TUAN_GUARD_DIR
  [ -d "$TUAN_GUARD_DIR" ] || { mkdir -p "$TUAN_GUARD_DIR" 2>/dev/null && chmod 700 "$TUAN_GUARD_DIR" 2>/dev/null; }

  _tuan_g_cleanup() {
    # 清理自己的命令文件: 子 shell 里摘掉 guard 变量 → PATH 包装器直接 exec
    # 真正的 rm, 不会为「清理临时文件」再问一次代理 (否则这条 rm 自己也会被
    # 判成 E-PROTECTED-DELETE, 往 stderr 打一条假拒绝)。
    ( unset TUAN_GUARD_PORT TUAN_GUARD_TOKEN; command rm -f "$1" ) 2>/dev/null
  }

  _tuan_g_check() {
    # 递归上锁: 钩子内部执行的命令也会触发 DEBUG
    [ -n "$_TUAN_G_IN" ] && return 0
    # extdebug 必须在 trap 内部打开: 在 BASH_ENV 里打开会让 bash 以为要进
    # bashdb 调试器 (打印 "cannot start debugger" 并把 extdebug 关掉, 于是
    # "拒绝"只剩一句提示、命令照跑)。放在这里打开则干净地生效。
    if [ -z "$_TUAN_G_EXT" ]; then
      _TUAN_G_EXT=1
      shopt -s extdebug 2>/dev/null || true
    fi
    local _cmd="$BASH_COMMAND"
    [ -z "$_cmd" ] && return 0
    case "$_cmd" in
      *"$TUAN_GUARD_TOKEN"*) return 0 ;;   # 钩子自己的请求里带令牌, 不重复判
    esac

    # 轻量预筛 (TUAN_GUARD_PREFILTER=none 时全量判): 只把"可能产生后果"的命令
    # 送过去, 避免 echo/cd/test 这种每步一次往返拖慢脚本
    if [ "${TUAN_GUARD_PREFILTER:-danger}" != "none" ]; then
      case "$_cmd" in
        *rm\ *|*rmdir*|*unlink*|*dd\ *|*mkfs*|*fdisk*|*shred*|*chmod*|*chown*|\
        *mv\ *|*cp\ *|*tee\ *|*truncate*|*install\ *|*ln\ *|*find\ *|*tar\ *|*zip*|\
        *curl*|*wget*|*ssh*|*scp*|*rsync*|*nc\ *|*ncat*|*socat*|*telnet*|\
        *sudo*|*su\ *|*doas*|*eval*|*exec*|*source*|*\.\ *|*bash*|*sh\ *|*zsh*|*python*|\
        *node*|*perl*|*ruby*|*php*|*git\ *|*docker*|*podman*|*kubectl*|*systemctl*|\
        *service\ *|*crontab*|*at\ *|*mount*|*umount*|*insmod*|*modprobe*|*iptables*|\
        *nft*|*useradd*|*passwd*|*kill*|*pkill*|*shutdown*|*reboot*|*poweroff*|*halt*|\
        *">"*|*"|"*|*\`*|*'$('*|*base64*|*openssl*|*gpg*|*chpasswd*|*visudo*)
          : ;;
        "export "*|"unset "*|"local "*|"declare "*|"typeset "*|"readonly "*|"read "*) return 0 ;;
        "echo "*|"printf "*|"cd "*|"pwd"|"true"|"false"|":"|"["*|"test "*|"return "*|"shift"|"break"|"continue")
          return 0 ;;
        *) : ;;
      esac
    fi

    _TUAN_G_IN=1
    local _f _rc _ans _word
    _f="$TUAN_GUARD_DIR/c.$$.$RANDOM"
    if ! printf '%s' "$_cmd" >"$_f" 2>/dev/null; then
      _TUAN_G_IN=
      echo "[tuan-guard] 无法写出待判命令; 按拒绝处理" >&2
      exit 1
    fi

    # 用"复合命令的重定向"而不是 `exec 3<>`: 后者在 DEBUG trap 里一旦连不上,
    # bash 会直接退出 (连提示都来不及打), 看起来像"静默放行/静默失败"。
    if ! { printf 'CHECK %s %s %s\n' "$TUAN_GUARD_TOKEN" "$_f" "$PWD" >&3 \
           && IFS= read -r _ans <&3; } \
         3<>"/dev/tcp/${TUAN_GUARD_HOST:-127.0.0.1}/$TUAN_GUARD_PORT" 2>/dev/null; then
      _tuan_g_cleanup "$_f"
      _TUAN_G_IN=
      _ans=""
      if [ "${TUAN_GUARD_FAILCLOSED:-1}" = "1" ]; then
        echo "[tuan-guard] 连不上审批代理 ($TUAN_GUARD_PORT): 按拒绝处理 (TUAN_GUARD_FAILCLOSED=0 可放行)" >&2
        exit 1
      fi
      return 0
    fi
    _tuan_g_cleanup "$_f"
    _TUAN_G_IN=
    _word="${_ans%% *}"
    case "$_word" in
      ALLOW|PONG) return 0 ;;
      DENY)
        echo "[tuan-guard] ${_ans#DENY }" >&2
        echo "[tuan-guard] 该命令已被 Tuan 拦截 (与用哪个模型无关)" >&2
        echo "[tuan-guard] 怎么办: 改成工作区内等价写法, 或 tuan safe inherit run --command '<命令>' 在隔离里跑, 或回到 Tuan 会话人工确认一次" >&2
        # 不用 `return 1` 指望 extdebug 跳过: 这里直接退出, 保证命令一步都不执行。
        # 代价是脚本会中止 —— 这是"拒绝"该有的代价, 不是 bug。
        exit 1
        ;;
      *)
        # 响应无法解析 = 代理异常: 同样按失败处理
        if [ "${TUAN_GUARD_FAILCLOSED:-1}" = "1" ]; then
          echo "[tuan-guard] 审批响应异常, 按拒绝处理: ${_ans:-<空>}" >&2
          exit 1
        fi
        return 0
        ;;
    esac
  }

  trap '_tuan_g_check' DEBUG
fi
"""


def shim_path() -> Path:
    from .broker import runtime_dir

    return runtime_dir() / f"bash_env_v{SHIM_VERSION}.sh"


def shim_text() -> str:
    return SHIM_TEMPLATE.replace("__VERSION__", SHIM_VERSION)


def install_shim() -> Path:
    """写好钩子文件 (0600) 并返回路径。内容按版本号缓存, 升级后自动换新文件。"""
    p = shim_path()
    try:
        old = p.read_text(encoding="utf-8")
    except OSError:
        old = ""
    if old != shim_text():
        tmp = p.with_suffix(".tmp")
        tmp.write_text(shim_text(), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(p)
    return p
