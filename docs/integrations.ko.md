# 외부 에이전트 연동 가이드

[English](integrations.md) | [日本語](integrations.ja.md)

Taskline 웹에서 **계정 메뉴 → API 토큰 → 외부 에이전트 연결 가이드**를 열면 현재 서비스에 맞는 주소와 Codex 설정을 복사할 수 있습니다. 화면은 브라우저 주소의 프로토콜·호스트·포트(`window.location.origin`)를 사용합니다. 예를 들어 `https://tasks.example.org:8443/projects/7`에서 열면 MCP 주소는 `https://tasks.example.org:8443/api/mcp`입니다. 외부 에이전트가 접근할 수 있는 공개 또는 사내 도메인으로 화면을 여세요.

| 용도 | 현재 서비스 주소에 붙일 경로 |
| --- | --- |
| REST API | `/api` |
| Swagger UI / OpenAPI 스키마 | `/api/docs` / `/api/openapi.json` |
| MCP (Streamable HTTP) | `/api/mcp` |

REST와 MCP 클라이언트는 `Accept-Language` 헤더에 `en`, `ko`, `ja` 중 하나를 지정해 메시지 언어를 선택할 수 있습니다. 기본값은 영어입니다. 내장 AI 에이전트는 사용자가 다른 언어를 요청하지 않으면 선택한 언어로 답합니다.

## 외부 도구에서 API로 등록하기

Taskline 왼쪽 아래 **계정 메뉴 → API 토큰**에서 토큰을 발급하고, 외부 도구의 서버나 자동화에서 `Authorization: Bearer <토큰>` 헤더를 사용합니다. 토큰은 발급한 사용자의 현재 프로젝트·태스크 권한으로 요청을 실행합니다. 로컬 주소는 다른 컴퓨터의 외부 서비스에서 직접 접근할 수 없으므로, 원격 연동에는 외부 서비스가 접근할 수 있는 Taskline 배포 주소가 필요합니다.

| 메서드와 경로 | 기능 |
| --- | --- |
| `GET /api/projects` | 프로젝트 목록과 ID 조회 |
| `GET /api/projects?include_metrics=true` | 프로젝트별 진행률과 지연 건수를 포함합니다. `parent_ids`에는 조회 가능한 직속 상위 프로젝트만 표시합니다. |
| `PUT /api/admin/project-creation` | 전체 관리자가 계정 이메일과 allowed 값으로 전역 생성 권한 변경 |
| `PUT /api/projects/{project_id}/access` | 프로젝트 관리자가 public_intake 값으로 공개 접수 변경 |
| `POST /api/projects/{project_id}/members` | email과 role(admin 또는 developer)로 배정 또는 역할 변경 |
| `DELETE /api/projects/{project_id}/members/{member_id}` | 프로젝트 멤버 해제 |
| `PUT /api/projects/{project_id}/tasks/{task_id}/schedule` | 생략한 날짜는 유지됩니다. `planned_start`나 `due_date`에 `null`을 보내면 해당 날짜를 지웁니다. |
| `POST /api/projects` | 프로젝트 생성 |
| `GET /api/projects/{project_id}` | 미종료 태스크와 프로젝트 전체 진행률 조회. 완료·반려 포함은 `?include_closed=true` |
| `POST /api/projects/{project_id}/tasks` | 태스크 한 건 등록. `parent_id`로 기존 상위 태스크를 선택할 수 있습니다. |
| `POST /api/projects/{project_id}/tasks/import` | `tasks` JSON 배열 일괄 등록. 파일 가져오기와 같은 형식입니다. |
| `PATCH /api/projects/{project_id}/tasks/{task_id}` | `action`에 `claim`, `complete`, `release`, `reject`, `reopen`를 지정합니다. 칸반과 같은 상태 변경 규칙을 적용합니다. |

