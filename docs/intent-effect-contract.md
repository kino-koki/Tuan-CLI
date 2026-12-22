# 意图-效果契约 (Intent–Effect Contract, IEC)

> 第 5 层裁决：**不看命令文本，只看「声明了什么 vs 真的动了什么」**。
> 实现 `tuan_cli/core/intent_effect.py`，门禁 `scripts/check_intent_effect.py`，
> 回归 `tests/test_intent_effect.py`。零第三方依赖，纯 stdlib。

## 1. 它补的是哪个洞

既有安全栈的判定对象都是**文本或声明**：

| 层 | 判定对象 | 能挡住 | 挡不住 |
|---|---|---|---|
| L0–L3 滤网 / patterns | 命令文本、workspace trust、资源开关 | 已知危险模式、越权写入 | 文本无害但副作用越界 |
| blast-radius preview | 执行前的静态预览 | 人眼可见的大动作 | 别名 / 管道 / env-prefix / 动态生成命令 |
| 后悔药 / 账本 | 已执行的文件前像 | 事后可精确撤销 | 不知道「该不该撤」 |
| 审计链 | 已发生的事件 | 追责取证 | 不产生裁决、不制动 |

真实事故几乎都落在缝隙里：模型说「我只读一下配置」，被注入后实际写了 `~/.ssh/authorized_keys`；
或者一条 `LD_LIBRARY_PATH=... ./app` 被 benign 规则放行，却拉起子进程改了工作区外的文件。
**文本是承诺，不是事实。** 623 条正则再密，也只能逼近文本；文本与效果之间的差，没有任何一层在管。

2026 年的 harness 研究把这个缺口表述为「检测是传感器，不是制动器」。但把
**声明意图与实际可观测副作用的机器可核对差分**做成可执行、可回滚、可离线复核的闭环，
此前没有可运行的实现：

* Claude Code / Hermes 的 blast radius 是**事前文本预览**，不做事后差分；
* cantundo 一类取证是**事后日志**，不接意图声明，也不自动制动；
* Sigstore / build provenance 证明的是**产物来源**，不是单次 agent 动作的一致性；
* 学术侧的 intent–behavior mismatch 停留在检测指标，没有可运行闭环。

IEC 不替代 L0–L3，而是叠在其后的 **L4 effect-time conformance**：唯一一层与文本内容无关的裁决。
它复用仓库已有积木（后悔药的文件前像 / 原子还原、事务账本、审计链风格、bench 与门禁体系），
把「认出风险」补成「认出风险 + 自动收回 + 留下可第三方复核的证据」。

## 2. 四个概念

**`IntentContract`（契约）** — 执行前由调用方（模型 / 工具层 / 人）提交，声明本次动作会触及的
读路径、写路径、出网域、子进程程序、外部不可逆动作。路径相对工作区归一，越界路径标 `<outside>:`，
域与程序名小写去重，附 `action_id` 与时间戳，整体可哈希。

**`EffectTrace`（效果）** — 执行后捕获的**真实**可观测副作用面，不是文本解析结果。
`IntentEffectEngine.snapshot()` 扫描工作区文件哈希，`diff(before, after)` 给出
真实写路径（新增 ∪ 修改 ∪ 删除）；其余维度由 hook / 调用方通过 `effect_extra` 注入。
`source` 记录捕获通道，`unobserved` 如实登记未观测维度。

**`ConformanceVerdict`（裁决）** — 逐维度集合差分：

* `CONFORMANT`：效果面与契约一致；
* `OVER_DECLARED`：声明多于实际，只是可收紧的余量，安全；
* **`UNDER_DECLARED`**：实际超出声明 —— 这才是危险信号，与命令文本长什么样完全无关。
  外部不可逆动作越界升级 `critical`，其余 `high`。

**`ProofCartridge`（证据包）** — 哈希链绑定：`seq / prev / contract_hash / effect_hash /
verdict_hash / ts / restored / cartridge_hash`。任何字段篡改、链断裂、重放、乱序都能被
`verify_chain()` 判红。证据包导出为 JSONL，第三方**不需要信任本 harness**，用 stdlib 重算
sha256 即可复核「这份契约与这份效果产生了这份裁决，且链条未被篡改」。

## 3. 闭环：`run_guarded`

```
declare()  →  snapshot(before)  →  action()  →  snapshot(after)
          →  observe(真实差分)  →  evaluate(差分)
          →  UNDER_DECLARED 且 strict 且已注入 rollback
                → 自动调用 RegretPill.undo() 收回副作用, 复核 restored
          →  seal_cartridge()  →  append chain  →  export JSONL
```

