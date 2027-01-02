# 可选隔离后端：NANOGATE 官方插件

`tuan-nanogate` 是 Tuan-CLI 的**官方可选**系统级隔离后端，对应配置 `sandbox.backend=nanogate`。它与 `bwrap-hardened` / `docker` / `seatbelt` / `jobobject` 并列，**不替代** Tuan 的爆炸半径预览、硬红线、多阶段确认、`/undo` ledger 与 posture budget。

## 分层

| 层 | 归属 |
|---|---|
| L3 决策（预览 / 红线 / 审批 / 撤销 / posture budget） | Tuan-CLI |
| L0–L2 强制（BPF LSM 17 hooks、seccomp A1、netns/mount、NGPROXY1 代理、审计环） | NANOGATE（插件驱动） |

Tuan 仓只保留 6 个注册点，真实实现在 NANOGATE 仓 `integrations/tuan-cli/`；两个仓库互不硬依赖：不装插件时后端如实不可用。

## 启用

```bash
pip install -e /path/to/NANOGATE/integrations/tuan-cli
python -m tuan_nanogate doctor            # 7 项真实只读能力探测
sudo -E make -C /path/to/NANOGATE load   # 需要 lsm=...,bpf 的主机 + CAP_BPF
tuan config set sandbox.backend nanogate
tuan doctor --compact                     # 看 isolation backend 一行
```

`doctor()` 检查 `linux` / `lsm_bpf` / `bpftool` / `build_files` / `pin_dir` / `pins` / `pins_readable`，全部通过才 `available=true`。

## 可选 ≠ 默认

`nanogate` 在 `sandbox/backends.py` 的 `_OPTIONAL_BACKENDS` 中，**不进入 `auto` 强度降序**：安装插件不改变任何现有用户的默认隔离层级。只有显式 `sandbox.backend=nanogate` 才会选择它，且自检不过时 `pick_backend` 返回 `(name, False)` 并**不回落**到其它后端，交由上层 fail-closed 裁决。

## 失败即关闭

`core/sandbox_provider.py::NanogateSandbox` 是薄适配器；插件 `doctor()` 不全绿时 `healthcheck().available=False`、`run()` 返回 `enforced=False`，`manager._run_provider()` 收敛成 `terminal_refusal=True`。能力齐备时走 `BPF_OBJ_GET` 重开 pinned 对象 → `nanogate-supervisor --init-only` 起域与 consumer → `pass_fds` 交给 `nanogate-exec` 的 S0/S2 边界，**无裸跑回落**。

`os_boundary` / `egress_plan` 已把 `nanogate` 归入强后端。`egress_plan` 目前无法核验 NGPROXY1 的域名级握手，因此遇逐命令域名声明时按 `MODE_UNPROVABLE` **断网**（fail-closed），不放行。

