# Taskline

[English](README.md) | [日本語](README.ja.md)

팀의 작업을 프로젝트별로 등록하고 추적하는 서비스입니다. 프로젝트를 열면 칸반에서 할 일을 접수하고 진행률을 갱신할 수 있습니다. 태스크 트리와 WBS에서 상하위 작업과 일정을 보고, 대시보드에서 접근 가능한 프로젝트와 개발자의 작업을 비교합니다.

## 가이드

| 목적 | 문서 |
| --- | --- |
| Docker Compose 설치, 최초 관리자 설정, 컨테이너 없는 로컬 실행 | [설치 가이드](docs/install.ko.md) |
| 프로젝트와 권한 관리, 칸반, WBS, CSV 가져오기, 대시보드 사용 | [사용자 가이드](docs/user-guide.ko.md) |
| 개인 토큰 발급, REST 호출, 외부 에이전트 MCP 연결 | [연동 가이드](docs/integrations.ko.md) |
| 개발 작업 배정과 검증 기준 | [개발 하네스](AGENTS.md) |

## 실행

저장소 루트에서 Docker Compose로 실행합니다.

```sh
docker compose up --build -d
```

기본 접속 주소는 [http://localhost:8080](http://localhost:8080)입니다. 첫 계정 가입 후 프로젝트 생성 권한을 부여하는 방법과 운영 설정은 [설치 가이드](docs/install.ko.md)를 따르세요.

로그인 화면과 사이드바에서 영어, 한국어 또는 일본어를 선택할 수 있으며 선택은 저장됩니다. 처음에는 브라우저의 우선 언어를 사용하고 지원하지 않으면 영어로 표시합니다.

## 구성과 검증

React·Vite 프런트엔드는 같은 호스트의 `/api`로 요청하고, FastAPI 백엔드는 PostgreSQL에 태스크·첨부파일·변경 이력을 저장합니다. 기본 배포 구성은 [compose.yaml](compose.yaml), 설정 예시는 [.env.example](.env.example)에 있습니다.

개발 의존성을 설치한 뒤 저장소 루트에서 `./scripts/check`를 실행하면 백엔드 테스트, 프런트엔드 테스트와 프로덕션 빌드를 확인합니다.
