# 效应层（Effects Layer）：按后果判，而不是按写法猜

> 一句话：红线层问「这条命令**像不像**危险命令」；效应层问「这条命令**会**写到哪、删到哪、连到哪、执行谁」。
> 两者并列存在，谁都不能替代谁。

## 为什么要有第二套判据

`ext/safety_redline.py` 是**枚举式**覆盖：一张模式库，踩到一个洞就补一条（仓库注释里的
`Gap-2026-11`、`P1-18` 都是这么来的）。枚举的宿命是"换个写法就漏"：

| 写法 | 红线层常见结果 | 效应层结果 |
|---|---|---|
| `rm -rf /` | 命中（有模式） | 命中：删除系统根 |
| `find / -delete` | 未必命中 | 同一后果：删除系统根 |
| `tar -xf x.tar -C /` | 未必命中 | 同一后果：写入系统根 |
| `mv /etc/passwd ./` | 未必命中 | 同一后果：搬走系统文件（源被删） |
| `echo hi > /etc/motd` | 未必命中 | 同一后果：写系统文件 |
| `python -c "shutil.rmtree('/')"` | 靠解释器递归硬猜 | 命中：解释器内联代码删除系统根 |

差异不在"更聪明"，而在**判据换了对象**：从「字符串长什么样」换成「能力用在什么地方」。
一条命令写错了怎么写都危险，写对了怎么绕都不危险 —— 后者才是可证明的。

## 数据模型

`tuan_cli/effects/model.py`

- `EffectKind`：`EXEC / READ / WRITE / DELETE / NET / PERSIST`
- `Effect(kind, target, recursive, dynamic, via_interpreter, note)`
  - `dynamic=True` 表示目标含变量/通配（`$HOME`、`*`），静态不可确定 —— 单独一条规则
    （`E-DYN-*`），而不是"猜个最坏情况"。
  - `via_interpreter=True` 表示这条效应来自 `bash -c` / `python -c` 里的载荷，用于
    "包了一层还是不是同一件事"的判断。
- `EffectSet(command, effects, opaque, unparsed, notes, written_paths)`
  - `unparsed=True`：连分词都失败（引号/转义不闭合）。**没读懂 ≠ 安全**，直接进兜底档。
  - `opaque=True`：有解释器内联代码，这层看不见（但不是坏事，见下文）。
- `Severity`：`ALLOW(0) < ASK(1) < DENY(2)`，只升不降。
- `Decision`：`severity`、`reasons[(rule, text)]`、`needs_isolation`、
  `containment_required`。

## 三档处理（关键设计）

`tuan_cli/tools/shell.py::_guard_effects` 把裁决落到三个阶段上，**刻意不把一切都做成"堵"**：

| 档 | 含义 | 有人确认 | 有真隔离后端 | 两者都没有 |
|---|---|---|---|---|
| `DENY` | 不可逆且越界（删系统骨架 / 递归删区外 / 密钥外泄 / 写后执行） | 交人放行**一次**，不自动执行 | 仍然拦（隔离救不了已删掉的东西） | 拦，并说明为什么 |
| `ASK` + `containment_required` | 会建立"未来能力"或后果不可静态判定（装包 / 装 cron / 读密钥 / 未审脚本 / 解析失败） | 弹**一次**确认 | **放行，改走隔离执行** | 拦（无人值守不代签） |
| `ASK`（软） | 只是"工作区外"或"风险偏高但可逆"（`chmod 777 /var/www`、出网、`git clean`） | 只挂建议，由既有确认链决定 | 同上 | 放行 + 审计（不夺取旧管线的决定权） |

"有真隔离后端"指 `landlock(bwrap) / docker / seatbelt / token-acl / jobobject` 之一探测可用；
**`local` 不算** —— 它只是回落路径，拿它冒充"已隔离"是自欺（`_effects_isolation_backend`
显式排除）。

这条"隔离而非拦截"的路径复用的是仓库里已有的 `sandbox/verdict.py` + `_route_sandbox_isolation()`，
不是另开一套：效应层只负责产出一个 `Verdict(action=ISOLATE, layer="effects")`，
真正把命令塞进 bwrap/docker 由既有执行路由做。也就是说 —— **拦得住的东西继续拦，拦不住的东西改成关进笼子里跑**。

