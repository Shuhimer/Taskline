# 社内ログインとディレクトリの連携

[English](internal-directory.md) · [한국어](internal-directory.ko.md) · [インストール](install.ja.md) · [REST と MCP](integrations.ja.md)

外部ログインとプロジェクトのメンバー検索ディレクトリは別々に設定します。両者のアカウントはメールアドレスではなく、完全に一致する安定した `issuer` と `subject` で識別します。サービスに HTTPS を適用し、`COOKIE_SECURE=true` に設定してください。

## ログイン

組み込みの OIDC 認可コードフローには `TASKLINE_AUTH_MODE=oidc`、`TASKLINE_OIDC_ISSUER`、`TASKLINE_OIDC_CLIENT_ID`、`TASKLINE_OIDC_CLIENT_SECRET`、`TASKLINE_OIDC_REDIRECT_URI`、32文字以上のランダムな `TASKLINE_SSO_SESSION_SECRET` が必要です。例えば `https://tasks.example.com/api/auth/sso/callback` を IdP に正確に登録します。OIDC ID トークンには安定した subject、名前、検証済みメール（`email_verified=true`）が必要で、state、nonce、PKCE と issuer が検証されます。

`TASKLINE_AUTH_MODE=local` はローカルログインを維持します。`custom` モードには `TASKLINE_CUSTOM_AUTH_MODULE`、`TASKLINE_OIDC_REDIRECT_URI`、`TASKLINE_SSO_SESSION_SECRET` が必要です。モジュールの `create_provider()` が、非同期の `start(request, redirect_uri, state, nonce)` と `callback(request, redirect_uri, state, nonce)` を持つオブジェクトを返します。前者はリダイレクト URL、後者は `{issuer, subject, name, email}` を返します。独自アダプターはプロトコル、認可コード、本人確認を自ら検証してください。

既存アカウントはメールだけでは自動連携されません。管理者が本人と issuer/subject を別途確認した後、デプロイ先の DB 設定で `backend/` から `python link_identity.py --user-id 123 --issuer ... --subject ...` を実行し、明示的に関連付けます。関連付けた ID には既存アカウントの権限が与えられます。

## ディレクトリアダプター

`TASKLINE_DIRECTORY_PROVIDER` が空の場合、登録済み Taskline アカウントを検索します。独自の値は `module:factory` 形式で、API プロセスからモジュールをインポートできる必要があります。ファクトリーは次の同期メソッドを持つオブジェクトを返します。

- `search(db, *, query, department, cursor)` → `{people: [{key, name, email}], departments: [{key, name}], next_cursor}`。一覧のメールは null 可、カーソルは文字列または null です。選択された `department` の直下の部署のみを返し、未選択時は最上位部署を返します。画面はパンくずと、ページ移動中の部署・検索語を維持します。
- `resolve(db, *, key)` → `{issuer, subject, name, email}` または `None`。メールは必須です。ブラウザーから渡された名前や ID を信用せず、信頼できるディレクトリでキーを再確認してください。issuer と subject は SSO と正確に一致する必要があります。

検索とメンバー割り当てはプロジェクト管理者のみ実行できます。メンバー API には既存アカウントの `email` または `directory_key` のどちらか一方と `role`（`admin` または `developer`）を送ります。初回ログイン前でもディレクトリ ID の Taskline アカウントが作成される場合があります。ディレクトリの認証と TLS はアダプターの責任です。

## 例の実行と確認

[`examples/internal-directory`](../examples/internal-directory/) は架空の JSON データを使う例です。本番用ディレクトリや認証システムではありません。実際の個人情報や認証情報をリポジトリに入れず、本番環境では信頼できるディレクトリアダプターを使用してください。

[コンテナを使わないインストール](install.ja.md)に従って DB と依存関係を用意し、リポジトリのルートからサンプルをリポジトリ外にコピーしてテスト IdP の issuer/subject に合わせて編集します。

```sh
cp examples/internal-directory/people.example.json /tmp/taskline-directory.json
export TASKLINE_DIRECTORY_PROVIDER=sample_directory:create_provider
export TASKLINE_SAMPLE_DIRECTORY_FILE=/tmp/taskline-directory.json
export PYTHONPATH="$PWD/examples/internal-directory:$PWD/backend${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/uvicorn app:app --app-dir backend --host 127.0.0.1 --port 8000
```

Compose の例を実行するには、リポジトリのルートに次の内容のローカル `compose.internal.yaml` を作成して実行します。API コンテナの非特権ユーザーがファイルを読み取れる必要があります。本番ではサンプルモジュールとデータを置き換えてください。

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

外部 DB の場合は上記コマンドの `compose.yaml` を `compose.external.yaml` に替え、インストールガイドに従って先にマイグレーションします。ホストのパスを `.env` に書くだけではコンテナから見えません。外部 DB の設定とマイグレーションは[インストールガイド](install.ja.md)を参照してください。別の `TASKLINE_ENV_FILE` は Compose の `DATABASE_URL` の補間値には使われません。

`.venv/bin/python examples/internal-directory/test_sample_directory.py -v` で例の検索と解決をテストします。デプロイ後、管理者としてメンバー設定で検索・部署フィルター・割り当てを試し、テストアカウントでログインしてください。管理者以外の検索拒否、削除済みキーの割り当て失敗、SSO とディレクトリの issuer/subject の一致も確認します。トークンや個人情報をログに残さないでください。
