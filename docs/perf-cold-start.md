# 冷启动 / 加载性能：从 2.7s 到 0.6s

本轮只优化「加载」这一条链，不动任何命令语义与输出。所有数字都用
`scripts/bench_cold_start.py` 在干净子进程里复现（每用例 5–7 次，取 min
与中位数）；沙盒文件系统的 stat 开销偏大，不同机器上绝对值会浮动，
**看的是同一台机器上的相对变化与导入数量**。

## 一、基线（优化前，本机）

| 用例 | min | 说明 |
|---|---|---|
| `import tuan_cli` | 196 ms | 包根已是 PEP 562 惰性导出，本来就轻 |
| `import tuan_cli.cli` | 2442 ms | 最大瓶颈 |
| `tuan --help` | 2689 ms | |
| `tuan --version` | 2650 ms | |

`-X importtime` 分解 `import tuan_cli.cli`：
`tuan_cli.cli` 累计 2430 ms，其中 `tuan_cli.cli.parser` 2056 ms；
而 `build_parser()` 本身只占 ~104 ms。也就是说 **90% 的冷启动花在
"导入"，不是"构建解析器"**。

## 二、四处真实浪费与做法

### 1. 48 个 cmd 模块的 eager import（主因）

`parser._auto_register()` 在模块加载时导入 `_ALL_SELF_REGISTERING_MODULES`
里的 48 个模块，只为触发模块底部的
`_register_command(name, module_path)`；连带拉起 109 个 `tuan_cli` 子模块
（config / ports/migration_legacy / gh / ecosystem …）。
而 `build_parser()` 在 `set_defaults(func="cmd_xxx")` 里只用**字符串**，
注册表只在 `_dispatch` 最后 `_resolve_func(func)` 时才需要。

做法：把注册表当成它本来的样子 —— 一份静态 `name -> module_path` 映射。
`scripts/gen_command_registry.py` 从源码 AST 抽出全部 `_register_command`
调用（51 项，无冲突）生成 `tuan_cli/cli/_command_registry_static.py`；
`_COMMAND_REGISTRY` 直接由静态表初始化，`_auto_register()` 改为显式入口，
`_resolve_func` 保留「门面优先 → 动态注册兜底」双轨。
`--check` 门禁保证静态表与源码逐项一致，不是手工维护的第二份清单。

顺带修好 3 个既有缺陷：`cmd_chat_handoff` / `cmd_drive` / `cmd_evolve`
调用了 `_register_command` 却不在 `_auto_register` 导入清单里，
运行时注册表永远查不到；静态表让它们真正可达。

### 2. `main()` 第一行为 `.env` 拉起整个配置包

`from ..config import load_dotenv` 会执行 `config/__init__.py`，连带
`defaults`（含 `importlib.resources` 与资源目录探测）、`loader`、`_yaml`、
`core.errors`，实测 ~483 ms。而 `load_dotenv` 本身只读一个文本文件。

做法：实现移到包外零依赖模块 `tuan_cli/_dotenv.py`（放包外是关键 ——
`import tuan_cli.config.xxx` 仍会先执行 `config/__init__.py`）。
`config.loader` 与 `config` 都 re-export 同一函数，两条既有导入路径不变；
`home_dir()` 的旧目录迁移仍在实际读配置时发生，行为等价、只是推后。

### 3. `--version` / `--help` 也装全局异常钩子

`install_top_level_handler()` 挂在 `parse_args()` 之前，拉起
`core.error_handler` (~171 ms)。但钩子对 `SystemExit` 本来就是直接透传，
argparse 的 `--version` / `--help` / 参数错误都以 `SystemExit` 结束。

做法：移到 `parse_args()` 之后、`_dispatch()` 之前。真实子命令照旧受保护。

### 4. help 文本为列 10 个人设名导入整个 core 人设系统

`parser_commands.py` 与 `subcommands/trust_policy.py` 里
`__import__("tuan_cli.core.personality", ...)` 出现在 `pset.add_argument`
的 help f-string 中，每次 `build_parser()` 都把 `tuan_cli.core` 包 +
300 行人设模块拉起来 (~54 ms)。

做法：10 个常量字符串放到包外 `tuan_cli/_personality_names.py`；
`core/personality.py` 与 `PERSONALITIES` 派生的名字逐项比对，
不一致直接 `RuntimeError`（不静默漂移）；帮助文本输出逐字不变。

## 三、结果（优化后，同一台机器）

| 用例 | 优化前 min | 优化后 min | 倍数 |
|---|---|---|---|
| `import tuan_cli.cli` | 2442 ms | 330 ms | ~7.4x |
| `tuan --help` | 2689 ms | 551 ms | ~4.9x |
| `tuan --version` | 2650 ms | 600 ms | ~4.4x |

`import tuan_cli.cli` 时 `sys.modules` 里的 `tuan_cli.*` 从 109 个降到
约 20 个；`--version` 路径不再导入 `tuan_cli.config` 与
`tuan_cli.core.personality`。真实子命令在 `_resolve_func` 命中时才导入
对应模块，总工作量没消失，只是**从"每次启动都付"变成"用得上才付"**。

