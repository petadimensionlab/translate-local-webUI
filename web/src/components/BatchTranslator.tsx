import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  cancelJob,
  createJob,
  downloadWithAuth,
  fetchJob,
  retryJob,
} from "../lib/api";
import type { GlossaryTerm, Job, JobFile } from "../lib/types";
import {
  MAX_FILES_PER_JOB,
  MAX_FILE_BYTES,
  errorCode,
  errorHint,
  errorMessage,
  fileStatusLabel,
  formatBytes,
  formatTime,
  isSupportedFile,
  jobStatusLabel,
} from "../lib/format";

interface BatchTranslatorProps {
  sourceLang: string;
  targetLang: string;
  form: "plain" | "polite" | null;
  context: string;
  glossary: GlossaryTerm[];
  useHistory: boolean;
  model: string | null;
  disabled?: boolean;
}

const STORAGE_KEY = "plamo-translate-batch-jobs";
const MAX_STORED_JOBS = 10;

function isJobActive(job: Job): boolean {
  return job.status === "queued" || job.status === "running";
}

function loadStoredJobIds(): string[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string");
  } catch {
    return [];
  }
}

function saveStoredJobIds(jobs: Job[]): void {
  try {
    const ids = jobs.slice(0, MAX_STORED_JOBS).map((j) => j.id);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
  } catch {
    // localStorage may be unavailable (private mode etc.).
  }
}

function JobError({ error }: { error: { code: string; message: string } | null }) {
  if (!error) return null;
  const hint = errorHint(error.code);
  return (
    <div className="mt-1.5 rounded-lg border border-red-200 bg-red-50 px-2.5 py-2 text-xs text-red-800">
      <p className="font-medium break-words">{error.message}</p>
      {hint ? <p className="mt-0.5 text-red-700">{hint}</p> : null}
    </div>
  );
}

