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

Compose 서비스를 종료하려면 `docker compose down`을 실행합니다. PostgreSQL 데이터와 첨부파일은 명명된 `taskline-data` 볼륨에 남아 다음 실행에서도 유지됩니다. `docker compose down -v`는 이 볼륨을 삭제하므로 데이터도 사라집니다. 로컬 개발 서버는 각 터미널에서 Ctrl+C로 종료하며, 데이터는 로컬 PostgreSQL에 남습니다.

## 외부 PostgreSQL 배포

별도로 관리하는 PostgreSQL을 사용할 때는 `compose.external.yaml`을 단독으로 사용합니다. API와 웹만 실행하며 DB는 생성하지 않습니다. DB와 스키마 객체를 생성·변경할 권한이 있는 마이그레이션 계정을 준비하고, 컨테이너에서 접근 가능한 PostgreSQL URI를 보호된 `.env` 또는 환경의 `DATABASE_URL`에 설정하세요. DB에 맞는 TLS와 인증서를 구성합니다. `sslmode=verify-full`을 사용하려면 API 컨테이너가 신뢰하는 CA가 필요합니다. 자격 증명은 커밋하지 마세요.

외부 구성의 `TASKLINE_AUTO_MIGRATE` 기본값은 `false`입니다. 새 릴리스 시작 전 마이그레이션 계정으로 실행한 뒤 API에 런타임 계정 정보를 설정합니다.

```sh
docker compose -f compose.external.yaml build api
docker compose -f compose.external.yaml run --rm --no-deps api python migrate.py
docker compose -f compose.external.yaml up --build -d
```

마이그레이션은 `DATABASE_URL`(직접 실행 시 표준 PostgreSQL `PG*` 변수도 가능)을 사용해 advisory lock과 트랜잭션 안에서 `backend/schema.sql`을 적용하며 실패 시 오류로 종료합니다. 업그레이드 전 DB를 백업하고 각 릴리스에서 API 실행 전에 마이그레이션하세요. 런타임 계정에 마이그레이션된 테이블과 시퀀스에 필요한 권한을 부여합니다. 시작 시 마이그레이션을 꺼도 API의 일반 작업과 이력 정리에 DB 접근이 필요합니다. 외부 DB의 데이터와 백업은 Compose 밖에서 관리하며 `down`으로 삭제되지 않습니다.

컨테이너 없이 실행할 때는 같은 DB 접속 설정으로 `.venv/bin/python backend/migrate.py`를 실행하고 API 프로세스에 `TASKLINE_AUTO_MIGRATE=false`를 설정하세요. 로컬 Compose와 직접 API 실행의 기본값은 기존처럼 `true`입니다. `.env`에 이 변수를 지정하면 외부 Compose의 기본값도 덮어씁니다.

두 Compose 구성은 API 환경 변수를 선택적으로 `.env` 또는 `TASKLINE_ENV_FILE`로 지정한 파일에서 읽습니다. `DATABASE_URL`, `TASKLINE_AUTO_MIGRATE`, 포트처럼 Compose가 치환하는 값은 셸 환경 또는 Compose의 `.env`에 지정해야 하며 `TASKLINE_ENV_FILE`만으로는 치환되지 않습니다. Compose에 명시된 환경 항목이 API 환경 파일보다 우선합니다.
