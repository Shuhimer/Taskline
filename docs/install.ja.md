# インストールと実行

[English](install.md) | [한국어](install.ko.md)

Taskline は React フロントエンド、FastAPI サーバー、PostgreSQL で構成されます。特に指定がなければ、以下のコマンドはリポジトリのルートで実行します。機能と操作は[ユーザーガイド](user-guide.ja.md)を参照してください。

初めてインストールする場合はソースを取得します。

```sh
git clone https://github.com/Shuhimer/taskline.git
cd taskline
```

## Docker Compose で実行

Docker と Docker Compose が必要です。設定を変更する場合はサンプルをコピーして `.env` を編集します。

```sh
cp .env.example .env
docker compose up --build -d
```

`.env` がなければ Compose の既定値を使用します。データベースの準備後に API と Web が順に起動します。[http://localhost:8080](http://localhost:8080) を開いてください。起動時に API がデータベースのスキーマを作成または更新します。

外部エージェントが利用する場合は、エージェントからアクセスできるドメインのルートに Web アプリを配置し、同じドメインの `/api/` リクエストを API に転送してください。標準の Compose の Nginx 設定はこのパスを処理します。接続ガイドはブラウザーのアドレスを使用します。

### 設定

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | `taskline_dev` | Compose PostgreSQL のパスワード |
| `BIND_ADDRESS` | `127.0.0.1` | Web サービスが待ち受けるホストアドレス |
| `PORT` | `8080` | Web サービスのホストポート |
| `SIGNUP_CODE` | 空 | 設定すると登録に必要なチームコード |
| `COOKIE_SECURE` | `false` | `true` の場合、セッション Cookie を HTTPS のみで送信 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI 互換 API のルート |
| `OPENAI_MODEL` | 空 | モデル ID。空の場合 AI 機能は無効 |
| `OPENAI_API_KEY` | 空 | プロバイダーの API キー。不要なサーバーでは空にできる |

共有サーバーでは HTTPS、強力な `POSTGRES_PASSWORD`、`SIGNUP_CODE`、`COOKIE_SECURE=true` を設定してください。外部接続が必要な場合は `BIND_ADDRESS` も環境に合わせて変更します。AI モデルは Chat Completions の function calling に対応する必要があり、質問と取得された業務データは設定したプロバイダーに送信されます。設定変更後は `docker compose up -d` でコンテナを再作成します。既存 DB ボリュームのパスワードは `.env` の変更だけでは更新されないため、DB アカウントのパスワードも別途変更してください。

## コンテナを使わないローカル開発

基準環境は PostgreSQL 16、Python 3.12、Node.js 22 で、以下は Bash のコマンドです。PostgreSQL 管理者権限でロールと DB を一度作成し、プロンプトでパスワードを入力します。

```sh
createuser --pwprompt taskline
createdb --owner=taskline taskline
```

最初のターミナルで API を起動します。DB 接続情報と任意の設定は API プロセスの環境変数として渡します。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=taskline PGUSER=taskline
read -rsp "PostgreSQL password: " PGPASSWORD
export PGPASSWORD
printf '\n'
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 18081
```

別のターミナルでフロントエンドを起動します。`API_TARGET` は Vite が `/api` リクエストを転送する API アドレスです。

```sh
cd frontend
npm ci
API_TARGET=http://127.0.0.1:18081 npm run dev -- --host 127.0.0.1 --port 5173
```

[http://127.0.0.1:5173](http://127.0.0.1:5173) を開きます。ポートが使用中の場合は Vite が表示したアドレスを使ってください。ローカル API にも `SIGNUP_CODE`、`COOKIE_SECURE`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_KEY` を環境変数として設定できます。`COOKIE_SECURE=true` は HTTPS 接続で使用します。

## 最初の管理者を指定

まず Web 画面でアカウントを登録し、運用者が信頼できるアカウントのメールアドレスを指定します。

```sh
docker compose exec api python grant_admin.py admin@example.com
```

コンテナを使わない場合は、API と同じ PostgreSQL 環境変数を設定したターミナルから次を実行します。

```sh
.venv/bin/python backend/grant_admin.py admin@example.com
```

メールアドレスを登録済みアカウントのものに置き換えます。そのアカウントで画面を更新するとプロジェクトを作成でき、ホームのグローバル権限管理から他のアカウントに作成権限を付与できます。

## 動作確認と終了

Compose では `docker compose ps` でサービスの状態を確認し、[ヘルスチェック](http://localhost:8080/api/health)が `{"status":"ok"}` を返すことを確認します。ログは `docker compose logs api` で確認できます。ローカル開発のヘルスチェックは [http://127.0.0.1:18081/api/health](http://127.0.0.1:18081/api/health) です。API ドキュメントは各アドレスの `/api/docs` で参照できます。

Compose サービスは `docker compose down` で停止します。PostgreSQL のデータと添付ファイルは名前付きボリューム `taskline-data` に残り、次回も使用できます。`docker compose down -v` はボリュームとデータを削除します。ローカル開発サーバーは各ターミナルで Ctrl+C を押して停止し、データはローカル PostgreSQL に残ります。

## 外部 PostgreSQL へのデプロイ

別管理の PostgreSQL を使用する場合は `compose.external.yaml` を単独で使用します。API と Web のみを起動し、DB は作成しません。DB とスキーマ内のオブジェクトを作成・変更できるマイグレーション用アカウントを用意し、コンテナから到達できる PostgreSQL URI を保護された `.env` または環境の `DATABASE_URL` に設定します。DB に適した TLS と証明書を構成してください。`sslmode=verify-full` には API コンテナが信頼する CA が必要です。認証情報をコミットしないでください。

外部構成の `TASKLINE_AUTO_MIGRATE` の既定値は `false` です。新しいリリースの起動前にマイグレーション用アカウントで実行し、その後 API に実行用アカウントを設定します。

```sh
docker compose -f compose.external.yaml build api
docker compose -f compose.external.yaml run --rm --no-deps api python migrate.py
docker compose -f compose.external.yaml up --build -d
```

マイグレーションは `DATABASE_URL`（直接実行時は標準の PostgreSQL `PG*` 変数も使用可能）を使い、アドバイザリロックとトランザクション内で `backend/schema.sql` を適用し、失敗時はエラーで終了します。アップグレード前に DB をバックアップし、各リリースで API を起動する前に実行してください。実行用アカウントには移行済みテーブルとシーケンスへの必要な権限を付与します。起動時のマイグレーションを無効にしても通常の操作と履歴の整理には DB アクセスが必要です。外部 DB のデータとバックアップは Compose の外で管理され、`down` では削除されません。

コンテナを使わない場合は同じ DB 接続設定で `.venv/bin/python backend/migrate.py` を実行し、API プロセスに `TASKLINE_AUTO_MIGRATE=false` を設定します。ローカル Compose と直接 API 起動の既定値は従来どおり `true` です。`.env` で変数を指定すると外部 Compose の既定値も上書きされます。

両 Compose 構成は API の環境変数を任意の `.env` または `TASKLINE_ENV_FILE` で指定したファイルから読み込みます。`DATABASE_URL`、`TASKLINE_AUTO_MIGRATE`、ポートなど Compose の補間に使う値はシェル環境または Compose の `.env` に指定してください。`TASKLINE_ENV_FILE` だけでは補間されません。Compose の明示的な環境設定は API 環境ファイルより優先されます。

## 監視

API 環境ファイルに `TASKLINE_METRICS_TOKEN` を設定すると、`Authorization: Bearer <token>` で `GET /api/metrics`（Prometheus 形式）を参照できます。バックグラウンドジョブの状態、文書インデックスの待機と失敗、外部通知の待機と失敗、エラーのある繰り返しルールの件数を提供します。`taskline_job_ok == 0` にアラートを設定してください。

## オプション: プロジェクト文書

文書機能は既定で無効です。API 環境ファイルに `TASKLINE_DOCUMENTS_ENABLED=true` を設定し、`docker compose --profile documents up --build -d` でワーカーを起動します。外部 DB はマイグレーション後に `docker compose -f compose.external.yaml --profile documents up --build -d` を使用します。API とワーカーには同じ DB、保存先設定、認証情報が必要です。ワーカーは API の準備後に文書インデックスのジョブを処理します。

サービスを有効にした後、プロジェクト所有者または管理者がプロジェクトごとに文書機能を有効にします。旧バージョンから更新すると、文書や Wiki のデータがあるプロジェクトは従来の設定を維持します。空のプロジェクトは、以前有効にしていた場合も無効になります。

`TASKLINE_DOCUMENT_STORAGE` の既定値は `s3` です。`TASKLINE_DOCUMENT_BUCKET`、`TASKLINE_DOCUMENT_REGION` と、S3 互換サーバーの場合は `TASKLINE_DOCUMENT_ENDPOINT` を設定します。保護された API 環境ファイルに `AWS_ACCESS_KEY_ID`、`AWS_SECRET_ACCESS_KEY`、必要なら `AWS_SESSION_TOKEN` を指定するか、適切な AWS 認証プロバイダーを使用します。バケットとアクセス方針は別途用意してください。ファイルシステム保存は `TASKLINE_DOCUMENT_STORAGE=filesystem` を指定し、`TASKLINE_DOCUMENT_DIR` の既定値は `/var/lib/taskline/documents` です。Compose の API とワーカーは同じ名前付きボリュームをそのパスにマウントします。パス変更時はシェル環境または Compose の `.env` と API 環境ファイルの両方に設定します。既定のイメージ内パスはアプリユーザーが書き込めますが、変更先や既存ボリュームの権限は別途確認してください。文書オブジェクトと DB は一緒にバックアップします。`docker compose down -v` はファイルシステム文書を含むローカルボリュームを削除します。

Taskline は現在の版を含む文書ごとの最新3バージョンを保持します。新しい版が受理されると、超過した版のメタデータ、ジョブ、抽出本文は削除され、原本オブジェクトはワーカーの削除キューに入ります。既存文書に3版を超える版がある場合もワーカーがバッチで整理します。削除された版のリンクと引用は利用できません。文書のアーカイブ保持期間は別の設定です。ストレージ提供元のバージョニング、ライフサイクル規則、オブジェクトロック、複製、バックアップに追加のコピーが残る場合があるため、保持と削除の方針を別途設定・確認してください。バックアップの復元により、稼働中のアプリケーションで整理済みの版が戻る場合もあります。

**プロジェクト設定 → 機能管理**で、システム管理者はアシスタントがユーザーの閲覧できる文書、公開済みの Wiki ページとプロジェクト概要を設定済みのモデルに送信することを許可できます。プロジェクト管理者は概要の自動提案を設定できます。既定値はそれぞれ `TASKLINE_DOCUMENT_MODEL_ENABLED` と `TASKLINE_WIKI_ENABLED` で、どちらも初期値は `false` です。プロジェクトごとに変更して保存した値が環境変数より優先されます。

新規文書のインデックス登録は文書ワーカーが行います。既定では、ワーカーが新しい概要生成ジョブを8秒以内に取得しない場合、API が登録済みの本文から提案を生成できます。専用ワーカーのみで生成するには API に `TASKLINE_WIKI_API_FALLBACK=false` を設定してください。

プロジェクト設定にかかわらず、埋め込みと文書のアクセスレベルの推奨にはサーバーの `TASKLINE_DOCUMENT_MODEL_ENABLED=true` が必要です。

外部 MCP による文書アクセスを許可するには、システム管理者が **ホーム → 全体権限管理** で機能を有効にし、プロジェクト管理者が対象プロジェクトごとに **プロジェクト設定 → 機能管理** でアクセスを許可します。どちらも既定ではオフです。変更は PostgreSQL に保存され、API を再起動せずに次の呼び出しから反映されます。アップグレード前に環境変数で有効にしていた場合も、以前の値は引き継がれません。引き続き使用する場合は両方の設定を有効にしてください。

設定を保存した後、利用するトークンで `tools/list` を確認します。[連携ガイド](integrations.ja.md) に参照14種類と承認が必要な変更9種類の例があります。MCP の参照にはチャットモデルが不要です。概要生成にはプロジェクトの両方の AI 設定とモデルが必要です。

キーワード検索、版の比較、リンクの参照には PostgreSQL だけを使い、pgvector や別のグラフ DB は不要です。標準の Compose DB イメージには pgvector が含まれません。キーワード検索のみなら埋め込みモデルは未設定にします。意味検索を有効にする前に pgvector を導入してください。埋め込みプロバイダーには本文と検索語が送信されます。

オプションの意味検索には `TASKLINE_DOCUMENT_EMBEDDINGS_MODEL` と `TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS`（モデル使用時に必須、1–16000）が必要で、`OPENAI_BASE_URL` と `OPENAI_API_KEY` を使用します。PostgreSQL に pgvector が必要です。アプリのマイグレーション後、DB とモデルの設定を使ってベクトルスキーマを初期化し再インデックスします。

```sh
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py init
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py reindex
```

インデックス作業は DB に残り、成功するまで再試行されます。埋め込みプロバイダーの停止中にアップロードした文書も、復旧後に意味検索へ追加されます。障害中、ワーカーは 1〜15 分間隔で確認し、失敗した文書は少なくとも 1 時間ごと、プロバイダーが拒否し続ける文書は少なくとも 1 日ごとに再試行します。**システム状態** で待機中と失敗の件数を確認でき、監視では `taskline_semantic_jobs_failed` を利用できます。モデルや次元数を変更したとき、すべてをすぐに再試行したいとき、また自動再試行のないバージョンからアップグレードした後に一度、`reindex` を実行してください。以前の失敗は記録されていないためです。未処理の文書が残っている場合はエラーで終了します。

外部 PostgreSQL の場合は `docker compose` の後に `-f compose.external.yaml` を追加します。初期化には拡張とスキーマの権限が必要です。管理 DB の要件に応じて拡張を事前に用意してください。埋め込み対象の文書内容は設定したプロバイダーに送信されます。

アーカイブした文書の保持期間は既定で 30 日です。`TASKLINE_DOCUMENT_RETENTION_DAYS` で変更でき、最小は 1 日です。ワーカーが期限後の文書レコードとオブジェクトの削除を予約・再試行するため、クリーンアップにはワーカーを稼働させてください。ストレージのバージョン管理とバックアップには別の保持ポリシーが適用されます。

Wiki の提案を自動生成するにはサーバーとプロジェクトで文書を有効にし、上記の両方のプロジェクト設定をオンにして、`OPENAI_MODEL` を設定し、文書ワーカーを起動します。 Compose を使用しない場合は、API と同じ仮想環境と設定でリポジトリのルートから `python -m backend.document_search worker` を実行します。

文書のレベルはプロジェクトへのアクセスを前提とした全員、開発者（既定）、管理者です。変更できるのは現在もプロジェクトメンバーである文書作成者または実効プロジェクト管理者です。全員レベルは公開受付プロジェクトのゲストに現在版を許可し、版が変わっても維持されます。開発者文書の従来の明示的共有は現在のファイル 1 版に固定されます。プロジェクト文書が有効で、配備環境に `TASKLINE_DOCUMENT_MODEL_ENABLED=true` と `OPENAI_MODEL` が設定されている場合、ワーカーは既存文書を含むインデックス済み現在版のレベルを自動で推奨しますが、推奨が権限を変更することはありません。AI が生成するプロジェクト概要の公開は管理者が行い、出典にも読者の文書権限が適用されます。

出典依存関係の追跡導入前に作成された Wiki の下書き、提案、公開ページ、版履歴は出典権限を確認できないため、管理者を含め非表示になります。プロジェクト管理者は現在アクセス可能な出典から提案を再生成し、レビュー・適用して再公開できます。新しい版はモデルへの全入力を追跡します。

ユーザー作成の Wiki ページは生成されたプロジェクト概要とは別です。プロジェクトメンバーが下書きを作り、作成者と実効管理者が公開できます。プロジェクトにアクセスできる全員への公開には管理者権限が必要です。アップロードまたは文書から取得した Wiki 画像は非公開のプロジェクトストレージを使用し、取得のたびに権限を確認します。画像オブジェクトを DB と一緒にバックアップしてください。リンクが維持されても、後のアクセス権変更は回避できません。

## 外部通知（Webhook とメール）

通知は標準では Taskline の中だけに表示されます。運用者は、Slack 互換の Webhook やメールでも通知を受け取れるように設定できます。どちらも標準では無効です。

- `TASKLINE_NOTIFY_WEBHOOKS=true` にすると、ユーザーが **通知 → 配信設定** で Webhook アドレスを登録できます。公開された `https://` のアドレスのみ受け付け、プライベート／ループバック／リンクローカルのアドレスは拒否します。リダイレクトは追わず、配信のたびにアドレスを一度だけ解決するため、内部ホストにすり替えられません。（`TASKLINE_WEBHOOK_ALLOW_PRIVATE=true` はローカルテスト専用です。）
- `TASKLINE_SMTP_HOST`（および `TASKLINE_SMTP_PORT`、`TASKLINE_SMTP_SECURITY`、`TASKLINE_SMTP_USER`、`TASKLINE_SMTP_PASSWORD`、`TASKLINE_SMTP_FROM`）を設定すると、アカウントのメールアドレスに送信します。
- `TASKLINE_PUBLIC_URL` はメッセージ内のリンクに使うアドレスです。

メッセージにはタスク名とリンクだけが含まれ、説明やコメント本文は含まれません。配信は DB のキューに積まれ、失敗すると 1 分・5 分・30 分・2 時間後に再試行し、その後は諦めます。Webhook アドレスは秘密情報ですが DB には平文で保存され、設定画面には末尾だけが表示されます。

## ヘルスチェック、保存期間、バックアップ、復元

`GET /api/health/ready` は DB 接続に加えて、バックグラウンドジョブ（クリーンアップ、期限リマインダー、外部通知の配信、繰り返しタスク）が最近動作したかを確認し、1つでも遅延していれば 503 を返します。ロードバランサーやオーケストレーターの監視に使えます。ドキュメント機能を有効にすると、ドキュメント処理ワーカー（別コンテナ）とプロジェクト概要の生成も表示されます。これらが止まっても `warnings` に出るだけで 503 にはなりません（サインインとタスクは動作し続けるため）。システム管理者はアカウントメニューの **システム状態** で同じ情報を確認できます。すべてのレスポンスに `X-Request-ID` ヘッダーが付き（有効なリクエスト値はそのまま使用）、`TASKLINE_JSON_LOGS=true` ならログにも記録されます。Compose のサービスは自動的に再起動し（`restart: unless-stopped`）、ドキュメント処理ワーカーは DB が一時的に応答しない場合、間隔を延ばしながら（最大1分）再試行します。

API の再起動時、前回の正常応答が古い内部ジョブには 90 秒の猶予があります。クリーンアップは直ちに開始します。文書機能が無効でも、添付ファイルを外部に保存する場合は文書ワーカーが必要です。ワーカーの遅延は警告として表示され、API は利用できます。定期実行時に `python -m backend.document_search worker --once` は DB 接続障害などの予期しないエラーで 0 以外の終了コードを返します。

**システム状態** ではワーカーの正常応答と各ジョブの待機・実行・失敗件数を別々に確認できます。文書機能が有効なアクティブプロジェクトの現行版と各プロジェクトの最新の概要ジョブが対象です。保管専用の形式は失敗に含めません。**最終成功** は対象のジョブが最後に成功した時刻です。問題の解決後に **更新** を選択してください。

監査ログは既定で 730 日（最小 30 日、`TASKLINE_AUDIT_RETENTION_DAYS`）、アプリ内通知は既定で 90 日（最小 1 日、`TASKLINE_NOTIFICATION_RETENTION_DAYS`）保存します。

リクエスト内の1つの DB 文が 30 秒（`TASKLINE_DB_STATEMENT_TIMEOUT`）を超えるか、ロックを 10 秒（`TASKLINE_DB_LOCK_TIMEOUT`）を超えて待つと、503 で中断され、再試行できます。単位は秒で、`0` は無制限です。バックグラウンドジョブ、マイグレーション、バックアップには適用されません。

Compose はコンテナごとにログを最大 50 MB（10 MB × 5 ファイル）保持します。別のログドライバーを使う場合は、Compose の override ファイルで `logging` を変更してください。

### 自動バックアップ

`compose.yaml` の `backup` サービスが、毎日 18:00 UTC（日本時間 午前3時）に DB とローカル保存の文書ファイルを `./backups` に保存し、最新の14件を保持します。有効化の操作は不要です。保存したバックアップを最後まで読み取れた場合だけ完了とし、変更のない文書はハードリンクで保存するため容量は増えません。

**同じディスク上のバックアップは、ディスクの故障で一緒に失われます。** `TASKLINE_BACKUP_DIR` に別のディスクやマウント済みのネットワークストレージを指定するか、定期的に別のサーバーへコピーしてください。

| 変数（シェルまたは Compose の `.env`） | 既定値 | 用途 |
|---|---|---|
| `TASKLINE_BACKUP_DIR` | `./backups` | 保存先のホストディレクトリ |
| `TASKLINE_BACKUP_TIME` | `18:00` | 毎日の開始時刻（UTC） |
| `TASKLINE_BACKUP_KEEP` | `14` | 保持する件数 |
| `TASKLINE_BACKUP_ENABLED` | `true`（外部 DB 構成は `false`） | `false` で定期実行を停止 |

失敗した場合は15分ごとに再試行し、以前のバックアップは削除しません。**システム状態** で最後に成功した時刻を確認でき、36時間を過ぎると遅延と表示されます。監視を使う場合は `taskline_job_ok{job="backup"} == 0` にアラートを設定してください。

```sh
scripts/backup                              # 今すぐバックアップ（アップグレード前など）
scripts/restore                             # 一覧を表示
scripts/restore taskline-20260101-180000Z
```

バージョン 2 はサイズと件数を `manifest.json` に、同ファイル、DB ダンプ、全ローカルファイルの SHA-256 を `SHA256SUMS` に記録します。復元時の `TASKLINE_DOCUMENT_STORAGE` は作成時と同じ値にします。ファイルシステムではダンプと同一時点の DB 参照を確認し、切り替え前に再確認します。S3 は別途バックアップし先に復元してください。チェックサムだけでは出所を保証できません。

コピー失敗やファイル競合時は現行 DB が維持されます。ボリュームを確認し、信頼できるコピーから一致するファイルを入手して再試行してください。追加ファイルが残る場合があります。運用中のファイルは削除しないでください。旧形式と単独ダンプは隔離環境で別途検証し、`scripts/restore --allow-legacy <名前またはファイル>` で復元します。

`scripts/restore` はバックアップを検査し、確認の後で API、文書ワーカー、バックアップサービスを停止し、終了後に動作していたサービスを再起動します。新しい DB に復元し、成功した場合だけ入れ替えるため、失敗しても現在のデータは残ります。以前の DB は次の復元まで `taskline_before_restore` として残ります。不要になったら `docker compose exec db dropdb -U taskline taskline_before_restore` で削除してください。文書ファイルは不足分だけを追加し、既存のファイルは変更しません。起動時のスキーマ移行は `TASKLINE_AUTO_MIGRATE` が有効な場合だけ実行されます。

次のものは含まれないため、別途保管してください。

- **S3 に保存した文書と添付ファイル。** バケットのバージョニングまたはレプリケーションを有効にしてください。
- **環境ファイル。** 特に `TASKLINE_SECRET_KEY` がないと、復元後に2段階認証の利用者がサインインできません。

`compose.external.yaml` では `TASKLINE_BACKUP_ENABLED=true` を設定し、`--profile backup` を追加します。`TASKLINE_BACKUP_IMAGE`（既定 `postgres:17-alpine`）は DB サーバーより古いバージョンにできません。`scripts/restore` は外部 DB に対応していません。プロバイダーのスナップショット、または `database.dump` に対する `pg_restore --clean --if-exists --no-owner` を使い、復元中はすべての API とワーカーを停止し、その後にマイグレーションコマンドを実行してください。

バックアップにはセッション、API トークン、Webhook アドレス、文書が含まれ、暗号化されません。DB と同じレベルで保護し、別のサーバーで定期的に復元を試してください。

## 2段階認証

ローカルアカウントモードでは、認証アプリ（TOTP、RFC 6238）でサインインを保護できます。`TASKLINE_SECRET_KEY` に長いランダム値（例: `openssl rand -hex 32`）を設定すると有効になり、このキーが保存された秘密情報を暗号化します。他の秘密情報と一緒に保管・バックアップしてください。キーが変わる、または失われると、2段階認証を有効にした人は管理者がリセット（**管理 → 2段階認証のリセット**）するまでサインインできません。

- ユーザーはアカウントメニューの **2段階認証** でパスワードを確認し、アプリにキーを追加してコードを入力します。1回だけ表示されるリカバリーコードを10個受け取ります。
- 誤ったコードは、サインイン試行ごとに5回、アカウントごとに15分で10回まで。同じコードは2回使えません。
- パスワード再設定では2段階認証は解除されません。SSOモードではIDプロバイダーが担当します。
- 利用者がいる状態で `TASKLINE_SECRET_KEY` を外すと、確認を省略せずサインインがサービスエラーになります。

### 運用状況とデータ保護

移行を先に実行し、API、ワーカー、バックアップサービスを一緒に更新します。使用中のタグを保持し、未使用タグを削除し、通知処理トークン、失敗日時、バックアップ結果を追加します。失敗日時がない過去の通知は作成日時で集計します。Webhook 受信側で `Idempotency-Key` を使って重複を排除してください。メール再試行では同じ `Message-ID` を使います。通信障害時は重複する場合があります。
