# 사내 로그인 및 디렉터리 연동

[English](internal-directory.md) · [日本語](internal-directory.ja.md) · [설치](install.ko.md) · [REST 및 MCP](integrations.ko.md)

외부 로그인과 프로젝트 멤버 검색 디렉터리는 별도로 설정합니다. 두 시스템은 이메일이 아니라 정확히 일치하는 안정적인 `issuer`와 `subject`로 계정을 식별합니다. 서비스에 HTTPS를 적용하고 `COOKIE_SECURE=true`로 설정하세요.

## 로그인

기본 OIDC 인증 코드 흐름은 `TASKLINE_AUTH_MODE=oidc`와 `TASKLINE_OIDC_ISSUER`, `TASKLINE_OIDC_CLIENT_ID`, `TASKLINE_OIDC_CLIENT_SECRET`, `TASKLINE_OIDC_REDIRECT_URI`, 32자 이상의 무작위 `TASKLINE_SSO_SESSION_SECRET`이 필요합니다. 예를 들어 `https://tasks.example.com/api/auth/sso/callback`을 IdP에 정확히 등록합니다. OIDC ID 토큰에 안정적인 subject, 이름과 검증된 이메일(`email_verified=true`)이 필요하며 state, nonce, PKCE와 issuer를 검증합니다.

`TASKLINE_AUTH_MODE=local`은 자체 로그인을 유지합니다. `custom` 모드는 `TASKLINE_CUSTOM_AUTH_MODULE`, `TASKLINE_OIDC_REDIRECT_URI`, `TASKLINE_SSO_SESSION_SECRET`을 사용합니다. 모듈의 `create_provider()`는 비동기 `start(request, redirect_uri, state, nonce)`와 `callback(request, redirect_uri, state, nonce)`을 가진 객체를 반환합니다. 전자는 리디렉션 URL을, 후자는 `{issuer, subject, name, email}`을 반환합니다. 사용자 정의 어댑터는 프로토콜, 인증 코드와 신원을 직접 검증해야 합니다.

기존 계정은 이메일만으로 자동 연결하지 않습니다. 운영자가 신원과 issuer/subject를 별도로 확인한 뒤 배포 환경의 DB 설정으로 `backend/`에서 `python link_identity.py --user-id 123 --issuer ... --subject ...`를 실행해 명시적으로 연결할 수 있습니다. 연결된 신원은 기존 계정의 권한을 갖습니다.

## 디렉터리 어댑터

`TASKLINE_DIRECTORY_PROVIDER`가 비어 있으면 등록된 Taskline 계정을 검색합니다. 사용자 정의 값은 `module:factory`이며 API에서 모듈을 가져올 수 있어야 합니다. 팩토리는 동기 메서드 두 개를 반환합니다.

- `search(db, *, query, department, cursor)` → `{people: [{key, name, email}], departments: [{key, name}], next_cursor}`. 목록의 이메일은 null일 수 있고 커서는 문자열 또는 null입니다. 선택한 `department`의 직속 하위 부서만 반환하고 선택이 없으면 최상위 부서를 반환하세요. 화면은 경로를 표시하고 페이징 중 선택한 부서와 검색어를 유지합니다.
- `resolve(db, *, key)` → `{issuer, subject, name, email}` 또는 `None`. 이메일이 필수입니다. 브라우저가 전달한 이름이나 신원을 신뢰하지 말고 신뢰할 수 있는 디렉터리에서 키를 다시 확인하세요. 반환한 issuer와 subject는 SSO와 정확히 일치해야 합니다.

검색과 멤버 배정은 프로젝트 관리자만 할 수 있습니다. 멤버 API에는 기존 계정의 `email` 또는 `directory_key` 중 하나와 `role` (`admin` 또는 `developer`)을 전달합니다. 디렉터리 신원은 첫 로그인 전에도 Taskline 계정으로 생성될 수 있습니다. 디렉터리의 인증과 TLS는 어댑터가 책임집니다.

## 예제 실행 및 확인

[`examples/internal-directory`](../examples/internal-directory/)는 가상의 JSON 데이터로 동작하는 예제입니다. 실사용 디렉터리나 인증 시스템이 아닙니다. 실제 개인정보나 자격 증명을 저장소에 넣지 말고, 운영 환경에는 조직의 신뢰할 수 있는 디렉터리 어댑터를 사용하세요.

[컨테이너 없는 설치](install.ko.md)에 따라 DB와 의존성을 준비한 후 저장소 루트에서 예제 데이터를 저장소 밖으로 복사하고 실제 테스트 IdP의 issuer/subject에 맞게 수정합니다.

```sh
cp examples/internal-directory/people.example.json /tmp/taskline-directory.json
export TASKLINE_DIRECTORY_PROVIDER=sample_directory:create_provider
export TASKLINE_SAMPLE_DIRECTORY_FILE=/tmp/taskline-directory.json
export PYTHONPATH="$PWD/examples/internal-directory:$PWD/backend${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/uvicorn app:app --app-dir backend --host 127.0.0.1 --port 8000
```

Compose 예제를 실행하려면 저장소 루트에 다음 내용의 로컬 `compose.internal.yaml`을 만들고 실행합니다. API 컨테이너의 비특권 사용자가 파일을 읽을 수 있어야 합니다. 운영 시에는 예제 모듈과 데이터를 교체하세요.

```yaml
services:
  api:
    environment:
      TASKLINE_DIRECTORY_PROVIDER: sample_directory:create_provider
      TASKLINE_SAMPLE_DIRECTORY_FILE: /opt/taskline-directory/people.json
      PYTHONPATH: /opt/taskline-directory
    volumes:
      - ./examples/internal-directory/sample_directory.py:/opt/taskline-directory/sample_directory.py:ro
      - ./examples/internal-directory/people.example.json:/opt/taskline-directory/people.json:ro
```

```sh
docker compose -f compose.yaml -f compose.internal.yaml up --build -d
```

외부 DB에서는 위 명령의 `compose.yaml`을 `compose.external.yaml`로 바꾸고 설치 가이드에 따라 먼저 마이그레이션합니다. 호스트 경로만 `.env`에 넣어서는 컨테이너에서 읽을 수 없습니다. 외부 DB 배포와 마이그레이션은 [설치 가이드](install.ko.md)를 따르세요. 별도 `TASKLINE_ENV_FILE`은 Compose의 `DATABASE_URL` 보간값을 제공하지 않습니다.

`.venv/bin/python examples/internal-directory/test_sample_directory.py -v`로 예제 검색과 확인을 시험합니다. 배포 후 관리자로 로그인해 멤버 설정에서 검색·부서 필터·배정을 확인하고 테스트 계정으로 로그인하세요. 비관리자 검색 차단, 삭제된 키의 배정 실패, SSO와 디렉터리의 issuer/subject 일치도 확인합니다. 실제 토큰과 개인정보를 로그에 남기지 마세요.
