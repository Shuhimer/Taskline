# Taskline

[English](README.md) · 한국어 · [日本語](README.ja.md)

팀의 작업을 프로젝트별로 등록하고 추적하는 서비스입니다. 프로젝트를 열면 칸반에서 할 일을 접수하고 진행률을 갱신할 수 있습니다. 태스크 트리와 WBS에서 상하위 작업과 일정을 보고, 대시보드에서 접근 가능한 프로젝트와 개발자의 작업을 비교합니다.

![프로젝트 일정과 진행률을 보여 주는 간트 차트](docs/images/project-schedule.webp)

[전체 화면 보기](docs/images/user-guide/wbs.webp) · [영어 소개](README.md)

개인 토큰은 읽기/쓰기 범위와 선택적 도구 제한을 지원하며 UI 기본값은 읽기입니다. 실행 기록과 문서 도구는 연동 가이드를 참고하세요.

## 가이드

| 목적 | 문서 |
| --- | --- |
| Docker Compose 설치, 최초 관리자 설정, 컨테이너 없는 로컬 실행 | [설치 가이드](docs/install.ko.md) |
| 프로젝트와 권한 관리, 칸반, WBS, CSV 가져오기, 대시보드 사용 | [사용자 가이드](docs/user-guide.ko.md) |
| 개인 토큰 발급, REST 호출, 외부 에이전트 MCP 연결 | [연동 가이드](docs/integrations.ko.md) |
| 개발 작업 배정과 검증 기준 | [개발 하네스](AGENTS.md) |

프로젝트 문서를 활성화하면 멤버가 파일 버전을 관리하고 태스크에 연결하거나, 스크린샷을 본문에 넣은 Markdown 위키 페이지를 게시할 수 있습니다. 열람 가능한 문서, 게시된 위키와 프로젝트 개요를 함께 검색할 수 있습니다. 버전별 본문을 비교하고 해당 문서와 연결된 태스크와 위키를 확인한 후 태스크나 위키 초안을 만들 수 있습니다. AI 어시스턴트와 MCP에서도 같은 흐름으로 작업하고 변경 시 사용자 확인을 받습니다. 관리자는 게스트 공개와 AI 기반 프로젝트 개요 게시를 관리합니다. [설치 가이드](docs/install.ko.md) · [위키 가이드](docs/user-guide.ko.md#위키-페이지)

## AI 에이전트 사용

**Taskline 안에서** 태스크 상세를 열고 AI 패널에 “이 태스크 아래에 로그인 흐름 검증을 추가해 줘”라고 요청할 수 있습니다. 에이전트는 열린 태스크를 상위로 지정하고, 기본적으로 변경안을 먼저 보여줍니다. API 서비스에 `OPENAI_BASE_URL`, `OPENAI_MODEL`과 제공자가 요구하는 API 키를 설정하면 사용할 수 있습니다. [환경 설정](.env.example)

**외부 에이전트에서** 연결하려면 Taskline의 **계정 메뉴 → API 토큰 → 외부 에이전트 연결 가이드**에서 개인 토큰을 발급하고 현재 서비스 주소에 맞는 Streamable HTTP 설정을 복사하세요. `projects`로 프로젝트를 찾고 `project_capabilities`로 권한을 확인합니다. `search_tasks`로 태스크를 찾고 `get_task_detail`로 변경 결과를 확인할 수 있습니다. MCP 변경 요청은 토큰 소유자의 권한으로 즉시 반영됩니다. 태스크 트리를 옮기기 전에는 `preview_task_transfer`로 이동할 태스크와 해제될 연결을 확인하세요. [MCP 설정과 REST 예제](docs/integrations.ko.md)

## 실행

저장소 루트에서 Docker Compose로 실행합니다.

```sh
docker compose up --build -d
```

기본 접속 주소는 [http://localhost:8080](http://localhost:8080)입니다. 첫 계정 가입 후 프로젝트 생성 권한을 부여하는 방법과 운영 설정은 [설치 가이드](docs/install.ko.md)를 따르세요.

로그인 화면과 사이드바에서 영어, 한국어 또는 일본어를 선택할 수 있으며 선택은 저장됩니다. 처음에는 브라우저의 우선 언어를 사용하고 지원하지 않으면 영어로 표시합니다.

## 구성과 검증

React·Vite 프런트엔드는 Nginx를 통해 같은 호스트의 `/api`로 요청합니다. FastAPI와 PostgreSQL은 프로젝트, 권한, 태스크, 댓글, 변경 이력과 기본 태스크 첨부파일을 관리합니다. 프로젝트 문서는 S3 호환 저장소 또는 파일시스템에 저장하며, 선택적인 문서 워커가 내용을 추출하고 색인합니다. AI 모델과 외부 에이전트는 선택적으로 연결합니다. [아키텍처 다이어그램](README.md#architecture) · [Compose 구성](compose.yaml) · [환경 설정](.env.example)

개발 의존성을 설치한 뒤 저장소 루트에서 `./scripts/check`를 실행하면 백엔드 테스트, 프런트엔드 테스트와 프로덕션 빌드를 확인합니다.

[사내 로그인 및 디렉터리 연동](docs/internal-directory.ko.md) — SSO 설정과 실행 가능한 디렉터리 예제.
