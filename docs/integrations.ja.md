# 外部エージェント連携ガイド

[English](integrations.md) | [한국어](integrations.ko.md)

Taskline の「API トークン → 外部エージェント接続ガイド」から、現在のサービスに合ったアドレスと Codex の設定をコピーできます。画面はブラウザーのプロトコル・ホスト・ポート（`window.location.origin`）を使用します。例えば `https://tasks.example.org:8443/projects/7` で開くと MCP アドレスは `https://tasks.example.org:8443/api/mcp` です。外部エージェントがアクセス可能な公開または社内ドメインで画面を開いてください。

| 用途 | 現在のサービスのパス |
| --- | --- |
| REST API | `/api` |
| Swagger UI / OpenAPI スキーマ | `/api/docs` / `/api/openapi.json` |
| MCP（Streamable HTTP） | `/api/mcp` |

RESTおよびMCPクライアントは、`Accept-Language`ヘッダーに`en`、`ko`、`ja`を指定してメッセージの言語を選択できます。既定は英語です。内蔵AIアシスタントは、別の言語を依頼しない限り、選択された言語で回答します。

## API でタスクを作成

Taskline 左下の API トークンからトークンを発行し、外部ツールのサーバーや自動化で `Authorization: Bearer <token>` ヘッダーを使用します。リクエストは発行したユーザーの現在のプロジェクト・タスク権限で実行されます。ローカルアドレスには別のコンピューター上のサービスから直接アクセスできないため、リモート連携には外部サービスが到達できる Taskline のアドレスが必要です。

| メソッドとパス | 機能 |
| --- | --- |
| `GET /api/projects` | プロジェクト一覧と ID を取得 |
| `GET /api/projects?include_metrics=true` | プロジェクトごとの進捗率と遅延件数を取得します。`parent_ids` には閲覧可能な直接の親だけが含まれます。 |
| `PUT /api/admin/project-creation` | 全体管理者がメールアドレスと `allowed` で作成権限を変更 |
| `PUT /api/projects/{project_id}/access` | プロジェクト管理者が `public_intake` で公開受付を変更 |
| `POST /api/projects/{project_id}/members` | `email` と `role`（`admin` または `developer`）でメンバーを割り当て、または役割を変更 |
| `DELETE /api/projects/{project_id}/members/{member_id}` | プロジェクトメンバーを削除 |
| `PUT /api/projects/{project_id}/tasks/{task_id}/schedule` | 省略した日付は維持されます。`planned_start` または `due_date` に `null` を指定すると該当の日付を解除します。 |
| `POST /api/projects` | プロジェクトを作成 |
| `GET /api/projects/{project_id}` | 未終了タスクと全体進捗を取得。完了・却下を含めるには `?include_closed=true` |
| `POST /api/projects/{project_id}/tasks` | タスクを 1 件作成。`parent_id` で既存の親を指定可能 |
| `POST /api/projects/{project_id}/tasks/import` | ファイルインポートと同じ形式の JSON `tasks` 配列を一括登録 |
| `PATCH /api/projects/{project_id}/tasks/{task_id}` | `action` に `claim`、`complete`、`release`、`reject`、`reopen` を指定。かんばんと同じ状態変更ルールが適用される |

```bash
TASKLINE_URL=https://taskline.example.com   # 実際のサービスアドレスに変更
read -rsp "Taskline API token: " TASKLINE_API_TOKEN
printf '\n'

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  "$TASKLINE_URL/api/projects"

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title":"ログイン画面","description":"メールログイン UI を実装"}' \
  "$TASKLINE_URL/api/projects/1/tasks"
```

例のプロジェクト ID `1` は一覧で取得した ID に置き換えます。トークンはツールのサーバーに保管し、ブラウザーに配布するコードには含めないでください。

## 外部 MCP エージェントを接続

外部 MCP クライアントは同じ個人 Bearer トークンを使い、Taskline の `POST /api/mcp` Streamable HTTP エンドポイントに接続します。サーバーはステートレスで、ツールはトークン発行者の現在の権限で実行されます。クライアントがアクセスできるアドレスを使用してください。REST API 契約は `/api/openapi.json`、対話型ドキュメントは `/api/docs` にあります。

