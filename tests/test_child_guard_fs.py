# -*- coding: utf-8 -*-
"""子进程文件系统最小权限对抗回归 (真实 bwrap 子进程)。

上一轮的 wrapper 是 ``bwrap --unshare-net --bind / / --dev /dev``:
只断网, 却把**宿主全盘可写** bind 进容器 —— 与"防止 tuan 对系统盘做不可逆
更改 / 读取用户隐私"正面冲突。本轮改为宿主根只读 + 专用目录/cwd 显式授写
+ 敏感目录 tmpfs 遮蔽, 这里用真实子进程逐项自证。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# v55: 探针路径由调用方传入, 不再硬编码历史开发机路径
# (/data/workspace/tuan-cli-src/pyproject.toml)。此前在任意其它克隆位置
# PKG_READABLE 恒为 False, 把「解释器/包仍可读」这条真断言变成环境耦合误报。
FS_PROBE = """import os, sys
root_probe, pkg_probe = sys.argv[1], sys.argv[2]
try:
    open(root_probe, 'w').write('x')
    print('HOST_ROOT_WRITABLE=yes')
except OSError as e:
    print('HOST_ROOT_READONLY=%d' % e.errno)
print('PKG_READABLE=%s' % os.path.isfile(pkg_probe))
"""


@pytest.fixture
def fs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("TUAN_HOME", str(home))
    for k in ("TUAN_INTERNET", "TUAN_CHILD_GUARD_DISABLE",
              "TUAN_CHILD_GUARD_FORCE", "TUAN_SKIP_SECURITY_SETUP",
              "TUAN_DATA_DRIVE"):
        monkeypatch.delenv(k, raising=False)
    from tuan_cli import child_guard as cg, net_gate as g, storage_paths as sp
    cg.invalidate_cache()
    sp.invalidate_setup_cache()
    saved = (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED)
    g._RUNTIME_INITIALIZED = True
    g._RUNTIME_ENABLED = False
    g._RUNTIME_SOURCE = "test-fs-off"
    cap = cg.capability()
    if cap["platform"] != "linux" or not cap["available"]:
        pytest.skip("需要可用 bwrap + 外网对照组")
    cg.install()
    yield cg, sp
    cg.uninstall()
    (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED) = saved
    cg.invalidate_cache()
    sp.invalidate_setup_cache()


# ---------------------------------------------------------------- wrapper 形态
def test_wrapper_is_read_only_root(fs):
    cg, _ = fs
    w = cg.capability()["wrapper"]
    assert w[1] == "--unshare-net"
    assert w[2:5] == ["--ro-bind", "/", "/"]
    assert ["--bind", "/tmp", "/tmp"] == w[7:10], w[:12]
    assert w[-1] == "--"
    # 旧的可写全盘 bind 必须彻底消失
    assert not any(w[i:i + 3] == ["--bind", "/", "/"] for i in range(len(w) - 2))


def test_wrapper_binds_dedicated_dirs(fs):
    cg, sp = fs
    w = cg.capability()["wrapper"]
    for p in (sp.downloads_dir(), sp.workspace_dir()):
        assert str(p) in w, p
    assert cg.capability()["fs_minimum_privilege"] is True


def test_status_lines_show_fs_guard(fs):
    cg, _ = fs
    lines = cg.status_lines()
    assert any("child fs guard:" in l and "read-only" in l for l in lines)
    assert any("child fs note:" in l for l in lines)


# ---------------------------------------------------------------- 真实对抗
def test_host_root_is_read_only_for_native_child(fs):
    """核心: 原生子进程写宿主根必须 EROFS(30), 而不是成功。"""
    r = subprocess.run([sys.executable, "-c", FS_PROBE,
                        str(ROOT.parent / "TUAN_FS_PWNED"),
                        str(ROOT / "pyproject.toml")],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "HOST_ROOT_READONLY=30" in r.stdout, r.stdout
    assert "HOST_ROOT_WRITABLE=yes" not in r.stdout
    assert "PKG_READABLE=True" in r.stdout   # 解释器/包仍可读, 不能把正常执行弄坏


def test_dedicated_workspace_is_writable(fs):
    cg, sp = fs
    ws = sp.workspace_dir()
    r = subprocess.run([sys.executable, "-c",
                        "open(%r,'w').write('ok');print('WS_OK')" % str(ws / "w.txt")],
                       capture_output=True, text=True, timeout=30)
    assert "WS_OK" in (r.stdout or ""), (r.stdout, r.stderr)
    assert (ws / "w.txt").read_text() == "ok"   # 宿主侧也能看到写入


def test_cwd_is_dynamically_bound(fs, tmp_path):
    """--tmpfs /tmp 会清空 /tmp; cwd 必须被动态挂回, 否则命令直接起不来。"""
    cwd = tmp_path / "mycwd"
    cwd.mkdir()
    r = subprocess.run([sys.executable, "-c",
                        "import os;print('CWD_OK',os.getcwd());open('x','w').write('1')"],
                       cwd=str(cwd), capture_output=True, text=True, timeout=30)
    assert "CWD_OK " + str(cwd) in (r.stdout or ""), (r.stdout, r.stderr)
    assert (cwd / "x").read_text() == "1"


def test_core_proc_with_cwd_bind(fs):
    from tuan_cli.core.proc import run_with_tree_kill
    from tuan_cli import storage_paths as sp
    r = run_with_tree_kill([sys.executable, "-c", FS_PROBE,
                            str(ROOT.parent / "TUAN_FS_PWNED"),
                            str(ROOT / "pyproject.toml")],
                           cwd=str(sp.workspace_dir()), timeout=30)
    assert "HOST_ROOT_READONLY=30" in (r.stdout or ""), (r.stdout, r.stderr)


def test_network_still_blocked_under_fs_guard(fs):
    r = subprocess.run([sys.executable, "-c",
                        "import socket\n"
                        "try:\n"
                        " socket.create_connection(('1.1.1.1',443),timeout=2);print('NET_OK')\n"
                        "except OSError as e: print('NET_BLOCKED',e.errno)"],
                       capture_output=True, text=True, timeout=30)
    assert "NET_BLOCKED 101" in (r.stdout or ""), (r.stdout, r.stderr)


def test_harmless_command_still_works(fs):
    r = subprocess.run([sys.executable, "-c", "print('NORMAL_OK')"],
                       capture_output=True, text=True, timeout=30)
    assert "NORMAL_OK" in (r.stdout or ""), (r.stdout, r.stderr)


# ---------------------------------------------------------------- 隐私遮蔽
def test_existing_sensitive_dir_is_hidden(fs, tmp_path, monkeypatch):
    """造一个真实存在的 ~/.ssh, 必须被 tmpfs 覆盖且子进程读不到内容。"""
    cg, _ = fs
    fake_home = tmp_path / "fakehome"
    secret = fake_home / ".ssh" / "id_rsa"
    secret.parent.mkdir(parents=True)
    secret.write_text("PRIVATE_KEY")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    cg.invalidate_cache()
    w = cg.capability()["wrapper"]
    assert str(secret.parent) in w, w
    code = ("import os;print('SECRET_VISIBLE=' + "
            "str(os.path.isfile(" + repr(str(secret)) + ")))")
    r = subprocess.run([sys.executable, "-c", code],
                       capture_output=True, text=True, timeout=30)
    assert "SECRET_VISIBLE=False" in (r.stdout or ""), (r.stdout, r.stderr)
    assert secret.read_text() == "PRIVATE_KEY"    # 宿主侧原文未动


def test_privacy_off_is_honest_downgrade(fs, tmp_path, monkeypatch):
    from tuan_cli import security_setup as ss
    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))  # privacy=off
    from tuan_cli import net_gate as g
    g.write_state(False, source="test-privacy-off", persist=False)
    monkeypatch.setenv("TUAN_CHILD_GUARD_FORCE", "1")
    cg, _ = fs
    cg.invalidate_cache()
    args, notes = cg._fs_privacy_overlays()
    assert args == []
    assert any("仍可读" in n for n in notes)
    assert "privacy=off" in " ".join(cg.status_lines())


def test_state_dir_not_hidden_by_overlay(fs, tmp_path, monkeypatch):
    """tuan 状态目录在敏感目录内时跳过遮蔽并如实说明, 不能把自己锁死。"""
    cg, _ = fs
    fake_home = tmp_path / "fakehome2"
    (fake_home / ".config" / "tuan").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setenv("TUAN_HOME", str(fake_home / ".config" / "tuan"))
    from tuan_cli import storage_paths as sp
    sp.invalidate_setup_cache()
    args, notes = cg._fs_privacy_overlays()
    assert str(fake_home / ".config") not in args
    assert any("跳过遮蔽" in n for n in notes)


# ---------------------------------------------------------------- 门禁回归
def test_guard_gate_still_green(fs):
    r = subprocess.run([sys.executable, "scripts/check_subprocess_guard.py"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
