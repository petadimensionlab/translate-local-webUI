# PLaMo 3 Translate ローカル Web UI

[PLaMo 3 Translate](https://huggingface.co/pfnet/plamo-3-translate-2b)（2B / 8B の GGUF）を
`llama-server` でローカル実行し、Google Translate 風の画面で翻訳する Web アプリです。
推論はすべて手元のマシンで行われ、原文・訳文を外部サービスへ送信しません。

長文は節・文単位にロスレスに分割して翻訳するため、途中の内容を省略せずに処理します。
複数ファイルをまとめて翻訳するバッチ機能（進捗表示・キャンセル・再試行・ZIP ダウンロード）も備えます。

## 機能

- **テキスト翻訳**: 原文言語（自動検出または指定）→ 訳文言語（対応 53 言語）の選択、言語入れ替えボタン、
  手動翻訳／自動翻訳（入力後 0.9 秒）の切替、コピー・テキストダウンロード。
  日本語への翻訳では文体（常体／敬体）を指定できます。文脈・用語集・直前の訳文（履歴）をプロンプトに含めることもできます。
- **モデル選択**: PLaMo 3 Translate **2B**（Q4_K_M、約 1.81 GB）と **8B**（Q4_K_M、約 5.28 GB）を画面から切替・ロードできます。
- **バッチ翻訳**: `.txt` / `.md`（`.markdown`）/ `.srt` / `.vtt` をドラッグ＆ドロップで複数ファイル翻訳。
  Markdown のコードフェンス・Front Matter・テーブル区切りや、字幕のタイムスタンプ・タグなどは保護し、本文だけを翻訳します。
  1 ファイル最大 5 MB、1 ジョブ最大 20 ファイル（設定変更可能）。ファイル単位の進捗・エラー表示、キャンセル、失敗ファイルの再試行、
  個別ダウンロードと ZIP 一括ダウンロードに対応します。
- **長文処理**: 本文を壊さずに文（atom）へ分解し、コンテキスト予算内に収まるチャンクへ束ねて順次翻訳します。
  直前のチャンクの訳文を履歴として次へ渡すため、文脈の連続性も保ちます。生成が途中で終わった場合は縮小して再試行し、
  それでも不完全なら部分訳を返さずエラーとして報告します（ファイル全体を「完了」にしません）。
- **API**: FastAPI による JSON API と SSE 進捗イベント。OpenAPI ドキュメントは `/api/docs`。
  任意の API トークン（`APP_API_TOKEN`）による保護に対応します。

## アーキテクチャ

```text
ブラウザ (Astro + React + Tailwind, 静的)
  │  fetch / SSE / ポーリング
  ▼
FastAPI バックエンド (127.0.0.1:8080)
  ├─ チャンク分割・プロンプト構築 (PFML3)・推論キュー直列化
  ├─ バッチジョブ管理（インメモリ、進捗イベント、ZIP 生成）
  └─ llama-server の起動・停止・モデル切替（子プロセスとして管理）
       │
       ▼
llama-server (--jinja --no-prefill-assistant) ── GGUF (models/)
```

- フロントエンドは `web/`（Astro、静的出力）、バックエンドは `backend/`（FastAPI）。
- ローカル実行時は FastAPI がビルド済みフロント（`web/dist`）を同一オリジンで配信します。
- すでに `llama-server` が起動している場合は、子プロセス管理を切替えて外部接続モードでも使えます（下記 `LLAMA_EXTERNAL_URL`）。

## 前提条件

| 項目 | 要件 |
|---|---|
| Python | 3.12 以上（開発環境は `uv` を推奨） |
| Node.js | 22.23.4 以上、npm 9.6.5 以上（Astro 7 の要件） |
| llama.cpp | `llama-server` コマンドが実行可能であること（例: macOS では `brew install llama.cpp`） |
| モデル | PLaMo 3 Translate 2B および／または 8B の GGUF（Q4_K_M） |

モデル重みは PLaMo Community License で提供されます（収益等に応じた利用条件があります）。
本リポジトリにはモデルを同梱していません。ダウンロード前に
[公式の案内](https://www.preferred.jp/ja/news/pr20261105) とライセンス条件を確認してください。

### モデルのダウンロード

Hugging Face CLI（`hf`、`huggingface_hub` パッケージ）が必要です。

```bash
uv tool install huggingface_hub   # または pipx install huggingface_hub

./scripts/download_model.sh       # 2B と 8B の両方
./scripts/download_model.sh 2b    # 2B のみ
./scripts/download_model.sh 8b    # 8B のみ
```

保存先は `models/`（環境変数 `MODELS_DIR` で変更可能）です。
なお、2026-11-08 以前に取得した GGUF はチャットテンプレート更新のため再ダウンロードが必要です。

## クイックスタート（同一オリジン配信）

```bash
# 1) フロントエンドをビルド
cd web
npm install
npm run build
cd ..

# 2) バックエンドの依存関係を同期
cd backend
uv sync
cd ..

# 3) 起動（モデルは初回翻訳時、または画面のモデル選択でロードされます）
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8080
```

ブラウザで <http://127.0.0.1:8080> を開きます。画面上部のモデル選択から 2B / 8B を切り替えてください。
`llama-server` のログは `models/logs/llama-server.log` に出力されます。

### 開発モード（フロントエンドのホットリロード）

```bash
# ターミナル 1: バックエンド
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8080

# ターミナル 2: Astro 開発サーバー（http://localhost:4321）
cd web
PUBLIC_API_BASE_URL=http://127.0.0.1:8080 npm run dev
```

開発時の CORS は既定で `http://localhost:4321` と `http://127.0.0.1:4321` のみ許可します。

## API

ベースは `/api`。エラーはすべて `{"error": {"code", "message", "details?"}}` 形式で返ります。

| メソッド | パス | 説明 | トークン |
|---|---|---|---|
| GET | `/api/health` | バックエンド／`llama-server` の状態 | 不要 |
| GET | `/api/models` | モデル一覧（GGUF の有無、ロード状態、ダウンロードコマンド） | 不要 |
| POST | `/api/models/load` | モデルの切替・ロード `{"model": "2b"\|"8b"}` | 必要 |
| GET | `/api/languages` | 対応 53 言語と表示名 | 不要 |
| POST | `/api/translate` | テキスト翻訳（長文は自動分割） | 必要 |
| POST | `/api/jobs` | 複数ファイルの一括翻訳ジョブ作成（multipart） | 必要 |
| GET | `/api/jobs/{id}` | ジョブ状態・進捗の取得 | 必要 |
| GET | `/api/jobs/{id}/events` | SSE で進捗イベントを購読 | 必要 |
| POST | `/api/jobs/{id}/cancel` | ジョブのキャンセル | 必要 |
| POST | `/api/jobs/{id}/retry` | 失敗／キャンセル済みファイルのみ再試行 | 必要 |
| GET | `/api/jobs/{id}/files/{file_id}` | 個別結果のダウンロード | 必要 |
| GET | `/api/jobs/{id}/download.zip` | 完了ファイルの一括 ZIP ダウンロード | 必要 |

`POST /api/translate` の主なフィールド: `text`、`source_lang`（省略時は自動）、`target_lang`（既定 `ja`）、
`form`（`plain` / `polite`、訳文が日本語のときのみ）、`context`、`glossary`（`[{source, target}]`）、
`model`（`2b` / `8b`）、`use_history`、`history`（`[{source, target}]`、最大 4 件）。

`POST /api/jobs` は multipart/form-data で `files`（複数）と `target_lang` を送り、
任意で `source_lang` / `form` / `context` / `glossary`（JSON 文字列）/ `model` / `use_history` を指定します。

主なエラーコード: `invalid_request`、`unauthorized`、`model_missing`、`llama_unavailable`、
`context_too_small`、`translation_incomplete`、`translation_failed`、`timeout`、`job_cancelled`、
`unsupported_format`、`file_too_large`。

## 環境変数

バックエンド（`backend/app/config.py`）はすべて環境変数で設定します。既定値はローカル実行向けです。

| 変数 | 既定値 | 説明 |
|---|---|---|
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8080` | バックエンドの待ち受け（ドキュメント上の既定。起動時は uvicorn の引数が優先） |
| `MODELS_DIR` | `<repo>/models` | GGUF の置き場 |
| `WEB_DIST_DIR` | `<repo>/web/dist` | 配信するフロントエンドのビルド出力 |
| `ACTIVE_MODEL` | `2b` | 起動時の既定モデル（`2b` / `8b`） |
| `LLAMA_SERVER_BIN` | `llama-server` | `llama-server` 実行ファイルのパス |
| `LLAMA_CONTEXT` | `16384` | コンテキスト長（256〜32768） |
| `LLAMA_GPU_LAYERS` | （なし） | GPU オフロード層数（`--n-gpu-layers`） |
| `LLAMA_PORT` | （空） | 管理下 `llama-server` のポート（空なら空きポートを自動選択） |
| `LLAMA_ALIAS` | `plamo-3-translate` | モデルエイリアス |
| `LLAMA_EXTRA_ARGS` | （なし） | 追加の引数（空白区切り） |
| `LLAMA_STARTUP_TIMEOUT` | `240` | `llama-server` 起動待ちの上限秒 |
| `LLAMA_REQUEST_TIMEOUT` | `180` | 推論リクエストのタイムアウト秒 |
| `LLAMA_EXTERNAL_URL` | （なし） | 設定時は管理下プロセスではなく既起動の `llama-server` へ接続 |
| `LLAMA_EXTERNAL_MODEL` | `2b` | 外部接続時に表示するモデルキー |
| `MAX_OUTPUT_TOKENS` | `8192` | 1 チャンクあたりの最大出力トークン |
| `MAX_QUEUE` | `8` | 推論キューの最大待ち数 |
| `MAX_FILE_BYTES` | `5000000` | バッチ 1 ファイルの上限（5 MB） |
| `MAX_FILES_PER_JOB` | `20` | 1 ジョブのファイル数上限 |
| `CORS_ORIGINS` | `http://localhost:4321,http://127.0.0.1:4321` | カンマ区切りの許可オリジン（空なら CORS 無効） |
| `APP_API_TOKEN` | （なし） | 設定時にトークン必須エンドポイントを保護（`X-API-Token` または `Authorization: Bearer`） |

フロントエンド（ビルド時）:

| 変数 | 既定値 | 説明 |
|---|---|---|
| `PUBLIC_API_BASE_URL` | （空） | バックエンドのオリジン（または `/api` 付き）。空なら同一オリジン `/api`。例: 開発時は `http://127.0.0.1:8080`、Cloudflare 配備時は公開バックエンドの URL |

## セキュリティ上の注意

- バックエンドは既定で `127.0.0.1` のみに待ち受け、`llama-server` もループバックで起動します。
- `APP_API_TOKEN` を設定すると、翻訳・モデルロード・ジョブ操作・ダウンロードがトークン必須になります。
  画面上部のトークン入力欄に入力した値は、その端末の `localStorage` に保存されます。
- 公開ネットワークに置く場合は、HTTPS 化、トークン（または Cloudflare Access 等の認証）、
  許可オリジンの絞り込みを必須としてください。`llama-server` 自体は直接公開しないでください。

## Cloudflare への配備（将来想定）

推論（`llama-server` + GGUF）は Cloudflare Pages / Workers 上では実行できないため、
配備は「UI は Cloudflare、推論は自前のマシン／VPS」という構成になります。

1. **Cloudflare Pages**: 本リポジトリの `web/` を静的サイトとして配備します
   （`web/wrangler.toml` がプロジェクト設定の例。ビルドコマンド `npm run build`、出力 `dist`）。
2. **ビルド時設定**: 公開先のバックエンド URL を `PUBLIC_API_BASE_URL` に設定してビルドします
   （`web/.env.example` 参照）。値はビルド時に静的 JS へ埋め込まれます。
3. **推論バックエンド**: FastAPI + `llama-server` を自前ホストで動かし、Cloudflare Tunnel + Access
   （または API トークン＋レート制限）で保護します。公開 API では `CORS_ORIGINS` を配備先オリジンに限定してください。
4. SSR が必要になった場合は `@astrojs/cloudflare` アダプターへの切替を検討しますが、
   推論バックエンドの分離構成は変わりません。

第三者へ翻訳サービスを提供する形態になる場合は、PLaMo Community License の商用・提供条件を再確認してください。

## テスト

```bash
# バックエンド（モック推論による単体・API テスト。実モデルは不要）
cd backend && uv run pytest -q

# フロントエンド（型チェックとビルド）
cd web && npm run check && npm run build
```

## プロジェクト構成

```text
.
├── backend/            # FastAPI バックエンド
│   ├── app/
│   │   ├── main.py        # API エンドポイント、静的配信、トークン認証
│   │   ├── config.py      # 環境変数とモデル定義（2B / 8B）
│   │   ├── llama.py       # llama-server 管理（起動・切替・/tokenize・補完）
│   │   ├── pfml3.py       # PFML3 プロンプト構築と言語・文体検証
│   │   ├── chunking.py    # ロスレスな文分解とチャンク計画
│   │   ├── translator.py  # トークン予算管理、履歴付の逐次翻訳
│   │   ├── formats.py     # .txt/.md/.srt/.vtt の解析とインライン保護
│   │   ├── service.py     # 単文／バッチ共通の翻訳サービス
│   │   ├── jobs.py        # バッチジョブ管理、SSE 進捗、ZIP 生成
│   │   ├── scheduler.py   # 推論の直列化キュー
│   │   ├── languages.py   # 対応 53 言語
│   │   └── schemas.py / errors.py
│   └── tests/
├── web/                # Astro + React + Tailwind フロントエンド
│   ├── src/pages/index.astro
│   ├── src/components/    # TranslatorApp / ModelBar / LanguageBar /
│   │                      # TextTranslator / BatchTranslator / OptionsPanel
│   ├── src/lib/           # api.ts（API クライアント）/ types.ts / format.ts
│   ├── public/_headers    # Cloudflare Pages 用セキュリティヘッダ
│   ├── .env.example / wrangler.toml
├── scripts/download_model.sh   # GGUF のダウンロード
└── models/             # GGUF 置き場（git 管理外）
```

## ライセンス

- 本アプリのコード: MIT（`LICENSE` 参照）。
- モデル重み（PLaMo 3 Translate 2B / 8B の GGUF）: 本リポジトリとは別に
  [PLaMo Community License](https://plamo.preferredai.jp/info/plamo-community-license-ja) が適用されます。
  商用利用や訳文の公開には条件（登録など）があるため、公式案内を確認してください。
  モデルファイルはリポジトリに同梱していません。


