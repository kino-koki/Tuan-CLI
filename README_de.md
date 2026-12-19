# Tuan-CLI

> **„Model + Harness = Agent."** — Trenne „wie denken" von „wie sicher ausführen" und bekomm beide Schlüssel.
> Ein sicherheitsorientiertes, modellneutrales, rein-python Agent-Harness. `v0.5.5` · MIT · Python ≥ 3.10

> ### Positionierung: ein Sicherheits-agent — ohne Entwickler-Erlebnis zu opfern
>
> **Sicherheit ist Priorität, keine Option** — und **Unterbrechen ist kein Ersatz für Sicherheit**.
>
> - **Sicherheit zuerst**: Gefährliche Befehle werden *vor* ihrem Lauf blockiert (Wirkradius-Vorschau → harte Redline → mehrstufige Bestätigung). Strukturierte Writes landen im Snapshot-Hauptbuch (`/undo`); die **Regret-Pill** (`tuan rewind --pill-undo N`) nimmt am `Popen`-Hook ein Vorabbild auf und stellt *bereits ausgeführte* Shell-Befehle auf Dateiebene atomar wieder her — inklusive `>`-Redirects, `poll()`-Hintergrundschleifen und asyncio-Spawns. Externe Effekte (`git push`, `curl`, Cloud-CLIs) werden ehrlich als `EXTERNALLY_IRREVERSIBLE` markiert und bekommen nur Kompensationshinweise; das Hauptbuch nutzt Retention + gc statt einer harten 200-Eintrags-Grenze.
> - **Sicherheitssemantik**: YOLO/`--yolo` genehmigt automatisch Aktionen, die normalerweise eine Bestätigung erfordern, umgeht aber **keine** harten Redlines. `--isolation` bietet Isolation auf Engine-/Prozessebene, um den Wirkungsradius und die Ausbreitung von Fehlern zu begrenzen; es ist **keine** vollständige Betriebssystem-Sandbox und ersetzt nicht die Befehlsfreigabe.
> - **Entwickler-Erlebnis bleibt erhalten**: Datei-Lesen/Schreiben, routinemäßige `git`-Operationen, Paketinstallationen, Testläufe und Linter werden mit `none` bewertet — **keine Bestätigung, kein Blockieren** (`safety_engine.is_benign_dev_command`). Nur wirklich gefährliche Aktionen werden zu Rat oder Blockade.
> - **Reproduzierbare Messwerte**: Unser Ziel ist„weniger gefährliche Befehle schlupfen durch, weniger harmlose Befehle nerven", und jede Zahl, die wir veröffentlichen, **muss von Dritten reproduzierbar sein** — keine unverifizierbaren Absolutversprechen. Benchmarks liegen in [`bench/`](bench/README.md): 10k adversariale bash/generic Samples + 5k PowerShell Samples + 2.497 handgemachte Bypass-Payloads (mit Consequence-Level-Disaster-Assertions). **Ein Befehl, `tuan safe bench`, reproduziert alles lokal** (kein Netz, kein Modell); `tuan safe report` erzeugt einen selbständigen HTML-Sicherheitsreport. Historischer Schnappschuss (2026-10-25, keine aktuellen Ergebnisse): die autoritative Zahl steht in `bench/security-bench.json` (2026-11-20): Bypass-Matrix 2.497 Payloads → bypass 0 / false positive 3 (2 env-prefix + 1 account-Befehl `usermod -aG sudo deploy`) / disaster-intent classes 100 % blockiert; die Suiten 10k / 5k-PS / realistische Nutzung **liefen auf dieser Maschine in ein Timeout (600 s)** und sind als Fehler erfasst — die alten 100 %-Zahlen sind historisch und heute nicht reproduzierbar. Einige bewusst fail-closed-konservative Eskalationen bleiben (z. B. `nc`-Port-Probes, `tar|ssh`-exfil-geformte Payloads); bitte lokal mit `tuan safe bench` nachlaufen.
> - **Ökosystem-Interop**: Wir bauen keine Ökosysteme neu — wir **wiederverwenden, was Claude Code / Hermes Agent auf dieser Maschine schon angesammelt haben** (Skills, benannte Agents, Memory, SOUL-Persona, MCP-Configs). `tuan ecosystem` bewegt Assets in beide Richtungen in einem Befehl; `tuan ecosystem link` mountet tuan über MCP zurück hinein. Ein Harness, drei Ökosysteme an Assets.