例えば Codex を実行する環境でトークンを非表示で入力し、環境変数に設定します。

```bash
read -rsp "Taskline API token: " TASKLINE_API_TOKEN
printf '\n'
export TASKLINE_API_TOKEN
```

Codex の `config.toml` に以下を追加し、URL を実際のアドレスに変更します。

```toml
[mcp_servers.taskline]
url = "https://taskline.example.com/api/mcp"
bearer_token_env_var = "TASKLINE_API_TOKEN"
```

「API トークン → 外部エージェント接続ガイド」から現在のアドレスに合わせた設定をコピーできます。他のクライアントでは Streamable HTTP を選択し、サーバー URL と Bearer ヘッダーを設定します。リモート接続には HTTPS を使用してください。読み取り専用の `projects` ツールで接続を確認できます。空の一覧も正常な応答です。HTTP 401 の場合、トークンの期限・再発行と環境変数の受け渡しを確認します。

接続後、クライアントはツール一覧と入力スキーマを取得できます。パス・クエリ引数は最上位、JSON 本文は `body` に入れます。ID は実際の結果を使い、エラーを確認してください。変更ツールはトークン所有者の現在の権限で直ちに実行されます。

一般的な手順は次のとおりです。

1. `projects` でアクセス可能なプロジェクトと実効ロールを確認します。`project_capabilities` に `{"project_id": 1}` と必要に応じて `"task_id": 42` を渡し、現在の権限を確認します。結果は参考情報であり、変更時には権限とタスクの状態を再検証します。
2. `search_tasks` に `{"project_id": 1, "q": "ログイン", "limit": 25, "offset": 0}` を渡して検索します。`q` はタイトルを検索し、タスク ID、状態、担当者、タグ、親、`root_only`、期限範囲、`include_closed` も指定できます。既定では未終了を取得し、状態を明示すれば終了済みも取得できます。ページサイズは既定25件、最大100件で、次ページには `offset` と `has_more` を使います。`get_task_detail` に `{"project_id": 1, "task_id": 42}` を渡して対象を確認します。MCP の `project_workspace` は1ページ25件なので、`offset` と `task_count` で続きを取得します。
3. `create_task` に `{"project_id": 1, "body": {"title": "ログイン画面"}}` を渡して作成します。他の設定を上書きせず変更するには `update_project_fields` に `{"project_id": 1, "body": {"description": "更新した説明"}}` を渡します。PATCH は対応フィールド（`name`、`description`、`public_intake`）から null 以外を1つ以上必要とし、省略したフィールドは維持します。空の説明は説明を消去します。従来の MCP 名 `project_settings` も同じ部分更新を行い、REST の `PUT /api/projects/{project_id}/settings` は全体置換のままです。`schedule_task` で省略した日付は維持されます。`planned_start` または `due_date` に `null` を指定すると該当の日付を解除します。 `change_task` は任意の項目ではなく状態変更の `action` を受け付けます。

`schedule_task` で同時編集を検出するには `has_base: true` と最後に取得した `base_planned_start`、`base_due_date` を送信します。Wiki の作成者は自分の下書き、プロジェクト管理者は全下書きの `edit_version` を確認できます。`page_id` を省略すると一覧を取得できます。次のページには `next` を `before` として渡します。メタデータのみを返します。409 の場合は最新の下書きを確認してから再度承認を求めてください。
4. 移動前に `transfer_destinations` を確認し、必要に応じて `preview_task_transfer` に `{"project_id": 1, "destination_project_id": 2, "task_ids": [42]}` を渡して影響を確認します。プレビューにはタスク、関連、コメント、添付、履歴、タグの情報が含まれます。`preview_owner_transfer` に `project_id` と `user_id` を渡すと所有権移転も確認できます。実行時には権限と状態が再検証されます。インポートは1〜500件、移動は選択 ID 1〜5,000件までです。プロジェクト・タスク名は最大120文字、説明とコメントは各2,000文字です。