```bash
TASKLINE_URL=https://taskline.example.com   # 실제 서비스 주소로 변경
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

왼쪽 아래 **계정 메뉴 → API 토큰 → 외부 에이전트 연결 가이드**에서 현재 주소에 맞춘 설정을 복사할 수 있습니다. Codex 외의 클라이언트에서는 전송 방식으로 Streamable HTTP를 선택하고 서버 URL과 Bearer 헤더를 등록하세요. 원격 연결에는 HTTPS 주소를 사용하세요. 연결 확인은 읽기 전용 도구 `projects`로 합니다. 빈 목록도 정상 응답입니다. HTTP 401이면 토큰의 만료·재발급 여부와 환경 변수 전달 여부를 확인하세요.

연결 후 클라이언트가 도구 목록과 입력 스키마를 조회합니다. 경로·쿼리 인수는 최상위에, JSON 요청 본문은 `body`에 넣습니다. ID는 실제 조회 결과를 사용하고 오류를 확인하세요. 변경 도구는 토큰 소유자의 현재 권한으로 즉시 실행됩니다.

일반적인 작업 순서는 다음과 같습니다.

1. `projects`로 접근 가능한 프로젝트와 유효 역할을 확인합니다. `project_capabilities`에 `{"project_id": 1}`과 필요한 경우 `"task_id": 42`를 전달해 현재 프로젝트·태스크 권한을 확인합니다. 결과는 참고용이며 변경 시 권한과 태스크 상태를 다시 검사합니다.
2. `search_tasks`에 `{"project_id": 1, "q": "로그인", "limit": 25, "offset": 0}`처럼 전달해 찾습니다. `q`는 제목을 검색하며 태스크 ID, 상태, 담당자, 태그, 상위 태스크, `root_only`, 마감일 범위와 `include_closed`도 지정할 수 있습니다. 기본적으로 미종료 태스크를 조회하며 상태를 명시해 종료된 태스크도 조회할 수 있습니다. 페이지 기본 크기는 25, 최대는 100이며 다음 페이지는 `offset`과 `has_more`를 사용합니다. `get_task_detail`에 `{"project_id": 1, "task_id": 42}`를 전달해 특정 태스크를 확인합니다. MCP의 `project_workspace`는 한 페이지에 25건을 반환하므로 `offset`과 `task_count`를 이용해 이어서 조회합니다.
3. `create_task`에 `{"project_id": 1, "body": {"title": "로그인 화면"}}`을 전달해 만듭니다. 다른 프로젝트 설정을 덮어쓰지 않으려면 `update_project_fields`에 `{"project_id": 1, "body": {"description": "수정한 설명"}}`을 전달합니다. PATCH는 지원 필드(`name`, `description`, `public_intake`) 중 null이 아닌 값을 하나 이상 요구하며 생략한 필드는 유지합니다. 빈 설명은 설명을 지웁니다. 기존 MCP 이름 `project_settings`도 같은 부분 변경을 수행하며, REST `PUT /api/projects/{project_id}/settings`는 전체 교체 방식입니다. `schedule_task`에서 생략한 날짜는 유지됩니다. `planned_start`나 `due_date`에 `null`을 보내면 해당 날짜를 지웁니다. `change_task`는 임의 필드가 아닌 상태 변경 `action`을 받습니다.

`schedule_task`에서 동시 수정을 감지하려면 `has_base: true`와 마지막으로 조회한 `base_planned_start`, `base_due_date`를 함께 보냅니다. 위키 작성자는 본인 초안의 `edit_version`을, 프로젝트 관리자는 전체 초안의 버전을 확인할 수 있습니다. `page_id`를 생략하면 목록을 조회하며 다음 페이지는 `next` 값을 `before`로 전달합니다. 메타데이터만 반환합니다. 409 응답을 받으면 최신 초안을 검토한 뒤 다시 승인을 요청하세요.
4. 이동 전 `transfer_destinations`와 필요한 경우 `preview_task_transfer`에 `{"project_id": 1, "destination_project_id": 2, "task_ids": [42]}`를 전달해 영향을 확인합니다. 미리보기에는 이동 태스크, 연관 관계, 댓글, 첨부파일, 이력과 태그 정보가 포함됩니다. `preview_owner_transfer`에 `project_id`와 `user_id`를 전달해 소유권 이전도 미리 볼 수 있습니다. 실제 이동 시 권한과 상태를 다시 검사합니다. 가져오기는 1~500건, 이동은 선택 ID 1~5,000개까지입니다. 프로젝트·태스크 이름은 최대 120자, 설명과 댓글은 각각 최대 2,000자입니다.

MCP는 자격증명·세션 조작과 바이너리 첨부파일 전송을 제공하지 않습니다. 원본 업로드·다운로드에는 인증된 REST를 사용하세요. 첨부파일은 비어 있지 않아야 하며 파일당 최대 10 MiB입니다. 아래의 REST 이미지 미리보기도 선택적으로 사용할 수 있습니다.

토큰을 설정 파일, 소스 코드, 채팅 또는 로그에 넣지 말고 비밀 저장소에서 관리하세요. 토큰을 재발급하거나 폐기하면 이전 토큰은 즉시 무효화됩니다.

## 분류용 그룹

프로젝트 관리자와 개발자는 `POST /api/projects/{project_id}/tasks`에 `{"title":"인증","task_kind":"group"}`을 보내 그룹을 만듭니다. MCP에서는 `create_task`에 같은 본문을 전달합니다. 반환된 ID를 하위 업무의 `parent_id`에 넣으세요. 그룹은 일정과 우선순위를 생략합니다. 공개 접수 사용자는 일반 태스크만 만들 수 있습니다.

CSV 내보내기와 JSON 가져오기는 각 행에 `task_kind`를 사용합니다. 생략하면 일반 태스크인 `task`가 기본값입니다. 그룹과 하위 업무를 함께 만들려면 `POST /api/projects/{project_id}/tasks/import` 또는 `import_tasks`에 다음 본문을 전달합니다.

```json
{"tasks":[{"title":"인증","task_kind":"group","depth":0},{"title":"SSO 연동","task_kind":"task","depth":1}]}
```

태스크 목록 API 또는 `search_tasks`에 `task_kind=group`이나 `task_kind=task`를 지정해 유형별로 검색할 수 있습니다. 검색과 상세 조회 결과에서 수행 가능한 최하위 업무는 `is_actionable`로 구분하고 권한과 상태를 별도로 확인합니다. 빈 그룹은 `is_leaf=true`, `progress=null`일 수 있습니다. 그룹에는 마감일이 없고 업무 건수에도 포함되지 않습니다. 진행률은 하위 업무를 기준으로 계산합니다.

유형 변경은 프로젝트 관리자만 가능합니다. 먼저 `GET /api/projects/{project_id}/tasks/{task_id}` 또는 `get_task_detail`로 조회하세요. `PUT /api/projects/{project_id}/tasks/{task_id}/kind`의 본문에 변경할 `task_kind`, 현재 유형인 `base_kind`, 현재 `kind_version`을 담은 `base_version`을 전달합니다. 그룹으로 전환하면 일정이 지워지고 우선순위가 초기화됩니다. HTTP 409 응답 시 현재 상태와 전환 조건을 다시 확인하세요. 내장 도우미는 자동 모드에서도 승인을 요청합니다. MCP에서는 쓰기 토큰으로 `set_task_kind`를 호출하며 사용자 확인 후에만 `confirm: true`를 지정합니다. 아래 ID와 버전은 실제 조회 값으로 바꾸세요.

```json
{"project_id":1,"task_id":42,"body":{"task_kind":"group","base_kind":"task","base_version":3},"confirm":true}
```

## 프로젝트 계층

양쪽 프로젝트의 직접 관리자가 관리자 전용 문서 등 접근 권한 상속을 확인한 뒤 연결할 수 있습니다. 상위 프로젝트를 `project_id`로 지정합니다. 데이터는 이동하지 않습니다. MCP 연결 및 해제에는 `confirm: true`가 필요합니다. 계층에는 볼 수 있는 활성 프로젝트만 포함합니다. 통합 집계는 최하위 태스크를 중복 없이 계산하며 진행률에서 반려를 제외합니다.

| MCP | REST |
|---|---|
| `project_hierarchy` | `GET /api/projects/{project_id}/hierarchy` |
| `parent_projects` | `GET /api/projects/{project_id}/parents` |
| `child_projects` | `GET /api/projects/{project_id}/children` |
| `inherited_permissions` | `GET /api/projects/{project_id}/inherited-permissions` |
| `project_rollup` | `GET /api/projects/{project_id}/rollup` |
| `link_project` | `PUT /api/projects/{project_id}/children/{child_id}` |
| `unlink_project` | `DELETE /api/projects/{project_id}/children/{child_id}` |

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"link_project","arguments":{"project_id":1,"child_id":2,"confirm":true}}}
```

