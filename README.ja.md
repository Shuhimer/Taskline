# Taskline

[English](README.md) | [한국어](README.ko.md)

Taskline はチームの作業をプロジェクトごとに登録・追跡するサービスです。かんばんでタスクを引き受け、進捗を更新できます。タスクツリーと WBS で階層と予定を確認し、ダッシュボードでアクセス可能なプロジェクトや担当者の作業を比較できます。

## ガイド

| 目的 | ガイド |
| --- | --- |
| Docker Compose によるインストール、初期管理者、コンテナを使わないローカル実行 | [インストール](docs/install.ja.md) |
| プロジェクトと権限、かんばん、WBS、CSV インポート、ダッシュボード | [ユーザーガイド](docs/user-guide.ja.md) |
| 個人トークン、REST、外部エージェントの MCP 接続 | [連携](docs/integrations.ja.md) |
| 開発作業の割り当てと検証 | [開発ハーネス（英語）](AGENTS.md) |

プロジェクト文書を有効にすると、メンバーはファイルの版を管理してタスクに関連付けたり、スクリーンショットを本文に挿入した Markdown の Wiki ページを公開したりできます。文書と公開ページを閲覧権限の範囲で検索できます。ゲストへの公開と AI によるプロジェクト概要の公開は管理者が行います。[インストールガイド](docs/install.ja.md) · [Wiki ガイド](docs/user-guide.ja.md#wiki-ページ)

## AI エージェントの使い方

**Taskline 内では**、タスク詳細を開いて AI パネルに「このタスクに『ログイン手順の確認』という子タスクを追加して」と依頼できます。開いているタスクが親になり、既定では変更案を確認してから適用します。API サービスに `OPENAI_BASE_URL`、`OPENAI_MODEL` とプロバイダーが要求する API キーを設定してください。[環境設定](.env.example)

**外部エージェントから**接続するには、Taskline の **API トークン → 外部エージェント接続ガイド**で個人トークンを発行し、現在のサービス URL に合わせた Streamable HTTP 設定をコピーします。`projects` でプロジェクトを選び、`project_capabilities` で権限を確認します。`search_tasks` でタスクを検索し、変更結果は `get_task_detail` で確認できます。MCP の変更操作はトークン所有者の権限で即時に反映されます。ツリーの移動前には `preview_task_transfer` で対象タスクと解除されるリンクを確認できます。[MCP 設定と REST の例](docs/integrations.ja.md)

## 実行

リポジトリのルートで Docker Compose を実行します。

```sh
docker compose up --build -d
```

[http://localhost:8080](http://localhost:8080) を開きます。最初のアカウントを登録した後、プロジェクト作成権限の付与とサーバー設定については[インストールガイド](docs/install.ja.md)を参照してください。

ログイン画面とサイドバーで英語・韓国語・日本語を選択できます。選択は保存されます。初回はブラウザーの優先言語を使い、対応しない場合は英語になります。

## 構成と検証

React/Vite フロントエンドは同じホストの `/api` にリクエストを送り、FastAPI バックエンドはタスク、添付ファイル、変更履歴を PostgreSQL に保存します。標準のデプロイ構成は [compose.yaml](compose.yaml)、設定例は [.env.example](.env.example) にあります。

開発用依存関係をインストール後、リポジトリのルートで `./scripts/check` を実行すると、バックエンドとフロントエンドのテストおよび本番用ビルドを確認できます。

[社内ログインとディレクトリ連携](docs/internal-directory.ja.md) — SSO 設定と実行可能なディレクトリ例。
