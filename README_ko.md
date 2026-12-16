# Tuan-CLI

> **「Model + Harness = Agent」** — "생각"과 "안전하게 굴리기"를 갈라서, 둘 다 열쇠를 손에 쥐여줍니다.
> 안전 우선 · 모델 무관 · 순수 Python AI Agent Harness. `v0.5.5` · MIT · Python ≥ 3.10
>
> **안전 동작 의미**: YOLO/`--yolo`는 보통 확인이 필요한 작업을 자동 승인하지만, 하드 레드라인을 우회하지는 **못합니다**. `--isolation`은 영향 범위를 줄이고 장애를 제한하는 엔진/프로세스 수준 격리입니다. 완전한 OS 샌드박스가 아니며 명령 승인을 대체하지 않습니다.

<!-- public-posture:network-default -->
> **네트워크 기본값:** 아웃바운드 연결은 **기본적으로 거부**됩니다(`sandbox.resource.deny_network_by_default=true`). 이전 동작이 필요하면 일회성 마이그레이션 스위치 `sandbox.resource.legacy_network_allow=true`(폐기 경고 포함)를 사용하세요. `tuan Internet` / TUI `/Internet`로 명시적으로 켤 수 있고, `tuan doctor --compact`에서 실효 상태를 확인합니다.

**언어/Language:** [English](README.md) · [简体中文](README_zh-CN.md) · [繁體中文](README_zh-GAT.md) · [日本語](README_ja.md) · **한국어** · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · [Deutsch](README_de.md) · [Русский](README_ru.md)

**깔아보기 전에:** [SECURITY.md](SECURITY.md)（위협 모델）· [CHANGELOG.md](CHANGELOG.md)（버전 규율）· [ARCHITECTURE.md](ARCHITECTURE.md)（아키텍처）· `tuan models list-providers`

---

## 이 버전의 촉감

따뜻한 종이, 올리브 잉크, 살짝 얹은 라임 — 성깔은 있지만 패를 전부 펼쳐 보이는 터미널 도구.

- **경계가 보인다**: 명령이 실행되기 전 영향 반경을 미리 보여주고, 진짜 벽은 커널 강제 계층이 세운다. `tuan doctor --compact`는 실제로 적용된 백엔드를 그대로 말한다. "자꾸 방해하는 것"을 안전이라 바꿔 부르지 않는다.
- **세 업스트림, 하나의 육각형**: Hermes Agent / OpenCode / Codex CLI의 최신 감각을 여섯 능력 면에 녹였고, `tuan hexagon`으로 어느 면이 모자란지 한눈에 알 수 있다. 상위 런타임을 그대로 옮기지 않고 동등 대체를 택한 곳은 경계를 하나하나 적어두고, 초록 체크 뒤에 숨기지 않는다.
- **고집스러울 만큼 정직**: `/undo`는 구조화된 쓰기를 진짜로 되돌린다. 반면 셸 부작용과 이미 push한 결과는 "되돌릴 수 없음"으로 분명히 표시하며, 슬쩍 약속하지 않는다. 여기 숫자는 전부 스크립트로 재검산 가능한 값이지 구호가 아니다.

결국 두 열쇠 — 어떻게 생각할지, 어떻게 달려도 될지 — 모두 당신 손에 있다.

## 한 줄 요약

남들은 "모델 하나에 껍데기 씌우기". 칭샤오퇀은 반대——**뇌 갈아끼우기 가능한 몸통**을 줍니다. 63개 프로바이더 핫스왑, 완전 오프라인, 실수는 되돌리고, 명령 실행**전에** 영향 범위를 보여줍니다. **생각은 모델이, 그걸 받쳐주는 건 이 녀석이.**

**이건 아니다**: 특정 모델 전용 함체 아님(핫스왑·자체호스팅·오프라인 자유); IDE의 수행원 아님(표준 터미널 도구, ACP로 VSCode/Zed/JetBrains가 몰아붙임); 한 겹짜리 취약한 추상체도 아님(개발자용 플러그인 컨테이너 + 일반인용 원샷 `setup`).

---

## 뭐가 다르냐

