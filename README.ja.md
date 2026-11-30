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
