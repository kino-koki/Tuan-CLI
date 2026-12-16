# 青小團 · Tuan-CLI

> **「Model + Harness = Agent」** —— 把「會思考」跟「能穩穩跑」拆開，兩把鑰匙都交到你手上。
> 一個安全第一、模型不挑、純 Python 的 AI Agent Harness。`v0.5.5` · MIT · Python ≥ 3.10
>
> **安全語義**：YOLO/`--yolo` 會自動核准通常需要確認的操作，但**不會**繞過硬紅線。`--isolation` 提供引擎/程序層級隔離，以縮小影響範圍並限制故障；它不是完整的作業系統沙箱，也不能取代命令核准。

<!-- public-posture:network-default -->
> **連網預設值，直說：** 出站連線**預設拒絕**（`sandbox.resource.deny_network_by_default=true`）。需要舊行為可設一次性遷移開關 `sandbox.resource.legacy_network_allow=true`（附棄用警告）。`tuan Internet` / TUI `/Internet` 可明確開啟，`tuan doctor --compact` 查看生效姿態。

**語言/Language:** [English](README.md) · [简体中文](README_zh-CN.md) · **繁體中文** · [日本語](README_ja.md) · [한국어](README_ko.md) · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · [Deutsch](README_de.md) · [Русский](README_ru.md)

**動手前先翻：** [SECURITY.md](SECURITY.md)（威脅模型）· [CHANGELOG.md](CHANGELOG.md)（版本紀律）· [ARCHITECTURE.md](ARCHITECTURE.md)（架構）· `tuan models list-providers`

---

## 這一版的手感

暖紙底、橄欖墨、一點青檸——終端裡也能有脾氣，但底牌全攤給你看。

- **邊界看得見**：命令還沒響就先看影響半徑，真正的牆由核心強制層落地，`tuan doctor --compact` 直說生效的是哪個後端。絕不拿「多打擾幾次」冒充安全。
- **三個上游，一張六邊形**：Hermes Agent、OpenCode、Codex CLI 的最新本事融成六個能力面，`tuan hexagon` 一眼看出哪面還短；凡做等價替代而非照搬上游執行環境之處，邊界逐條寫明，不藏在綠勾後面。
- **誠實得有點倔**：`/undo` 真能救回結構化寫入；shell 副作用、已經 push 出去的後果，老實標「撤不回」，不偷許諾。這裡每個數字都能用腳本複算，不是口號。

說到底一句話：會思考的鑰匙、能怎麼跑的鑰匙，都握在你手上。

## 一句話

別家賣的是「把一個模型套殼」，青小團給的是「一副能隨時換腦的殼」。模型熱切換、63 家供應商、本地離線全都行；下錯指令能撤、動手前先算影響半徑；微核心插件隨你插。**模型負責想，它負責穩。**

**它不是什麼**：不是某家模型的禁臠（熱切換、自託管、離線隨你）；不是 IDE 的附庸（標準終端工具，可被 ACP/IDE 驅動）；不是一層套娃（給開發者的是微核心插件架構，給一般人的是一條 `setup`）。

---

## 它憑什麼不同

| 給你的 | 頂到哪 |
|---|---|
|  **安全第一** | 四道閘：靜態評分、影響半徑預攔截、YOLO 紅線兜底、交易日誌 `/undo` 精準回滾 |
|  **模型不挑** | 63 家供應商 + 本地 Ollama + 熱切換 + 自動路由（`router.*`） |
|  **三種主迴圈** | ReAct / Planner-Execute / DevLoop 可插拔；一個核心、多種「思考節奏」 |
|  **微核心** | 一行 `@plugin`、服務註冊表、append-only 事件總線、hook 中介——愛玩的人有福了 |
|  **記憶** | SQLite FTS5 + 會話事件流；三層記憶、`/undo`、checkpoint、replay、Trajectory 匯出 |
|  **生態系** | MCP + ACP：能插工具、也能被 IDE 驅動 |
|  **十種語言** | 預設正體中文用戶開箱即用，介面整個在地化 |
|  **純 Python** | ~412 個 `.py` / ~7.9 萬行 / 41 包 / 36 插件，MIT |

