# 설치와 실행

[English](install.md) | [日本語](install.ja.md)

Taskline은 React 화면, FastAPI 서버, PostgreSQL로 구성됩니다. 아래 명령은 별도 표시가 없으면 저장소 루트에서 실행합니다. 기능과 사용 절차는 [사용자 가이드](user-guide.ko.md)를 참고하세요.

처음 설치한다면 다음 명령으로 소스를 받습니다.

```sh
git clone https://github.com/Shuhimer/taskline.git
cd taskline
```

## Docker Compose로 실행

Docker와 Docker Compose가 필요합니다. 설정을 변경하려면 예제 파일을 복사하고 `.env`를 편집합니다.

```sh
cp .env.example .env
docker compose up --build -d
```

`.env` 없이 실행하면 Compose의 기본값을 사용합니다. DB가 준비된 후 API와 웹이 순서대로 시작됩니다. 기본 주소는 [http://localhost:8080](http://localhost:8080)입니다. 최초 실행 시 API가 데이터베이스 스키마를 생성하고 기존 스키마를 갱신합니다.

외부 에이전트가 접근할 도메인의 루트에 웹을 배포하고 `/api/` 요청도 같은 도메인에서 API로 전달하세요. 기본 Compose의 Nginx가 이 경로를 처리합니다. 연결 가이드에는 브라우저로 접속한 주소가 사용됩니다.

### 설정

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | `taskline_dev` | Compose PostgreSQL 비밀번호 |
| `TASKLINE_AUTO_MIGRATE` | `true` (로컬), `false` (외부) | `true`이면 API 시작 시 스키마 적용 |
| `TASKLINE_ENV_FILE` | `.env` | 선택적 API 환경 파일 경로 |
| `BIND_ADDRESS` | `127.0.0.1` | 웹 서비스가 수신할 호스트 주소 |
| `PORT` | `8080` | 웹 서비스의 호스트 포트 |
| `SIGNUP_CODE` | 빈 값 | 설정하면 가입 시 필요한 팀 코드 |
| `COOKIE_SECURE` | `false` | `true`이면 세션 쿠키를 HTTPS에서만 전송 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI 호환 API 루트 |
| `OPENAI_MODEL` | 빈 값 | 모델 ID. 비워 두면 AI 기능 비활성화 |
| `OPENAI_API_KEY` | 빈 값 | 공급자 API 키. 키가 필요 없는 서버에서는 비울 수 있음 |

팀이 공유하는 서버는 HTTPS를 구성하고 강력한 `POSTGRES_PASSWORD`, `SIGNUP_CODE`, `COOKIE_SECURE=true`를 설정하세요. 외부에서 접속해야 한다면 `BIND_ADDRESS`도 환경에 맞게 변경합니다. AI 모델은 Chat Completions의 function calling을 지원해야 하며, 질문과 조회된 업무 데이터는 설정한 공급자로 전송됩니다. 설정 변경 후 `docker compose up -d`로 컨테이너를 다시 만듭니다. 기존 DB 볼륨의 비밀번호는 `.env`를 수정하는 것만으로 변경되지 않으므로 DB 계정 비밀번호도 별도로 변경해야 합니다.

## 컨테이너 없이 개발 환경 실행

기준 환경은 PostgreSQL 16, Python 3.12, Node.js 22이며 아래 명령은 Bash 기준입니다. PostgreSQL 관리자 권한으로 역할과 DB를 한 번 생성합니다. 비밀번호는 프롬프트에 입력합니다.

```sh
createuser --pwprompt taskline
createdb --owner=taskline taskline
```

첫 번째 터미널에서 API를 실행합니다. DB 접속 정보와 선택적 설정은 API 프로세스 환경 변수로 전달합니다.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=taskline PGUSER=taskline
read -rsp "PostgreSQL 비밀번호: " PGPASSWORD
export PGPASSWORD
printf '\n'
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 18081
```

다른 터미널에서 프런트엔드를 실행합니다. `API_TARGET`은 Vite가 `/api` 요청을 전달할 API 주소입니다.

```sh
cd frontend
npm ci
API_TARGET=http://127.0.0.1:18081 npm run dev -- --host 127.0.0.1 --port 5173
```

[http://127.0.0.1:5173](http://127.0.0.1:5173)에 접속합니다. 포트가 사용 중이면 Vite가 출력한 주소를 사용하세요. 로컬 API에도 `SIGNUP_CODE`, `COOKIE_SECURE`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_API_KEY`를 환경 변수로 설정할 수 있습니다. `COOKIE_SECURE=true`는 HTTPS 접속에서 사용하세요.

## 첫 관리자 지정

웹 화면에서 먼저 계정을 가입한 후 운영자가 신뢰할 수 있는 계정의 이메일을 지정합니다.

```sh
docker compose exec api python grant_admin.py admin@example.com
```

컨테이너 없이 실행한다면 API와 같은 PostgreSQL 환경 변수가 설정된 터미널에서 다음을 실행합니다.

```sh
.venv/bin/python backend/grant_admin.py admin@example.com
```

이메일을 가입한 계정으로 바꿉니다. 해당 계정으로 화면을 새로고침한 뒤 프로젝트를 만들고 홈의 **전역 권한 관리**에서 다른 계정에 생성 권한을 부여할 수 있습니다.

## 동작 확인과 종료

Compose에서는 `docker compose ps`로 서비스 상태를 확인하고 [헬스 체크](http://localhost:8080/api/health)에서 `{"status":"ok"}` 응답을 확인합니다. 로그는 `docker compose logs api`로 확인할 수 있습니다. 로컬 개발 환경의 헬스 체크는 [http://127.0.0.1:18081/api/health](http://127.0.0.1:18081/api/health)입니다. API 문서는 각 주소의 `/api/docs`에서 볼 수 있습니다.

Compose 서비스를 종료하려면 `docker compose down`을 실행합니다. PostgreSQL 데이터와 DB에 저장된 첨부파일은 명명된 `taskline-data` 볼륨에 남습니다. 파일시스템 저장을 설정한 문서와 외부 첨부파일은 별도의 `taskline-documents` 볼륨에 저장됩니다. `docker compose down -v`는 두 명명 볼륨과 그 데이터를 삭제합니다. 로컬 개발 서버는 각 터미널에서 Ctrl+C로 종료하며, 데이터는 로컬 PostgreSQL에 남습니다.

## 외부 PostgreSQL 배포

별도로 관리하는 PostgreSQL을 사용할 때는 `compose.external.yaml`을 단독으로 사용합니다. API와 웹만 실행하며 DB는 생성하지 않습니다. DB와 스키마 객체를 생성·변경할 권한이 있는 마이그레이션 계정을 준비하고, 컨테이너에서 접근 가능한 PostgreSQL URI를 보호된 `.env` 또는 환경의 `DATABASE_URL`에 설정하세요. DB에 맞는 TLS와 인증서를 구성합니다. `sslmode=verify-full`을 사용하려면 API 컨테이너가 신뢰하는 CA가 필요합니다. 자격 증명은 커밋하지 마세요.

외부 구성의 `TASKLINE_AUTO_MIGRATE` 기본값은 `false`입니다. 새 릴리스 시작 전 `DATABASE_URL`을 마이그레이션 계정으로 설정하고 마이그레이션을 한 번 실행합니다. 마지막 명령 전에 `DATABASE_URL`을 런타임 계정으로 변경합니다.

```sh
docker compose -f compose.external.yaml build api
docker compose -f compose.external.yaml run --rm --no-deps api python migrate.py
# 서비스를 시작하기 전에 DATABASE_URL을 런타임 계정으로 설정합니다.
docker compose -f compose.external.yaml up --build -d
```

마이그레이션은 `DATABASE_URL`(직접 실행 시 표준 PostgreSQL `PG*` 변수도 가능)을 사용해 advisory lock과 트랜잭션 안에서 `backend/schema.sql`을 적용하며 실패 시 오류로 종료합니다. 업그레이드 전 DB를 백업하고 각 릴리스에서 API 실행 전에 마이그레이션하세요. 런타임 계정에 마이그레이션된 테이블과 시퀀스에 필요한 권한을 부여합니다. 시작 시 마이그레이션을 꺼도 API의 일반 작업과 이력 정리에 DB 접근이 필요합니다. 외부 DB의 데이터와 백업은 Compose 밖에서 관리하며 `down`으로 삭제되지 않습니다.

컨테이너 없이 실행할 때는 같은 DB 접속 설정으로 `.venv/bin/python backend/migrate.py`를 실행하고 API 프로세스에 `TASKLINE_AUTO_MIGRATE=false`를 설정하세요. 로컬 Compose와 직접 API 실행의 기본값은 기존처럼 `true`입니다. `.env`에 이 변수를 지정하면 외부 Compose의 기본값도 덮어씁니다.

두 Compose 구성은 API 환경 변수를 선택적으로 `.env` 또는 `TASKLINE_ENV_FILE`로 지정한 파일에서 읽습니다. `DATABASE_URL`, `TASKLINE_AUTO_MIGRATE`, 포트처럼 Compose가 치환하는 값은 셸 환경 또는 Compose의 `.env`에 지정해야 하며 `TASKLINE_ENV_FILE`만으로는 치환되지 않습니다. Compose에 명시된 환경 항목이 API 환경 파일보다 우선합니다.

## 모니터링

API 환경 파일에 `TASKLINE_METRICS_TOKEN`을 설정하면 `Authorization: Bearer <token>`으로 `GET /api/metrics`(Prometheus 형식)를 조회할 수 있습니다. 백그라운드 작업 상태, 문서 색인 대기와 실패, 외부 알림 대기와 실패, 오류가 난 반복 규칙 수를 제공합니다. `taskline_job_ok == 0`에 경보를 설정하세요.

## 선택 기능: 프로젝트 문서

문서 기능은 기본적으로 꺼져 있습니다. API 환경 파일에 `TASKLINE_DOCUMENTS_ENABLED=true`를 설정하고 `docker compose --profile documents up --build -d`로 선택적 워커를 시작하세요. 외부 DB는 마이그레이션 후 `docker compose -f compose.external.yaml --profile documents up --build -d`를 사용합니다. API와 워커는 동일한 DB, 저장소 설정과 자격 증명이 필요합니다. 워커는 API가 준비된 뒤 문서 인덱싱 작업을 처리합니다.

서버에서 문서 서비스를 켠 뒤 프로젝트 소유자 또는 관리자가 프로젝트별로 문서 기능을 활성화해야 합니다. 이전 버전에서 업그레이드하면 문서나 위키 자료가 있는 프로젝트는 기존 설정을 유지합니다. 자료가 없는 프로젝트는 이전에 켰더라도 비활성화되므로 사용할 프로젝트에서 다시 켜세요.

`TASKLINE_DOCUMENT_STORAGE` 기본값은 `s3`입니다. `TASKLINE_DOCUMENT_BUCKET`, `TASKLINE_DOCUMENT_REGION`과 S3 호환 서버의 `TASKLINE_DOCUMENT_ENDPOINT`를 지정하고, 보호된 API 환경 파일에 `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, 필요한 경우 `AWS_SESSION_TOKEN`을 설정하거나 적절한 AWS 자격 증명 공급자를 사용하세요. 버킷과 접근 정책은 별도로 준비합니다. 파일시스템 저장은 `TASKLINE_DOCUMENT_STORAGE=filesystem`, `TASKLINE_DOCUMENT_DIR` 기본 경로는 `/var/lib/taskline/documents`입니다. Compose의 API와 워커가 같은 명명 볼륨을 이 경로에 마운트합니다. 경로를 변경하면 Compose의 셸 환경 또는 `.env`와 API 환경 파일에 모두 지정하세요. 기본 이미지 경로는 앱 사용자가 쓸 수 있지만, 변경한 경로나 기존 볼륨의 쓰기 권한은 직접 확인해야 합니다. 문서 객체와 DB를 함께 백업하세요. `docker compose down -v`는 파일시스템 문서를 포함한 로컬 볼륨을 삭제합니다.

Taskline은 현재 버전을 포함해 문서별 최신 3개 버전을 보존합니다. 새 버전이 승인되면 초과 버전의 메타데이터, 작업 및 추출 본문을 삭제하고 원본 객체는 워커 삭제 대기열에 넣습니다. 기존 문서에 3개를 넘는 버전이 있으면 워커가 배치로 정리합니다. 삭제된 버전의 링크와 인용은 사용할 수 없습니다. 문서 보관 기간은 별도 설정입니다. 저장소 공급자의 버전 관리, 수명 주기 규칙, 객체 잠금, 복제 및 백업에는 추가 사본이 남을 수 있으므로 보존과 삭제 정책을 별도로 설정하고 확인하세요. 백업을 복원하면 실행 중인 애플리케이션에서 정리한 버전이 다시 나타날 수도 있습니다.

**프로젝트 설정 → 기능관리**에서 전체 관리자는 에이전트가 사용자의 열람 권한에 따라 문서와 게시된 위키 페이지 및 프로젝트 개요를 설정된 모델로 전송하도록 허용할 수 있습니다. 프로젝트 관리자는 개요 자동 제안 기능을 설정할 수 있습니다. 두 설정의 기본값은 각각 `TASKLINE_DOCUMENT_MODEL_ENABLED`와 `TASKLINE_WIKI_ENABLED`이며 둘 다 기본적으로 `false`입니다. 프로젝트별로 변경해 저장한 값이 환경 변수보다 우선합니다.

새 문서의 색인은 문서 워커가 담당합니다. 기본적으로 워커가 새 개요 제안 요청을 8초 동안 가져가지 않으면 API가 이미 색인된 본문으로 제안을 생성할 수 있습니다. 전용 워커에서만 생성하려면 API에 `TASKLINE_WIKI_API_FALLBACK=false`를 설정하세요.

프로젝트 설정과 관계없이 임베딩과 문서 접근 수준 추천에는 서버의 `TASKLINE_DOCUMENT_MODEL_ENABLED=true`가 필요합니다.

외부 MCP의 문서 접근을 허용하려면 전체 관리자가 **홈 → 전역 권한 관리**에서 기능을 켜고, 프로젝트 관리자가 대상 프로젝트마다 **프로젝트 설정 → 기능관리**에서 접근을 허용합니다. 두 설정은 기본적으로 꺼져 있습니다. 변경 사항은 PostgreSQL에 저장되며 API를 재시작할 필요 없이 다음 호출부터 적용됩니다. 업그레이드 전에 환경변수로 이 기능을 켰더라도 기존 값은 이전되지 않습니다. 계속 사용하려면 두 설정을 모두 켜세요. **프로젝트 설정 → 기능관리**의 외부 MCP 목록에서 저장소·프로젝트 문서·권한 상태를 확인할 수 있습니다. 전체 관리자는 이 목록에서 전역 MCP 설정을 바로 열 수 있습니다.

설정을 저장한 뒤 사용할 토큰으로 `tools/list`를 확인하세요. [연동 가이드](integrations.ko.md)에 조회 14종과 승인이 필요한 변경 9종의 사용 예시가 있습니다. MCP 조회는 채팅 모델 없이 가능하며 개요 생성에는 두 프로젝트 AI 설정과 모델이 필요합니다.

키워드 검색, 버전 비교와 연결 조회는 PostgreSQL만 사용하며 pgvector나 별도 그래프 DB가 필요 없습니다. 기본 Compose DB 이미지에는 pgvector가 없습니다. 키워드 검색만 사용하려면 임베딩 모델을 비워 두세요. 의미 검색을 활성화하려면 먼저 pgvector를 설치하세요. 임베딩 공급자에게 문서 본문과 검색어가 전송됩니다.

선택적인 의미 검색에는 `TASKLINE_DOCUMENT_EMBEDDINGS_MODEL`과 `TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS`(모델 사용 시 필수, 1–16000)가 필요하며 `OPENAI_BASE_URL`과 `OPENAI_API_KEY`를 사용합니다. PostgreSQL에 pgvector가 설치되어 있어야 합니다. 앱 마이그레이션 후 DB와 모델 설정을 사용해 벡터 스키마를 초기화하고 재색인합니다.

```sh
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py init
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py reindex
```

색인 작업은 DB에 남아 성공할 때까지 다시 시도하므로, 임베딩 공급자가 멈춘 동안 올린 문서도 공급자가 복구되면 의미 검색에 추가됩니다. 장애 중에는 워커가 1~15분 간격으로 확인하며, 실패한 문서는 적어도 1시간마다, 공급자가 계속 거부하는 문서는 적어도 하루마다 다시 시도합니다. **시스템 상태**에서 대기·실패 문서 수를 볼 수 있고, 모니터링에서는 `taskline_semantic_jobs_failed`로 확인할 수 있습니다. 모델이나 차원을 바꿨을 때, 전체를 바로 다시 시도할 때, 그리고 자동 재시도가 없던 버전에서 업그레이드한 뒤 한 번은 `reindex`를 실행하세요. 이전 버전의 실패는 기록되어 있지 않기 때문입니다. 색인되지 않은 문서가 남아 있으면 오류로 종료합니다.

외부 PostgreSQL에는 `docker compose` 뒤에 `-f compose.external.yaml`을 추가하세요. 초기화에는 확장과 스키마 권한이 필요하며 관리형 DB에서 요구하면 확장을 미리 설치합니다. 임베딩할 문서 내용은 설정한 외부 공급자에게 전송됩니다.

보관 처리된 문서는 기본 30일 동안 유지되며 `TASKLINE_DOCUMENT_RETENTION_DAYS`로 기간을 바꿀 수 있습니다(최소 1일). 워커가 기간이 지난 문서 기록과 객체의 삭제를 예약하고 재시도하므로 정리를 위해 워커를 계속 실행하세요. 저장소의 버전 관리와 백업 보존 정책은 별도로 적용됩니다.

위키 제안을 자동으로 생성하려면 서버와 프로젝트에서 문서 기능을 켜고 위의 프로젝트 설정 두 가지를 모두 활성화한 뒤 `OPENAI_MODEL`을 설정하고 문서 워커를 실행하세요. 컨테이너 없이 실행할 때는 API와 동일한 가상 환경과 설정으로 저장소 루트에서 `python -m backend.document_search worker`를 실행합니다.

문서 수준은 프로젝트 접근 범위 안에서 전체, 개발자(기본), 관리자입니다. 수준 변경은 현재 프로젝트 멤버인 문서 작성자 또는 유효 프로젝트 관리자가 할 수 있습니다. 전체 수준은 공개 접수 프로젝트의 게스트에게 현재 버전을 허용하며 버전이 바뀌어도 유지됩니다. 개발자 문서의 기존 명시적 공유는 현재 파일의 한 버전에 고정됩니다. 프로젝트 문서가 활성화되고 배포 환경에 `TASKLINE_DOCUMENT_MODEL_ENABLED=true`와 `OPENAI_MODEL`이 설정되면 워커가 기존 문서를 포함해 색인된 현재 버전의 수준을 자동 추천하지만 접근 권한을 바꾸지는 않습니다. AI가 생성한 프로젝트 개요의 게시는 관리자만 할 수 있으며 문서 원본에도 독자의 접근 권한이 적용됩니다.

원본 의존성 추적 도입 이전에 생성된 위키 초안, 제안, 게시 페이지와 버전 이력은 원본 권한을 확인할 수 없어 관리자에게도 숨겨집니다. 프로젝트 관리자는 현재 접근 가능한 원본으로 제안을 다시 생성하고 검토·적용한 뒤 재게시할 수 있습니다. 새 버전은 모델에 전달된 모든 원본을 추적합니다.

사용자가 작성하는 위키 페이지는 생성된 프로젝트 개요와 별도입니다. 프로젝트 멤버가 초안을 만들고 작성자와 유효 관리자가 게시할 수 있으며, 프로젝트 접근 사용자 모두에게 공개하려면 관리자 권한이 필요합니다. 업로드하거나 문서에서 가져온 위키 이미지는 비공개 프로젝트 저장소를 사용하고 매번 조회 권한을 확인합니다. 이미지 객체를 DB와 함께 백업하세요. 링크가 유지되어도 이후 변경된 접근 권한을 우회하지 않습니다.

## 외부 알림 (웹훅과 이메일)

알림은 기본적으로 Taskline 안에서만 보입니다. 운영자는 사용자가 Slack 호환 웹훅이나 이메일로도 알림을 받도록 켤 수 있으며, 둘 다 기본값은 꺼짐입니다.

- `TASKLINE_NOTIFY_WEBHOOKS=true`로 설정하면 사용자가 **알림 → 전달 설정**에서 웹훅 주소를 등록할 수 있습니다. 공개 `https://` 주소만 허용하고, 사설·루프백·링크로컬 주소는 거부합니다. 리다이렉트는 따라가지 않으며, 전송할 때마다 주소를 한 번만 확인해 내부 호스트로 바꿔치기할 수 없습니다. (`TASKLINE_WEBHOOK_ALLOW_PRIVATE=true`는 로컬 테스트 전용입니다.)
- `TASKLINE_SMTP_HOST`(와 `TASKLINE_SMTP_PORT`, `TASKLINE_SMTP_SECURITY`, `TASKLINE_SMTP_USER`, `TASKLINE_SMTP_PASSWORD`, `TASKLINE_SMTP_FROM`)를 설정하면 계정 이메일 주소로 보냅니다.
- `TASKLINE_PUBLIC_URL`은 메시지 속 링크에 쓰는 주소입니다.

메시지에는 태스크 제목과 링크만 들어가며 설명이나 댓글 내용은 포함되지 않습니다. 전송은 DB 대기열에 쌓이고, 실패하면 1분, 5분, 30분, 2시간 뒤에 다시 시도한 뒤 포기합니다. 웹훅 주소는 비밀값이지만 DB에 평문으로 저장되며, 설정 화면에는 주소의 끝부분만 표시됩니다.

## 상태 확인, 보관 기간, 백업과 복구

`GET /api/health/ready`는 DB 연결과 함께 백그라운드 작업(정리, 마감 알림, 외부 알림 전달, 반복 작업)이 최근에 동작했는지 확인하며, 하나라도 지연되면 503을 반환합니다. 로드 밸런서나 오케스트레이터의 점검에 사용하세요. 문서 기능을 켜면 문서 처리 작업자(별도 컨테이너)와 프로젝트 개요 생성도 표시되며, 이들이 멈추면 `warnings`에만 나타나고 503은 반환하지 않습니다(로그인과 작업은 계속 동작하므로). 시스템 관리자는 계정 메뉴의 **시스템 상태**에서 같은 정보를 볼 수 있습니다. 모든 응답에는 `X-Request-ID` 헤더가 붙고(유효한 요청 값은 그대로 사용), `TASKLINE_JSON_LOGS=true`이면 로그에도 기록됩니다. Compose 서비스는 자동으로 재시작되며(`restart: unless-stopped`), 문서 처리 작업자는 DB가 잠시 응답하지 않으면 간격을 늘려 가며(최대 1분) 다시 시도합니다.

API를 재시작하면 이전 정상 응답이 오래된 내부 작업에 90초의 유예 시간을 줍니다. 정리 작업은 즉시 시작합니다. 문서 기능을 끄더라도 외부 첨부 저장소를 사용하면 문서 워커가 필요합니다. 워커 지연은 API를 차단하지 않고 경고로 표시됩니다. 예약 실행 시 `python -m backend.document_search worker --once`는 DB 연결 실패 등 예기치 않은 오류가 발생하면 0이 아닌 종료 코드를 반환합니다.

**시스템 상태**에서 워커의 최근 정상 응답과 실제 작업 대기·처리·실패 건수를 따로 확인하세요. 문서를 사용하는 활성 프로젝트의 현재 문서 버전과 프로젝트별 최신 개요 작업을 집계합니다. 보관만 가능한 형식은 실패에 포함하지 않습니다. **최근 성공**은 집계 대상 중 마지막으로 완료된 작업의 시각입니다. 문제를 해결한 뒤 **새로고침**을 누르세요.

감사 로그는 기본 730일(최소 30일, `TASKLINE_AUDIT_RETENTION_DAYS`), 앱 내 알림은 기본 90일(최소 1일, `TASKLINE_NOTIFICATION_RETENTION_DAYS`) 보관합니다.

요청 하나의 DB 명령이 30초(`TASKLINE_DB_STATEMENT_TIMEOUT`)를 넘거나 잠금을 10초(`TASKLINE_DB_LOCK_TIMEOUT`) 넘게 기다리면 503으로 중단되며 다시 시도할 수 있습니다. 단위는 초이고 `0`이면 제한하지 않습니다. 백그라운드 작업, 마이그레이션, 백업에는 적용되지 않습니다.

Compose는 컨테이너별로 로그를 최대 50MB(10MB 파일 5개)까지 보관합니다. 다른 로그 드라이버를 쓰려면 별도 Compose override 파일에서 `logging`을 바꾸세요.

### 자동 백업

`compose.yaml`의 `backup` 서비스가 매일 18:00 UTC(한국 시간 새벽 3시)에 DB와 로컬에 저장된 문서 파일을 `./backups`에 저장하고 최근 14개를 보관합니다. 따로 켤 필요가 없습니다. 저장한 백업을 끝까지 읽어 본 뒤에만 완료로 처리하며, 바뀌지 않은 문서는 하드 링크로 저장해 공간을 더 쓰지 않습니다.

**같은 디스크에 있는 백업은 디스크가 고장 나면 함께 사라집니다.** `TASKLINE_BACKUP_DIR`을 다른 디스크나 마운트한 네트워크 저장소로 지정하거나, 백업 폴더를 정기적으로 다른 서버에 복사하세요.

| 변수(셸 또는 Compose `.env`) | 기본값 | 용도 |
|---|---|---|
| `TASKLINE_BACKUP_DIR` | `./backups` | 백업을 저장할 호스트 폴더 |
| `TASKLINE_BACKUP_TIME` | `18:00` | 매일 시작 시각(UTC) |
| `TASKLINE_BACKUP_KEEP` | `14` | 보관할 백업 개수 |
| `TASKLINE_BACKUP_ENABLED` | `true`(외부 DB 구성은 `false`) | `false`이면 예약 백업을 끔 |

백업에 실패하면 15분마다 다시 시도하며 이전 백업은 지우지 않습니다. **시스템 상태**에서 마지막 성공 시각을 볼 수 있고, 36시간이 지나면 지연으로 표시됩니다. 모니터링을 쓴다면 `taskline_job_ok{job="backup"} == 0`에 경보를 설정하세요.

```sh
scripts/backup                              # 지금 백업(예: 업그레이드 전)
scripts/restore                             # 백업 목록 보기
scripts/restore taskline-20260101-180000Z
```

버전 2는 `manifest.json`에 크기와 개수를 저장하고 `SHA256SUMS`에 이 파일과 DB 덤프, 모든 로컬 파일의 SHA-256 값을 기록합니다. 복원 시 `TASKLINE_DOCUMENT_STORAGE`를 백업 당시와 동일하게 설정하세요. 파일시스템은 덤프와 동일한 시점의 DB 참조를 확인하고 DB 교체 전 다시 검사합니다. S3 객체는 별도 백업하고 먼저 복원하세요. 체크섬은 손상을 탐지하지만 출처를 보증하지 않습니다.

복사 실패나 파일 충돌 시 현재 DB가 유지됩니다. 저장 공간을 확인하고 신뢰할 수 있는 사본에서 일치하는 파일을 확보한 뒤 다시 시도하세요. 실패한 복원으로 추가 파일이 남을 수 있습니다. 운영 파일을 임의로 삭제하지 마세요. 구형 디렉터리와 단일 덤프는 격리 환경에서 파일을 직접 검증한 뒤 `scripts/restore --allow-legacy <이름 또는 파일>`로 복원하세요.

`scripts/restore`는 백업을 검사하고 확인을 받은 뒤 API, 문서 워커, 백업 서비스를 멈추고, 끝나면 실행 중이던 서비스를 다시 시작합니다. 새 DB에 먼저 복원하고 성공했을 때만 교체하므로 복구에 실패해도 현재 데이터는 그대로입니다. 이전 DB는 다음 복구 때까지 `taskline_before_restore`로 남습니다. 필요 없어지면 `docker compose exec db dropdb -U taskline taskline_before_restore`로 삭제하세요. 문서 파일은 없는 것만 채우고 기존 파일은 바꾸지 않습니다. 시작 시 스키마 마이그레이션은 `TASKLINE_AUTO_MIGRATE`가 켜져 있을 때만 적용됩니다.

다음은 백업에 포함되지 않으므로 따로 보관하세요.

- **S3에 저장한 문서와 첨부파일.** 버킷의 버전 관리나 복제를 켜세요.
- **환경 파일.** 특히 `TASKLINE_SECRET_KEY`가 없으면 복구한 뒤 2단계 인증 사용자가 로그인할 수 없습니다.

`compose.external.yaml`에서는 `TASKLINE_BACKUP_ENABLED=true`를 설정하고 `--profile backup`을 추가하세요. `TASKLINE_BACKUP_IMAGE`(기본 `postgres:17-alpine`)의 버전은 DB 서버보다 낮으면 안 됩니다. `scripts/restore`는 외부 DB를 지원하지 않습니다. 제공자의 스냅샷이나 `database.dump`에 `pg_restore --clean --if-exists --no-owner`를 사용하고, 복구하는 동안 모든 API와 워커를 멈춘 뒤 마이그레이션 명령을 실행하세요.

백업에는 세션, API 토큰, 웹훅 주소와 문서가 들어 있으며 암호화되지 않습니다. DB와 같은 수준으로 보호하고, 다른 서버에서 정기적으로 복구를 시험하세요.

## 2단계 인증

로컬 계정 모드에서는 사용자가 인증 앱(TOTP, RFC 6238)으로 로그인을 보호할 수 있습니다. `TASKLINE_SECRET_KEY`에 긴 무작위 값(예: `openssl rand -hex 32`)을 설정해야 켜지며, 이 키가 저장된 비밀값을 암호화합니다. 다른 비밀값과 함께 보관·백업하세요. 키가 바뀌거나 사라지면 2단계 인증을 켠 사용자는 관리자가 초기화(**관리 → 2단계 인증 초기화**)하기 전까지 로그인할 수 없습니다.

- 사용자는 계정 메뉴의 **2단계 인증**에서 비밀번호 확인 후 앱에 키를 추가하고 코드를 입력해 켭니다. 한 번만 보여 주는 복구 코드 10개를 받습니다.
- 잘못된 코드는 로그인 시도당 5회, 계정당 15분에 10회로 제한됩니다. 같은 코드는 두 번 쓸 수 없습니다.
- 비밀번호 재설정은 2단계 인증을 해제하지 않습니다. SSO 모드에서는 ID 제공자가 담당합니다.
- 2단계 인증 사용자가 있는데 `TASKLINE_SECRET_KEY`를 제거하면 검사를 건너뛰지 않고 로그인이 서비스 오류로 실패합니다.

## 배포 전 확인

GitHub Actions의 `release-ready`가 통과한 커밋만 배포하세요. 이 검사는 백엔드·프런트엔드·Chromium·pgvector 확인이 모두 성공해야 통과합니다. 병합을 막으려면 저장소 규칙에서 `release-ready`를 필수 상태 검사로 지정하세요. 이 작업 자체가 배포를 실행하지는 않습니다.

프로젝트 기능관리의 **모델 연결 테스트**는 기본 응답을, **도구 호출 테스트**는 자동 도구 호출을 각각 확인합니다. 두 테스트 모두 프로젝트 데이터를 보내거나 반환된 도구를 실행하지 않습니다. 실제 스테이징 모델로 문서 검색부터 작업 승인까지도 한 번 확인하세요.

### 운영 상태와 데이터 보호

마이그레이션을 먼저 실행하고 API, 워커, 백업 서비스를 함께 업데이트하세요. 연결된 태그를 유지하고 미사용 태그를 정리하며 알림 처리 토큰, 실패 시각과 백업 기록을 추가합니다. 과거 알림 실패 시각이 없으면 24시간 집계에 생성 시각을 사용합니다. 웹훅 수신 측은 `Idempotency-Key`로 중복을 제거하세요. 메일 재시도에는 같은 `Message-ID`를 사용합니다. 네트워크 단절로 수신 여부가 불분명하면 중복될 수 있습니다.