export function BatchTranslator({
  sourceLang,
  targetLang,
  form,
  context,
  glossary,
  useHistory,
  model,
  disabled = false,
}: BatchTranslatorProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [downloadBusy, setDownloadBusy] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const [restoreNote, setRestoreNote] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const jobsRef = useRef<Job[]>([]);

  useEffect(() => {
    jobsRef.current = jobs;
    if (jobs.length > 0) saveStoredJobIds(jobs);
  }, [jobs]);

  useEffect(() => {
    const ids = loadStoredJobIds();
    if (ids.length === 0) return;
    let cancelled = false;
    void (async () => {
      const restored: Job[] = [];
      await Promise.all(
        ids.map(async (id) => {
          try {
            restored.push(await fetchJob(id));
          } catch {
            // Job expired or backend restarted; drop silently.
          }
        }),
      );
      if (cancelled || restored.length === 0) return;
      setJobs((prev) => {
        const merged = [...prev];
        for (const job of restored) {
          if (!merged.some((j) => j.id === job.id)) merged.push(job);
        }
        merged.sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
        return merged;
      });
      setRestoreNote("前回のジョブ履歴を読み込みました。");
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const activeKey = jobs
    .filter(isJobActive)
    .map((j) => j.id)
    .join("|");

  useEffect(() => {
    if (!activeKey) return;
    let cancelled = false;
    const ids = activeKey.split("|");

    const tick = async () => {
      const updates = await Promise.all(
        ids.map(async (id) => {
          try {
            return await fetchJob(id);
          } catch {
            return null;
          }
        }),
      );
      if (cancelled) return;
      const fresh = updates.filter((u): u is Job => u !== null);
      if (fresh.length === 0) return;
      setJobs((prev) =>
        prev.map((job) => fresh.find((u) => u.id === job.id) ?? job),
      );
    };

    void tick();
    const handle = window.setInterval(() => {
      void tick();
    }, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(handle);
    };
  }, [activeKey]);

  const addFiles = (incoming: File[]) => {
    setSubmitError(null);
    setRestoreNote(null);
    const errors: string[] = [];
    const next = [...files];
    for (const file of incoming) {
      if (next.length >= MAX_FILES_PER_JOB) {
        errors.push(`ファイルは 1 ジョブにつき最大 ${MAX_FILES_PER_JOB} 件です。`);
        break;
      }
      if (!isSupportedFile(file.name)) {
        errors.push(`${file.name}: 未対応の形式です（対応: .txt / .md / .srt / .vtt）。`);
        continue;
      }
      if (file.size > MAX_FILE_BYTES) {
        errors.push(
          `${file.name}: ${formatBytes(file.size)} は上限 ${formatBytes(MAX_FILE_BYTES)} を超えています。`,
        );
        continue;
      }
      if (file.size === 0) {
        errors.push(`${file.name}: ファイルが空です。`);
        continue;
      }
      if (
        next.some(
          (f) =>
            f.name === file.name &&
            f.size === file.size &&
            f.lastModified === file.lastModified,
        )
      ) {
        continue;
      }
      next.push(file);
    }
    setFiles(next);
    setValidationErrors(errors);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    const dropped = Array.from(event.dataTransfer.files ?? []);
    if (dropped.length > 0) addFiles(dropped);
  };

  const removeFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
    setValidationErrors([]);
  };

  const handleSubmit = async () => {
    if (disabled || submitting || files.length === 0 || !targetLang) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const job = await createJob(files, {
        target_lang: targetLang,
        source_lang: sourceLang || null,
        form: targetLang === "ja" ? form : null,
        context: context.trim() || null,
        glossary: glossary.filter((g) => g.source.trim() && g.target.trim()),
        model: model || null,
        use_history: useHistory,
      });
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
      setFiles([]);
      setValidationErrors([]);
    } catch (err) {
      setSubmitError(err instanceof ApiError ? err : new Error(errorMessage(err)));
    } finally {
      setSubmitting(false);
    }
  };

  const replaceJob = (updated: Job) => {
    setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
  };

  const handleCancel = async (jobId: string) => {
    setActionBusy(`${jobId}:cancel`);
    setActionError(null);
    try {
      replaceJob(await cancelJob(jobId));
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new Error(errorMessage(err)));
    } finally {
      setActionBusy(null);
    }
  };

  const handleRetry = async (jobId: string) => {
    setActionBusy(`${jobId}:retry`);
    setActionError(null);
    try {
      replaceJob(await retryJob(jobId));
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new Error(errorMessage(err)));
    } finally {
      setActionBusy(null);
    }
  };

  const handleDownload = async (
    key: string,
    path: string,
    fallbackName: string,
  ) => {
    setDownloadBusy(key);
    setDownloadError(null);
    try {
      await downloadWithAuth(path, fallbackName);
    } catch (err) {
      setDownloadError(err instanceof ApiError ? err : new Error(errorMessage(err)));
    } finally {
      setDownloadBusy(null);
    }
  };

  const removeJobFromList = (jobId: string) => {
    setJobs((prev) => prev.filter((j) => j.id !== jobId));
    try {
      const ids = loadStoredJobIds().filter((id) => id !== jobId);
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
    } catch {
      // ignore
    }
  };

  const submitHint = errorCode(submitError) ? errorHint(errorCode(submitError) ?? "") : null;
  const actionHint = errorCode(actionError) ? errorHint(errorCode(actionError) ?? "") : null;
  const downloadHint = errorCode(downloadError) ? errorHint(errorCode(downloadError) ?? "") : null;

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="ファイル一括翻訳">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">ファイルを一括翻訳</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              MVP 対応形式: .txt / .md / .srt / .vtt（.docx / .pdf / .epub は今後対応予定）
            </p>
          </div>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600">
            {files.length} / {MAX_FILES_PER_JOB} 件
          </span>
        </div>

        <div className="p-4">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              if (!disabled) setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={handleDrop}
            className={`flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-4 py-7 text-center transition ${
              dragging
                ? "border-blue-500 bg-blue-50"
                : "border-slate-300 bg-slate-50/70"
            } ${disabled ? "opacity-60" : ""}`}
          >
            <svg viewBox="0 0 24 24" className="h-8 w-8 text-slate-400" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
              <path d="M12 16V4m0 0-4 4m4-4 4 4M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <p className="text-sm font-medium text-slate-700">
              ここにファイルをドラッグ＆ドロップ
            </p>
            <p className="text-xs text-slate-500">
              または下のボタンから選択（1 ファイル最大 {formatBytes(MAX_FILE_BYTES)}）
            </p>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept=".txt,.md,.srt,.vtt"
              className="sr-only"
              disabled={disabled}
              onChange={(e) => {
                const chosen = Array.from(e.target.files ?? []);
                if (chosen.length > 0) addFiles(chosen);
                e.target.value = "";
              }}
            />
            <button
              type="button"
              disabled={disabled}
              onClick={() => inputRef.current?.click()}
              className="mt-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
            >
              ファイルを選択
            </button>
          </div>

          {validationErrors.length > 0 ? (
            <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900" role="alert">
              <p className="font-semibold">追加できなかったファイルがあります</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {validationErrors.map((message, i) => (
                  <li key={i}>{message}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {files.length > 0 ? (
            <div className="mt-3 overflow-hidden rounded-xl border border-slate-200">
              <table className="w-full table-fixed text-left text-sm">
                <thead className="bg-slate-50 text-[11px] uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-3 py-2 font-semibold">ファイル名</th>
                    <th className="w-24 px-3 py-2 font-semibold">サイズ</th>
                    <th className="w-12 px-3 py-2 font-semibold">
                      <span className="sr-only">削除</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {files.map((file, index) => (
                    <tr key={`${file.name}-${file.size}-${file.lastModified}`}>
                      <td className="truncate px-3 py-2 font-medium text-slate-800" title={file.name}>
                        {file.name}
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-500">{formatBytes(file.size)}</td>
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          onClick={() => removeFile(index)}
                          disabled={submitting}
                          aria-label={`${file.name} を一覧から削除`}
                          className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-500 transition hover:bg-red-50 hover:text-red-700 disabled:opacity-40"
                        >
                          <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                            <path d="M6 6l12 12M18 6 6 18" strokeLinecap="round" />
                          </svg>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {submitError ? (
            <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
              <p className="font-medium">ジョブを作成できませんでした</p>
              <p className="mt-0.5 text-xs break-words">{errorMessage(submitError)}</p>
              {submitHint ? <p className="mt-0.5 text-xs text-red-700">{submitHint}</p> : null}
            </div>
          ) : null}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSubmit}
              disabled={disabled || submitting || files.length === 0 || !targetLang}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <span
                    className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"
                    aria-hidden="true"
                  />
                  アップロード中…
                </>
              ) : (
                `${files.length > 0 ? files.length : ""} ファイルを翻訳する`
              )}
            </button>
            <span className="text-[11px] text-slate-500">
              選択中の言語・文体・オプション・モデルが適用されます。ジョブはバックエンドで順番に処理されます。
            </span>
          </div>
        </div>
      </section>

      {downloadError ? (
        <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          <p className="font-medium">ダウンロードできませんでした</p>
          <p className="mt-0.5 text-xs break-words">{errorMessage(downloadError)}</p>
          {downloadHint ? <p className="mt-0.5 text-xs text-red-700">{downloadHint}</p> : null}
        </div>
      ) : null}

      <section aria-label="翻訳ジョブ一覧">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-800">
            ジョブ履歴（{jobs.length} 件）
          </h2>
          {restoreNote ? <span className="text-xs text-slate-500">{restoreNote}</span> : null}
        </div>

        {jobs.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
            まだジョブはありません。ファイルを追加して「翻訳する」を実行してください。
          </div>
        ) : (
          <div className="space-y-3">
            {jobs.map((job) => {
              const active = isJobActive(job);
              const percent = Math.round(Math.max(0, Math.min(1, job.progress)) * 100);
              const cancelBusy = actionBusy === `${job.id}:cancel`;
              const retryBusy = actionBusy === `${job.id}:retry`;
              return (
                <article key={job.id} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
                            job.status === "completed"
                              ? "bg-emerald-100 text-emerald-800"
                              : job.status === "failed"
                                ? "bg-red-100 text-red-800"
                                : job.status === "cancelled"
                                  ? "bg-amber-100 text-amber-800"
                                  : job.status === "running"
                                    ? "bg-blue-100 text-blue-800"
                                    : "bg-slate-100 text-slate-700"
                          }`}
                        >
                          {active ? (
                            <span
                              className="h-3 w-3 animate-spin rounded-full border-2 border-current/30 border-t-current"
                              aria-hidden="true"
                            />
                          ) : null}
                          {jobStatusLabel(job.status)}
                        </span>
                        <span className="font-mono text-xs text-slate-500">
                          #{job.id.slice(0, 8)}
                        </span>
                        <span className="text-xs text-slate-500">
                          {formatTime(job.created_at)} ・ モデル {job.model.toUpperCase()}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {job.units_done} / {job.units_total > 0 ? job.units_total : "?"} ユニット
                        {typeof job.options?.target_lang === "string"
                          ? ` ・ 訳文 ${job.options.target_lang}`
                          : ""}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {active ? (
                        <button
                          type="button"
                          onClick={() => handleCancel(job.id)}
                          disabled={cancelBusy || actionBusy !== null}
                          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
                        >
                          {cancelBusy ? "キャンセル中…" : "キャンセル"}
                        </button>
                      ) : null}
                      {job.can_retry ? (
                        <button
                          type="button"
                          onClick={() => handleRetry(job.id)}
                          disabled={retryBusy || actionBusy !== null}
                          className="rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
                        >
                          {retryBusy ? "再試行中…" : "失敗分を再試行"}
                        </button>
                      ) : null}
                      {job.download_zip_url ? (
                        <button
                          type="button"
                          onClick={() =>
                            handleDownload(
                              `${job.id}:zip`,
                              job.download_zip_url as string,
                              `translations-${job.id.slice(0, 8)}.zip`,
                            )
                          }
                          disabled={downloadBusy !== null}
                          className="rounded-lg bg-blue-600 px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
                        >
                          {downloadBusy === `${job.id}:zip` ? "ZIP 作成中…" : "完了分を ZIP で取得"}
                        </button>
                      ) : null}
                      {!active && !job.can_retry ? (
                        <button
                          type="button"
                          onClick={() => removeJobFromList(job.id)}
                          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-500 transition hover:bg-slate-50"
                          title="一覧からこのジョブを外す（バックエンドからは自動で掃除されます）"
                        >
                          履歴から削除
                        </button>
                      ) : null}
                    </div>
                  </div>

                  <div className="mt-3">
                    <div
                      className="h-2 w-full overflow-hidden rounded-full bg-slate-100"
                      role="progressbar"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={percent}
                      aria-label="ジョブの進捗"
                    >
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          job.status === "failed"
                            ? "bg-red-500"
                            : job.status === "cancelled"
                              ? "bg-amber-500"
                              : job.status === "completed"
                                ? "bg-emerald-500"
                                : "bg-blue-500"
                        }`}
                        style={{ width: `${percent}%` }}
                      />
                    </div>
                  </div>

                  <JobError error={job.error} />

                  <ul className="mt-3 divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200">
                    {job.files.map((file: JobFile) => {
                      const filePercent = Math.round(
                        Math.max(0, Math.min(1, file.progress)) * 100,
                      );
                      const downloadKey = `${job.id}:${file.id}`;
                      return (
                        <li key={file.id} className="px-3 py-2.5">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <p className="truncate text-sm font-medium text-slate-800" title={file.filename}>
                                {file.filename}
                              </p>
                              <p className="mt-0.5 text-[11px] text-slate-500">
                                {file.format.toUpperCase()} ・ {formatBytes(file.size)} ・{" "}
                                {fileStatusLabel(file.status)}
                                {file.units_total > 0
                                  ? ` ・ ${file.units_done}/${file.units_total}`
                                  : ""}
                              </p>
                            </div>
                            {file.status === "completed" && file.download_url ? (
                              <button
                                type="button"
                                onClick={() =>
                                  handleDownload(
                                    downloadKey,
                                    file.download_url as string,
                                    file.filename,
                                  )
                                }
                                disabled={downloadBusy !== null}
                                className="rounded-lg border border-blue-300 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-800 transition hover:bg-blue-100 disabled:opacity-50"
                              >
                                {downloadBusy === downloadKey ? "取得中…" : "ダウンロード"}
                              </button>
                            ) : null}
                          </div>

                          {file.status === "running" || file.status === "pending" ? (
                            <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-slate-100">
                              <div
                                className="h-full rounded-full bg-blue-500 transition-all duration-500"
                                style={{ width: `${filePercent}%` }}
                              />
                            </div>
                          ) : null}

                          <JobError error={file.error} />
                        </li>
                      );
                    })}
                  </ul>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {actionError ? (
        <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          <p className="font-medium">操作に失敗しました</p>
          <p className="mt-0.5 text-xs break-words">{errorMessage(actionError)}</p>
          {actionHint ? <p className="mt-0.5 text-xs text-red-700">{actionHint}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
