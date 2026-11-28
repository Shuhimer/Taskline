# Taskline

Taskline은 프로젝트별 태스크 트리, 칸반 보드, WBS를 제공하는 팀 작업 관리 앱입니다. React 프런트엔드, Python FastAPI 백엔드, PostgreSQL을 사용합니다.

## 실행

Docker와 Docker Compose가 설치된 환경에서 실행합니다. 개발 테스트는 [컨테이너 없이 로컬에서 실행하기](docs/user-guide.md#컨테이너-없이-로컬에서-실행하기)를 참고하세요.

```sh
docker compose up --build -d
```

[http://localhost:8080](http://localhost:8080)에서 팀 계정을 만듭니다. 아래 절차로 전체 관리자를 지정하면 프로젝트를 만들 수 있습니다. [API 문서](http://localhost:8080/api/docs)에서 엔드포인트를 확인할 수 있습니다. PostgreSQL 데이터와 첨부파일은 Compose 볼륨에 저장됩니다.

서비스 포트나 팀 가입 코드를 설정하려면 `.env.example`을 `.env`로 복사해 값을 수정하세요. 홈에는 공개 접수 프로젝트와 자신이 배정된 프로젝트가 표시됩니다. 팀이 공유하는 서버에서는 HTTPS를 구성하고 `SIGNUP_CODE`, `COOKIE_SECURE=true`, `POSTGRES_PASSWORD`를 설정하세요. 기본 바인딩은 `127.0.0.1`입니다.

## 첫 관리자 설정

서버 운영자가 가입을 마친 신뢰할 수 있는 계정의 이메일을 확인한 뒤 한 번 실행합니다.

```sh
docker compose exec api python grant_admin.py admin@example.com
```

컨테이너 없이 실행할 때는 API와 같은 PostgreSQL 환경 변수로 저장소 루트에서 `.venv/bin/python backend/grant_admin.py admin@example.com`을 사용합니다. 해당 계정으로 화면을 새로고침하고 홈의 **생성 권한 관리**에서 다른 계정에 생성 권한을 부여합니다. 새 프로젝트의 기본값은 **승인 멤버 전용**입니다.

기존 DB를 업그레이드하면 프로젝트는 멤버 전용으로 전환됩니다. 기존 담당자, 댓글 작성자, 첨부 업로더를 해당 프로젝트 개발자로 이관합니다. 기존 소유자 정보가 없으므로 전체 관리자가 **프로젝트 설정**에서 프로젝트별 관리자를 배정하고 필요에 따라 공개 접수를 켭니다.

## 사용 방식

[Taskline 사용자 가이드](docs/user-guide.md)에서 첫 프로젝트 만들기부터 샘플 실습까지 확인할 수 있습니다.

- **홈**에서 프로젝트를 생성하거나 선택합니다. 프로젝트를 열면 **간트 차트 (WBS)**가 표시됩니다. 왼쪽 **대시보드**에서 접근 가능한 프로젝트의 현황을 확인합니다. **전체 태스크**에는 상위·최하위 태스크가 모두 표시되며, 검색과 상태 필터를 사용할 수 있습니다.
- **칸반 보드**에는 할 일과 진행 중인 최하위 태스크만 카드로 표시합니다. 오른쪽 **완료**, **반려** 영역에 카드를 끌어 놓아 상태를 바꾸거나, 영역을 눌러 해당 상태의 최하위 태스크를 조회할 수 있습니다.
- 프로젝트 관리자와 개발자는 미배정 작업을 가져오거나 바로 반려할 수 있습니다. 가져온 작업은 진행 중으로 전환되며 담당자는 한 명입니다. 담당자는 완료 처리하거나 반납할 수 있으며, 칸반에서 끌어 놓거나 상세 화면에서 반려할 수 있습니다.
- **태스크 트리**에서 계층을 관리합니다. **WBS**는 프로젝트 전체 또는 선택한 상위 태스크의 진행률을 집계합니다. 반려된 최하위 태스크는 집계에서 제외하며, 집계 대상이 모두 완료되면 상위 태스크도 자동으로 완료됩니다. 집계 대상이 전부 반려된 상위 태스크는 반려로 표시됩니다.
- **작업 현황**에서 계정별 진행 중인 작업을 확인합니다. 프로젝트에 접근 가능한 사용자는 태스크 상세에서 댓글을 남기고 첨부파일을 올리거나 내려받을 수 있습니다. 첨부파일 크기는 개당 최대 10MiB입니다.

## 태스크 가져오기

화면의 **새 태스크**에서 직접 입력하거나 **가져오기**에서 CSV 또는 JSON 파일을 선택합니다. 파일당 최대 500개를 가져올 수 있습니다. CSV는 UTF-8을 사용하세요.

```csv
title,depth,description,priority,planned_start,due_date
사용자 계정,0,계정 관련 작업,normal,2026-12-01,2026-12-10
로그인 화면,1,이메일 로그인 UI 구현,high,2026-12-01,2026-12-04
로그아웃,1,로그아웃 기능 구현,normal,2026-12-07,2026-12-10
```

제목(`title`)만 필수입니다. `depth`는 최상위가 0이며, 하위 행은 상위 행 다음에 한 단계 깊게 배치합니다. 생략하면 최상위로 등록합니다. 날짜(`planned_start`, `due_date`)는 `2026-12-01`처럼 YYYY-MM-DD로 입력합니다. CSV에서 두 날짜를 모두 비우면 등록일을 사용합니다. **CSV 예제 다운로드**는 빈 프로젝트에서는 시작일과 마감일이 채워진 상·하위 태스크 3건을, 기존 프로젝트에서는 트리 순서대로 최대 5건의 제목·계층·설명·우선순위·계획 일정을 담습니다. 다시 가져오면 새 할 일로 등록됩니다. 한 파일에 최대 500건을 등록할 수 있습니다.

## 외부 도구에서 API로 등록하기

Taskline 왼쪽 아래의 **API 토큰**에서 토큰을 발급하고, 외부 도구의 서버나 자동화에서 `Authorization: Bearer <토큰>` 헤더를 사용합니다. 토큰은 발급한 사용자의 현재 프로젝트·태스크 권한으로 요청을 실행합니다. 로컬 주소는 다른 컴퓨터의 외부 서비스에서 직접 접근할 수 없으므로, 원격 연동에는 외부 서비스가 접근할 수 있는 Taskline 배포 주소가 필요합니다.

| 메서드와 경로 | 기능 |
| --- | --- |
| `GET /api/projects` | 프로젝트 목록과 ID 조회 |
| `PUT /api/admin/project-creation` | 전체 관리자가 계정 이메일과 allowed 값으로 전역 생성 권한 변경 |
| `PUT /api/projects/{project_id}/access` | 프로젝트 관리자가 public_intake 값으로 공개 접수 변경 |
| `POST /api/projects/{project_id}/members` | email과 role(admin 또는 developer)로 배정 또는 역할 변경 |
| `DELETE /api/projects/{project_id}/members/{member_id}` | 프로젝트 멤버 해제 |
| `PUT /api/projects/{project_id}/tasks/{task_id}/schedule` | planned_start와 due_date를 함께 저장. null이면 해당 계획 날짜를 해제 |
| `POST /api/projects` | 프로젝트 생성 |
| `GET /api/projects/{project_id}` | 미종료 태스크와 프로젝트 전체 진행률 조회. 완료·반려 포함은 `?include_closed=true` |
| `POST /api/projects/{project_id}/tasks` | 태스크 한 건 등록. `parent_id`로 기존 상위 태스크를 선택할 수 있습니다. |
| `POST /api/projects/{project_id}/tasks/import` | `tasks` JSON 배열 일괄 등록. 파일 가져오기와 같은 형식입니다. |
| `PATCH /api/projects/{project_id}/tasks/{task_id}` | `action`에 `claim`, `complete`, `release`, `reject`, `reopen`를 지정합니다. 칸반과 같은 상태 변경 규칙을 적용합니다. |

```bash
TASKLINE_URL=http://localhost:8080
read -rsp "Taskline API 토큰: " TASKLINE_API_TOKEN
printf '\n'

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  "$TASKLINE_URL/api/projects"

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title":"로그인 화면","description":"이메일 로그인 UI 구현"}' \
  "$TASKLINE_URL/api/projects/1/tasks"
```

예제의 프로젝트 ID `1`은 조회한 프로젝트 ID로 바꿉니다. 토큰은 도구의 서버에서 보관하고 브라우저에 배포하는 코드에는 넣지 않습니다.

## 외부 에이전트 MCP 연결

외부 MCP 클라이언트는 Taskline의 `POST /api/mcp` Streamable HTTP 엔드포인트에 위와 같은 개인 Bearer 토큰으로 연결합니다. 서버는 상태를 유지하지 않으며, 도구는 토큰을 발급한 사용자의 현재 권한으로 실행됩니다. 클라이언트가 접근할 수 있는 배포 주소를 사용하세요. REST API 계약은 `/api/openapi.json`, 대화형 문서는 `/api/docs`에서 확인할 수 있습니다.

예를 들어 Codex를 실행하는 환경에서 토큰을 비밀로 입력하고 환경 변수로 내보냅니다.

```bash
read -rsp "Taskline API 토큰: " TASKLINE_API_TOKEN
printf '\n'
export TASKLINE_API_TOKEN
```

Codex의 `config.toml`에 다음을 추가하고 주소를 실제 배포 주소로 바꿉니다.

```toml
[mcp_servers.taskline]
url = "https://taskline.example.com/api/mcp"
bearer_token_env_var = "TASKLINE_API_TOKEN"
```

왼쪽 메뉴 **API 토큰 → 외부 에이전트 연결 가이드**에서 현재 주소에 맞춘 설정을 복사할 수 있습니다. Codex 외의 클라이언트에서는 전송 방식으로 Streamable HTTP를 선택하고 서버 URL과 Bearer 헤더를 등록하세요. 원격 연결에는 HTTPS 주소를 사용하세요. 연결 확인은 읽기 전용 도구 `projects`로 합니다. 빈 목록도 정상 응답입니다. HTTP 401이면 토큰의 만료·재발급 여부와 환경 변수 전달 여부를 확인하세요.

연결 후 클라이언트가 도구 목록과 입력 스키마를 조회합니다. 예를 들어 `project_workspace`에 `{"project_id": 1}`을 전달해 프로젝트를 조회하고, `create_task`에 `{"project_id": 1, "body": {"title": "로그인 화면"}}`을 전달해 태스크를 만들 수 있습니다. ID는 실제 조회 결과를 사용합니다. 도구의 경로·쿼리 인수는 최상위에, JSON 요청 본문은 `body`에 넣습니다. 토큰 발급·폐기, 로그인·로그아웃 등 자격증명과 세션 도구 및 바이너리 첨부파일 전송은 MCP에서 제공하지 않습니다. 첨부파일은 인증된 REST API를 사용하세요.

토큰을 설정 파일, 소스 코드, 채팅 또는 로그에 넣지 말고 비밀 저장소에서 관리하세요. 토큰을 재발급하거나 폐기하면 이전 토큰은 즉시 무효화됩니다.

## WBS와 태스크 관계 API

연간 캘린더의 기본 범위는 올해입니다. 시작·종료 연도로 다년 일정을 조회할 수 있습니다. 상위 변경과 연관 연결은 프로젝트 관리자와 개발자가 수행합니다. 다음 경로는 `/api/projects/{project_id}/tasks/{task_id}` 아래에 있습니다.

| 요청 | 동작 |
| --- | --- |
| `PUT /parent` | `{"parent_id":123}`으로 하위 트리 전체 이동. null은 최상위 |
| `PUT /related/{other_id}` | 같은 프로젝트의 두 태스크를 양방향 연결 |
| `DELETE /related/{other_id}` | 어느 쪽에서나 연결 해제 |

프로젝트 조회 응답의 각 태스크에 `parent_id`와 `related_ids`가 포함됩니다.

## 공통 LLM과 외부 에이전트

`.env` 또는 API 프로세스 환경에 OpenAI 호환 설정을 지정하고 API를 재시작합니다. `OPENAI_BASE_URL`은 API 루트(예: https://provider.example.com/v1), `OPENAI_MODEL`은 공급자의 모델 ID, `OPENAI_API_KEY`는 서버 전용 키입니다. 키가 필요 없는 사내 모델은 키를 비워둘 수 있습니다. 모델은 Chat Completions의 function calling을 지원해야 합니다. 모델 ID를 비워 두면 AI만 비활성화됩니다. 질문, 대화 이력, 조회한 업무 데이터가 설정한 공급자로 전송됩니다.

`GET /api/agent/status`에서 활성 여부와 모델명을 확인합니다. 웹 세션 또는 개인 Bearer 토큰으로 `POST /api/agent/chat`을 호출합니다.

```json
{"project_id": 1, "message": "진행 중인 작업과 마감 일정을 요약해 줘", "apply_changes": false}
```

오른쪽 대화 패널은 프로젝트 화면과 함께 열립니다. 모델은 `ask_user` 도구로 필요한 정보를 질문할 수 있습니다. 응답의 `question`에는 질문과 선택지가, `tools`에는 실행된 도구명과 HTTP 상태가 담깁니다. API 클라이언트는 원래 요청과 질문을 `history`에 포함하고 다음 `message`에 답변을 보내 대화를 이어갑니다.

응답은 `message`, `proposals`(method, path, body), `receipts`(실행한 변경과 HTTP 결과)를 제공합니다. 프로젝트 ID를 생략하면 홈 범위입니다. 후속 대화는 `history`에 user/assistant 메시지를 전달합니다. 기본 모드는 변경을 제안합니다. 외부 에이전트가 `apply_changes: true`를 명시하면 현재 사용자의 권한으로 업무 API 변경을 직접 실행합니다. 동일 요청 내 중복 도구 호출은 재사용합니다. 별도의 채팅 요청은 새로운 실행이므로 POST 결과를 확인한 뒤 재시도하세요.

에이전트는 OpenAPI에서 프로젝트, 권한, 멤버, 작업, 일정, 관계, 댓글, 첨부 도구의 입력 계약을 읽습니다. 파일 전송, 토큰 발급·폐기, 로그아웃은 클라이언트로 넘겨 파일과 자격증명을 모델 응답에서 분리합니다. 가입·로그인은 기존 인증 API를 사용합니다. 외부 에이전트가 도구를 직접 구성할 때는 `/api/openapi.json`과 기존 REST API를 그대로 사용할 수 있습니다.

## 개발 하네스

개발 작업 배정과 검증 기준은 [AGENTS.md](AGENTS.md)를 따릅니다. Codex의 기본 모델과 병렬 실행 한도는 [.codex/config.toml](.codex/config.toml), 역할별 모델과 지시는 [.codex/agents](.codex/agents)에 있습니다. Prism의 [개발 하네스](https://github.com/Shuhimer/prism/tree/ff97b4f/.codex)를 기준으로 구성했습니다.

Python 의존성과 프런트엔드 패키지를 설치한 후 저장소 루트에서 `./scripts/check`를 실행하세요. 같은 명령을 GitHub Actions가 `main` 대상 PR과 `main` 푸시에서 실행합니다.