| 이거 | 어디까지 |
|---|---|
| 🛡️ **안전 우선** | 4중 게이트: 정적 리스크 판정, 영향 범위 사전 차단, YOLO 레드라인 바닥, 트랜잭션 원장으로 정밀 `/undo` |
| 🔌 **모델 무관** | 63 프로바이더 + 로컬 Ollama + 핫스왑 + 자동 라우팅（`router.*`） |
| 🧠 **세 가지 메인 루프** | ReAct / Planner-Execute / DevLoop 플러그형 — 하나의 커널, 여러 '사고 리듬' |
| 🔧 **플러그인 컨테이너** | 한 줄 `@plugin`, 서비스 레지스트리, append-only 이벤트 버스, hook 미들웨어 |
| 🗂️ **메모리** | SQLite FTS5 + 세션 이벤트 스트림; 3계층 메모리, `/undo`, checkpoint, replay, Trajectory 내보내기 |
| 🧩 **생태계** | MCP + ACP — 도구를 꽂거나, IDE한테 몰아붙여짐 |
| 🌍 **10개 언어** | 기본 중국어 포함 전면 로컬라이즈 |
| 🐍 **순수 Python** | 약 412 `.py` / 약 7.9만 줄 / 41 패키지 / 36 플러그인, MIT |

---

## 솔직히 말해서

