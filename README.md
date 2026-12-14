# Codyssey B3-2 · AI Git 커밋 & PR 초안 생성기

Git 변경을 읽고 Codyssey CoPA 또는 OpenAI API로 한국어 커밋 메시지와 PR 초안을 생성하는 Python CLI입니다. 터미널에 출력된 초안을 검토한 뒤 필요한 부분을 고치고 Git과 GitHub에 직접 적용하세요.

## Mac에서 바로 데모

Git과 Python 3.9 이상이 있는 Mac 터미널에서 실행하세요. 과제 권장 버전은 Python 3.10 이상입니다. 이미 복제했다면 그 저장소의 `main`을 `git pull --ff-only`로 업데이트하고 `./demo.sh`를 실행하면 됩니다.

```bash
git clone https://github.com/dolphin1404/codyssey-b3-2.git
cd codyssey-b3-2
./demo.sh
```

Finder에서 `demo.command`를 더블클릭하거나 터미널에서 `./demo.sh --step`을 실행하면 Return을 누를 때마다 각 항목을 볼 수 있습니다. 기본 데모는 임시 Git 저장소에서 변경 없음, 키 누락, 커밋과 PR 출력, 토큰 상한 차이, 안전 모드를 보여줍니다. Git 수집과 출력 검증은 실제 CLI로 실행하며, 생성 결과는 고정된 모의 응답으로 재현합니다. 기본 데모는 API 키나 패키지 설치 없이 실행됩니다.

### 교육장에서 CoPA로 라이브 시연

시연할 VS Code 또는 Mac 터미널의 zsh에서 Codyssey CoPA 가상 키를 설정하세요. `read` 명령을 먼저 실행하고 키를 붙여넣은 뒤 Return을 누릅니다. 키는 화면에 표시되지 않습니다. 이어서 같은 터미널에서 라이브 데모를 실행하세요.

```zsh
printf 'Codyssey CoPA 가상 키를 입력하고 Return을 누르세요. '
read -rs AI_API_KEY
printf '\n'
export AI_API_KEY
./demo.sh --live --provider copa --step
unset AI_API_KEY
```

이 명령은 샘플 변경을 `https://copa.codyssey.kr/v1/chat/completions`로 보내고, 안내 화면의 예제 모델 `gpt-5.5`를 최대 세 번 호출합니다. OpenAI 프로젝트 키로 직접 시연할 때는 `./demo.sh --live --provider openai --step`을 실행합니다.

### Python을 찾지 못할 때

