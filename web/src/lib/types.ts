export interface Language {
  code: string;
  name_ja: string;
  name_en: string;
}

export interface ModelInfo {
  key: string;
  label: string;
  filename: string;
  repo: string;
  quant: string;
  approx_size: string;
  available: boolean;
  active: boolean;
  loaded: boolean;
  download_command: string;
}

export interface ModelsResponse {
  models: ModelInfo[];
  active_model: string | null;
  mode: string;
  running: boolean;
  n_ctx: number;
  configured_context: number;
  max_output_tokens: number;
  max_queue: number;
  last_error: string | null;
}

export interface LoadModelResponse {
  status: {
    mode: string;
    active_model: string | null;
    running: boolean;
    last_error: string | null;
  };
  active_model: string | null;
  models: ModelInfo[];
}

export interface GlossaryTerm {
  source: string;
  target: string;
}

export interface HistoryPair {
  source: string;
  target: string;
}

export interface TranslateRequest {
  text: string;
  source_lang?: string | null;
  target_lang: string;
  form?: "plain" | "polite" | null;
  context?: string | null;
  glossary?: GlossaryTerm[];
  model?: string | null;
  use_history?: boolean;
  history?: HistoryPair[];
}

export interface TranslateResponse {
  translation: string;
  source_lang: string | null;
  target_lang: string;
  form: string | null;
  model: string;
  chunks: number;
  usage: Record<string, number>;
}

export type JobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

export interface JobFile {
  id: string;
  filename: string;
  format: string;
  size: number;
  status: string;
  progress: number;
  units_done: number;
  units_total: number;
  error: { code: string; message: string; details?: unknown } | null;
  download_url: string | null;
}

export interface Job {
  id: string;
  status: JobStatus;
  created_at: string;
  updated_at: string;
  options: Record<string, unknown>;
  model: string;
  progress: number;
  units_done: number;
  units_total: number;
  files: JobFile[];
  error: { code: string; message: string; details?: unknown } | null;
  download_zip_url: string | null;
  can_retry: boolean;
}

export interface JobCreatedResponse {
  job: Job;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: unknown;
  };
}

export interface HealthResponse {
  status: string;
  llama_mode: string;
  active_model: string | null;
  models_dir: string;
  llama_context: number;
  llama_running: boolean;
  available_models: string[];
}