**Q: 이거 진짜 '독자 개발'이야? 숨기는 거 없지?**
둘로 나눠서 답합니다. **코드**는 자체 구현: 커널과 대부분의 기능(`core/`·`runtime/`·`arch/`·`tools/`·`ports/` 등)은 Python으로 아키텍처부터 한 줄 한 줄 손으로 썼고, 상호운용을 위해 외부 **프로토콜**에만 인터페이스를 맞췄습니다. 하지만 **아이디어와 설계**는 알려진 에이전트 프로젝트에서 적극적으로 빌리고 섞었습니다——숨길 게 아니라, 기존의 어깨 위에 서는 일이죠. **코드는 우리 것, 아이디어는 빌린 것**, 그렇게 나눠 보세요. 유일하게 '스타일'까지 유지한 건 `--tui` 터미널 UI——현재는 프로젝트 공식 웹사이트의「따뜻한 종이·olive-ink/moss/lime」디자인 언어(`BRAND_PRIMARY="#5F6B43"`)를 채택하고, Kimi Code의 상호작용 패러다임(에이전트 다단계 루프·커맨드 팔레트 UX)은 인터페이스 정합성을 위한 기준으로 유지합니다. 크레딧은 [NOTICE](NOTICE). 전체 목록은 아래 [영감과 출처 표기](#영감과-출처-표기).

**Q: 왜 명령 실행 전에 막는데?**
기능이지 버그 아님. 위험 명령은 원래 확인을 받고, YOLO도 하드 레드라인은 못 어김. 귀찮으면 `tuan safe allow <cmd>`로 허용목록에——안전을 끄는 게 아니라.

**Q: `/undo`로 진짜 뭘 되돌리는데?**
원장에 기록된 모든 **쓰기**: 단일 파일, 단일 step, 턴 전체. 내부는 트랜잭션 원장 + diff `reverse_transform` + checkpoint 스냅샷. 만능은 아니지만, "까먹음 = 확실한 손해"를 "아마 건질 수 있음"으로 바꿉니다.

**Q: 내 개인 파일 읽을까 걱정돼.**
권한 정책은 domain allow-list로 도구 범위를 제한, 유출 방지용 egress 제어, 출력의 키는 마스킹.

**Q: 완전 오프라인은?**
`tuan models local`로 탐지, `/offline`으로 Ollama 관리. 인터넷 없어도 굴러갑니다.

**Q: 내 도구/플러그인 만들 수 있어?**
당연. `@plugin` 메타데이터 선언, `activate(kernel)` 안에서 `kernel.provide(...)` / `kernel.require(...)`. 3스텝:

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

## 버전 번호

**왜 `1.0`이 아니라 `0.5.5`인가요?** 정직한 [SemVer](https://semver.org/) 의미론: **`0.x` 버전은 공개 API(CLI 인터페이스, 설정 스키마, 도구 프로토콜, 플러그인 계약)가 아직 동결되지 않았음을 의미**하며 릴리스 간에 변경될 수 있습니다. Tuan-CLI는 이미 폭넓은 기능을 제공합니다 — 안전 게이팅/트랜잭션 롤백, 모델 무관 핫스왑(63개 프로바이더 + 로컬 Ollama), 세 가지 메인 루프, 플러그인 컨테이너 아키텍처, 3계층 메모리, 에코시스템 상호운용(MCP/ACP/Claude Code/Hermes 브리지), 서브에이전트와 Swarm, cron과 백그라운드 작업, Goal 모드와 정밀 권한 — 모두 테스트로 검증되었습니다. 그러나 **버전 번호는 인터페이스 안정성을 반영할 뿐, 기능 완성도를 반영하지 않습니다**: 기능이 완비되었다고 해서 API를 동결해야 하는 것은 아닙니다. `1.0`은 공개 API가 실제로 안정되어 하위 호환을 약속할 수 있을 때를 위해 남겨둡니다. 그때까지는: 파괴적 변경은 `0.x` 내에서 MINOR(마이그레이션 힌트 포함), 호환 기능은 MINOR, 수정은 PATCH를 올립니다([VERSION_POLICY.md](VERSION_POLICY.md) 참조).

| 버전 번호 의미 | 설명 |
|---|---|
| `0.5.5`(현재) | **API 미동결**: `0.x`에서는 파괴적 조정이 가능하며 마이그레이션 힌트와 함께 공지; 하위 호환은 보장하지 않음 |
| `1.0`(예약) | 공개 API가 동결되고 하위 호환이 보장될 때 활성화; 그때부터 파괴적 변경이 MAJOR(`2.0`)를 올림 |

---

## 영감과 출처 표기

칭샤오퇀은 돌에서 튀어나온 게 아닙니다. 설계는 명시적으로 아래 '알려진 에이전트 프로젝트와 프로토콜'에 기대고 있습니다. 숨기지 않고 나열합니다(가능하면 소스 주석에도 원출처를 명시):

| 참고 대상 | 무엇을 빌렸는가 |
|---|---|
| **DeepSeek Harness / Cordis** | 플러그인 컨테이너 + 서비스 레지스트리 + append-only 이벤트 버스 아키텍처（`core/kernel.py`에 주석） |
| **Kimi Code** | 터미널 TUI의 손맛과 색감（[NOTICE](NOTICE) 참조） |
| **Claude Code** | `/` 슬래시 커맨드 체계, 이름 붙은 에이전트（`.claude/agents` 호환）, Goal 모드, DevLoop 등 인터페이스 정합 |
| **ACP（Agent Client Protocol）** | server/client로서 메시지·핸드셰이크 시맨틱 정합, IDE가 칭샤오퇀을 몰 수 있게 |
| **MCP（Model Context Protocol）** | client로서 프로토콜 정합, 도구 생태계 연결 |
| **OpenAI / Anthropic / Google 등 벤더 API** | provider 어댑터를 공식 REST 시맨틱대로 구현, 프로토콜 적응만·내부 구현 복제 안 함 |

> 경계: **코드**는 자체 개발; **프로토콜/인터페이스**는 정합; **아이디어/설계**는 차용과 융합. 구체적 구현 디테일을 참조한 곳은 해당 소스 주석과 [NOTICE](NOTICE)에 명시합니다.

---

## 퀵스타트

```bash
git clone <이 레포> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

tuan setup
# 수동으로도: ~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # 키는 절대 평문으로 안 씀

tuan            # 대화
tuan --print run "안녕? 너를 한 줄로 소개해 봐."
```

---

## 커맨드 면: 97 서브커맨드 + 98 슬래시 커맨드

| 커맨드 | 용도 |
|---|---|
| `tuan` | 대화형 TUI (Kimi Code 스킨) |
| `tuan setup` / `tuan models` | 프로바이더 설정 / 63개 프로바이더 & 1486 모델 목록 |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | 저장된 세션 나열·재개·삭제, CLI에서 바로 재개 가능. 최초 실행 시 설정 마법사 자동 실행(`setup --skip`으로 건너뛰기) |
| `tuan agent` | 이름 붙은 에이전트 (`.claude/agents` 호환, 3계층 발견) |
| `tuan acp` | ACP server 켜서 VSCode / Zed / JetBrains가 컨트롤하게 |
| `tuan cron` | 정기 백그라운드 작업 |
| `tuan doctor` / `tuan bench` | 건강검진 / 벤치 |
| `tuan arch demo` | 5계층 아키텍처 한 방에 검증 |

애용 슬래시 커맨드: `/plan`·`/model`·`/undo`·`/impact`·`/swarm`·`/watch`·`/reach`·`/approvals`·`/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help` — 전체는 TUI에서 `Ctrl-G`.

---

## 세 가지 메인 루프, 같은 안정감

- **ReActLoop**: 생각→행동→확인, 기본 리듬.
- **PlannerExecuteLoop**: 강한 모델이 계획, 싼 모델이 실행（`router.*`로 구획 분리 지원）. 토큰 아끼는 장인.
- **DevLoop**: 쓰고→검증하고→자체 치유. `/verify`가 프로젝트 종류(Python/Node/Rust/Go) 자동 판별, 테스트 커맨드 추론 후 최대 N라운드 수리.

## 안전 모델: 4중 게이트 + 원장식 취소

1. **정적 스코어링** — 모든 셸 커맨드를 `safety_engine.score()`로 `none→critical` 판정, 간접 전개 처리(IFS, `$VAR`, 커맨드 치환, ANSI-C/8진/16진 이스케이프, PowerShell Base64, Unicode NFKC; 재귀 ≤32층).
2. **영향 범위 사전 차단** — 실행**전에** 닿을 범위를 보여줌（`--impact`）。
3. **YOLO 레드라인 바닥** — YOLO는 단계별 확인을 없앨 수 있지만 하드 레드라인（재귀 `rm`, force-push, `chmod -R 000 /`…）은 **절대 자동 실행 불가**.
4. **트랜잭션 원장** — 모든 쓰기 기록, `/undo`는 diff `reverse_transform` + 스냅샷으로 정밀 복원.

규칙은 늘 `deny > ask > allow`. `tuan safe allow <cmd>`로 허용목록을 쓰지, 안전을 꺼서 클릭 수를 줄이지 마세요.

**보안 심층 문서:** [`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)

---

## 아이디어 굴리는 곳

- **메모리** — 3계층(유저/프로젝트/세션) + SQLite FTS5(trigram), 못 쓰면 일반 텍스트로 자동 강등.
- **서브에이전트** — 타입드 위임(general-purpose / explore / plan / coder), 격리 서브에이전트, 병렬 워커, Swarm으로 긴 작업 분할.
- **Cron & 백그라운드** — `tuan cron start --detach`; 헤드리스로도 자율 가동.
- **Hooks** — `PreToolUse`가 `block`하거나 `args`를 수정（`hooks.allow_edit_args`）。
- **관측성** — `/stats`·`/audit`·`/impact`·`/bench`·`/cost`; 비용을 테이블 위에.
- **crypto** — v2 확실: `cryptography` 있으면 AES-GCM(AEAD), 없으면 HMAC-SHA256 스트림 암호, `open()`은 MAC 누락·변조 시 늘 fail-closed.

---

## 개발 & 계약

```bash
python -m pytest tests/ -q        # 2500+ 테스트
python -m mypy tuan_cli       # 타입 게이트
tuan --print run "안녕."            # 스모크
```

- **다국어 문서 규율**: `README_zh-CN.md`가 권위 있는 마스터. 각 언어는 "생생하고, 드리프트 없이" 로컬라이즈, **기계 번역 금지**.
- **규모**: 약 412 `.py` / 약 7.9만 줄 / 41 패키지 / 플러그인 36.
- **버전**: `v0.5.5` (`0.x` 라인 — API는 아직 동결되지 않음); 파괴적 조정은 사전 공지 + 마이그레이션 힌트와 함께, `1.0`은 API 동결을 위해 예약됨.
- **0.5.0 신규 기능**: `/watch`(영상 시청) · `/reach`(멀티플랫폼 읽기) · `/approvals`(Codex 식 3단계 승인), TUI F3 작업 패널, 공식 사이트와 같은 칭나이(青奈) 디자인의 웹 워크벤치.
- **딥다이브**: 9대 엔진 시그니처와 새 도구 워크스루는 `README_zh-CN.md` 부록.

---

## 완전 로컬 오프라인 · 계정 로그인 없음

Tuan-CLI는 **계정 로그인을 제공하지 않습니다**: GitHub / Apple / DeepSeek 연동도, OAuth 콜백도, 로그인 토큰 저장도 없습니다. 이는 의도된 설계입니다 — **직접 설정한 모델 API 외에는 모두 로컬에서 실행됩니다**.

- **로그인 없이 완전히 사용 가능**: 파일 입출력, 명령 실행, 메모리, 스킬, 서브에이전트, 안전 가드 모두 로컬.
- **유일한 "클라우드"는 당신의 모델 API**: 키는 당신 것이며, 해당 엔드포인트 요청에만 쓰이고 제3자를 거치지 않습니다.
- **완전 오프라인으로 쓰려면**: Ollama 또는 llama.cpp 설치 → `tuan models local` 탐지 → `tuan models set ollama <모델>` 연결.

### 모델 API 키 설정

```bash
tuan models set deepseek deepseek-chat   # 프로바이더와 모델 선택
tuan models                              # 대화형 설정 (키는 ~/.tuan/.env 에 저장)
```

키는 `~/.tuan/.env` 에 모입니다(권한 600 권장·커밋 금지). 환경 변수(예: `DEEPSEEK_API_KEY`)도 가능합니다.

## License & 관련

- **License**: MIT（자유 사용·수정·배포, 저작권 표시 유지）
- **필독**: [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)

> "박스깨고 나오자마자 특정 벤더에 묶이고 싶다"는 사람들은 다른 거 고르세요. **내 모델로 돌리고, 통제권을 갖고, 사고 났을 때 되돌릴 수 있는**——열쇠는 여기.