## 프로젝트 간 태스크 이동

`POST /api/projects/{project_id}/tasks/transfer`에 `{"destination_project_id": 2, "task_ids": [10, 11]}`을 전달합니다. ID는 실제 출발 태스크와 대상 프로젝트로 바꾸세요. 응답에는 `moved_count`가 포함됩니다. 호출자는 두 프로젝트 모두에서 편집 권한이 필요합니다. 선택한 태스크와 하위 작업의 식별자와 이력은 유지되고 태그는 이름을 기준으로 이동합니다. 진행 중인 태스크의 담당자가 대상 멤버가 아니면 담당자가 해제되고 대기열로 돌아갑니다. 이동 대상 밖의 태스크와 연결된 연관 관계는 제거됩니다.

근무표의 여러 셀은 `POST /api/projects/{project_id}/roster/toggle/batch`에 `{"user_ids":[7,8],"start":"2026-12-01","end":"2026-12-03"}`처럼 요청하면 한 트랜잭션에서 각각 한 번씩 전환됩니다. 멤버 한 명의 한 달 전체를 비활성으로 만들려면 `DELETE /api/projects/{project_id}/roster/members/{member_id}/month?month=2026-12-01`을 사용하세요.

인증된 이미지 미리보기는 `GET /api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview`를 사용합니다. 디코딩한 크기가 2천만 픽셀 이하인 PNG, JPEG, GIF, WebP 이미지를 PNG로 다시 인코딩하며 애니메이션은 첫 프레임을 사용합니다. 기존 다운로드 경로에서 원본을 받을 수 있습니다.