`python3 --version`으로 버전을 확인하세요. Homebrew가 있는 Mac에서는 `brew install python@3.12`로 설치하고 아래처럼 실행할 수 있습니다. [Python 공식 macOS 설치 파일](https://www.python.org/downloads/macos/)을 사용했다면 설치 후 터미널을 다시 여세요.

```bash
GITGEN_PYTHON="$(brew --prefix python@3.12)/bin/python3.12" ./demo.sh --step
```

시연 순서와 평가 질문별 답변 예시는 [피평가자 준비 가이드](docs/evaluation-guide.md)에서 확인할 수 있습니다.

## 설치

Git과 Python 3.9 이상이 필요합니다. 가상 환경에 `requests`를 설치합니다.

**macOS / Linux**

```bash
git clone https://github.com/dolphin1404/codyssey-b3-2.git
cd codyssey-b3-2
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

**Windows PowerShell**

```powershell
git clone https://github.com/dolphin1404/codyssey-b3-2.git
cd codyssey-b3-2
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py --help
```

Windows에서 가상 환경을 활성화하지 않은 경우 아래 예시의 `python`을 `.\.venv\Scripts\python.exe`로 바꿔 실행하세요.

## API 키 설정

사용할 제공자에서 발급받은 키를 현재 터미널의 `AI_API_KEY` 환경변수에 넣습니다. `YOUR_KEY`는 발급받은 키로 바꾸세요. CLI의 기본 제공자는 `openai`입니다. Codyssey 가상 키를 사용할 때는 `--provider copa`를 붙이거나 `AI_PROVIDER=copa`를 설정하세요.

| 제공자 | 요청 주소 | 키 종류 | 기본 모델 |
| --- | --- | --- | --- |
| `copa` | `https://copa.codyssey.kr/v1/chat/completions` | Codyssey CoPA 가상 키 | `gpt-5.5` |
| `openai` | `https://api.openai.com/v1/chat/completions` | OpenAI 프로젝트 키 | `gpt-4o-mini` |

```bash
# macOS / Linux
export AI_API_KEY='YOUR_KEY'
```

```powershell
# Windows PowerShell
$env:AI_API_KEY = 'YOUR_KEY'
```

## 사용법

변경 사항이 있는 Git 작업 트리에서 실행합니다. 다른 저장소에 사용하려면 그 저장소로 이동한 뒤 `python /설치경로/codyssey-b3-2/main.py commit`처럼 스크립트 경로를 지정합니다.

```bash
python main.py commit
python main.py commit --provider copa
python main.py pr --base main --why '새 팀원이 의존성을 설치할 수 있도록'
python main.py commit --model gpt-4o-mini --temperature 0.2 --max-tokens 250
python main.py pr --safe-mode --dry-run
```

| 명령·옵션 | 동작 |
| --- | --- |
| `commit` | 스테이징한 diff가 있으면 그 변경을 사용합니다. 스테이징한 diff가 비어 있으면 추적 중인 파일의 작업 트리 변경을 사용합니다. |
| `pr` | 기준과 `HEAD`의 공통 조상부터 현재 커밋까지 비교합니다. 커밋된 차이가 없거나 자동 기준을 찾지 못하면 추적 파일의 작업 트리 변경을 사용합니다. |
| `--base` | PR 비교 기준을 지정합니다. 생략 시 로컬에 있는 `origin/HEAD`, `main`, `origin/main`, `master`, `origin/master`를 순서대로 확인합니다. |
| `--provider` | `copa` 또는 `openai` 요청 주소를 선택합니다. 옵션, `AI_PROVIDER`, `openai` 기본값 순으로 적용됩니다. |
| `--why` | 변경 이유를 전달합니다. PR에서 입력을 생략하면 `Why`에 작성 표시가 들어갑니다. |
| `--dry-run` | 모델·파라미터와 전송량을 확인합니다. API 호출은 0회입니다. |
| `--safe-mode` / `--no-safe-mode` | 안전 모드를 켜거나 끕니다. 기본은 켜짐입니다. |

추적되지 않은 파일은 `git add` 안내와 함께 제외합니다. 비교할 변경이 없으면 안내 후 정상 종료합니다. 오류나 잘림 안내는 표준 에러로, 초안은 표준 출력으로 보냅니다. Git·API 오류의 종료 코드는 `1`, 잘못된 옵션·설정의 종료 코드는 `2`입니다.

## 출력 예시

임시 Git 저장소에서 README 설치 명령을 추가하고, 모의 OpenAI 응답을 연결해 CLI를 실행한 결과입니다. 아래에는 표준 출력의 초안을 담았습니다.

```text
──────── 커밋 메시지 초안 ────────
docs: README에 설치 명령 추가

- README에 pip 설치 명령을 문서화
```

```text
──────── PR 제목 초안 ────────
README에 설치 방법 추가

──────── PR 본문 초안 ────────
## Why
- 새 팀원이 의존성을 설치할 수 있도록

## What
- README에 pip 설치 명령 추가

## How to Test
- README에 설치 명령이 표시되는지 확인
```

## 모델 설정과 실험

OpenAI의 기본 모델은 `gpt-4o-mini`입니다. `temperature`를 낮추면 제목과 형식이 일관되기 쉽고, 높이면 표현의 변동 폭이 커집니다. `max_tokens`는 모델이 생성할 수 있는 출력의 상한입니다. API 요청에는 `max_completion_tokens`로 전달합니다.

| 명령 | `temperature` | `max_tokens` | 선정 근거 |
| --- | ---: | ---: | --- |
| `commit` | 0.2 | 250 | 제목과 최대 두 불릿을 간결하게 작성하도록 설정했습니다. |
| `pr` | 0.4 | 750 | 세 섹션을 작성할 여유를 두고 표현의 변동 폭을 낮게 유지합니다. |

CoPA의 `gpt-5.5`는 `temperature`의 제공자 기본값을 사용합니다. CoPA의 출력 상한 기본값은 커밋 1024, PR 2048이며 시연에서는 같은 diff의 `max_tokens` 상한을 바꿔 비교합니다.

CLI 옵션이 가장 우선이고, 다음으로 `AI_MODEL`, `AI_TEMPERATURE`, `AI_MAX_TOKENS` 환경변수, 로컬 저장소 루트의 `.ai-gitgen.json`, 기본값이 적용됩니다. 설정 파일에는 필요한 필드만 입력하면 됩니다.

```json
{"model": "gpt-4o-mini", "temperature": 0.3, "max_tokens": 300}
```

같은 diff에서 `temperature`를 고정하고 상한을 바꿔 제목, 본문, 잘림 경고를 비교할 수 있습니다. `--dry-run`을 붙이면 전송 설정만 비교합니다.

```bash
python main.py commit --temperature 0.2 --max-tokens 15
python main.py commit --temperature 0.2 --max-tokens 250
```

모의 API로 `15`는 제목만 담긴 `finish_reason=length`, `250`은 불릿까지 있는 `finish_reason=stop`을 반환해 확인했습니다. 첫 실행은 잘림 경고를 출력했고 두 번째는 본문까지 출력했습니다. 이 비교는 요청 옵션 전달과 잘림 처리를 검증합니다. 모델의 실제 샘플링을 비교하려면 같은 diff에서 `--max-tokens 250`을 고정하고 `--temperature 0.0`과 `--temperature 0.8`로 여러 번 실행해 표현과 형식을 비교하세요.

## 처리 흐름과 오류

1. `git_collector`가 Git 상태와 비교 범위에 맞는 diff를 수집합니다. Git 인덱스와 커밋 기록은 그대로 유지됩니다.
2. `safe_mode`가 전송할 diff와 파일 경로, 브랜치 이름, 변경 이유에 마스킹과 제한을 적용합니다.
3. `prompt_builder`가 형식 지시와 JSON 형태의 변경 데이터를 서로 다른 역할의 메시지에 담습니다.
4. `ai_client`가 선택한 제공자의 Chat Completions REST API를 한 번 호출합니다. 연결과 읽기 제한 시간은 각각 10초와 60초입니다.
5. `validator`가 커밋 제목을 72자 이내(50자 권장), PR 제목을 80자 이내로 다듬고 PR의 `Why`, `What`, `How to Test` 섹션과 불릿을 확인합니다. 빠진 내용은 `(확인 필요)`로 남기고 경고합니다. 후처리를 선택해 요청 횟수를 일정하게 유지하며, 의미와 검증 절차는 사람이 확인합니다.

키가 없으면 호출 전에 안내합니다. API의 `400`은 모델·파라미터, `401`은 인증, `403`은 접근 권한, `404`는 모델, `429`는 사용량·한도, `5xx`는 서버 오류를 확인할 수 있게 표시합니다. 네트워크 오류, 타임아웃, 응답 형식 오류, 빈 초안과 토큰 상한 도달도 각각 안내합니다.

## 민감정보와 비용

- 안전 모드는 `.env` 계열, 개인 키, 알려진 자격 증명 경로, 잠금 파일과 바이너리 diff를 제외합니다. API 키, 토큰, 비밀번호 대입문, 이메일, 전화번호처럼 알려진 패턴을 마스킹합니다.
- Git이 반환한 순서로 최대 파일 10개, 전체 200줄, 파일당 60줄, diff UTF-8 24 KiB까지 보냅니다. 마스킹, 제외, 생략 건수는 표준 에러에서 확인할 수 있습니다.
- 정규식의 탐지 범위는 알려진 패턴에 한정됩니다. 사내 코드와 개인정보가 포함된 변경은 조직의 공유 기준에 따라 검토하세요. `--no-safe-mode`로 실제 생성하면 수집한 diff와 메타데이터가 그대로 선택한 제공자에 전달됩니다.
- 초안 생성 한 번에는 최대 한 번의 API 호출이 발생합니다. 입력과 출력 토큰이 과금에 영향을 주므로 큰 diff에는 기본 안전 모드를 사용하고, 호출 전 `--dry-run`으로 범위와 설정을 확인하세요.

## 검증

```bash
python -m unittest discover -s tests -v
```

테스트는 임시 Git 저장소와 모의 HTTP 응답을 사용합니다. API 키 없이 Git 비교 범위, 초안 출력, 옵션 전달, 예외 처리와 민감정보 마스킹을 확인할 수 있습니다.