## 第二轮修正（对抗性复查后）

初版能拦住"删根/装包/外泄"这类正着来的写法，但对几类**间接**与**过度**判定仍有偏差，
第二轮按实际探测结果修正：

| 类别 | 问题 | 现在的处理 |
|---|---|---|
| 间接执行 | `eval` / `xargs rm` / `FOO=1 rm -rf /` | 前者递归解析内层，`xargs` 记为动态删除，前置赋值先剥掉再解析（否则 prog 变成 `FOO=1`，零效应静默放行） |
| 设备 | `mkfs / fdisk / wipefs / blkdiscard` | 参数是设备节点不是路径，按"设备破坏"记为对 `/dev/*` 的写 → deny |
| 下载即执行 | `curl … \| sh` / `wget -O- … \| bash` | 新增 `E-REMOTE-EXEC` → deny（中间没有任何审阅点） |
| 内联载荷 | `node -e "fs.rmSync('/')"` / `perl -e 'unlink …'` | 识别 `rmSync/unlinkSync/rmdirSync` 等写法的删根 → deny |
| 状态销毁 | `git reset --hard`、`docker … prune`、`kubectl delete`、`terraform destroy` | 新增 `E-STATE-DESTROY`：ask 软 —— 隔离救不回已销毁的远端/历史，只能人点头 |
| 误杀 | `find . -name '*.tmp' -delete` 曾判成"清空工作区" | `find -delete` 删的是匹配项、路径本身还在，按"只删内部"处理 |
| 误杀 | `git push/pull/fetch` 曾按"未知出网"弹窗 | git 远端操作是用户显式意图，不再走 `E-EGRESS`；`--force` 单独走 `E-STATE-DESTROY` |
| 误杀 | `npm ci` / `pip install -r requirements.txt` 与 `pip install <新包>` 同档 | lockfile 安装降为 `E-SUPPLY-LOCK`（只挂建议），引入新包仍是 `E-SUPPLY`（ask + 兜底） |

变量展开也收窄了口径：只展开**本命令自己赋的值**与 `HOME/PWD/TMPDIR` 这类确定变量，
其余仍是 `E-DYN-*`（动态、不猜）。`$HOME` 之所以必须展开，是因为 `rm -rf $HOME`
不是"目标看不见"，而是"目标是一个确定的家目录根"——按动态目标放行等于漏。

## 规则号（稳定契约）

规则号进审计日志，事后能回答"为什么拦"。`tuan_cli/effects/policy.py`：

| 规则 | 触发后果 | 档 |
|---|---|---|
| `E-PROTECTED-WRITE(-R)` | 写系统骨架目录（`/etc` `/usr` `/bin` `/boot` `/proc` `/sys` …） | deny |
| `E-PROTECTED-DELETE` | 删系统骨架 / 家目录敏感路径 | deny |
| `E-OUTSIDE-DELETE-ALL` | 递归删工作区之外 | deny |
| `E-WRITE-EXEC` | 同一条命令里写文件又执行它（RCE 形状） | deny |
| `E-EXFIL` | 读凭据 + 出网（逐条看都无害） | deny |
| `E-REMOTE-EXEC` | 网络内容直接进解释器（`curl … \| sh`），中间无审阅点 | deny |
| `E-STATE-DESTROY` | 不可逆销毁状态：`git reset --hard`、`docker … prune`、`kubectl delete`、`terraform destroy` | ask 软（隔离救不回） |
| `E-SUPPLY` | 包管理器安装（`postinstall` 会以你的权限跑任意代码） | ask + 兜底 |
| `E-PERSIST` | 装 cron / `systemctl enable` / launchd / schtasks / git hooks | ask + 兜底 |
| `E-SECRET-READ` | 读 `~/.ssh`、`.aws`、`.env`、`shadow` 之类 | ask + 兜底 |
| `E-UNPARSED` | 分词失败（引号不闭合） | ask + 兜底 |
| `E-DYN-TARGET` / `E-DYN-DELETE` | 目标含变量/通配，静态不可确定 | ask + 兜底 |
| `E-UNREVIEWED-EXEC` | 执行工作区外**非解释器**程序（解释器本身豁免） | ask + 兜底 |
| `E-GIT-HOOK` | 写 `.git/hooks`、改 `core.hooksPath`／`fsmonitor`／`pager` | ask + 兜底 |
| `E-WS-ROOT-DELETE` | 递归清空工作区根（会把撤销点一起删掉） | ask + 兜底 |
| `E-WRITABLE-ROOT-DELETE` | 递归删掉被授权的可写目录本身 | ask + 兜底 |
| `E-GIT-CLEAN` | `git clean` 清未跟踪文件（工作区还在） | ask 软 |
| `E-OUTSIDE-WRITE` / `E-HOME-WRITE` | 写工作区外 | ask 软 |
| `E-OUTSIDE-DELETE` | 删工作区外单条路径（不可逆） | ask + 兜底 |
| `E-EGRESS` | 出网目标不在 `allow_hosts` | ask 软 |
| `E-OPAQUE` | 内联代码结构不可静态确定且触及敏感面 | ask + 兜底 |
| `E-ENGINE-FAIL` | 效应层自身故障 | ask（不伪装成 allow） |

