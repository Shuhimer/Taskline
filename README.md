# Taskline

Taskline은 프로젝트별 태스크 트리, 칸반 보드, WBS를 제공하는 팀 작업 관리 앱입니다. React 프런트엔드, Python FastAPI 백엔드, PostgreSQL을 사용합니다.

## 실행

Docker와 Docker Compose가 설치된 환경에서 실행합니다. 개발 테스트는 [컨테이너 없이 로컬에서 실행하기](docs/user-guide.md#컨테이너-없이-로컬에서-실행하기)를 참고하세요.

```sh
docker compose up --build -d
```

[http://localhost:8080](http://localhost:8080)에서 팀 계정을 만들고 프로젝트를 추가합니다. [API 문서](http://localhost:8080/api/docs)에서 엔드포인트를 확인할 수 있습니다. PostgreSQL 데이터와 첨부파일은 Compose 볼륨에 저장됩니다.

서비스 포트나 팀 가입 코드를 설정하려면 `.env.example`을 `.env`로 복사해 값을 수정하세요. 이 앱은 단일 팀 워크스페이스를 사용하며 가입한 계정은 모든 프로젝트를 볼 수 있습니다. 팀이 공유하는 서버에서는 HTTPS를 구성하고 `SIGNUP_CODE`, `COOKIE_SECURE=true`, `POSTGRES_PASSWORD`를 설정하세요. 기본 바인딩은 `127.0.0.1`입니다.

## 사용 방식

[Taskline 사용자 가이드](docs/user-guide.md)에서 첫 프로젝트 만들기부터 샘플 실습까지 확인할 수 있습니다.

- **홈**에서 프로젝트를 생성하거나 선택합니다. 프로젝트의 **전체 태스크**에는 상위·최하위 태스크가 모두 표시되며, 검색과 상태 필터를 사용할 수 있습니다.
- **칸반 보드**에는 할 일과 진행 중인 최하위 태스크만 카드로 표시합니다. 오른쪽 **완료**, **반려** 영역에 카드를 끌어 놓아 상태를 바꾸거나, 영역을 눌러 해당 상태의 최하위 태스크를 조회할 수 있습니다.
- 미배정 작업은 누구나 가져오거나 바로 반려할 수 있습니다. 가져온 작업은 진행 중으로 전환되며 담당자는 한 명입니다. 담당자는 완료 처리하거나 반납할 수 있으며, 칸반에서 끌어 놓거나 상세 화면에서 반려할 수 있습니다.
- **태스크 트리**에서 계층을 관리합니다. **WBS**는 프로젝트 전체 또는 선택한 상위 태스크의 진행률을 집계합니다. 반려된 최하위 태스크는 집계에서 제외하며, 집계 대상이 모두 완료되면 상위 태스크도 자동으로 완료됩니다. 집계 대상이 전부 반려된 상위 태스크는 반려로 표시됩니다.
- **팀 작업**에서 계정별 진행 중인 작업을 확인합니다. 로그인한 팀원은 배정 여부나 작업 상태와 관계없이 태스크 상세에서 댓글을 남기고 첨부파일을 올리거나 내려받을 수 있습니다. 첨부파일 크기는 개당 최대 10MiB입니다.

## 태스크 가져오기

화면의 **새 태스크**에서 직접 입력하거나 **가져오기**에서 CSV 또는 JSON 파일을 선택합니다. 파일당 최대 500개를 가져올 수 있습니다. CSV는 UTF-8을 사용하세요.

```csv
key,title,parent_key,description,priority
account,사용자 계정,,계정 관련 작업,normal
login,로그인 화면,account,이메일 로그인 UI 구현,high
logout,로그아웃,account,로그아웃 기능 구현,normal
```

`key`와 `title`은 필수입니다. `parent_key`는 같은 파일의 상위 태스크를 가리키며, `description`과 `priority`는 선택 항목입니다. 가져오기 전에 계층 전체를 검사하고 한 트랜잭션으로 저장합니다. 가져오기는 매번 새 태스크를 생성합니다.

## 외부 도구에서 API로 등록하기

Taskline 왼쪽 아래의 **API 토큰**에서 토큰을 발급하고, 외부 도구의 서버나 자동화에서 `Authorization: Bearer <토큰>` 헤더를 사용합니다. 토큰은 발급한 사용자의 프로젝트·태스크 권한으로 요청을 실행합니다. 로컬 주소는 다른 컴퓨터의 외부 서비스에서 직접 접근할 수 없으므로, 원격 연동에는 외부 서비스가 접근할 수 있는 Taskline 배포 주소가 필요합니다.

| 메서드와 경로 | 기능 |
| --- | --- |
| `GET /api/projects` | 프로젝트 목록과 ID 조회 |
| `POST /api/projects` | 프로젝트 생성 |
| `GET /api/projects/{project_id}` | 프로젝트 전체 태스크, 진행률, 담당 현황 조회 |
| `POST /api/projects/{project_id}/tasks` | 태스크 한 건 등록. `parent_id`로 기존 상위 태스크를 선택할 수 있습니다. |
| `POST /api/projects/{project_id}/tasks/import` | `tasks` JSON 배열 일괄 등록. 파일 가져오기와 같은 형식입니다. |
| `PATCH /api/projects/{project_id}/tasks/{task_id}` | `action`에 `claim`, `complete`, `release`, `reject`를 지정합니다. 칸반과 같은 상태 변경 규칙을 적용합니다. |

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
