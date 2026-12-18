import { useState } from "react";
import type { ModelsResponse } from "../lib/types";
import { errorCode, errorHint, errorMessage } from "../lib/format";

interface ModelBarProps {
  data: ModelsResponse | null;
  loading: boolean;
  error: string | null;
  selectedModel: string;
  onSelect: (key: string) => void;
  onLoad: (key: string) => void;
  loadingModel: string | null;
  loadError: unknown;
  onRefresh: () => void;
  apiToken: string;
  onApiTokenChange: (token: string) => void;
}

export function ModelBar({
  data,
  loading,
  error,
  selectedModel,
  onSelect,
  onLoad,
  loadingModel,
  loadError,
  onRefresh,
  apiToken,
  onApiTokenChange,
}: ModelBarProps) {
  const [copied, setCopied] = useState(false);
  const externalMode = data?.mode === "external";
  const selected = data?.models.find((m) => m.key === selectedModel) ?? null;

  const copyCommand = async (command: string) => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm" aria-label="モデル設定">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">翻訳モデル</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            PLaMo 3 Translate の GGUF（Q4_K_M）を 2B / 8B から選択できます。モデルは 1 つずつアクティブになります。
          </p>
        </div>
        <div className="flex items-center gap-2">
          {data ? (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                data.running ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${data.running ? "bg-emerald-500" : "bg-slate-400"}`}
                aria-hidden="true"
              />
              {data.running ? "llama-server 稼働中" : "llama-server 停止中"}
            </span>
          ) : null}
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-50"
          >
            {loading ? "更新中…" : "状態を更新"}
          </button>
        </div>
      </div>

      {error ? (
        <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          <p className="font-medium">モデル情報を取得できませんでした</p>
          <p className="mt-0.5 text-xs">{error}</p>
          {errorHint("network_error") ? <p className="mt-0.5 text-xs text-red-700">{errorHint("network_error")}</p> : null}
        </div>
      ) : null}

      {data ? (
        <>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {data.models.map((model) => {
              const isSelected = model.key === selectedModel;
              const isLocked = externalMode && !model.active;
              return (
                <button
                  key={model.key}
                  type="button"
                  disabled={isLocked}
                  onClick={() => onSelect(model.key)}
                  className={`flex items-start justify-between gap-3 rounded-xl border px-3 py-2.5 text-left transition ${
                    isSelected
                      ? "border-blue-500 bg-blue-50 ring-1 ring-blue-500"
                      : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
                  } ${isLocked ? "cursor-not-allowed opacity-50" : ""}`}
                  aria-pressed={isSelected}
                >
                  <div>
                    <p className="text-sm font-semibold text-slate-900">{model.label}</p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {model.quant} ・ 約 {model.approx_size}
                    </p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {model.available ? (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          DL 済み
                        </span>
                      ) : (
                        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                          未ダウンロード
                        </span>
                      )}
                      {model.active ? (
                        <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[11px] font-medium text-blue-800">
                          アクティブ
                        </span>
                      ) : null}
                      {model.loaded ? (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                          読み込み済み
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <span
                    className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${
                      isSelected ? "border-blue-500 bg-blue-500 text-white" : "border-slate-300 bg-white"
                    }`}
                    aria-hidden="true"
                  >
                    {isSelected ? (
                      <svg viewBox="0 0 20 20" className="h-3.5 w-3.5" fill="currentColor">
                        <path d="M16.7 5.3a1 1 0 0 0-1.4 0L8 12.6 5.7 10.3a1 1 0 1 0-1.4 1.4l3 3a1 1 0 0 0 1.4 0l7.9-8a1 1 0 0 0 0-1.4Z" />
                      </svg>
                    ) : null}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
            <span>
              接続モード:{" "}
              <span className="font-medium text-slate-700">
                {externalMode ? "外部 llama-server" : "ローカル管理（llama-server）"}
              </span>
            </span>
            <span>
              コンテキスト: <span className="font-medium text-slate-700">{data.n_ctx} tokens</span>
              {data.configured_context !== data.n_ctx ? `（設定 ${data.configured_context}）` : ""}
            </span>
            <span>
              最大出力: <span className="font-medium text-slate-700">{data.max_output_tokens} tokens</span>
            </span>
            {data.last_error ? (
              <span className="text-amber-700">直近のエラー: {data.last_error}</span>
            ) : null}
          </div>

          {externalMode ? (
            <p className="mt-2 text-xs text-slate-500">
              外部サーバー接続モードでは、モデルはバックエンドの LLAMA_EXTERNAL_MODEL に固定されます。
            </p>
          ) : null}

          {selected && !selected.available ? (
            <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <p className="font-medium">選択したモデルはまだダウンロードされていません</p>
              <p className="mt-1 text-xs">
                リポジトリの <code className="rounded bg-amber-100 px-1">models/</code> に GGUF を配置してください。
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 overflow-x-auto rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100">
                  {selected.download_command}
                </code>
                <button
                  type="button"
                  onClick={() => copyCommand(selected.download_command)}
                  className="rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs font-medium text-amber-900 transition hover:bg-amber-100"
                >
                  {copied ? "コピーしました" : "コマンドをコピー"}
                </button>
              </div>
            </div>
          ) : null}

          {!externalMode && selected?.available ? (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => onLoad(selected.key)}
                disabled={loadingModel !== null || (selected.loaded && selected.active)}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loadingModel === selected.key
                  ? "モデルを読み込み中…"
                  : selected.loaded && selected.active
                    ? "読み込み済み"
                    : `${selected.key.toUpperCase()} モデルを読み込む`}
              </button>
              <span className="text-xs text-slate-500">
                翻訳を実行すると必要に応じて自動で読み込まれます（初回は時間がかかります）。
              </span>
            </div>
          ) : null}

          {loadError ? (
            <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
              <p className="font-medium">モデルの読み込みに失敗しました</p>
              <p className="mt-0.5 text-xs">{errorMessage(loadError)}</p>
              {errorHint(errorCode(loadError) ?? "") ? (
                <p className="mt-0.5 text-xs">{errorHint(errorCode(loadError) ?? "")}</p>
              ) : null}
            </div>
          ) : null}
        </>
      ) : loading ? (
        <div className="mt-3 space-y-2" aria-hidden="true">
          <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
          <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
        </div>
      ) : null}

      <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
        <summary className="cursor-pointer font-medium text-slate-700">
          接続設定（API トークン）
        </summary>
        <div className="mt-2 flex flex-col gap-1.5 sm:flex-row sm:items-center">
          <label htmlFor="api-token" className="sr-only">
            API トークン
          </label>
          <input
            id="api-token"
            type="password"
            autoComplete="off"
            value={apiToken}
            onChange={(e) => onApiTokenChange(e.target.value)}
            placeholder="APP_API_TOKEN（未設定なら空欄）"
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
          />
          <span className="text-[11px] text-slate-500">
            バックエンドで APP_API_TOKEN を設定した場合のみ入力します。この端末の localStorage に保存されます。
          </span>
        </div>
      </details>
    </section>
  );
}