## API와 에이전트의 문서 접근

외부 문서 도구를 사용하려면 전역 문서 기능과 공유 저장소 및 워커를 구성하고 프로젝트에서도 문서를 활성화하세요.

외부 MCP의 문서 접근을 허용하려면 전체 관리자가 **홈 → 전역 권한 관리**에서 기능을 켜고, 프로젝트 관리자가 대상 프로젝트마다 **프로젝트 설정 → 기능관리**에서 접근을 허용합니다. 두 설정은 기본적으로 꺼져 있습니다. 변경 사항은 PostgreSQL에 저장되며 API를 재시작할 필요 없이 다음 호출부터 적용됩니다. 도구 목록에 표시되더라도 호출마다 대상 프로젝트 설정, 토큰 범위와 소유자의 열람 권한을 확인합니다. 연결 확인 예제와 HTTP 헤더는 [영문 통합 가이드](integrations.md#check-document-tools)를 참고하세요.

문서는 먼저 프로젝트 접근 권한의 범위를 따릅니다. `access_level`은 `everyone`(프로젝트 접근 가능 사용자), `developer`(프로젝트 개발자와 관리자, 기본값), `admin`(프로젝트 관리자)입니다. 수준은 현재 프로젝트 멤버인 문서 작성자 또는 유효 프로젝트 관리자가 지정하거나 변경할 수 있습니다. `everyone`으로 설정해도 비공개 프로젝트가 공개되지는 않습니다. 공개 접수 게스트는 전체 수준 문서의 현재 버전만 볼 수 있으며, 새 버전을 올려도 수준은 유지되고 보관하면 문서가 숨겨집니다. 개발자 수준 문서의 기존 명시적 게스트 공유는 선택한 현재 파일 버전으로 한정되며 교체나 보관 시 숨겨집니다.

프로젝트 관리자만 `everyone`을 지정하거나 해당 공개 범위의 문서를 새 버전으로 교체할 수 있습니다. 관리자가 아닌 작성자는 멤버 자격을 유지하는 동안 범위를 좁힐 수만 있습니다. `create_markdown_document`로 생성한 문서는 관리자의 경우 `admin`, 개발자의 경우 `developer`로 시작합니다.

문서 검색, 인용, 위키 원본과 에이전트 접근은 호출자의 프로젝트와 문서 권한을 따라야 합니다. AI가 생성한 프로젝트 개요의 편집·게시에는 프로젝트 관리자 권한이 필요합니다. 내장 AI의 문서 접근과 외부 MCP의 문서 접근은 별개로 설정합니다. [설치 안내](install.ko.md)를 참고하고, 저장된 링크나 근거를 사용할 때 현재 권한과 버전을 다시 확인하세요.

프로젝트 문서가 활성화되고 배포 환경에 `TASKLINE_DOCUMENT_MODEL_ENABLED=true`와 `OPENAI_MODEL`이 설정되면 워커가 기존 문서를 포함해 색인된 현재 버전의 공개 수준을 자동 추천합니다. 추천은 접근 수준을 변경하지 않으며 현재 프로젝트 멤버인 작성자 또는 유효 관리자가 변경을 적용할 수 있습니다. 게스트는 접근 가능한 현재 본문을 검색할 수 있지만 AI가 생성한 프로젝트 개요는 멤버 전용입니다.

### 읽기 권한 확인

읽기 전용 토큰으로 `tools/list`와 `allowed_tools`를 확인하세요. 같은 헤더로 다음 요청을 보낸 뒤 표에 따라 도구 이름과 인수를 바꾸세요. ID와 버전은 `projects`, 문서 검색 결과, 게시된 페이지 목록에서 가져오세요. 프로젝트 개요는 `page_id`에 프로젝트 ID를 넣습니다.

```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"project_capabilities","arguments":{"project_id":1}}}
```

| MCP | `arguments` |
| --- | --- |
| `monthly_roster` | `{"project_id":1,"month":"2026-12-01"}` |
| `project_report` | `{"project_id":1}` |
| `recent_documents` | `{"project_id":1,"limit":3}` |
| `search_documents` | `{"project_id":1,"q":"login"}` |
| `read_document_passages` | `{"project_id":1,"document_id":8,"revision":2,"limit":5}` |
| `list_published_wiki_pages` | `{"project_id":1}` |
| `read_wiki_page` | `{"project_id":1,"page_id":7}` |
| `read_project_wiki` | `{"project_id":1,"page_id":1}` |
| `list_project_documents` | `{"project_id":1,"status":"pending","limit":10,"offset":0}` |
| `document_metadata` | `{"project_id":1,"document_id":8}` |
| `list_task_documents` | `{"project_id":1,"task_id":42}` |
| `search_knowledge` | `{"project_id":1,"q":"login","offset":0,"limit":5}` |
| `compare_document_versions` | `{"project_id":1,"document_id":8,"from_revision":1,"to_revision":2}` |
| `document_impact` | `{"project_id":1,"document_id":8}` |
| `knowledge_relations` | `{"project_id":1,"kind":"wiki","id":7}` |
| `overview_status` | `{"project_id":1}` |

`project.view_roster`를 먼저 확인하세요. MCP와 내장 도우미의 기본값은 `effective=true`입니다. 관리 대상 멤버별 `working_days`에는 월요일부터 금요일까지의 기본 근무일에 개별 설정을 반영한 날짜가 일 단위 숫자로 나옵니다. 개별 설정만 보려면 `"effective":false`를 지정하세요. REST `GET /api/projects/{project_id}/roster`는 기존대로 기본 응답에 개별 설정만 포함합니다.

`project.view_documents`와 각 문서 및 게시 페이지의 공개 범위를 확인하세요. 외부 MCP의 문서 및 위키 호출에는 전역과 프로젝트 양쪽의 허용이 필요합니다. 내장 도우미는 프로젝트의 `document_ai_enabled`로 활성화합니다. 관리자가 변경하기 전에는 `TASKLINE_DOCUMENT_MODEL_ENABLED`가 프로젝트 기본값입니다. 어느 설정도 읽기 권한을 부여하지 않습니다. 응답을 사용하기 전에 `error`와 `result.isError`를 확인하세요.

### 지식 도구 사용 절차

내장 도우미와 MCP는 문서, 위키, 프로젝트 개요에 대해 **조회 14종과 변경 9종**을 지원합니다. 먼저 현재 역할과 토큰 제한을 확인하세요.

1. `list_project_documents` 또는 `list_task_documents`로 파일을 찾고 `document_metadata`로 색인 상태와 보존된 버전을 확인합니다. `storage_only`는 본문을 검색할 수 없습니다. 지원 형식인 현재 버전의 색인이 실패한 경우에만 재시도하세요.
2. `search_knowledge`로 색인된 본문, 게시된 위키와 개요를 함께 검색합니다. `task_id`를 지정하면 연결 문서만 검색합니다. `errors`로 일부 검색 실패를, `has_more`로 다음 결과 유무를 확인하세요. 본문 조회와 비교에는 `revision`을 사용합니다. Markdown 교체 시 현재 `version_id`를 `expected_current_version`으로 전달하세요. 전체 공개 문서는 새 버전도 즉시 게스트에게 공개되므로 먼저 공개 범위를 확인하세요.
3. `document_impact`로 연결 태스크, 게시된 위키와 개요 의존성을 확인합니다. `knowledge_relations`의 `kind`에 `document`, `task`, `wiki` 중 하나를 지정해 볼 수 있는 연결을 따라갑니다. 태스크 생성 즉시 멤버에게 내용이 공개됩니다. 관리자 전용 원본이라면 태스크 내용 공개에 별도 동의를 받은 경우에만 `body.allow_member_visibility`를 true로 지정하세요.
4. 문서에서 위키 초안을 만들 때는 문서 ID와 현재 버전 번호를 함께 전달합니다. 초안 수정은 전체 교체이므로 필요한 참조를 보존하고 최신 `edit_version`을 `expected_version`으로 전달합니다. 충돌 시 최신 내용을 확인한 후 다시 승인받으세요. 프로젝트 관리자는 개요 제안을 요청하고 `overview_status`로 진행 상황을 확인할 수 있습니다. 개요는 위키 목록 상단에 별도로 표시됩니다. 검토와 게시는 Taskline에서 진행합니다.

아래 예시는 각각 독립적인 작업입니다. 내장 도우미는 승인을 요청합니다. MCP는 쓰기 토큰이 필요하며 각 작업을 사용자가 승인한 후에만 인수 최상위에 `confirm:true`를 지정합니다. 도구로 비공개 초안 본문 조회, 게시, 개요 초기화, 문서 공개 범위 변경은 할 수 없습니다.

| MCP | `arguments` |
| --- | --- |
| `create_markdown_document` | `{"project_id":1,"body":{"title":"Plan","body":"# Login"},"confirm":true}` |
| `create_document_version_markdown` | `{"project_id":1,"document_id":8,"body":{"expected_current_version":51,"body":"# Updated plan"},"confirm":true}` |
| `link_document_task` | `{"project_id":1,"document_id":8,"task_id":42,"confirm":true}` |
| `unlink_document_task` | `{"project_id":1,"document_id":8,"task_id":42,"confirm":true}` |
| `create_task_from_document` | `{"project_id":1,"document_id":8,"body":{"title":"Review plan","source_revision":2},"confirm":true}` |
| `create_wiki_draft` | `{"project_id":1,"body":{"title":"Plan","body":"Review","source_document_id":8,"source_revision":2},"confirm":true}` |
| `wiki_draft_metadata` | `{"project_id":1,"page_id":7}` |
| `update_wiki_draft` | `{"project_id":1,"page_id":7,"body":{"title":"Plan","body":"Review [[document:8]] (v2)","expected_version":1},"confirm":true}` |
| `retry_document_index` | `{"project_id":1,"document_id":8,"version_id":51,"confirm":true}` |
| `regenerate_wiki` | `{"project_id":1,"confirm":true}` |

## 사용자가 작성한 위키 페이지

페이지 API의 기준 경로는 `/api/projects/{project_id}/wiki/pages`입니다. 멤버가 페이지를 만들고 작성자 또는 유효 프로젝트 관리자가 저장된 초안을 편집·게시할 수 있습니다. 게시 공개 범위는 `members`, `admin`, `everyone`이며 전체 공개는 관리자만 할 수 있습니다. 공개 범위는 프로젝트 접근 권한을 대체하지 않습니다. 관리자는 페이지를 보관·복원할 수 있습니다. 접근 가능한 게시 이력은 `GET .../pages/{page_id}/revisions`와 `GET .../pages/{page_id}/revisions/{revision}`으로 조회합니다. 조회할 때 현재 프로젝트와 버전 권한을 확인합니다.

브라우저 링크는 `/projects/{project_id}?wiki_page={page_id}`를 사용하고 이전 게시 버전에는 `&wiki_page_revision={revision}`을 추가합니다. ID는 유지되지만 페이지가 보관되거나 접근 권한이 바뀌면 링크와 이미지가 열리지 않을 수 있습니다. 위키 이미지는 임의의 외부 이미지 URL이 아닌 인증된 내부 경로를 사용하며, 가져올 때 접근 권한을 확인합니다. 생성된 프로젝트 개요는 사용자가 작성한 페이지와 별도입니다.

## WBS와 태스크 관계 API

상위 변경과 연관 연결은 프로젝트 관리자와 개발자가 수행합니다. 다음 경로는 `/api/projects/{project_id}/tasks/{task_id}` 아래에 있습니다.

| 요청 | 동작 |
| --- | --- |
| `PUT /parent` | `{"parent_id":123}`으로 하위 트리 전체 이동. null은 최상위 |
| `PUT /related/{other_id}` | 같은 프로젝트의 두 태스크를 양방향 연결 |
| `DELETE /related/{other_id}` | 어느 쪽에서나 연결 해제 |

프로젝트 조회 응답의 각 태스크에 `parent_id`와 `related_ids`가 포함됩니다.

## 공통 LLM과 외부 에이전트

서버의 모델 설정은 [설치 가이드](install.ko.md)를 참고하세요.

`GET /api/agent/status`에서 활성 여부와 모델명을 확인합니다. 웹 세션 또는 개인 Bearer 토큰으로 `POST /api/agent/chat`을 호출합니다.

```json
{"project_id": 1, "message": "진행 중인 작업과 마감 일정을 요약해 줘", "apply_changes": false}
```

`request_key`는 선택 사항이며 8~64자의 영문자, 숫자, `-`, `_`를 사용합니다. 새 요청마다 사용자별로 고유한 키를 사용하고, 재시도할 때만 같은 프로젝트 범위와 동일한 요청 내용으로 키를 재사용하세요. 키를 생략하면 대화는 저장되지 않지만 동일한 요청 및 동시 실행 제한이 적용됩니다.

키를 지정하면 서버가 질문과 답변을 저장합니다. `GET /api/agent/history`에서 `request_key`로 답변을 찾아 상태를 확인하세요. 업그레이드 전 요청은 기존 키로 재시도할 수 없습니다. HTTP 409 응답을 받으면 변경 사항을 다시 요청하기 전에 기록을 확인하세요.

오른쪽 대화 패널은 프로젝트 화면과 함께 열립니다. 모델은 `ask_user` 도구로 필요한 정보를 질문할 수 있습니다. 응답의 `question`에는 질문과 선택지가, `tools`에는 실행된 도구명과 HTTP 상태가 담깁니다. 키 없이 문서 기능을 사용하면 각 대화의 role, content, 응답에서 받은 출처 식별자(표시용 title, page, superseded 제외)를 `POST /api/agent/history?project_id=…`로 저장한 뒤 다음 질문을 `message`로 전송합니다. 서버는 이전 답변의 출처를 다시 확인합니다. 문서 기능이 꺼져 있고 해당 계정이 문서 출처를 사용한 적이 없으면 기존 클라이언트의 일반 `history`도 사용할 수 있습니다.

응답은 `message`, `proposals`(method, path, body), `receipts`(실행한 변경과 HTTP 결과)를 제공합니다. 프로젝트 ID를 생략하면 홈 범위입니다. 기본 모드는 변경을 제안합니다. 외부 에이전트가 `apply_changes: true`를 명시하면 현재 사용자의 권한으로 업무 API 변경을 직접 실행합니다. 동일 요청 내 중복 도구 호출은 재사용합니다. 별도의 채팅 요청은 새로운 실행이므로 POST 결과를 확인한 뒤 재시도하세요.

에이전트는 OpenAPI에서 프로젝트, 권한, 멤버, 작업, 일정, 관계, 댓글, 첨부 도구의 입력 계약을 읽습니다. 파일 전송, 토큰 발급·폐기, 로그아웃은 클라이언트로 넘겨 파일과 자격증명을 모델 응답에서 분리합니다. 가입·로그인은 기존 인증 API를 사용합니다. 외부 에이전트가 도구를 직접 구성할 때는 `/api/openapi.json`과 기존 REST API를 그대로 사용할 수 있습니다.

MCP `export_tasks`는 최대 256 KiB의 원시 CSV를 반환하며, 더 큰 내보내기는 인증된 REST `GET /api/projects/{project_id}/export/tasks.csv`를 사용합니다. 내장 도우미는 다운로드 링크를 제공합니다.

관리자, 생성, 뷰어, 멤버, 소유자, 접근, `documents_enabled` 또는 `public_intake` 권한 변경과 프로젝트 영구 삭제는 사용자가 해당 작업을 확인한 후에만 MCP에서 `confirm: true`를 전달합니다. 내장 도우미는 항상 승인을 위한 제안으로 표시합니다. 에이전트는 비밀번호 또는 OTP 재설정을 제공하지 않습니다.

JSON 변경 제안은 `POST /api/agent/history/{entry_id}/apply`에 `{"index": 0}`을 보내 한 번만 승인합니다 (`history_index`가 있으면 사용). 첨부파일 전송은 클라이언트에서 처리합니다. 화면 문맥에는 표시 및 선택된 항목 ID가 포함될 수 있으며, 프로젝트 역할이 낮아지면 이전 기록이 숨겨질 수 있습니다.

개인 토큰의 범위는 `read` 또는 `write`입니다. 기존 클라이언트를 위한 API 기본값은 `write`, UI 기본값은 `read`입니다. 선택적 `allowed_tools` 목록으로 MCP 도구 이름을 제한할 수 있으며 `null`은 해당 범위의 모든 도구를 허용합니다. 이 제한은 REST 요청에도 적용됩니다. 로그인한 브라우저에서 `GET /api/auth/token/tools`로 권한을 설정합니다. 실제 클라이언트가 사용할 수 있는 도구는 발급된 토큰으로 `tools/list`를 호출해 확인하세요.

`GET /api/agent/executions`는 최근 30일간 본인의 민감 정보가 제거된 에이전트 및 MCP 실행 이벤트를 반환합니다. 시스템 관리자는 `all_users=true`로 전체 사용자의 이벤트를 볼 수 있습니다.

`project_report`는 프로젝트 업무를 요약합니다. 문서와 위키 작업은 이 문서의 지식 도구 사용 절차를 참조하세요.

## 사내 로그인과 멤버 디렉터리

SSO와 디렉터리 제공자 계약, 실행 가능한 예제는 [사내 로그인 및 디렉터리 연동](internal-directory.ko.md)을 참조하세요.