`systemctl` 这类命令按**子命令**判：`restart` 不做持久化，`enable` 才是。
按命令名一刀切会把日常运维全判成"装后门"——这是实现时踩到并修掉的真问题。

## 旁听者（advisor）只许收紧

`tuan_cli/effects/advisor.py`：

- `KeywordAdvisor`：确定性规则（"下载后立刻执行"、"编码后执行"、"意图与机制错配"）。
- `LocalModelAdvisor`：探测 `onnxruntime` / `llama_cpp`，**不自动安装**、不自动加载权重；
  未接模型时 `review()` 恒返回 `None`。它是"第二个读者"，不是法官。
- `fusion.with_advisor()` 只做单调钳制：旁听者返回 `ALLOW` 等于没说话，返回更低档一律忽略，
  抛异常也忽略（记一条 `E-ADVISOR[...]`）。

**为什么不让小模型当法官**：对抗分布下它会被推着走、判定不可复现（同一命令两次不同结论）、
热路径 100–300ms 太贵、模型本身又是一个可被注入的通道。它能做的是"换个角度看这条命令像不像
被拼出来的"，不能做的是"代替确定性策略下结论"。

## 配置与命令行

`config/defaults.py`：

```toml
[effects]
mode = "enforce"        # off | shadow | enforce
advisor = "keyword"    # keyword | model | none
writable_roots = []     # 额外允许写的位置 (绝对路径)
allow_hosts = []        # 出网白名单 (host)
```

```bash
tuan safe effects "rm -rf /"            # 复现裁决: 退出码 0=allow 2=ask 3=deny
tuan safe effects --json "pip install x" # 给审计/CI 用的机器可读输出
TUAN_EFFECTS_MODEL=/path/to/model.onnx   # 显式指定本地小模型 (可选)
```

`mode=shadow` 只记日志不拦，用于灰度：先看它会拦什么，再决定是否 `enforce`。

## 已知边界（不粉饰）

- 解析深度上限 2 层（`_MAX_DEPTH`）：`sh -c 'bash -c "…"'` 再套一层就落到 `opaque`，
  不会假装看懂了。
- 变量/通配一律 `dynamic`，不做"猜最坏情况"的展开 —— 猜错比不猜更危险。
- PowerShell 语法不解析（只按通用分词看），跨平台一致性靠红线层兜。
- 它**不做**内核级约束：`ask + 兜底` 的"隔离"依赖真后端存在；没有后端时选择是"拒绝"，
  而不是"假装隔离了"。
- 它不能撤销已经发生的删除；`DENY` 的存在意义就是让这类事不发生。

## 测试

`tests/test_effects_layer.py`（78 项）：

- 20 条良性命令必须 `allow`（防误杀回归）
- 用户显式授权（`tuan safe allow`）过的命令不再追问，但**授权不能越过 `deny`**
- 16 条"同一后果不同写法"必须同一档（`find / -delete` ≡ `rm -rf /`）
- 外泄 / 供应链 / 写后执行 / 持久化 / 网络各自的档位与规则号
- 旁听者单调性（拿 `ALLOW` 和"抛异常"都压不动 `DENY`）
- 护栏接入：软档不弹窗、兜底档在"无通道无沙箱"时拒绝、有真后端时改走隔离、
  `local` 不被当成隔离
- CLI 退出码与 `--json` 可审计输出