插件侧另有 `NGEGRESS1` 证据契约：`_run_provider()` 传下来的 `profile.network=False` 或 `profile.allowed_domains` 必须在启动域**之前**由真实代理 harness 的证据文件证明（断网需 `NET_DENIED`、域名需逐项匹配且绑定 `NG_SESSION_TOKEN`）。缺证据、域名不符或陈旧 token → `enforced=False` 且命令不启动，不会把 Tuan 的出网约束静默丢弃后宣称隔离成功。证据格式见 NANOGATE 仓 `integrations/tuan-cli/tuan_nanogate/egress.py`。`PROXY_READY` 不是自报 flag：同仓的 `tuan_nanogate/harness.py` 会真启动 `nanogate-proxy.py`、真发 4 个 NGPROXY1 TCP 帧、真写审计 JSONL，`egress.verify_audit()` 在插件启动域之前复核这条链（session 绑定、坏 token / 未声明域名拒绝探针、无越界 allow、无陈旧日志）。这只证明用户态代理，仍不等于内核 L2 已通过。NGEGRESS v2 另带 `endpoint`（真实回环监听地址）：插件在命令**执行前**发一帧 NGPROXY1 并要求审计链出现新增 `handshake allow`，在**执行后**再复核一次，因此代理中途死掉不会得到 `enforced=True`；停掉代理但历史链仍新鲜时会直接拒绝且不启动命令。v3 进一步：证据端点必须等于 BPF LSM 唯一允许的托管端点 `127.0.0.1:39081`（从 BPF 源码/策略/代理 CLI 三处派生交叉校验，随机端口不再被接受），且命令执行期间新增的审计记录会被单独复核，出现越界 `egress allow` 即不宣称 enforced。注意 **`enforced` 的作用域不等于出网被代理**：`enforced=True` 只表示域已启动、主机侧代理在命令前后都活着、命令窗口无越界 allow，不表示命令自己的出网经过该代理。插件侧 `egress_path.blocks()` 从真实源码机械派生出四条独立硬阻断：`ng_stage1` 的 `unshare(CLONE_NEWNET)`（域内回环≠主机回环）、附录 B `allow_list` 无 `SYS_socket/connect/bind`、§4.6 `env_allow` scrub `*_TOKEN`、A4 `ng_close_inherited_fds`/`close_at_stage1` 且 `socket_bind` 全 deny。所以不是"缺一个域内 shim"，而是需同时改 §4.6 白名单、附录 B、A4 继承 fd 与 netns 设计四处承力不变量。`provider.run()` 把事实单独写进 `evidence["egress_enforced"]`（无 `NGSHIM1` 时恒 False）与 `egress_path_blockers`；`NGSHIM1` 是给未来真实域内 harness 的严格接线口，缺证据报 `UNPROVEN` 而不拒绝域执行。`make egress-path-check`（15/15）任意主机可跑。**作用域证据现在真的到达调用方**：`SandboxExecResult` 新增带默认值的 `evidence` 字段，`_run_provider` 的成功与 `terminal_refusal` 分支都整包传递，`as_shell_text()` 在 `egress_enforced` 非 True 时追加一行 `[nanogate]` 提示（含四条阻断名），无 evidence 时不加噪声。此前 manager 只拷 6 个字段、把 evidence 丢弃，插件里分开报告的事实到这一层就消失了（第二十一处结构性假绿）。NANOGATE 仓的 `make egress-scope-wiring-check`（14/14）在 L1 里 clone 本仓，只 patch 两个注入点、中间走真实适配器/manager 代码做端到端断言。**来源归因**：`nanogate-proxy.py` 给它写的每行审计标 `origin=host`；NGSHIM1 必须指向命令窗口内一条 `origin=domain` 的握手行，命令前主机侧探针的 `handshake allow` 不再能被当成域内证据（此前 `egress_enforced=True` 的一个"正例"因此被推翻）。`make egress-path-check`（31/31）用一条显式标注 SIMULATED 的域内来源行验证接线口语义，**不宣称域内出网路径已接线**；四条承力不变量仍未放宽。**已验证行快照**：`verify_execution_window()` 现在返回它实际验证过的窗口行对象，provider 分离后直传 `assess`，后者不再从磁盘重读审计链 —— 窗口判定后重写 JSONL 也不会改变被检查的内容（此前"验证了 A、检查时用了 B"的最后一处变体）。**发布级 L2 状态**：`L2_VERIFIED` 恒为 False 的插件硬常量随 evidence 到达了 `SandboxExecResult`，但此前只有 `healthcheck()` 读它、执行结果链路没有消费者。现 `as_shell_text()` 独立判定 `l2_unproven`，与 `egress_unproven` 用 `or` 合并成一条 `[nanogate]` 声明，明确写 `L2_VERIFIED=False` 与 `enforced 不等于 verifier/attach/E01-E26 通过`；**不拒绝执行、不改 `enforced`、不把 L2 变绿**，只让"从未跑过发布级内核门禁"在终端可见。NANOGATE 仓的 `make egress-scope-wiring-check`（19/19）有决定性对照：即使 `egress_enforced=True`，L2 提示仍独立出现。**派生阻断优先于自报位**：`NGSHIM1.facts` 没有生产 emitter、四位全是自报，而 `blocks()` 从真实 loader 源码派生出四条硬阻断全成立；此前这个派生结果只进展示字段，导致合规 NGSHIM1 可以让 `egress_enforced=True` 与"内核源码说域内连不上网"并存。现在 `egress_enforced=True` 以 `not closed` 为唯一硬前置（`make egress-path-check` 35/35 有决定性对照），正例统一在显式标注 `SIMULATED FUTURE STATE` 的 patch 下验证接线口契约，**不宣称域内路径已接线**。

## 诚实边界

NANOGATE 的 L2 发布门禁（verifier / 17 hook attach / 19 `BPF_PROG_RUN` 分支 / E01–E26 / 内核侧性能预算）仍在 `[self-hosted, linux, bpf-lsm]` runner 上排队。插件 `L2_VERIFIED` 恒为 `False`：`doctor().available` 只表示**域可启动**，不表示沙箱已经内核验证过。在此之前，选择该后端只会得到 fail-closed 拒绝，这是设计如此。

详见 NANOGATE 仓 `integrations/tuan-cli/README.md` 与 `docs/DEPLOYMENT.md` §6.5。
