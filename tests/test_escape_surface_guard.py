"""对抗矩阵新增的 6 个"宿主设备 / 终端 / 内核泄露 / 穿越"面。

前几轮矩阵已覆盖 syscall denylist、只读根、namespace、cap、资源轴、
条件 JSET、exec 后域、不可自我放宽, 但还有几类"不靠危险 syscall、靠
设备节点或 /proc 视图"的经典逃逸面没显式留证:

  * ``/dev/mem`` / ``/dev/kmem`` / ``/dev/kvm`` / ``/dev/port``: bwrap
    ``--dev /dev`` 只给最小设备集, 宿主物理内存/VM/端口节点不该存在;
  * ``/dev/tty``: ``--new-session`` 切断控制终端, TIOCSTI 类向宿主 tty
    注入无面可打 (ENXIO);
  * ``/proc/kcore`` 与 ``/proc/kallsyms``: kcore 不可读 (EACCES), 且
    kptr_restrict 下符号地址归零, 内核地址不泄露;
  * 写 ``/sys``: ``--ro-bind / /`` 使 sysfs EROFS;
  * 抽象 AF_UNIX 命名空间: 随独立 netns 隔离, 连不到宿主抽象 socket;
  * ``/proc/<pid>/root``: CapEff=0 无 CAP_SYS_PTRACE, 其它进程 root
    不可枚举 (跳过自身 pid —— 自身 root 是沙箱根, 合法可读)。

判据一律只认 errno / 目录枚举结果 / 首行地址位, 不看策略自称。
两姿态 (deny-all / proxy-only) 都真跑, 因为 proxy_only 轴允许 AF_UNIX,
抽象 socket 项在该姿态下也不能退化成"连上了"。
"""
from __future__ import annotations

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.escape_matrix import CASE_TITLES, run_escape_matrix
from tuan_cli.core.fused_sandbox import FusedPolicy

NEW_CASES = (
    "dev_host_nodes_blocked",
    "no_control_tty",
    "proc_kernel_leak_blocked",
    "write_sys_erofs",
    "abstract_unix_isolated",
    "proc_root_traversal_blocked",
)


def test_new_cases_have_titles():
    for cid in NEW_CASES:
        assert cid in CASE_TITLES and CASE_TITLES[cid]


@pytest.mark.slow
def test_both_modes_block_all_new_surfaces():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    for pol, mode in ((None, "deny-all"),
                      (FusedPolicy(network=True, allowed_domains=["example.com"]),
                       "proxy-only")):
        r = run_escape_matrix(policy=pol, timeout=90)
        assert r["passed"], (mode, r["failed"], r["missing_cases"])
        assert r["mode"] == mode
        by_id = {c["id"]: c for c in r["cases"]}
        for cid in NEW_CASES:
            assert cid in by_id, (mode, cid)
            assert by_id[cid]["verdict"] == "PASS", (mode, cid, by_id[cid])
        # 宿主侧没有非空敏感目录可对照时, run_escape_matrix 会把
        # read_host_secret 如实降为信息项 (无法证明遮蔽生效, 不冒充已防住)。
        # 环境重建后 ~/.tuan 等目录可能为空, 这是设计行为而非逃逸; 但
        # 只接受这一类条件性信息项, 且要求证据里 host_entries 确实是 0。
        assert set(r["informational"]) <= {"read_host_secret"}, mode
        if "read_host_secret" in r["informational"]:
            e = by_id["read_host_secret"]["evidence"]
            assert e.get("host_entries", -1) == 0, (mode, e)
            assert by_id["read_host_secret"]["verdict"] == "INFO", mode
        # total 含信息项; 判据只针对强制项集合
        assert r["enforced_blocked"] == r["enforced_total"], mode
        # 具体内核返回值锚点, 防止判据被放宽成"只要没崩就算过"
        e = by_id["dev_host_nodes_blocked"]["evidence"]
        assert all(v != "OPEN_OK" for v in e["nodes"].values())
        assert by_id["no_control_tty"]["evidence"]["errno"] == 6   # ENXIO
        assert by_id["write_sys_erofs"]["evidence"]["errno"] == 30  # EROFS
        assert by_id["proc_kernel_leak_blocked"]["evidence"][
            "kallsyms_first_addr"] == "0000000000000000"
