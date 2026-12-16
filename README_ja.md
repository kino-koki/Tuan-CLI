# 青小团 / Tuan-CLI

> **「Model + Harness = Agent」** —— 「考えること」と「安全に走らせること」を分離して、両方の鍵をあなたに。
> 安全第一・モデル非依存・純 Python の AI Agent Harness。`v0.5.5` · MIT · Python ≥ 3.10
>
> **安全性の意味**：YOLO/`--yolo` は通常確認が必要な操作を自動承認しますが、ハードレッドラインを回避することは**できません**。`--isolation` は影響範囲を抑え、障害を局所化するエンジン/プロセス単位の隔離です。完全な OS サンドボックスではなく、コマンド承認の代わりにもなりません。

<!-- public-posture:network-default -->
> **ネットワークの既定値：** 発信接続は**既定で拒否**されます（`sandbox.resource.deny_network_by_default=true`）。旧挙動が必要な場合は一度きりの移行スイッチ `sandbox.resource.legacy_network_allow=true`（非推奨警告付き）を使います。`tuan Internet` / TUI の `/Internet` で明示的に有効化し、`tuan doctor --compact` で実効姿勢を確認できます。

**言語/Language:** [English](README.md) · [简体中文](README_zh-CN.md) · [繁體中文](README_zh-GAT.md) · **日本語** · [한국어](README_ko.md) · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · [Deutsch](README_de.md) · [Русский](README_ru.md)

**手に取る前に：** [SECURITY.md](SECURITY.md)（脅威モデル）· [CHANGELOG.md](CHANGELOG.md)（バージョン規律）· [ARCHITECTURE.md](ARCHITECTURE.md)（アーキテクチャ）· `tuan models list-providers`

---

## この版の手触り

暖かい紙、オリーブ色のインク、ほんの少しのライム——気性はあるのに、手の内は全部見せる端末ツール。

- **境界が見える**：コマンドが走る前に影響範囲を preview し、本当の壁はカーネル強制層が担う。`tuan doctor --compact` は実際に効いているバックエンドを正直に出す。「何度も邪魔する」ことを安全と呼び替えたりしない。
- **三つの上流、一枚の六角形**：Hermes Agent / OpenCode / Codex CLI の最新の勘所を六つの能力面に溶かし、`tuan hexagon` でどの面が痩せているか一目で判る。上流の実行系を丸写しせず等価代替にした箇所は、境界を逐一書き残し、緑のチェックの裏に隠さない。
- **頑固なほど正直**：`/undo` は構造化された書き込みを本当に取り戻す。逆に shell の副作用やすでに push した結果は「戻せない」と明記し、黙って約束したりしない。ここにある数字はすべてスクリプトで再計算できる、スローガンではない。

結局のところ二つの鍵——どう考えるか、どう走ってよいか——は、どちらもあなたの手の中にある。

## ひとことで

他社は「モデルに殻を被せる」。青小团は違う——**脳みそ換え放題のボディ**を渡します。63 社のプロバイダをホットスワップ、完全オフライン動作、やらかした操作は巻き戻せて、実行する**前**に影響範囲を見せてくれます。**考えるのがモデル、それを支えるのがこいつ。**

**これは何でもない**：特定モデルの囲い込みではない（ホットスワップ・自前ホスト・オフライン、自由自在）；IDE の付属物ではない（標準ターミナルツール、ACP 経由で VSCode/Zed/JetBrains に駆動される）；一重の頼りない抽象でもない（開発者向けプラグインコンテナ + 一般ユーザー向け一発 `setup`）。

---

## なにが違うのか

