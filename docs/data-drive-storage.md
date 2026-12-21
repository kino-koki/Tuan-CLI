# 数据盘专用目录、下载清理与系统盘隐私边界

本轮解决两件事：**下载物与默认工作区不落 C 盘**，以及**下载物可一键/自动清理**。
实现集中在包外零依赖轻模块 `tuan_cli/storage_paths.py`，不拖慢冷启动
（见 [perf-cold-start.md](perf-cold-start.md)）。

## 一、目录布局（Windows + 可写非系统盘 D 盘）

| 用途 | 路径 |
|---|---|
| 下载物 / 临时媒体 | `D:\tuan downloads`（临时文件在 `.tmp\` 子层） |
| 默认工作区 | `D:\tuan workspace` |
| 自动清理配置 | `~/.tuan/storage.json` |
| Internet 开关 | `~/.tuan/internet.json` |

启动时 `cli.main()` 调 `ensure_storage_roots()` 幂等创建两个目录，并跑一次
带 24h 节流的 `maybe_auto_clean()`（默认关闭，开销仅一次 stat）。

**只在 Windows 且存在可写、非系统盘的 D 盘时改变默认行为**。其它平台 / 无 D 盘
机器保持 [paths.py](../tuan_cli/paths.py) 原有的「尊重 CWD」语义，并如实回退到
`~/.tuan/downloads` / `~/.tuan/workspace`，**不假装有 D 盘**。

环境变量：

| 变量 | 作用 |
|---|---|
| `TUAN_DATA_DRIVE` | 显式指定数据盘（也用于 CI/沙盒用临时目录模拟验证） |
| `TUAN_RESPECT_CWD` | `1` 恢复「尊重当前目录」，不进入专用工作区 |
| `TUAN_ALLOW_SYSTEM_DRIVE` | `1` 显式放行系统盘访问（隐私边界逃生口） |
| `TUAN_AUTO_CLEAN` | `0` 一次性关闭自动清理，不影响手动 `clean` |

显式 `--workspace` / `TUAN_WORKSPACE` / `agent.workspace` 仍优先于专用工作区。

## 二、下载落点收口

- `coze_infra.DOWNLOADS_DIR` 与 `validate_download_request()` 的默认
  `savePath` 都改为 `download_target(fileName)` → 专用目录 + 安全文件名 +
  冲突追加 `(N)`；文件名做路径穿越/控制字符收敛。
- `videowatch/watch.py` 的下载临时目录从系统 temp 迁到
  `D:\tuan downloads\.tmp\`，受同一清理策略管辖。
- 外部显式给的 `savePath` 要先过 `guard_system_drive(write=True)`，防止模型
  把文件写回 C 盘用户目录。
- `tools/browser.py` 的 `accept_downloads=False` 既有默认值保持不变。

## 三、一键清理与自动清理

复用既有 `tuan storage` 顶层命令（**不新增顶层入口**，避免命令面膨胀）：

```
tuan storage downloads [--json]                # 目录姿态 / 文件数 / 体积 / 自动清理配置
tuan storage clean [--all] [--dry-run]         # 一键清理 (默认用自动清理配置)
tuan storage clean --older-than 3 --max-mb 128
tuan storage auto-clean [on|off|status|now]    # 开关 / 立即跑一次(忽略节流)
```

默认策略：保留 7 天、上限 512 MB、启动后 24h 节流一次。配置落
`~/.tuan/storage.json`，损坏/缺失一律按**关闭**处理（不擅自删文件）。
`auto-clean now` 可忽略节流立即执行；`TUAN_AUTO_CLEAN=0` 只关自动，不关手动。

清理的硬边界（实测回归覆盖）：

- 只扫描 `downloads_dir()` 一层文件与 `.tmp` 子层，解析后二次校验仍在目录内；
- 跳过符号链接，绝不跟随；
- 只 `unlink` 普通文件，不 `rmtree` 任意目录；
- 目录外文件、dry-run、年龄/体积策略、失败记账都有断言。

`clean_downloads()` 的计数字段叫 `skipped_entries`，与 `maybe_auto_clean()`
的 `skipped`（跳过原因字符串）刻意区分，避免审计口径混淆。

## 四、系统盘隐私边界

`guard_system_drive(path, write=...)`：仅在「Windows 数据盘模式」生效，
C 盘路径的读写一律拒绝；白名单只有 tuan 自己的状态目录 `~/.tuan`（含
`TUAN_HOME` 覆盖）与本包安装目录的**只读**访问。返回 `(allowed, reason)`，
拒绝理由可直接给用户看。

接线点：

- `core/write_boundary.py::recheck_write` —— 独立叠加于既有
  `permissions.blockWritesOutsideWorkingDirectories` 开关之前，即使该开关关闭
  或 `/add-dir` 授权过，C 盘写仍被拒；
- `tools/filesystem.py::_resolve` —— 读路径同样受边界管辖；
- `coze_infra` 的显式 `savePath`、下载落点校验。

**如实边界**：

- 这是进程内 Python 路径裁决，不是内核级文件隔离；shell 命令重定向、
  子进程里的原生二进制写入由融合沙箱（netns / seccomp / bwrap 挂载层）承担。
- `TUAN_ALLOW_SYSTEM_DRIVE=1` 是用户显式逃生口，开启后边界不生效。
- 非 Windows 数据盘模式不适用；此时行为与改造前一致，不冒充已保护。
- 沙盒是 Linux，本轮用 `TUAN_DATA_DRIVE` 指向临时目录模拟数据盘、并 patch
  `system_drive()` 为 `:` 模拟「目标落在系统盘」来验证判定逻辑；**真 Windows
  D 盘上的端到端行为需用户在自己机器上复核**。

## 五、验证

`tests/test_storage_paths.py`（22 项）：数据盘探测/回退、目录创建幂等、
文件名收敛与去重、清理（年龄/体积/全清/dry-run/符号链接/不越界）、自动清理
配置与节流与损坏 fail-closed、隐私边界与白名单、paths 集成（默认工作区 /
CWD 逃生 / 显式优先 / 进入工作区）、coze 落点、CLI 子命令注册与端到端往返。

配套门禁：`scripts/readme_numbers.py`、`verify_doc_numbers.py`、
`check_doc_alignment.py --emit` 随命令面新增（`Internet` + 3 个嵌套子命令）
同步刷新：95 个核心子命令 / 含嵌套 468。