---

## 攤開來講

**Q：它真的是「獨立自研」嗎？不遮不掩說清楚。**
兩件事分開看。**程式碼**是自研的：核心與絕大部分能力（`core/`、`runtime/`、`arch/`、`tools/`、`ports/` 等）從架構到實作逐行手寫，只對相關**協定**做介面對齊。但**理念與設計**確實大量借鑒、融合了已知的 Agent 專案——這沒什麼好遮掩的，恰恰是站在前人肩膀上。**程式碼是清的，理念是借的**。唯一連「風格」都保留的部分是終端 TUI——`--tui` 的操作手感與配色現為項目官網「暖紙底·olive-ink/moss/lime」設計語言（`BRAND_PRIMARY="#5F6B43"`），互動範式（agent 多步迴圈、命令面板 UX）仍對齊 Kimi Code，版權與署名見 [NOTICE](NOTICE)。完整受借鑒清單見下文[受借鑒與融合](#受借鑒與融合)。

**Q：幹嘛我下指令前總攔我？**
是功能不是 bug。危險指令預設要確認；YOLO 撞上硬紅線一樣拒。嫌囉嗦就 `tuan safe allow <cmd>` 白名單放行，別關安全。

**Q：/undo 到底撤得掉啥？**
所有進交易日誌的**寫入**：單檔、單 step、整段。底層 = 交易日誌 + diff `reverse_transform` + checkpoint 快照。不是萬靈丹，但把「一時手滑 = 穩輸」變成「大概撈得回來」。

**Q：怕它碰我隱私檔？**
權限策略用 domain allow-list 圈住工具範圍；網路出口有管控防外帶；輸出會對你金鑰脫敏。安全是它的日常 KPI。

**Q：想全離線？**
`tuan models local` 偵測、`/offline` 管 Ollama。沒網照跑。

**Q：能寫自己的工具/插件？**
當然。`@plugin` 宣告中繼資料，`activate(kernel)` 裡 `kernel.provide(...)` / `kernel.require(...)`，三步搞定：

```python
from ..core.kernel import Kernel, Plugin

@plugin("my.tool", provides=["loop_registry"])
class MyTool(Plugin):
    def activate(self, kernel):
        def _handler(ctx, query: str) -> str:
            return f"echo: {query}"
        kernel.provide("tools.my", _handler)
```

---

## 版本號說明

**為什麼現在是 `0.5.5`，不是 `1.0`？** 遵循 [SemVer](https://semver.org/) 的誠實口徑：**`0.x` 階段意味著公共 API（CLI 介面、配置 schema、工具協定、外掛契約）尚未凍結**，仍可能隨迭代調整。Tuan-CLI 功能面已相當完整（安全攔截/交易回滾、模型無關熱切換（63 家供應商 + 本地 Ollama）、三種主迴圈、微核心外掛架構、三層記憶、生態互操作（MCP/ACP/Claude Code/Hermes 三方橋）、子代理與 Swarm、cron 與背景任務、Goal 模式與精確權限等，均配有測試），但**版本號反映的是介面穩定度，不是功能完成度**——功能齊全 ≠ API 該凍結。`1.0` 預留給公共 API 真正穩定、敢於承諾向後相容之時。此前：破壞性變更在 `0.x` 內升 MINOR（並附遷移提示）、相容功能升 MINOR、修復升 PATCH（見 [VERSION_POLICY.md](VERSION_POLICY.md)）。

| 版本號語義 | 說明 |
|---|---|
| `0.5.5`（當前） | **API 尚未凍結**：`0.x` 階段允許破壞性調整，會預告 + 給遷移提示；不承諾向後相容 |
| `1.0`（預留） | 公共 API 凍結、承諾向後相容時啟用；此後破壞性變更才升 MAJOR（2.0） |

**Git 歷史說明（開源透明披露）**：本倉庫的 Git 提交歷史 **並非「有意隱藏/覆蓋」**，真實情況是：**早期專案並沒有放入 Git 版本管理，程式碼一直在其他機器上開發；後來那台機器損壞，才導致部分早期紀錄丟失，之後我們重建了 Git 歷史。慶幸的是硬碟並沒有損壞**，目前程式碼從架構到實作完整可審查。因此：**Git 歷史不可考，對於幾乎所有人來說沒有任何影響**——程式碼是完整的、可審查的，功能演進請以 [CHANGELOG.md](CHANGELOG.md) 的版本記錄為準（版本紀律不受影響）。我們不修飾、不隱藏，如實披露這一點，也**請不要揪著不放**。

---

## 受借鑒與融合

青小團不是從石頭裡蹦出來的，設計上明確借鑒、融合了以下幾種「已知 Agent 專案與協定」，在此如實列出（並盡可能在原始碼註解標註出處）：

| 借鑒對象 | 借鑒了什麼 |
|---|---|
| **DeepSeek Harness / Cordis** | 微核心 + 服務註冊表 + append-only 事件總線的架構理念（`core/kernel.py` 有註解標註） |
| **Kimi Code** | 終端 TUI 的互動範式（多步 agent 迴圈、命令面板 UX）（見 [NOTICE](NOTICE)） |
| **Claude Code** | `/` 斜線指令體系、命名 Agents（`.claude/agents` 相容）、Goal 模式、DevLoop 等互動範式的介面對齊 |
| **ACP（Agent Client Protocol）** | 作為 server/client 對齊其訊息與握手語義，讓 IDE 能驅動青小團 |
| **MCP（Model Context Protocol）** | 作為 client 對齊其協定，接上工具生態 |
| **OpenAI / Anthropic / Google 等廠商 API** | provider 配接器按官方 REST 語義實作，只做協定配接、不復刻內部實作 |

> 邊界：**程式碼**為自研；**協定/介面**做對齊；**理念/設計**做借鑒與融合。若某處引用了具體實作細節，會在對應原始碼註解與 [NOTICE](NOTICE) 中聲明。

---

## 快速上手

```bash
git clone <此倉庫> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

tuan setup
# 或手動：~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # 金鑰不寫明文

tuan            # 開聊
tuan --print run "你好，一句話介紹你自己"
```

---

## 指令面：97 個子指令 + 98 個斜線指令

| 指令 | 用途 |
|---|---|
| `tuan` | 互動 TUI（Kimi Code 皮） |
| `tuan setup` / `tuan models` | 配供應商 / 列出 63 家供應商 & 1486 模型 |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | 列出/恢復/刪除已存工作階段，可從命令列直接續跑；首次執行自動彈出設定精靈（`setup --skip` 跳過） |
| `tuan agent` | 命名 Agents（相容 `.claude/agents`，三層發現） |
| `tuan acp` | 開 ACP server，讓 VS Code / Zed / JetBrains 來驅動你 |
| `tuan cron` | 定時背景任務 |
| `tuan doctor` / `tuan bench` | 體檢 / 跑分 |
| `tuan arch demo` | 一鍵驗證五層架構插件 |

常用斜線指令：`/plan` · `/model` · `/undo`·`/impact` · `/swarm` · `/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help`——TUI 內按 `Ctrl-G` 看全部。

---

## 三種主迴圈，一樣的穩

- **ReActLoop**：想→做→看，預設節奏。
- **PlannerExecuteLoop**：強模型拆計畫、便宜模型打執行（`router.*` 支援分艙）。省點數大師。
- **DevLoop**：自動寫→測→自癒（`/verify` 自動認出 Python/Node/Rust/Go，推斷測試指令、自修最多 N 輪）。

## 安全模型：四道閘 + 記帳撤回

1. **靜態評分**：`safety_engine.score()` 判 `none→critical`，含間接呼叫展開（IFS、`$VAR`、指令替換、ANSI-C/八/十六進轉義、PowerShell Base64、Unicode NFKC，遞迴 ≤32 層）。
2. **影響半徑預攔**：動手前先看會碰到啥（`--impact`）。
3. **YOLO 紅線兜底**：YOLO 能關逐條確認，**關不掉**硬紅線（遞迴 `rm`、force-push、`chmod -R 000 /`…永不可自動執行）。
4. **交易日誌**：寫入全記帳，`/undo` 用 diff `reverse_transform` + 快照精準還原。

規則恆為 `deny > ask > allow`。用 `tuan safe allow <cmd>` 白名單，別拿安全換點擊。

**安全深入文件：**[`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)

---

## 各種開腦洞

- **記憶**：三層（使用者/專案/會話）+ SQLite FTS5（trigram），不可用自動降級純文字。
- **子代理**：型別化委派（general-purpose / explore / plan / coder）+ 隔離子代理 + 併發 Worker + Swarm 切碎長任務。
- **Cron & 背景**：`tuan cron start --detach`；headless 也能自己跑。
- **Hooks**：`PreToolUse` 可 `block` 或改寫 `args`（`hooks.allow_edit_args`）。
- **可觀測**：`/stats`·`/audit`·`/impact`·`/bench`·`/cost`，成本攤上檯面。
- **crypto**：v2 夠硬——有 `cryptography` 走 AES-GCM(AEAD)，否則 HMAC-SHA256 串流加密，`open()` 缺 MAC/被竄改一律 fail-closed。

---

## 開發 & 契約

```bash
python -m pytest tests/ -q        # 2500+ 用例
python -m mypy tuan_cli       # 型別門檻
tuan --print run "你好，一句話。"   # 冒煙
```

- **多語文檔紀律**：以 `README_zh-CN.md` 為權威母本，全部 10 份同步；對譯求「生動、零漂移」，**禁機械直譯**。
- **規模**：~412 `.py` / ~7.9 萬行 / 41 包 / 插件 36。
- **版本**：`v0.5.5`（`0.x` 階段 API 未凍結）；破壞性調整提前預告 + 遷移提示，`1.0` 預留給 API 凍結。
- **0.5.0 新增**：`/watch`（看影片）· `/reach`（讀網頁）· `/approvals`（Codex 同款審批三檔）、TUI F3 任務面板，以及換上官網同款青奈設計的 Web 工作臺。
- **深挖**：九大引擎簽名、新增工具走查，附錄在 `README_zh-CN.md` 尾段。

---

## 完全本地離線 · 無帳戶登入

Tuan-CLI **不提供任何帳戶登入**：沒有 GitHub / Apple / DeepSeek 帳號綁定，沒有 OAuth 回呼，沒有登入態令牌落盤。
這是刻意的設計選擇——**除了你自己設定的模型 API，一切都跑在本地**。

- **不登入即可完整使用**：檔案讀寫、命令執行、記憶、技能、子代理、安全護欄全部本地。
- **唯一的「雲端」是你選的模型 API**：金鑰由你掌握，只用於向該端點發起模型請求，不經過任何第三方中轉。
- **想整條鏈路零連網**：裝 Ollama 或 llama.cpp，`tuan models local` 探測、`tuan models set ollama <模型>` 接入。

### 設定模型 API Key

```bash
tuan models set deepseek deepseek-chat   # 選擇供應商與模型
tuan models                              # 互動式設定 (API Key 寫入 ~/.tuan/.env)
```

金鑰集中存放於 `~/.tuan/.env`（建議權限 600、勿入庫），也可直接用環境變數（如 `DEEPSEEK_API_KEY`）。

## License & 相關閱讀

- **License**：MIT（自由使用/修改/散佈，保留版權聲明）
- **必讀**：[SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)

> 要「開箱即用、閉源、被綁在特定廠商」的是別家；要「跑在自己的模型上、拿得到控制權、出事能撤回」——鑰匙就在這。