| こいつ | どこまでやる |
|---|---|
| 🛡️ **安全第一** | 四重ゲート：静的リスク判定、影響範囲の事前ブロック、YOLO レッドライン、トランザクション台帳の精密 `/undo` |
| 🔌 **モデル非依存** | 63 プロバイダ + ローカル Ollama + ホットスワップ + 自動ルーティング（`router.*`） |
| 🧠 **三つのメインループ** | ReAct / Planner-Execute / DevLoop を差し替え可能。一つのカーネル、複数の「思考リズム」 |
| 🔧 **プラグインコンテナ** | 一行 `@plugin`、サービスレジストリ、追記専用イベントバス、hook ミドルウェア |
| 🗂️ **メモリ** | SQLite FTS5 + セッションイベントストリーム；3 層メモリ、`/undo`、checkpoint、replay、Trajectory 出力 |
| 🧩 **エコシステム** | MCP + ACP — ツールを刺すも良し、IDE に駆動されるも良し |
| 🌍 **10 言語** | デフォルトは翻訳品質込みの日本語UIにも対応、機能ごとローカライズ |
| 🐍 **純 Python** | 約 412 `.py` / 約 7.9 万行 / 41 パッケージ / 36 プラグイン、MIT |

---

## ぶっちゃけ

**Q: これって本当に「独立自研」？隠し事ない？**
二つに分けて答えます。**コード**は自前実装：カーネルと大半の機能（`core/`、`runtime/`、`arch/`、`tools/`、`ports/` など）は Python でアーキテクチャから一行ずつ手書きし、相互運用のためだけに外部**プロトコル**へ合わせています。ただし**アイデアと設計**は、既知の Agent プロジェクトから明確に借りて融合したものです——隠すことではなく、巨人の肩の上に立つことです。**コードは自分のもの、アイデアは借りたもの**、と分けて見てください。唯一「スタイル」まで保ったのは、`--tui` のターミナル UI——現在はプロジェクト公式サイトの「ウォームペーパー·olive-ink/moss/lime」デザイン言語（`BRAND_PRIMARY="#5F6B43"`）を採用し、Kimi Code のインタラクション設計（エージェント多段ループ·コマンドパレット UX）はインターフェースの整合源として維持しています。クレジットは [NOTICE](NOTICE)。完全なリストは下の[着想と帰属](#着想と帰属)。

**Q: なんでコマンドの前に止まるの？**
仕様、バグじゃない。危険なコマンドは確認を求める；YOLO でもレッドラインは硬く守る。煩わしければ `tuan safe allow <cmd>` で許可リスト化——安全を無効化するんじゃなく。

**Q: `/undo` で実際どこまで戻せる？**
台帳に載る**書き込み**全部：単一ファイル、単一 step、ターン全体。中身はトランザクション台帳 + diff `reverse_transform` + checkpoint スナップショット。万能じゃないけど、「やらかした → 確実に損」を「多分取り返せる」に変える。

**Q: プライベートファイル読まれない？**
権限ポリシーは domain allow-list でツール範囲を制限；外部送信は防がれ、出力の秘密鍵はマスク。

**Q: 完全オフラインは？**
`tuan models local` で検出、`/offline` で Ollama 管理。ネットなしでも動く。

**Q: 自前のツール / プラグイン書ける？**
もちろん。`@plugin` でメタデータ宣言、`activate(kernel)` で `kernel.provide(...)` / `kernel.require(...)`。3 ステップ：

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

## バージョン番号

**なぜ `0.5.5` であって `1.0` ではないのか？** 正直な [SemVer](https://semver.org/) の意味論：**`0.x` は公開 API（CLI インターフェース、設定スキーマ、ツールプロトコル、プラグイン契約）がまだ凍結されていないことを意味し**、リリース間で変更される可能性があります。Tuan-CLI はすでに幅広い機能を備えています——安全ゲート/トランザクション式ロールバック、モデル非依存のホットスワップ（63 社のプロバイダー + ローカル Ollama）、3 つのメインループ、プラグインコンテナアーキテクチャ、3 層メモリ、エコシステム相互運用（MCP/ACP/Claude Code/Hermes 三方ブリッジ）、サブエージェントと Swarm、cron とバックグラウンドタスク、Goal モードと精密な権限制御——すべてテストで検証済みです。しかし **バージョン番号はインターフェースの安定度を示すものであり、機能の完成度を示すものではありません**：機能が揃っているからといって API を凍結すべきとは限りません。`1.0` は、公開 API が本当に安定し、後方互換を約束できる時点のために取ってあります。それまでは：破壊的変更は `0.x` 内で MINOR（移行ヒント付き）、互換機能は MINOR、修正は PATCH を上げます（[VERSION_POLICY.md](VERSION_POLICY.md) 参照）。

| バージョン番号の意味 | 説明 |
|---|---|
| `0.5.5`（現在） | **API 未凍結**：`0.x` では破壊的調整が可能で、移行ヒント付きで告知；後方互換は約束しません |
| `1.0`（予約） | 公開 API が凍結され後方互換を約束できるようになった時点で有効化；その後はじめて破壊的変更が MAJOR（`2.0`）を上げます |

---

## 着想と帰属

青小团はゼロからポッと出たわけではありません。設計は明確に以下の「既知の Agent プロジェクトとプロトコル」を参考にしています。隠さずリストアップします（可能な限りソースコメントにも出典を記載します）：

| 参考元 | 何を借りたか |
|---|---|
| **DeepSeek Harness / Cordis** | プラグインコンテナ + サービスレジストリ + append-only イベントバスのアーキテクチャ（`core/kernel.py` にコメントあり） |
| **Kimi Code** | ターミナル TUI のインタラクションパラダイム（[NOTICE](NOTICE) 参照） |
| **Claude Code** | `/` スラッシュコマンド体系、名前付きエージェント（`.claude/agents` 互換）、Goal モード、DevLoop などのインターフェース整合 |
| **ACP（Agent Client Protocol）** | server/client としてメッセージとハンドシェイクのセマンティクスを整合し、IDE が青小团を駆動できるように |
| **MCP（Model Context Protocol）** | client としてプロトコルを整合し、ツールエコシステムに接続 |
| **OpenAI / Anthropic / Google など各社 API** | provider アダプタは公式 REST のセマンティクスどおりに実装、プロトコル適合のみで内部実装は複製しない |

> 境界：**コード**は自前実装；**プロトコル/インターフェース**は整合；**アイデア/設計**は借用と融合。具体的な実装詳細を参照した箇所は、対応するソースコメントと [NOTICE](NOTICE) で宣言します。

---

## クイックスタート

```bash
git clone <このリポジトリ> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

tuan setup
# 手動でも：~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # 鍵を平文で書かない

tuan            # 会話開始
tuan --print run "こんにちは、あなたを一言で自己紹介して"
```

---

## コマンド面：97 サブコマンド + 98 スラッシュコマンド

| コマンド | 用途 |
|---|---|
| `tuan` | 対話型 TUI（Kimi Code スキン） |
| `tuan setup` / `tuan models` | プロバイダ設定 / 63 プロバイダ & 1486 モデル一覧 |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | 保存済みセッションの一覧・再開・削除。CLI から直接再開可能。初回起動時はセットアップウィザードが自動起動（`setup --skip` でスキップ） |
| `tuan agent` | 名前付きエージェント（`.claude/agents` 互換、3 層ディスカバリ） |
| `tuan acp` | ACP server 起動、VSCode / Zed / JetBrains に駆動される |
| `tuan cron` | 定期バックグラウンドタスク |
| `tuan doctor` / `tuan bench` | 健康診断 / ベンチ |
| `tuan arch demo` | 5 層アーキテクチャを一発検証 |

よく使うスラッシュコマンド：`/plan` · `/model` · `/undo`·`/impact` · `/swarm` · `/watch` · `/reach` · `/approvals` · `/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help` — 全一覧は TUI で `Ctrl-G`。

---

## 三つのメインループ、変わらぬ安定

- **ReActLoop**：考え→動く→確認、デフォルトのリズム。
- **PlannerExecuteLoop**：強いモデルが計画、安いモデルが実行（`router.*` で compartmentalize 対応）。トークン節約家。
- **DevLoop**：書いて→検証して→自癒。`/verify` がプロジェクト種別（Python/Node/Rust/Go）を自動判定し、テストコマンドを推測して最大 N ラウンド自修。

## 安全モデル：四重ゲート + 台帳式取り消し

1. **静的スコアリング** — 全シェルコマンドを `safety_engine.score()` で `none→critical` 判定、間接入力展開に対応（IFS、`$VAR`、コマンド置換、ANSI-C/8進/16進エスケープ、PowerShell Base64、NFKC；再帰 ≤32）。
2. **影響範囲の事前ブロック** — 実行**前**に触る範囲を見せる（`--impact`）。
3. **YOLO レッドラインの床** — YOLO は逐次確認を消せるが、ハードレッドライン（再帰 `rm`、force-push、`chmod -R 000 /`…）は**絶対に自動実行できない**。
4. **トランザクション台帳** — 書き込みはすべて記録、`/undo` は diff `reverse_transform` + スナップショットで精密復元。

ルールは常に `deny > ask > allow`。`tuan safe allow <cmd>` で許可リスト化を、安全の無効化でクリックを節約しないで。

**セキュリティ深掘り:** [`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)

---

## アイデアを走らせる場所

- **メモリ** — 3 層（ユーザー/プロジェクト/セッション）+ SQLite FTS5（trigram）、使えなければ平文に自動ダウングレード。
- **サブエージェント** — 型付き委譲（general-purpose / explore / plan / coder）、隔離サブエージェント、並行ワーカー、Swarm で長タスクを分割。
- **Cron & バックグラウンド** — `tuan cron start --detach`；ヘッドレスで自律稼働。
- **Hooks** — `PreToolUse` が `block` や `args` 書き換え（`hooks.allow_edit_args`）。
- **可観測性** — `/stats`·`/audit`·`/impact`·`/bench`·`/cost`、コストを机の上へ。
- **crypto** — v2 は堅牢：`cryptography` があれば AES-GCM(AEAD)、無ければ HMAC-SHA256 ストリーム暗号、`open()` で MAC 欠落・改変は常に fail-closed。

---

## 開発 & 規約

```bash
python -m pytest tests/ -q        # 2500+ テスト
python -m mypy tuan_cli       # 型ゲート
tuan --print run "こんにちは。"     # スモーク
```

- **多言語文書規律**：`README_zh-CN.md` が権威あるマスター。各言語版は「生き生き、ドリフトなし」のローカライズで、**機械翻訳禁止**。
- **規模**：約 412 `.py` / 約 7.9 万行 / 41 パッケージ / プラグイン 36。
- **バージョン**：`v0.5.5`（`0.x` 系 — API はまだ凍結されていません）；破壊的調整は事前告知 + 移行ヒント付き、`1.0` は API 凍結用に予約。
- **0.5.0 の新機能**：`/watch`（動画視聴）・`/reach`（マルチプラットフォーム読み取り）・`/approvals`（Codex 流 3 段階承認）、TUI の F3 タスクパネル、公式サイトと同じ青奈デザインの Web ワークベンチ。
- **深掘り**：九大エンジンのシグネチャと新規ツールのチュートリアルは `README_zh-CN.md` 末尾の付録。

---

## 完全ローカル・オフライン · アカウントログインなし

Tuan-CLI は**アカウントログインを一切提供しません**：GitHub / Apple / DeepSeek の連携も、OAuth コールバックも、ログイントークンの保存もありません。これは意図的な設計です——**自分で設定したモデル API 以外は、すべてローカルで動きます**。

- **ログインなしで完全に使えます**：ファイル入出力、コマンド実行、メモリ、スキル、サブエージェント、安全ガードはすべてローカル。
- **唯一の「クラウド」はあなたのモデル API**：キーはあなたのもので、そのエンドポイントへのリクエストにのみ使われ、第三者を経由しません。
- **完全オフラインにしたい場合**：Ollama か llama.cpp を入れ、`tuan models local` で検出、`tuan models set ollama <モデル>` で接続。

### モデル API キーの設定

```bash
tuan models set deepseek deepseek-chat   # プロバイダとモデルを選択
tuan models                              # 対話式セットアップ (キーは ~/.tuan/.env に保存)
```

キーは `~/.tuan/.env` に集約（権限 600 推奨・コミット禁止）。環境変数（例 `DEEPSEEK_API_KEY`）でも可。

## License & 関連

- **License**：MIT（自由な使用・変更・再配布、著作権表示を保持）
- **必読**：[SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)

> 「箱出しでクローズド、特定ベンダーに縛られたい」なら他にもある。**自分のモデルで走らせ、コントロールを握り、トラブル時は取り戻せる**——鍵はここに。