## 三之二、第二轮：极速通道与同进程重复构建

上一节解决的是"启动一次性付太多"，这轮解决剩下两种浪费：
`--version` 仍要构建整棵命令树；同一 TUI 会话里每次 `/xxx` 都要重建。

### 5. `tuan --version` 极速通道

`cli/__init__.py` 顶层原本 `from .parser import main as _parser_main`，
即使只想打印一行版本号也要把 parser_commands / 静态注册表 / 9 个
subcommands 分片全部拉起。现在顶层导入改为惰性（放进 `main()` 末尾），
并把 `args == ["--version"]` 这一最窄形态直接输出
`f"tuan {__version__}"` —— 与 argparse `action="version"` 逐字一致，
但不进 argparse 命令树、不进 config / core 体系。

组合形态（`--profile x --version`、`--version --profile x`）仍走完整
`parser.main()`，语义零改变；`--help` 决不进快速通道（必须保留完整
命令列表）。快速通道跳过 `_ensure_utf8_safe_stdio` / `load_dotenv` /
全局异常钩子：输出是纯 ASCII 一行，三者对 `SystemExit` 或本路径都无
实际作用，已在文档里如实标注。

### 6. slash 桥接的共享 parser

`cmd_slash_bridge._cli_namespace()` 与 `_known_subcommands()` 各自调用
`build_parser()`；长会话里每敲一次 `/xxx` 就可能重建 2 次 argparse 树
（实测单次构建 ~100–300ms，取决于文件系统）。

新增 `parser.get_parser()`：进程级懒建、带锁的共享实例，
`reset_parser_cache()` 供命令面动态变更后失效。`build_parser()` 保持
"每次新建"的原有契约，只有这两个高频只读调用方切到共享实例。
argparse 的 `parse_args` 只读 actions / option_string_actions、不改
parser 结构，因此共享实例连续解析不同 argv 不会串味（已有回归锁定：
`models` → `--yolo run hello` → `doctor --compact`）。
`_known_subcommands` 读 `_actions` 也只读不写。

实测：20 次 `_cli_namespace` 从 ~800ms 降到 **0.5ms**；
20 次 `_known_subcommands` 只付首次构建；monkeypatch 计数确认
6 轮桥接只 `build_parser()` **1 次**（旧实现是 12 次）。

### 结果（第二轮后，同一台机器）

| 用例 | 第一轮后 min | 第二轮后 min |
|---|---|---|
| `tuan --version` | 600 ms | **332 ms** |
| `tuan --help` | 551 ms | ~640 ms（同量级，未改路径） |

`--version` 路径的 `sys.modules` 里不再出现
`tuan_cli.cli.parser` / `parser_commands` / `_command_registry_static` /
`subcommands` / `config` / `core.error_handler`（子进程探针断言）。
相对最初基线 2650 ms，累计约 **8x**。

## 四、防退化

- `python scripts/gen_command_registry.py --check`：静态表与源码 AST 一致
  （漏生成 / 改名 / 多注册 / 冲突都会红）。
- `python scripts/bench_cold_start.py [--runs N] [--json] [--budget-ms X]`：
  5 个用例的干净子进程基准；不设硬阈值（不同机器文件系统差异大），
  需要卡预算时显式传 `--budget-ms`。
- `tests/test_cold_start_registry.py`（26 项）：静态表一致性、
  **轻路径不得 eager 导入重模块**（子进程探针查 `sys.modules`）、
  `load_dotenv` 行为等价（显式 home / `TUAN_HOME` / 不覆盖已有变量）、
  两条 re-export 路径同一实现、人设清单单一真源、帮助文本逐字不变、
  reload 重建与 `_auto_register()` 显式入口仍可用；第二轮另加 10 项：
  `--version` 极速通道不进命令树、与 argparse 输出逐字一致、组合形态
  走原路径、`--help` 不被吞、`get_parser` 幂等/失效/8 线程并发、
  共享实例连续解析不串味、slash 桥接 6 轮只构建 1 次。
- 既有 `tests/test_parser.py`、`test_opencode_zen_config.py`、
  `test_personality.py`、`test_api_config_fixes.py` 同批复跑 119 passed。

## 五、如实保留的边界

- 这是**冷启动/导入链**优化，不是 Agent 运行时、模型调用或工具执行的
  性能优化；交互式 TUI 启动仍要加载完整内核，不在本轮口径内。
- 静态表只覆盖字面量常量的 `_register_command(name, "path")` 调用；
  生成脚本会跳过动态拼出来的调用。当前全仓 51 项均为字面量，
  无冲突、无跳过项（脚本发现冲突会直接报错）。
- 沙盒/overlayfs 上 stat 较慢，`self` 耗时普遍被 IO 放大；
  因此在普通 SSD 上绝对毫秒数会更小，但**导入模块数量**的下降是
  机器无关的，这也是回归测试选择断言 `sys.modules` 的原因。
- 共享 parser 成立的前提是"命令面在进程内静态不变"。若将来支持运行时
  插件动态增删子命令，必须在变更后调 `reset_parser_cache()`，否则
  slash 桥接会看到旧命令面；本轮命令面由静态表 + 9 个声明分片固定。
