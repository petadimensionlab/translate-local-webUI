import type {
  ApiErrorBody,
  GlossaryTerm,
  HistoryPair,
  Job,
  JobCreatedResponse,
  Language,
  LoadModelResponse,
  ModelsResponse,
  TranslateResponse,
} from "./types";

/**
 * `PUBLIC_API_BASE_URL` points at the backend origin (or its `/api` prefix).
 * When it is empty the UI talks to the same-origin `/api` (local FastAPI hosting).
 */
function normalizeApiBase(raw: string | undefined): string {
  const trimmed = (raw ?? "").trim().replace(/\/+$/, "");
  if (!trimmed) return "/api";
  if (trimmed.endsWith("/api")) return trimmed;
  return `${trimmed}/api`;
}

export const API_BASE = normalizeApiBase(import.meta.env.PUBLIC_API_BASE_URL);
/** Prefix used to turn backend-supplied `/api/...` paths into usable URLs. */
const API_PREFIX = API_BASE.replace(/\/api$/, "");

export function resolveApiPath(path: string): string {
  return `${API_PREFIX}${path}`;
}

let apiToken = "";

export function configureApiToken(token: string): void {
  apiToken = token.trim();
}

export function getConfiguredApiToken(): string {
  return apiToken;
}

export class ApiError extends Error {
  code: string;
  status: number;
  details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function authHeaders(): Record<string, string> {
  return apiToken ? { "X-API-Token": apiToken } : {};
}

async function parseError(response: Response): Promise<ApiError> {
  let code = `http_${response.status}`;
  let message = response.statusText || `HTTP ${response.status}`;
  let details: unknown;
  try {
    const body = (await response.json()) as Partial<ApiErrorBody>;
    if (body?.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      details = body.error.details;
    }
  } catch {
    // Non-JSON error body; keep the HTTP status text.
  }
  return new ApiError(response.status, code, message, details);
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal,
      headers: {
        Accept: "application/json",
        ...authHeaders(),
        ...(init.headers ?? {}),
      },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      0,
      "network_error",
      "バックエンドに接続できません。サーバーが起動しているか、API の URL 設定を確認してください。",
    );
  }
  if (!response.ok) throw await parseError(response);
  return (await response.json()) as T;
}

export async function fetchLanguages(signal?: AbortSignal): Promise<Language[]> {
  const data = await requestJson<{ languages: Language[] }>("/languages", {}, signal);
  return data.languages;
}

export async function fetchModels(signal?: AbortSignal): Promise<ModelsResponse> {
  return requestJson<ModelsResponse>("/models", {}, signal);
}

export async function loadModel(model: string, signal?: AbortSignal): Promise<LoadModelResponse> {
  return requestJson<LoadModelResponse>(
    "/models/load",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model }),
    },
    signal,
  );
}

export async function translateText(
  payload: {
    text: string;
    source_lang: string | null;
    target_lang: string;
    form: "plain" | "polite" | null;
    context: string | null;
    glossary: GlossaryTerm[];
    model: string | null;
    use_history: boolean;
    history: HistoryPair[];
  },
  signal?: AbortSignal,
): Promise<TranslateResponse> {
  return requestJson<TranslateResponse>(
    "/translate",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    signal,
  );
}

export async function createJob(
  files: File[],
  options: {
    target_lang: string;
    source_lang: string | null;
    form: "plain" | "polite" | null;
    context: string | null;
    glossary: GlossaryTerm[];
    model: string | null;
    use_history: boolean;
  },
): Promise<Job> {
  const form = new FormData();
  for (const file of files) form.append("files", file, file.name);
  form.append("target_lang", options.target_lang);
  if (options.source_lang) form.append("source_lang", options.source_lang);
  if (options.form) form.append("form", options.form);
  if (options.context) form.append("context", options.context);
  if (options.glossary.length > 0) {
    form.append("glossary", JSON.stringify(options.glossary));
  }
  if (options.model) form.append("model", options.model);
  form.append("use_history", String(options.use_history));

  const response = await fetch(`${API_BASE}/jobs`, {
    method: "POST",
    headers: { Accept: "application/json", ...authHeaders() },
    body: form,
  });
  if (!response.ok) throw await parseError(response);
  const created = (await response.json()) as JobCreatedResponse;
  return created.job;
}

export async function fetchJob(jobId: string, signal?: AbortSignal): Promise<Job> {
  return requestJson<Job>(`/jobs/${encodeURIComponent(jobId)}`, {}, signal);
}

export async function cancelJob(jobId: string): Promise<Job> {
  return requestJson<Job>(
    `/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST" },
  );
}

export async function retryJob(jobId: string): Promise<Job> {
  return requestJson<Job>(`/jobs/${encodeURIComponent(jobId)}/retry`, {
    method: "POST",
  });
}

/** Fetch a download endpoint with auth headers and save it as a browser download. */
export async function downloadWithAuth(path: string, fallbackName: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(resolveApiPath(path), { headers: authHeaders() });
  } catch {
    throw new ApiError(0, "network_error", "ダウンロードに失敗しました。接続を確認してください。");
  }
  if (!response.ok) throw await parseError(response);
  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") ?? "";
  const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  let filename = fallbackName;
  if (utf8Match) {
    try {
      filename = decodeURIComponent(utf8Match[1]);
    } catch {
      // Keep the fallback name.
    }
  } else {
    const plainMatch = /filename="([^"]+)"/i.exec(disposition);
    if (plainMatch) filename = plainMatch[1];
  }
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
}
