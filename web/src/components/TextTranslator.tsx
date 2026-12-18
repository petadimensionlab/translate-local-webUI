import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, translateText } from "../lib/api";
import type { GlossaryTerm, HistoryPair, TranslateResponse } from "../lib/types";
import { errorCode, errorHint, errorMessage } from "../lib/format";

interface TextTranslatorProps {
  sourceLang: string;
  targetLang: string;
  form: "plain" | "polite" | null;
  context: string;
  glossary: GlossaryTerm[];
  useHistory: boolean;
  model: string | null;
  disabled?: boolean;
  onDetectedLang: (code: string | null) => void;
}

const MAX_HISTORY_CHARS = 200_000;

function historyForRequest(pair: HistoryPair | null): HistoryPair[] {
  if (!pair) return [];
  if (pair.source.length > MAX_HISTORY_CHARS || pair.target.length > MAX_HISTORY_CHARS) {
    return [];
  }
  return [pair];
}

export function TextTranslator({
  sourceLang,
  targetLang,
  form,
  context,
  glossary,
  useHistory,
  model,
  disabled = false,
  onDetectedLang,
}: TextTranslatorProps) {
  const [text, setText] = useState("");
  const [output, setOutput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [auto, setAuto] = useState(false);
  const [meta, setMeta] = useState<TranslateResponse | null>(null);
  const [copied, setCopied] = useState(false);
  const [lastPair, setLastPair] = useState<HistoryPair | null>(null);

  const lastPairRef = useRef<HistoryPair | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const requestSeq = useRef(0);

  useEffect(() => {
    lastPairRef.current = lastPair;
  }, [lastPair]);

  useEffect(() => {
    return () => controllerRef.current?.abort();
  }, []);

  const runTranslation = useCallback(
    async (inputText: string) => {
      const trimmed = inputText.trim();
      if (!trimmed) {
        setOutput("");
        setError(null);
        setMeta(null);
        onDetectedLang(null);
        return;
      }
      if (disabled) return;

      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;
      const seq = ++requestSeq.current;

      setLoading(true);
      setError(null);
      try {
        const response = await translateText(
          {
            text: inputText,
            source_lang: sourceLang || null,
            target_lang: targetLang,
            form: targetLang === "ja" ? form : null,
            context: context.trim() || null,
            glossary: glossary.filter((g) => g.source.trim() && g.target.trim()),
            model: model || null,
            use_history: useHistory,
            history: useHistory ? historyForRequest(lastPairRef.current) : [],
          },
          controller.signal,
        );
        if (seq !== requestSeq.current) return;
        setOutput(response.translation);
        setMeta(response);
        onDetectedLang(response.source_lang);
        if (response.translation.trim()) {
          setLastPair({ source: inputText, target: response.translation });
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (seq !== requestSeq.current) return;
        setError(err instanceof ApiError ? err : new Error(errorMessage(err)));
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [
      context,
      disabled,
      form,
      glossary,
      model,
      onDetectedLang,
      sourceLang,
      targetLang,
      useHistory,
    ],
  );

  const translateFnRef = useRef(runTranslation);
  useEffect(() => {
    translateFnRef.current = runTranslation;
  }, [runTranslation]);

  useEffect(() => {
    if (!auto || disabled) return;
    if (!text.trim()) return;
    const handle = window.setTimeout(() => {
      translateFnRef.current(text);
    }, 900);
    return () => window.clearTimeout(handle);
  }, [auto, disabled, text]);

  const handleTranslate = () => {
    void runTranslation(text);
  };

  const handleCopy = async () => {
    if (!output) return;
    try {
      await navigator.clipboard.writeText(output);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  const handleClear = () => {
    controllerRef.current?.abort();
    requestSeq.current += 1;
    setLoading(false);
    setText("");
    setOutput("");
    setError(null);
    setMeta(null);
    setLastPair(null);
    onDetectedLang(null);
  };

  const handleSwapOutput = () => {
    if (!output.trim()) return;
    setText(output);
    setOutput("");
    setMeta(null);
    setError(null);
    setLastPair(null);
  };

  const hint = errorCode(error) ? errorHint(errorCode(error) ?? "") : null;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="テキスト翻訳">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-slate-800">テキストを翻訳</h2>
          <span className="text-xs text-slate-500">
            {text.length > 0 ? `${text.length.toLocaleString("ja-JP")} 文字` : "長文は自動で分割して翻訳します"}
          </span>
        </div>
        <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
          <input
            type="checkbox"
            checked={auto}
            disabled={disabled}
            onChange={(e) => setAuto(e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 accent-blue-600"
          />
          自動翻訳（入力が落ち着いてから実行）
        </label>
      </div>

      <div className="grid gap-3 p-4 lg:grid-cols-2">
        <div className="flex flex-col">
          <label htmlFor="source-text" className="mb-1.5 text-xs font-semibold text-slate-700">
            原文
          </label>
          <textarea
            id="source-text"
            value={text}
            disabled={disabled}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                handleTranslate();
              }
            }}
            rows={12}
            placeholder="翻訳したいテキストを入力してください（⌘/Ctrl + Enter で翻訳）"
            className="min-h-[260px] w-full resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm leading-relaxed text-slate-900 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-200 disabled:opacity-60"
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleTranslate}
              disabled={disabled || loading || !text.trim()}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? (
                <>
                  <span
                    className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"
                    aria-hidden="true"
                  />
                  翻訳中…
                </>
              ) : (
                <>
                  <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                    <path d="M4 7h9m-4-3 4 3-4 3M20 17h-9m4-3-4 3 4 3" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                  翻訳
                </>
              )}
            </button>
            <button
              type="button"
              onClick={handleClear}
              className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-50"
            >
              クリア
            </button>
            <span className="text-[11px] text-slate-500">
              {auto ? "入力後 0.9 秒で自動実行されます" : "ボタンまたは ⌘/Ctrl + Enter で実行"}
            </span>
          </div>
        </div>

        <div className="flex flex-col">
          <div className="mb-1.5 flex items-center justify-between">
            <label htmlFor="translated-text" className="text-xs font-semibold text-slate-700">
              訳文
            </label>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleSwapOutput}
                disabled={!output.trim() || disabled}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
                title="訳文を原文欄へ移して続けて翻訳する"
              >
                原文へ戻す
              </button>
              <button
                type="button"
                onClick={handleCopy}
                disabled={!output}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
              >
                {copied ? "コピーしました" : "コピー"}
              </button>
            </div>
          </div>
          <textarea
            id="translated-text"
            value={output}
            readOnly
            rows={12}
            placeholder="翻訳結果がここに表示されます"
            className="min-h-[260px] w-full resize-y rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm leading-relaxed text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
          />

          {error ? (
            <div className="mt-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
              <p className="font-medium">翻訳できませんでした</p>
              <p className="mt-0.5 text-xs break-words">{errorMessage(error)}</p>
              {hint ? <p className="mt-0.5 text-xs text-red-700">{hint}</p> : null}
            </div>
          ) : null}

          {meta ? (
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
              <span>モデル: {meta.model.toUpperCase()}</span>
              <span>チャンク: {meta.chunks}</span>
              <span>入力トークン: {meta.usage.prompt_tokens ?? "-"}</span>
              <span>出力トークン: {meta.usage.completion_tokens ?? "-"}</span>
              {meta.form ? <span>文体: {meta.form}</span> : null}
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}