MCP は認証情報・セッションの操作とバイナリ添付の転送を提供しません。原本のアップロード・ダウンロードには認証済み REST を使用します。添付ファイルは空でないことが必要で、1ファイル最大10 MiBです。以下の REST 画像プレビューも利用できます。

トークンは秘密情報ストアで管理し、設定ファイル、ソースコード、チャット、ログに入れないでください。再発行または無効化すると以前のトークンは即座に無効になります。

## 分類用グループ

プロジェクト管理者と開発者は `POST /api/projects/{project_id}/tasks` に `{"title":"認証","task_kind":"group"}` を送信してグループを作成します。MCP では `create_task` に同じ本文を渡します。取得した ID を子タスクの `parent_id` に設定します。グループの日付と優先度は省略します。公開受付の依頼者が作成できるのは通常のタスクのみです。

CSV 出力と JSON 取込では各行に `task_kind` を指定します。省略時は通常のタスクを表す `task` です。グループと子タスクを一括で作成するには `POST /api/projects/{project_id}/tasks/import` または `import_tasks` に次の本文を渡します。

```json
{"tasks":[{"title":"認証","task_kind":"group","depth":0},{"title":"SSO 連携","task_kind":"task","depth":1}]}
```

一覧 API または `search_tasks` で `task_kind=group` や `task_kind=task` を指定すると種類で絞り込めます。検索や詳細の結果では `is_actionable` で実行できる末端タスクを識別し、権限と状態を別途確認します。空のグループでは `is_leaf=true`、`progress=null` の場合があります。グループには期限がなく、作業件数にも含まれません。進捗率は配下の作業から計算します。

種類の変更はプロジェクト管理者のみ可能です。まず `GET /api/projects/{project_id}/tasks/{task_id}` または `get_task_detail` で詳細を取得します。`PUT /api/projects/{project_id}/tasks/{task_id}/kind` の本文に変更先の `task_kind`、現在の種類を `base_kind`、現在の `kind_version` を `base_version` として指定します。グループに変更すると日付は消去され、優先度は初期化されます。HTTP 409 の場合は現在の状態と変更条件を再確認してください。内蔵アシスタントは自動モードでも承認を求めます。MCP では書き込みトークンで `set_task_kind` を呼び出し、利用者の確認後のみ `confirm: true` を指定してください。次の ID とバージョンは取得した値に置き換えてください。

```json
{"project_id":1,"task_id":42,"body":{"task_kind":"group","base_kind":"task","base_version":3},"confirm":true}
```

## プロジェクト階層

両方のプロジェクトの直接の管理者が管理者限定文書を含む権限継承を確認してからリンクします。親を `project_id` に指定します。データは移動しません。MCP のリンクと解除には `confirm: true` が必要です。閲覧可能な有効なプロジェクトだけを対象とし、末端タスクの重複を除き、却下を進捗率から除外します。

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

## プロジェクト間でタスクを移動

`POST /api/projects/{project_id}/tasks/transfer` に `{"destination_project_id": 2, "task_ids": [10, 11]}` を渡します。ID は実際の移動元タスクと移動先プロジェクトのものに置き換えてください。応答には `moved_count` が含まれます。呼び出し元には両プロジェクトでの編集権限が必要です。選択タスクと子孫の ID と履歴は保持され、タグは名前に基づいて移動します。進行中のタスクの担当者が移動先のメンバーでない場合、担当を解除して待機列に戻します。移動対象外のタスクとの関連リンクは削除されます。

勤務表の範囲を切り替えるには `POST /api/projects/{project_id}/roster/toggle/batch` に `{"user_ids":[7,8],"start":"2026-12-01","end":"2026-12-03"}` のように送信します。各セルを1回ずつ同一トランザクションで反転します。メンバー1人の月内の全日を休みにするには `DELETE /api/projects/{project_id}/roster/members/{member_id}/month?month=2026-12-01` を使用します。

認証済み画像プレビューには `GET /api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview` を使用します。展開後 2,000 万ピクセル以下の PNG、JPEG、GIF、WebP を PNG に再エンコードし、アニメーションは最初のフレームを使用します。原本は既存のダウンロード経路で取得できます。

