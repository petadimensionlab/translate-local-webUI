import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  configureApiToken,
  fetchLanguages,
  fetchModels,
  loadModel,
} from "../lib/api";
import type { GlossaryTerm, Language, ModelsResponse } from "../lib/types";
import { errorHint, errorMessage } from "../lib/format";
import { LanguageBar } from "./LanguageBar";
import { ModelBar } from "./ModelBar";
import { OptionsPanel } from "./OptionsPanel";
import { TextTranslator } from "./TextTranslator";
import { BatchTranslator } from "./BatchTranslator";

const TOKEN_KEY = "plamo-translate-api-token";
const MODEL_KEY = "plamo-translate-model";

const FALLBACK_LANGUAGES: Language[] = [
  { code: "ja", name_ja: "日本語", name_en: "Japanese" },
  { code: "en", name_ja: "英語", name_en: "English" },
  { code: "zh-hans", name_ja: "中国語（簡体）", name_en: "Chinese (Simplified)" },
  { code: "ko", name_ja: "韓国語", name_en: "Korean" },
];

function readStorage(key: string): string {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function writeStorage(key: string, value: string): void {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
  } catch {
    // ignore unavailable storage
  }
}

function pickModel(data: ModelsResponse, current: string): string {
  const keys = data.models.map((m) => m.key);
  if (data.mode === "external" && data.active_model && keys.includes(data.active_model)) {
    return data.active_model;
  }
  if (keys.includes(current)) return current;
  if (data.active_model && keys.includes(data.active_model)) return data.active_model;
  return keys[0] ?? current;
}