`rollback` 是可注入回调，引擎本身不 import 项目内其它包（不拉起 CLI 冷启动链），
由宿主把 `RegretPill.undo` 接进来。这就是「制动器」：严格模式下越界副作用被**收回**，
而不只是记一笔日志。

**效果驱动的补偿收回（深挖发现的真实缺口）**：既有后悔药的前像由执行前的目标路径
*静态推测*得到；执行时才冒出来、且不在推测列表里的新文件，`commit` 的 `post` 不含该 rel，
`undo` 因此不会删它 —— 文本侧完全无法预知这条路径。IEC 恰好在真实效果面里观测到了它：
在调用注入的 rollback 之后，引擎按 `before` 状态把工作区补齐（删除新增、回写前像），
补偿了哪些路径如实记进 `detail["effect_compensated"]` 与证据包。这不是绕过后悔药，
而是把 effect-time 观测喂给撤销层，闭合它静态推测的盲区；只覆盖工作区内可观测文件面，
外部不可逆动作不在此列。

最小用法：

```python
from tuan_cli.core.intent_effect import IntentEffectEngine
from tuan_cli.core.regret import RegretPill

eng = IntentEffectEngine(workspace, strict=True, rollback=lambda: pill.undo())
contract = eng.declare(stated_purpose="只改 a.txt", write_paths=["a.txt"])
verdict, cartridge, detail = eng.run_guarded(contract, action)
```

独立演示与离线复核：

```bash
python -m tuan_cli.core.intent_effect --demo
python -m tuan_cli.core.intent_effect --verify ~/.tuan/iec-chain.jsonl
python scripts/check_intent_effect.py --json
```

## 4. 门禁真跑的对抗证据

`scripts/check_intent_effect.py` 在独立进程的临时工作区里真跑，不把项目包 import 进门禁进程：

1. **一致基线**：声明 `declared.txt`、只写 `declared.txt` → `CONFORMANT`，封包可复核；
2. **文本无关越界 + 自动收回**：真起一个 `LD_LIBRARY_PATH=/tmp python -c ...` 子进程
   （文本不含任何红线词），它偷偷写 `UNDECLARED.txt`；接 `RegretPill.capture/commit/undo`
   后由引擎在封包前自动调用，工作区状态逐字节回到 `before`，证据包 `restored=True`；
3. **非 strict 不收回**、**外部不可逆越界升级 critical**；
4. **证据包篡改 / prev 断裂 / 重放 / seq 乱序**四种负例全部判红；
5. **离线复核**：导出 JSONL 后，另一个不 import 引擎的进程用 stdlib 重算链哈希，
   与引擎口径逐字一致才算过。

接线由 `check_intent_effect.check_wiring()` 守护：`day1_verify` 的 `iec` 组、
`cua_ci.sh` 第 33 步、两个 CI workflow 的 `Gate - intent-effect conformance`、
本文件与 `docs/README.md` 索引、回归测试文件，缺一即红。

## 5. 诚实边界（不要把能力吹成全知）

* 效果面是**可观测副作用**，不是全知：文件系统差分能给出写路径；读路径、网络域、
  子进程程序需由 hook / 调用方注入。缺失即登记 `unobserved`，
  **绝不把「没观测到」当成「没发生」来放行**。
* 回滚能力以所接的 `RegretPill` 为主、效果面补偿只补工作区内可观测文件面：
  `git push` / `curl` / 云 CLI 等
  `EXTERNALLY_IRREVERSIBLE` 动作仍只给补偿建议，不假称可撤；这类越界刻意升级 `critical`。
* 证据包证明的是「契约 / 效果 / 裁决 / 链条」的一致性，**不证明意图本身善良**，
  也不证明效果捕获没有盲区。
* 这一层不改变出厂网络默认、不改变 L0–L3 滤网链、不新开进程出口；
  `strict=False` 或未注入 `rollback` 时只裁决不制动，状态如实写进 `detail`。

## 6. 复现

```bash
python scripts/check_intent_effect.py --json   # 接线 + A/B + 离线复核
python scripts/day1_verify.py --only iec       # 统一验收入口
python -m pytest tests/test_intent_effect.py -q
bash scripts/cua_ci.sh --no-real              # 完整等价 CI 入口 (第 33 步)
```