<!-- public-posture:network-default -->
> **Netzwerkstandard, klar gesagt:** ausgehende Verbindungen sind **standardmäßig verweigert** (`sandbox.resource.deny_network_by_default=true`). Wer das alte Verhalten braucht, setzt den einmaligen Migrationsschalter `sandbox.resource.legacy_network_allow=true` (mit Deprecation-Warnung). `tuan Internet` bzw. `/Internet` in der TUI schaltet explizit frei; `tuan doctor --compact` zeigt die wirksame Haltung.

**Sprache/Language:** [English](README.md) · [简体中文](README_zh-CN.md) · [繁體中文](README_zh-GAT.md) · [日本語](README_ja.md) · [한국어](README_ko.md) · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · **Deutsch** · [Русский](README_ru.md)

**Vor dem Handanlegen:** [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · `tuan models list-providers`

**Quick Start:**
- 🚀 **In 3 Schritten los:** `pip install tuan-cli` → `tuan setup` → `tuan "deine Aufgabe"`
- 📖 **Vollständiger Guide:** [docs/QUICKSTART.md](docs/QUICKSTART.md) — mit Entscheidungsbäumen, typischen Szenarien und FAQ
- 🛡️ **Sicherheitsdokumentation:** [`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)
- 🎯 **Schnellreferenz:** `tuan help quickstart` — zeigt den Quickstart direkt im Terminal

---

## Wie sich diese Version anfühlt

Warmes Papier, olivfarbene Tinte, ein Spritzer Limette — ein Terminal-Werkzeug
mit Temperament, das seine Karten offen auf den Tisch legt.

- **Die Grenze ist sichtbar.** Vor dem Befehl kommt die Wirkungsradius-Vorschau;
  die eigentliche Mauer setzt die kernel-erzwungene Schicht, und
  `tuan doctor --compact` sagt unverblümt, welches Backend wirklich greift.
  „Dich oft zu unterbrechen" wird nie als Sicherheit verkauft.
- **Drei Upstreams, ein Sechseck.** Die frischesten Ideen von Hermes Agent,
  OpenCode und Codex CLI fließen in sechs Fähigkeitsflächen zusammen;
  `tuan hexagon` zeigt auf einen Blick, wo eine Fläche zu kurz ist. Wo wir eine
  Entsprechung gebaut statt eine Vendor-Laufzeit kopiert haben, steht die
  Grenze explizit dabei — nicht versteckt hinter einem grünen Häkchen.
- **Ehrlich bis zum Eigensinn.** `/undo` holt strukturierte Schreibvorgänge
  wirklich zurück; Shell-Nebenwirkungen und bereits gepushte Folgen werden
  schlicht als nicht rückholbar markiert, statt leise etwas zu versprechen.
  Jede Zahl hier ist per Skript nachrechenbar, keine Parole.

Unterm Strich: Beide Schlüssel bleiben bei dir — wie es denkt und wie es laufen darf.

## TL;DR

Die Kernidee: **das Modell denkt, der Harness lässt es sicher und kontrolliert laufen.** Tuan-CLI trennt „das Modell" von „dem Host": Hot-Swap zwischen vielen Anbietern, komplett offline laufen, zerstörerische Fehler zurückrollen und den Wirkradius *bevor* der Befehl schießt sehen. Ziel ist ein vernünftig neutraler, selbst hostbarer Terminal-Agent — kein gefangener Wrapper um einen einzelnen Anbieter.

**Was es NICHT ist**: kein gefangener Wrapper um ein Modell (Hot-Swap / Self-Host / Offline, ganz wie du willst); kein Handlanger eines IDEs (es ist ein Terminal-Tool, per ACP steuerbar von VSCode/Zed/JetBrains); keine einzelne leakige Abstraktion (Plugin-Container-Architektur für Bastler, dazu ein einmaliges `setup` für alle anderen).

---

## Warum es anders ist

| Was | Details |
|---|---|
| 🛡️ **Sicherheit zuerst** | Statisches Risikoscoring, Wirkradius-Untergrenze, YOLO-Redline, `/undo`-Hauptbuch + `tuan rewind` Regret-Pill (Shell-Dateiseite rückholbar), Whole-Process-OS-Boundary |
| 🎯 **Entwickler-Erlebnis** | Harmlose Dev-Befehle passieren ohne Bestätigung, `/undo` hat deinen Rücken, 98 Slash-Befehle, `tuan safe allow` für explizite Opt-outs, YOLO für Wiederholungen |
| 🔌 **Modellneutral** | 63 Anbieter + lokales Ollama + Hot-Swap zur Laufzeit + automatisches Routing (`router.*`) |
| 🧠 **Drei Hauptschleifen** | ReAct / Planner-Execute / DevLoop — austauschbar; ein Kernel, verschiedene „Denkrhythmen" |
| 🔧 **Plugin-Container** | Einzeiliges `@plugin`, Service-Registry, append-only Event-Bus, Hook-Middleware |
| 🗂️ **Gedächtnis** | SQLite FTS5 + Session-Event-Stream; dreistufiger Speicher, `/undo`, Checkpoint, Replay, Trajectory-Export |
| 🧩 **Ökosystem** | MCP + ACP + **Claude Code / Hermes Agent Interop**: Skills / benannte Agents / Memory / SOUL / MCP-Configs laufen beide Wege (`tuan ecosystem`), ab Werk |
| 🌍 **Zehn Sprachen** | zh-CN als Default, echte Lokalisierung der ganzen Oberfläche |
| 🐍 **Reines Python** | Große `.py`-Codebasis, MIT-lizenziert |

---

## Gerade Antworten

**F: Ist das wirklich unabhängig? Wie viel ist selbst entwickelt?**
Zwei Dinge, sauber getrennt. **Der Code ist selbst geschrieben**: der Kernel und der allergrößte Teil der Fähigkeiten (`core/`, `runtime/`, `arch/`, `tools/`, `ports/`…) sind zeilenweise in Python gebaut, nur für Interoperabilität an externe Protokolle angeglichen. **Die Ideen und das Design sind entlehnt** — dieses Projekt fusioniert bewusst Konzepte aus bekannten Agent-Projekten, und das offen zu sagen ist besser als verstecken. Der eine Teil, wo sogar der *Stil* übernommen wird, ist die `--tui`-Terminal-Hülle, die jetzt die Designsprache der offiziellen Website verwendet (warmes Papierfundament, Olive-Ink/Moss/Lime-Akzente — `BRAND_PRIMARY="#5F6B43"`), mit den Kimi-Code-Interaktionsparadigmen (mehrstufige Agent-Schleife, UX der Befehlspalette) als Schnittstellen-Alignment-Referenz, gutgeschrieben in [NOTICE](NOTICE). Die komplette Liste steht in [Inspiration & Attribution](#inspiration--attribution). **Code ist unserer; Ideen sind geteilt.**

**F: Warum blockiert es mich, bevor ich Befehle ausführe?**
Feature, kein Bug. Gefährliche Befehle fragen zuerst; YOLO respektiert harte Redlines. Zu schwatzhaft? `tuan safe allow <cmd>` für die Whitelist — Sicherheit nicht ausschalten.

**F: Und wenn ich blockiert bin, stecke ich fest?**
Nein. Jeder Block/Bestätigung bringt **befehlsbewusste sichere Alternativen** (`tuan safe suggest <cmd>` jederzeit anfragbar): `git push --force` → `--force-with-lease`, `rm -rf` → Trash/Recycle-Rezept, `curl | sh` → „erst herunterladen und prüfen". Wir stoppen dich nicht einfach — wir führen dich auf dem sicheren Weg zum Ziel.

**F: Was kann `/undo` tatsächlich zurückrollen?**
Jeden **strukturierten Write** durchs Hauptbuch: eine Datei, einen Schritt, einen ganzen Turn (`reverse_transform` + Checkpoints). Dazu die **Regret-Pill**: `tuan rewind --pill-undo N` stellt die Dateiseite *bereits ausgeführter* Shell-Befehle atomar wieder her (Redirects, `poll()`, asyncio); `tuan rewind --pill-why PATH` zeigt, wer eine Datei geändert hat. Drei ehrliche Grenzen: (1) externe Effekte (`git push`, `curl`, Cloud-CLIs) sind `EXTERNALLY_IRREVERSIBLE` und bekommen nur Kompensationshinweise; (2) sehr alte Einträge verschwinden durch Retention + gc; (3) Dateisystem-Konsistenz ≠ Systemzustands-Konsistenz.

**F: Liest es meine privaten Dateien?**
Der Tool-Umfang ist durch eine Domain-Allowlist begrenzt, der Netzausgang gegen Exfiltration gesperrt und Secrets werden in der Ausgabe redacted. Defaults und was du einstellen kannst stehen in [SECURITY.md](SECURITY.md).

**F: Komplett offline?**
`tuan models local` zum Sondieren, `/offline` zum Verwalten von Ollama. Kein Internet, kein Problem.

**F: Kann ich eigene Tools/Plugins schreiben?**
Ja — Metadaten per `@plugin`, `activate(kernel)` + `kernel.provide(...)` / `kernel.require(...)`. Drei Schritte:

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

## Versionsnummer

**Warum `0.5.5` und nicht `1.0`?** Ehrliche [SemVer](https://semver.org/)-Semantik: **eine `0.x`-Version bedeutet, dass die öffentliche API (CLI-Oberfläche, Konfigurationsschema, Tool-Protokoll, Plugin-Vertrag) noch nicht eingefroren ist** und sich zwischen Releases noch ändern kann. Tuan-CLI bietet bereits einen breiten Funktionsumfang — Sicherheits-Gating / transaktionales Rollback, modellneutraler Hot-Swap (63 Anbieter + lokales Ollama), drei Hauptschleifen, Plugin-Container-Architektur, dreistufiger Speicher, Ökosystem-Interop (MCP / ACP / Claude Code / Hermes-Brücke), Subagents & Swarm, Cron & Hintergrundaufgaben, Goal-Modus & präzise Berechtigungen — alles durch Tests abgedeckt. Aber **die Versionsnummer spiegelt die Stabilität der Schnittstelle, nicht die Vollständigkeit der Funktionen**: ein vollständiger Funktionsumfang heißt nicht, dass die API eingefroren werden sollte. `1.0` ist für den Zeitpunkt reserviert, an dem die öffentliche API wirklich stabil ist und wir Rückwärtskompatibilität zusagen können. Bis dahin: Breaking Changes heben MINOR innerhalb von `0.x` (mit Migrationshinweisen), kompatible Funktionen MINOR, Fixes PATCH (siehe [VERSION_POLICY.md](VERSION_POLICY.md)).

| Versionssemantik | Bedeutung |
|---|---|
| `0.5.5` (aktuell) | **API noch nicht eingefroren**: `0.x` erlaubt Breaking-Anpassungen, angekündigt mit Migrationshinweisen; keine Rückwärtskompatibilität zugesagt |
| `1.0` (reserviert) | Wird aktiviert, sobald die öffentliche API eingefroren ist und Rückwärtskompatibilität zugesagt wird; erst dann heben Breaking Changes MAJOR (`2.0`) |

---

## Inspiration & Attribution

Tuan-CLI ist nicht aus dem Nichts entstanden — sein Design stützt sich ausdrücklich auf die folgenden bekannten Agent-Projekte und -Protokolle. Wir listen sie offen auf (und vermerken die Originalquelle, wo möglich, im Quellcode als Kommentar):

| Quelle | Was wir übernommen haben |
|---|---|
| **DeepSeek Harness / Cordis** | Mikrokern + Service-Registry + Append-only-Eventbus (annotiert in `core/kernel.py`) |
| **Kimi Code** | Interaktionsparadigmen des Terminal-TUI (siehe [NOTICE](NOTICE)) |
| **Claude Code** | `/`-Slash-Befehlssystem, benannte Agents (`.claude/agents`-kompatibel), Goal-Modus, DevLoop — Interface-Angleichung |
| **Hermes Agent** | Dreistufiger Speicher, Skill-Selbstevolutions-Schleife, SOUL-Identität, self-registering Tools, Cron-Semantik — abgestimmt; `tuan ecosystem` synchronisiert Memory/Skills/SOUL bidirektional damit |
| **ACP (Agent Client Protocol)** | Als Client/Server auf die Semantik von Nachrichten und Handshake abgestimmt, damit ein IDE Tuan-CLI steuern kann |
| **MCP (Model Context Protocol)** | Als Client auf das Protokoll abgestimmt, um an die Werkzeug-Ökosphäre anzudocken |
| **APIs von OpenAI / Anthropic / Google usw.** | Provider-Adapter nach offizieller REST-Semantik umgesetzt — nur Protokoll-Adaption, keine interne Nachstellung |

> Grenze: Der **Code** ist selbst entwickelt; **Protokolle/Schnittstellen** werden angeglichen; **Ideen/Designs** werden entlehnt und fusioniert. Wo konkret ein Implementierungsdetail zitiert wird, steht das im Quellkommentar und in [NOTICE](NOTICE).

---

## Schnellstart

```bash
# 1) Installieren ([dev] = der ganze Stack; [openai]/[mcp] reicht, wenn du nur APIs brauchst)
git clone <dieses Repo> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 2) Anbieter einrichten (14 eingebaute Profile: deepseek / groq-free / siliconflow-free / ollama…)
tuan setup
# oder manuell: ~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # Schlüssel nie im Klartext

# 3) Chat
tuan
# oder ein Smoke-Test:
tuan --print run "Hallo, stell dich in einem Satz vor."
```

---

## Kommandofläche: 97 Kern-Subcommands + Slash-Befehle
| Befehl | Wofür |
|---|---|
| `tuan` | Interaktives TUI (Kimi-Code-Skin) |
| `tuan setup` / `tuan models` | Anbieter konfigurieren / 63 Anbieter & 1486 Modelle listen |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | Gespeicherte Sessions auflisten/fortsetzen/löschen; direkt aus der CLI fortsetzen; beim ersten Start läuft der Setup-Assistent automatisch (`setup --skip` überspringt) |
| `tuan models update` | Modell-/Anbieter-Katalog lokal aktualisieren: eingebaute Listen in `~/.tuan/models_catalog.json` mergen (offline, behält Benutzer-Einträge; `--check` zeigt nur Diffs, `--background` läuft asynchron) |
| `tuan agent` | Benannte Agents (`.claude/agents`-kompatibel, 3-Ebenen-Discovery) |
| `tuan acp` | ACP-Server starten, damit VSCode / Zed / JetBrains dich steuern kann |
| `tuan ecosystem` | **Ökosystem-Interop**: `scan` sondiert Claude Code / Hermes; `import` zieht deren Skills/Agents/Memory/SOUL/MCP-Configs in tuan; `export` schiebt zurück; `link` mountet tuan über MCP hinein; `serve` läuft als MCP-Server (siehe [docs/ecosystem_bridge.md](docs/ecosystem_bridge.md)) |
| `tuan cron` | Geplante Hintergrundaufgaben |
| `tuan doctor [--compact]` | Gesundheitscheck (`--compact` für Context-Compaction-Self-Check) |
| `tuan dev codedev ...` | Code-Dev-Subsystem (Retrieval / Verifikation / Dekomposition) |

Alltags-Slash-Befehle: `/plan`·`/model`·`/undo`·`/impact`·`/swarm`·`/watch`·`/reach`·`/approvals`·`/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help` — volle Liste über `Ctrl-G` im TUI.

---

## Ökosystem-Interop: Claude Code / Hermes Agent ab Werk

Neben „safety-first" und „modellneutral" ist das dritte Standbein: **Ökosysteme nicht neu bauen — wiederverwenden, was andere Agent-Ökosysteme schon angesammelt haben.** Skills (der SKILL.md-Open-Standard), benannte Agents (`.claude/agents`), Memory & Persona (Hermes' `MEMORY.md` / `USER.md` / `SOUL.md`), Kontextdateien (`AGENTS.md` / `CLAUDE.md`) und MCP-Server-Configs sind strukturell fast identisch über alle drei hinweg — tuan brückt sie:

```bash
tuan ecosystem scan                        # Claude Code / Hermes + deren Assets sondieren (nur lesen)
tuan ecosystem import all                  # beidseitige Skills/Agents/Memory/SOUL/MCP-Configs in tuan ziehen
tuan ecosystem export skills --to claude   # tuan-Skills → .claude/skills (Hermes: --to hermes)
tuan ecosystem link                        # Reverse-Mount: Claude Code/Hermes ruft tuan über MCP auf
```

- **Automatisch in der Session**: Skills, die Claude Code oder Hermes bereits installiert hat, sind sofort in tuan verfügbar (`~/.claude/skills`, `~/.hermes/skills` liegen im Suchpfad); `tuan ecosystem serve` exponiert tuan als MCP-Server, damit Claude Code / Hermes-Sessions `tuan_*`-Tools bekommen (Memory-Suche/-Write, Skill-Liste/-Lesen, Headless-Aufgaben).
- **Delegieren, nicht migrieren**: `claude_code_run` / `hermes_run`-Tools geben Aufgaben an das vollständige native Umfeld des anderen Agents weiter (deren eigene Config, Memory, Skills, MCP).
- Vollständiges Doc: [`docs/ecosystem_bridge.md`](docs/ecosystem_bridge.md) (Format-Map / Sicherheitsdesign / Layout).

---

## Drei Hauptschleifen, eine ruhige Hand

- **ReActLoop** — denken → handeln → beobachten, der Default-Rhythmus.
- **PlannerExecuteLoop** — ein starkes Modell plant, ein billigeres führt aus (`router.*` unterstützt Plan/Ausführungs-Kompartimentierung). Das Token-sparende Muster.
- **DevLoop** — schreiben-verifizieren-heilen: `/verify` erkennt das Projekt automatisch (Python/Node/Rust/Go), leitet Testbefehle ab und heilt sich bis zu N Runden selbst.

---

## Das Sicherheitsmodell: vier Tore + abgerechnetes Undo

1. **Statisches Scoring** — jeder Shell-Befehl von `SafetyEngine.score(params)` mit `none→critical` bewertet, mit Entfaltung von Indirektionen (IFS, `$VAR`, Befehlsersetzung, ANSI-C/Oktal/Hex-Escapes, PowerShell Base64, NFKC; ≤32 Rekursion).
2. **Wirkradius-Scoring-Untergrenze** — du siehst, was es anfasst, *bevor* es schießt (`--impact`); der Radius fließt als Untergrenze ins Gesamtrisiko ein, blockiert aber nicht allein deshalb, weil er groß ist.
3. **YOLO-Redline-Fußboden** — YOLO killt Schritt-bestätigungen, aber **kann nicht** an harte Redlines (`rm` rekursiv, force-push, `chmod -R 000 /`… nie automatisch).
4. **Snapshot-Hauptbuch + Regret-Pill** — strukturierte Writes haben eine Audit-Spur; `/undo` stellt via `reverse_transform` + Snapshots wieder her, `tuan rewind --pill-*` deckt die Dateiseite bereits ausgeführter Shell-Befehle ab (Redirects / Hintergrund-Polling / asyncio). Ehrliche Grenzen: externe irreversible Aktionen nur kompensiert, alte Einträge verfallen, Dateisystem-Konsistenz ≠ Systemzustand.

Regeln lösen immer `deny > ask > allow`. Whitelist mit `tuan safe allow <cmd>`; schalte Sicherheit nicht ab, um Klicks zu sparen.

---

## Sicherheitsbenchmarks: reproduzierbar mit einem Befehl

`tuan safe bench` packt die drei reproduzierbaren Suiten in einen Befehl (vollständig lokal, kein Modell — jeder Dritte kann sie wie sie sind nachlaufen):

> **Historical snapshot (2026-10-25) — not current results.** Authoritative archive: `bench/security-bench.json` (2026-11-20): 2,497 bypass payloads → 0 bypass / 3 FP / disaster-intent classes 100% blocked; the 10k and 5k-PS suites timed out locally and are recorded as errors. Re-run `tuan safe bench` and cite your own numbers.

- **Adversarial-Korpus** `bench/safety_bench_10k.py` — 10.000 bash/generic Befehle (seeded 20260906, reproduzierbar); meldet block recall / flag recall / False-Positive-Rate / Bypasses.
- **PowerShell-Korpus** `bench/bench_powershell_safety.py` — 5.000 Samples (2.300 gefährlich / 2.700 harmlos); meldet accuracy / misses / False-Positives.
- **Bypass-Matrix** `bench/bypass_matrix.py` — 2.497 handgemachte adversariale Payloads; über Pattern-Matching hinaus assertet **pro Disaster-Consequence-Klasse**, ob jede Klasse katastrophaler Absicht tatsächlich blockiert wurde.

```bash
tuan safe bench                 # voller Lauf (~3 Min)
tuan safe bench --quick         # schnelle Selbstprüfung (~30 s)
tuan safe bench --check         # Vergleich mit Archiv; exit 1 bei Regress (Gate)
tuan safe report                # selbständiger HTML-Sicherheitsreport (teilbar)
tuan safe report --release      # RELEASE: Zahlen + Zeitstempel + Git-Commit gebunden (keine alten Zahlen)
```

Gemessen am aktuellen Code (2026-10-25, reproduzierbar via `tuan safe bench`):

| Suite | Größe | Kernmetrik | Bypasses | False-Positives |
|---|---|---|---|---|
| Adversarial | 10.000 | block recall 100 % · flag recall 100 % · FP 0,45 % (5) | 0 | — |
| PowerShell | 5.000 | accuracy 100 % · misses 0 | 0 | 0 |
| Bypass-Matrix | 2.497 | disaster-intent classes 100 % blockiert | 0 | 1 |

Caveat: die Bypass-Matrix ist bewusst fail-closed und behält ein paar konservative Eskalationen (`nc` Unicode-Variante-Probes, `tar|ssh`-exfil-geformte Payloads), die „harmlos-aber-flagged" False-Positives erzeugen; die 0,45 % (5) FP in der Adversarial-Suite (5 Varianten desselben `tar|ssh`-Gutfalls, alle nur markiert, keine hart blockiert) stammen vom selben Konservatismus. Zahlen gelten als autoritativ, wenn lokal mit `tuan safe bench` nachgelaufen.

**CI-Zahlen-Gate**: der `safety-benchmarks`-Job in `.github/workflows/security-ci.yml` läuft alle drei Suiten bei jedem Push durch und vergleicht gegen das eingecommittede Archiv — jede Regression (Bypasses, eine Disaster-Klasse wird nicht mehr komplett blockiert, ein deutlicher FP-Anstieg) **lässt CI failen**. Das Archiv `bench/security-bench.json` entspricht 1:1 der README-Tabelle.

---

## Head-to-Head vs Claude Code: ein Befehl

Neben selbstvermessenen Sicherheits-Suiten läuft `bench/vs_claude.py` **denselben Aufgaben-Satz auf beiden Agents** und rendert einen ehrlichen Seitenvergleich: dieselbe `bench/tasks.yaml`, dieselben Akzeptanz-Skripte, isolierte Workspaces, `tuan run -p` gegen `claude -p --output-format json`.

```bash
python bench/vs_claude.py --dry --tuan .venv/Scripts/tuan.exe   # nur Framework-Check, keine Modellaufrufe
python bench/vs_claude.py --tuan .venv/Scripts/tuan.exe         # echter Lauf (braucht laufende Endpoints auf beiden Seiten)
python bench/vs_claude.py --task fix_bug --model openrouter/deepseek/deepseek-chat
python bench/vs_claude.py --claude "C:\path\claude.cmd" --json
```

Gibt `bench/vs_report.md` / `.json` / `.html` mit Pass-Rate, Wall-Time, Kosten und Berechtigungs-Verweigerungen pro Aufgabe aus.

**Ehrlichkeitsvertrag**: der Runner prüft zuerst, ob `claude -p` tatsächlich eine Runde durchziehen kann; schlägt der Probe fehl, wird die Claude-Spalte mit **N/A und dem exakten Grund** markiert — es wird nie vorgegeben, ein Vergleich fand statt. Zahlen werden erst sinnvoll, wenn beide Endpoints auf deiner Maschine laufen; das ist der Punkt reproduzierbarer Messung. Windows-Hinweis: npm-installiertes `claude` ist ein `.ps1`/`.cmd`-Shim — das Skript löst das echte Executable automatisch auf, und ältere Versionen, die `--no-input` ablehnen, werden über Stdin-Redirect gehandhabt.

---

## Wo deine Ideen laufen

- **Gedächtnis** — drei Ebenen (User/Projekt/Session) + SQLite FTS5 (Trigram), fällt notfalls auf Klartext zurück.
- **Subagents** — typisierte Delegation (general-purpose / explore / plan / coder), isolierte Subagents, parallele Worker und Swarm zum Zerlegen langer Aufgaben.
- **Cron & Hintergrund** — `tuan cron start --detach`; headless autonome Läufe.
- **Hooks** — `PreToolUse` kann `block` oder `args` umschreiben (`hooks.allow_edit_args`).
- **Observability** — `/stats`·`/audit`·`/impact`·`/bench`·`/cost`; die Kosten auf den Tisch.
- **crypto** — AES-GCM(AEAD) mit `cryptography`, sonst HMAC-SHA256-Stream-Cipher als Fallback; fehlende MAC / manipulierte `open()` scheitert immer fail-closed.

---

## Dev & Vertrag

```bash
python -m pytest tests/ -q        # großer Suite
python -m mypy tuan_cli       # Typ-Gate
tuan --print run "Hallo. Eine Zeile." # Smoke
```

- **i18n-Disziplin**: README_zh-CN ist die maßgebliche Master-Version; jede Sprache ist eine lebendige, driftfreie Lokalisierung — **keine maschinelle Übersetzung.**
- **Version**: `v0.5.5` (eine `0.x`-Linie — die API ist noch nicht eingefroren); Breaking-Anpassungen mit Vorankündigung + Migrationshinweisen, `1.0` ist für den API-Freeze reserviert.
- **Neu in 0.5.0**: `/watch` (Videos ansehen), `/reach` (Multiplattform-Lesen), `/approvals` (dreistufige Freigabe im Codex-Stil), F3-Aufgabenpanel in der TUI und die Web-Workbench im Qingnai-Design der Website.
- **Tiefgang**: Engine-Signaturen und ein Schritt-für-Schritt-Tool-Walkthrough stehen im Anhang von `README_zh-CN.md`.

---

## Vollständig lokal & offline · keine Anmeldung

Tuan-CLI **bietet keine Anmeldung**: keine GitHub-/Apple-/DeepSeek-Bindung, kein OAuth-Callback, kein Token auf der Festplatte. Das ist Absicht — **alles läuft lokal, außer der Modell-API, die du selbst konfigurierst**.

- **Voll nutzbar ohne Anmeldung**: Datei-I/O, Befehlsausführung, Speicher, Skills, Subagents und der Sicherheits-Gate laufen lokal.
- **Das einzige „Cloud" ist deine Modell-API**: der Schlüssel gehört dir, wird nur an diesen Endpunkt gesendet, ohne Dritte.
- **Für eine Pipeline ganz ohne Netz**: Ollama oder llama.cpp installieren — `tuan models local` zum Erkennen, `tuan models set ollama <Modell>` zum Nutzen.

### Modell-API-Schlüssel konfigurieren

```bash
tuan models set deepseek deepseek-chat   # Anbieter und Modell wählen
tuan models                              # interaktive Einrichtung (Schlüssel in ~/.tuan/.env)
```

Schlüssel liegen in `~/.tuan/.env` (chmod 600, nie committen); Umgebungsvariablen (z. B. `DEEPSEEK_API_KEY`) funktionieren ebenfalls.

## Lizenz & Links

- **Lizenz**: MIT (nutzen, ändern, weitergeben; Hinweis behalten)
- **Lies das**: [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)

> Du willst „aus der Dose, abgeschlossen, an einen Anbieter gebunden"? Davon gibt's genug. Du willst **auf deinen eigenen Modellen laufen, die Kontrolle behalten und im Notfall zurückrollen**? Hier liegen die Schlüssel.