## API とエージェントの文書アクセス

外部文書ツールには、文書機能の全体設定、共有ストレージとワーカー、プロジェクトでの文書有効化が必要です。

外部 MCP による文書アクセスを許可するには、システム管理者が **ホーム → 全体権限管理** で機能を有効にし、プロジェクト管理者が対象プロジェクトごとに **プロジェクト設定 → 機能管理** でアクセスを許可します。どちらも既定ではオフです。変更は PostgreSQL に保存され、API を再起動せずに次の呼び出しから反映されます。ツールが一覧に表示されていても、呼び出しごとに対象プロジェクトの設定、トークンの範囲と所有者の権限が確認されます。接続確認と HTTP ヘッダーは[英語の連携ガイド](integrations.md#check-document-tools)を参照してください。

文書アクセスはまずプロジェクト権限の範囲内です。`access_level` は `everyone`（プロジェクトにアクセス可能なユーザー）、`developer`（プロジェクトの開発者と管理者、既定値）、`admin`（プロジェクト管理者）です。レベルの指定・変更は現在もプロジェクトメンバーである文書作成者または実効プロジェクト管理者が行えます。`everyone` にしても非公開プロジェクトは公開されません。公開受付ゲストは全員レベルの現在版のみを閲覧でき、新版でもレベルは維持され、アーカイブすると非表示になります。開発者レベル文書の従来の明示的ゲスト共有は選択した現在のファイル版に限られ、置換またはアーカイブ時に非表示になります。

`everyone` の指定とその範囲の文書の新版への置換はプロジェクト管理者のみ可能です。管理者以外の作成者はメンバーである間、公開範囲を狭めることだけができます。`create_markdown_document` での作成時は管理者なら `admin`、開発者なら `developer` です。

文書検索、引用、Wiki の出典、エージェントのアクセスは呼び出し元のプロジェクトと文書の権限に従う必要があります。AI が生成するプロジェクト概要の編集・公開にはプロジェクト管理者権限が必要です。内蔵 AI の文書アクセスと外部 MCP の文書アクセスは個別に設定します。[インストール案内](install.ja.md)を参照し、保存したリンクや根拠を使う前に現在の権限と版を再確認してください。

プロジェクト文書が有効で、配備環境に `TASKLINE_DOCUMENT_MODEL_ENABLED=true` と `OPENAI_MODEL` が設定されていれば、ワーカーは既存文書を含むインデックス済み現在版の公開レベルを自動で推奨します。推奨はアクセスレベルを変更せず、変更できるのは現在もプロジェクトメンバーである作成者または実効管理者です。ゲストはアクセス可能な現在版の本文を検索できますが、AI が生成するプロジェクト概要はメンバー専用です。

### 読み取り権限の確認

読み取り専用トークンで `tools/list` と `allowed_tools` を確認します。同じヘッダーで次の例を送り、表に従ってツール名と引数を変更します。ID と版番号は `projects`、文書検索結果、公開ページ一覧から取得してください。プロジェクト概要では `page_id` にプロジェクト ID を指定します。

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

`project.view_roster` を確認してください。MCP と内蔵アシスタントでは `effective=true` が既定です。管理対象者の `working_days` は月曜から金曜を勤務日とし、個別設定を反映した日付の日の部分です。個別設定のみ取得するには `"effective":false` を指定します。REST の `GET /api/projects/{project_id}/roster` は従来どおり個別設定のみが既定です。

`project.view_documents` と各文書・公開ページの公開範囲を確認してください。外部 MCP の文書・Wiki ツールには全体とプロジェクトの両方の許可が必要です。内蔵アシスタントはプロジェクトの `document_ai_enabled`（管理者が変更するまでは `TASKLINE_DOCUMENT_MODEL_ENABLED`）で有効になります。どちらも閲覧権限を付与しません。結果を使う前に `error` と `result.isError` を確認します。

### ナレッジツールの使い方

内蔵アシスタントと MCP は文書、Wiki、プロジェクト概要について **参照14種類と変更9種類** に対応します。現在の役割とトークンの制限を確認してください。

1. `list_project_documents` または `list_task_documents` でファイルを探し、`document_metadata` でインデックス状態と保持中の版を確認します。`storage_only` は本文を検索できません。対応形式の現行版で登録に失敗した場合のみ再試行してください。
2. `search_knowledge` で登録済みの本文、公開済み Wiki と概要を検索します。`task_id` を指定すると関連文書だけが対象です。`errors` で一部の検索失敗を、`has_more` で続きの有無を確認します。本文の参照と比較には `revision`、Markdown の置換には現在の `version_id` を `expected_current_version` として使います。全員に公開した文書は新版もすぐにゲストに公開されるため、先に公開範囲を確認してください。
3. `document_impact` で関連タスク、公開ページ、概要の依存関係を確認します。`knowledge_relations` の `kind` に `document`、`task`、`wiki` を指定すると閲覧可能なリンクをたどれます。作成したタスクの内容は直ちにメンバーに共有されます。管理者専用文書の場合、タスク内容の公開に別途同意を得た場合のみ `body.allow_member_visibility` を true にしてください。
4. 文書から Wiki の下書きを作るには文書 ID と現行版の番号を指定します。更新は全文置換のため必要な参照を残し、最新の `edit_version` を `expected_version` として渡します。競合時は最新の状態を確認して再承認を求めます。プロジェクト管理者は概要案をリクエストし、`overview_status` で進捗を確認できます。概要は Wiki 一覧の先頭に別途表示されます。レビューと公開は Taskline で行います。

以下は独立した操作例です。内蔵アシスタントは承認を求めます。MCP では書き込みトークンを使い、個々の操作にユーザーの同意を得た後でのみ引数の最上位に `confirm:true` を指定します。ツールでは非公開の下書き本文の取得、公開、概要のリセット、文書の公開範囲の変更はできません。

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

## ユーザーが作成する Wiki ページ

ページ API の基点は `/api/projects/{project_id}/wiki/pages` です。メンバーがページを作成し、作成者または実効プロジェクト管理者が保存済みの下書きを編集・公開できます。公開範囲は `members`、`admin`、`everyone` で、全員への公開は管理者のみ可能です。公開範囲はプロジェクトのアクセス権に優先しません。管理者はページをアーカイブ・復元できます。アクセス可能な公開履歴は `GET .../pages/{page_id}/revisions` および `GET .../pages/{page_id}/revisions/{revision}` で取得します。取得時に現在のプロジェクトと版の権限を確認します。

ブラウザーのリンクは `/projects/{project_id}?wiki_page={page_id}` を使用し、過去の公開版には `&wiki_page_revision={revision}` を追加します。ID は維持されますが、ページのアーカイブや権限変更によりリンクや画像が開けなくなる場合があります。Wiki 画像は任意の外部 URL ではなく認証済みの内部パスを使い、取得時に権限を確認します。生成されたプロジェクト概要はユーザー作成ページとは別です。

## WBS とタスク関係 API

親の変更と関連付けはプロジェクト管理者と開発者が行います。次のパスは `/api/projects/{project_id}/tasks/{task_id}` の下にあります。

| リクエスト | 動作 |
| --- | --- |
| `PUT /parent` | `{"parent_id":123}` でサブツリー全体を移動。`null` で最上位へ移動 |
| `PUT /related/{other_id}` | 同一プロジェクトの 2 タスクを双方向に関連付け |
| `DELETE /related/{other_id}` | どちら側からでも関連を解除 |

プロジェクト取得結果の各タスクには `parent_id` と `related_ids` が含まれます。

## 共通 LLM と外部エージェント

サーバーのモデル設定は[インストールガイド](install.ja.md)を参照してください。

`GET /api/agent/status` で有効状態とモデル名を確認します。Web セッションまたは個人 Bearer トークンで `POST /api/agent/chat` を呼び出します。

```json
{"project_id": 1, "message": "進行中の作業と期限をまとめてください", "apply_changes": false}
```

`request_key` は任意で、英数字、`-`、`_` の 8〜64 文字です。新しいリクエストごとにユーザー単位で一意のキーを使い、同じプロジェクト範囲と同じ内容の再試行に限り再利用してください。キーを省略すると会話は保存されませんが、同じレート制限と同時実行制限が適用されます。

キーを指定すると質問と回答が保存されます。`GET /api/agent/history` の `request_key` で回答と状態を確認してください。更新前のリクエストは以前のキーで再試行できません。HTTP 409 が返された場合は、変更を再度依頼する前に履歴を確認してください。

右側のチャットパネルはプロジェクト画面と一緒に開きます。モデルは `ask_user` ツールで必要な情報を質問できます。応答の `question` は質問と選択肢、`tools` は実行したツール名と HTTP ステータスを含みます。キーを省略して文書機能を使う場合、role、content、応答の出典識別子（表示用の title、page、superseded を除く）を `POST /api/agent/history?project_id=…` で保存し、次の質問を `message` に渡します。サーバーは履歴の出典を再確認します。文書機能が無効で、文書出典の利用履歴がないアカウントは従来の `history` を使用できます。

応答には `message`、`proposals`（method、path、body）、`receipts`（実行した変更と HTTP 結果）が含まれます。プロジェクト ID を省略するとホームの範囲になります。続きの会話では user/assistant メッセージを `history` に渡します。既定では変更を提案します。外部エージェントが `apply_changes: true` を明示すると、現在のユーザーの権限で業務 API の変更を直接実行します。同じリクエスト内の重複ツール呼び出しは再利用されます。別のチャットリクエストは新しい実行なので、再試行前に POST の結果を確認してください。

エージェントは OpenAPI からプロジェクト、権限、メンバー、タスク、予定、関係、コメント、添付のツール入力契約を読み取ります。ファイル転送、トークン発行・無効化、ログアウトはクライアントに委ね、ファイルと認証情報をモデル応答から分離します。登録・ログインは既存の認証 API を使用します。外部エージェントがツールを直接構成する場合は `/api/openapi.json` と既存 REST API をそのまま使用できます。

MCP の `export_tasks` は最大 256 KiB の生 CSV を返します。より大きい出力には認証付き REST `GET /api/projects/{project_id}/export/tasks.csv` を使います。組み込みアシスタントはダウンロードリンクを提供します。

管理者、作成、閲覧者、メンバー、所有者、アクセス、`documents_enabled`、`public_intake` に関する権限変更とプロジェクトの完全削除では、ユーザーがその操作を確認した後に限り MCP に `confirm: true` を渡します。組み込みアシスタントは常に承認用の提案として提示します。エージェントはパスワードや OTP のリセットを提供しません。

JSON 変更の提案は `POST /api/agent/history/{entry_id}/apply` に `{"index": 0}` を送り、一度だけ承認します（`history_index` があればそれを使用）。添付ファイルの転送はクライアントで行います。画面コンテキストには表示中および選択中の項目 ID を含められます。プロジェクトのロールが下がると過去の履歴が非表示になる場合があります。

個人トークンのスコープは `read` または `write` です。既存クライアント向けの API の既定値は `write`、UI の既定値は `read` です。任意の `allowed_tools` リストで MCP ツール名を制限でき、`null` はスコープ内のすべてのツールを許可します。この制限は REST リクエストにも適用されます。ログイン中のブラウザーで `GET /api/auth/token/tools` を使って権限を設定します。発行したトークンで `tools/list` を実行し、クライアントが使用できるツールを確認してください。

`GET /api/agent/executions` は直近 30 日間の本人のサニタイズ済みエージェントおよび MCP 実行イベントを返します。システム管理者は `all_users=true` で全ユーザーのイベントを参照できます。

`project_report` はプロジェクトの作業を要約します。文書と Wiki の操作については、このガイドのナレッジツールの使い方を参照してください。

## 社内ログインとメンバーディレクトリ

SSO、ディレクトリプロバイダーの仕様、実行できる例は[社内ログインとディレクトリ連携](internal-directory.ja.md)を参照してください。
