export const MVP_EXTENSIONS = [".txt", ".md", ".srt", ".vtt"] as const;
export const MAX_FILE_BYTES = 5_000_000;
export const MAX_FILES_PER_JOB = 20;

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fileExtension(name: string): string {
  const index = name.lastIndexOf(".");
  return index >= 0 ? name.slice(index).toLowerCase() : "";
}

export function isSupportedFile(name: string): boolean {
  return (MVP_EXTENSIONS as readonly string[]).includes(fileExtension(name));
}

export function stripExtension(name: string): string {
  const index = name.lastIndexOf(".");
  return index > 0 ? name.slice(0, index) : name;
}

export function joinExtension(name: string, ext: string): string {
  return `${stripExtension(name)}${ext}`;
}

export const JOB_STATUS_LABELS: Record<string, string> = {
  queued: "待機中",
  running: "実行中",
  completed: "完了",
  failed: "失敗",
  cancelled: "キャンセル",
};

export const FILE_STATUS_LABELS: Record<string, string> = {
  pending: "待機中",
  running: "翻訳中",
  completed: "完了",
  failed: "失敗",
  cancelled: "キャンセル",
};

export function jobStatusLabel(status: string): string {
  return JOB_STATUS_LABELS[status] ?? status;
}

export function fileStatusLabel(status: string): string {
  return FILE_STATUS_LABELS[status] ?? status;
}

const ERROR_HINTS: Record<string, string> = {
  model_missing:
    "モデルの GGUF ファイルが未ダウンロードです。モデル欄に表示される `hf download` コマンドを実行してから再試行してください。",
  llama_unavailable:
    "llama-server を起動できなかったか、応答しません。llama.cpp が PLaMo 3 Translate 対応版か、モデルファイルが正しいか確認してください。",
  context_too_small:
    "LLAMA_CONTEXT が小さすぎます。環境変数 LLAMA_CONTEXT を大きくしてサーバーを再起動してください。",
  backend_truncated:
    "出力が長すぎて途中で打ち切られました。MAX_OUTPUT_TOKENS や LLAMA_CONTEXT を増やすか、テキストを短く区切ってください。",
  translation_incomplete:
    "翻訳を安全に完了できませんでした。対象言語や入力形式を確認し、テキストを短く区切って再試行してください。",
  timeout:
    "推論がタイムアウトしました。長文は時間がかかるため、分割して翻訳するかタイムアウト設定を確認してください。",
  busy:
    "同時に処理できる上限に達しています。少し待ってから再試行してください。",
  unauthorized:
    "API トークンが必要です。設定欄で APP_API_TOKEN と一致するトークンを入力してください。",
  network_error:
    "バックエンドに接続できません。FastAPI サーバーが起動しているか確認してください。",
  unsupported_format:
    "MVP で対応している形式は .txt / .md / .srt / .vtt です。",
  file_too_large: "ファイルサイズが上限を超えています。",
  invalid_request: "入力内容を確認してください。",
  job_cancelled: "ジョブはキャンセルされました。",
};

export function errorHint(code: string): string | null {
  return ERROR_HINTS[code] ?? null;
}

export function errorMessage(error: unknown): string {
  if (typeof error === "string" && error) return error;
  if (error && typeof error === "object" && "message" in error) {
    const msg = (error as { message?: unknown }).message;
    if (typeof msg === "string" && msg) return msg;
  }
  return "不明なエラーが発生しました。";
}

export function errorCode(error: unknown): string | null {
  if (error && typeof error === "object" && "code" in error) {
    const code = (error as { code?: unknown }).code;
    if (typeof code === "string") return code;
  }
  return null;
}

export function modelUnavailableMessage(modelKey: string, command: string): string {
  return `${modelKey.toUpperCase()} モデルは未ダウンロードです。ターミナルで次を実行してください: ${command}`;
}