export function TranslatorApp() {
  const [languages, setLanguages] = useState<Language[]>([]);
  const [languagesError, setLanguagesError] = useState<string | null>(null);

  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const [selectedModel, setSelectedModel] = useState("2b");
  const selectedModelRef = useRef("2b");
  const [loadingModel, setLoadingModel] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);

  const [apiToken, setApiToken] = useState("");

  const [tab, setTab] = useState<"text" | "batch">("text");
  const [sourceLang, setSourceLang] = useState("");
  const [targetLang, setTargetLang] = useState("ja");
  const [detectedLang, setDetectedLang] = useState<string | null>(null);
  const [form, setForm] = useState<"plain" | "polite" | null>(null);
  const [context, setContext] = useState("");
  const [glossary, setGlossary] = useState<GlossaryTerm[]>([]);
  const [useHistory, setUseHistory] = useState(true);

  useEffect(() => {
    const savedToken = readStorage(TOKEN_KEY);
    setApiToken(savedToken);
    configureApiToken(savedToken);
    const savedModel = readStorage(MODEL_KEY).trim().toLowerCase();
    if (savedModel) {
      selectedModelRef.current = savedModel;
      setSelectedModel(savedModel);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setModelsLoading(true);
    setModelsError(null);
    setLanguagesError(null);

    void (async () => {
      try {
        const list = await fetchLanguages(controller.signal);
        if (controller.signal.aborted) return;
        if (list.length > 0) setLanguages(list);
        else setLanguages(FALLBACK_LANGUAGES);
      } catch (err) {
        if (controller.signal.aborted) return;
        setLanguagesError(errorMessage(err));
        setLanguages((prev) => (prev.length > 0 ? prev : FALLBACK_LANGUAGES));
      }

      try {
        const data = await fetchModels(controller.signal);
        if (controller.signal.aborted) return;
        setModels(data);
        const next = pickModel(data, selectedModelRef.current);
        if (next !== selectedModelRef.current) {
          selectedModelRef.current = next;
          setSelectedModel(next);
          writeStorage(MODEL_KEY, next);
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        setModelsError(errorMessage(err));
      } finally {
        if (!controller.signal.aborted) setModelsLoading(false);
      }
    })();

    return () => controller.abort();
  }, [refreshTick]);

  const refresh = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  const handleSelectModel = (key: string) => {
    selectedModelRef.current = key;
    setSelectedModel(key);
    writeStorage(MODEL_KEY, key);
    setLoadError(null);
  };

  const handleLoadModel = async (key: string) => {
    setLoadingModel(key);
    setLoadError(null);
    try {
      const response = await loadModel(key);
      setModels((prev) =>
        prev
          ? {
              ...prev,
              models: response.models,
              active_model: response.active_model,
              running: response.status.running,
              last_error: response.status.last_error,
            }
          : prev,
      );
      selectedModelRef.current = key;
      setSelectedModel(key);
      writeStorage(MODEL_KEY, key);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err : new Error(errorMessage(err)));
    } finally {
      setLoadingModel(null);
    }
  };

  const handleApiTokenChange = (value: string) => {
    setApiToken(value);
    configureApiToken(value);
    writeStorage(TOKEN_KEY, value.trim());
  };

  const handleSourceChange = (code: string) => {
    setSourceLang(code);
    setDetectedLang(null);
  };

  const handleTargetChange = (code: string) => {
    setTargetLang(code);
    setDetectedLang(null);
    if (code !== "ja") setForm(null);
  };

  const handleSwap = (nextSource: string, nextTarget: string) => {
    setSourceLang(nextSource);
    setTargetLang(nextTarget);
    setDetectedLang(null);
    if (nextTarget !== "ja") setForm(null);
  };

  const translatorDisabled = loadingModel !== null;
  const tabClass = (active: boolean) =>
    `rounded-lg px-3 py-2 text-sm font-semibold transition ${
      active
        ? "bg-white text-blue-700 shadow-sm ring-1 ring-slate-200"
        : "text-slate-600 hover:bg-white/70 hover:text-slate-800"
    }`;

  return (
    <div className="space-y-4">
      <ModelBar
        data={models}
        loading={modelsLoading}
        error={modelsError}
        selectedModel={selectedModel}
        onSelect={handleSelectModel}
        onLoad={handleLoadModel}
        loadingModel={loadingModel}
        loadError={loadError}
        onRefresh={refresh}
        apiToken={apiToken}
        onApiTokenChange={handleApiTokenChange}
      />

      {languagesError ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span>
            言語一覧を取得できませんでした（{languagesError}）。主要言語のみ表示しています。
          </span>
          <button
            type="button"
            onClick={refresh}
            className="rounded-md border border-amber-300 bg-white px-2 py-1 font-medium text-amber-900 transition hover:bg-amber-100"
          >
            再取得
          </button>
        </div>
      ) : null}

      <LanguageBar
        languages={languages}
        sourceLang={sourceLang}
        targetLang={targetLang}
        detectedLang={detectedLang}
        form={form}
        onSourceChange={handleSourceChange}
        onTargetChange={handleTargetChange}
        onFormChange={setForm}
        onSwap={handleSwap}
        disabled={translatorDisabled}
      />

      <OptionsPanel
        context={context}
        onContextChange={setContext}
        glossary={glossary}
        onGlossaryChange={setGlossary}
        useHistory={useHistory}
        onUseHistoryChange={setUseHistory}
        disabled={translatorDisabled}
      />

      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-slate-100/80 p-1.5" role="tablist" aria-label="翻訳モード">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "text"}
          className={tabClass(tab === "text")}
          onClick={() => setTab("text")}
        >
          <span className="flex items-center gap-1.5">
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M4 7h9m-4-3 4 3-4 3M20 17h-9m4-3-4 3 4 3" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            テキスト翻訳
          </span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "batch"}
          className={tabClass(tab === "batch")}
          onClick={() => setTab("batch")}
        >
          <span className="flex items-center gap-1.5">
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M4 5h6l2 2h8v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5Zm0 4h16" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            ファイル一括翻訳
          </span>
        </button>
        <span className="ml-auto px-2 text-[11px] text-slate-500">
          原文の言語は「言語を自動検出」のままでもモデルが判定します
        </span>
      </div>

      {tab === "text" ? (
        <TextTranslator
          sourceLang={sourceLang}
          targetLang={targetLang}
          form={form}
          context={context}
          glossary={glossary}
          useHistory={useHistory}
          model={selectedModel}
          disabled={translatorDisabled}
          onDetectedLang={setDetectedLang}
        />
      ) : (
        <BatchTranslator
          sourceLang={sourceLang}
          targetLang={targetLang}
          form={form}
          context={context}
          glossary={glossary}
          useHistory={useHistory}
          model={selectedModel}
          disabled={translatorDisabled}
        />
      )}

      {loadingModel !== null ? (
        <p className="text-xs text-slate-500">
          {loadingModel.toUpperCase()} モデルを読み込んでいます。読み込み中は翻訳操作を無効化しています。
        </p>
      ) : null}

      {errorHint("model_missing") ? (
        <p className="text-[11px] leading-relaxed text-slate-500">
          ヒント: モデル未取得の場合は上のモデル欄に表示される <code className="rounded bg-slate-100 px-1">hf download</code>{" "}
          コマンドを実行し、バックエンドを再起動または「状態を更新」してください。
        </p>
      ) : null}
    </div>
  );
}
