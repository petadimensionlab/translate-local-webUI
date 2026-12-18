import type { Language } from "../lib/types";

interface LanguageBarProps {
  languages: Language[];
  sourceLang: string;
  targetLang: string;
  detectedLang: string | null;
  form: "plain" | "polite" | null;
  onSourceChange: (code: string) => void;
  onTargetChange: (code: string) => void;
  onFormChange: (form: "plain" | "polite" | null) => void;
  onSwap: (nextSource: string, nextTarget: string) => void;
  disabled?: boolean;
}

export function LanguageBar({
  languages,
  sourceLang,
  targetLang,
  detectedLang,
  form,
  onSourceChange,
  onTargetChange,
  onFormChange,
  onSwap,
  disabled = false,
}: LanguageBarProps) {
  const detectedName = detectedLang
    ? languages.find((l) => l.code === detectedLang)?.name_ja ?? detectedLang
    : null;

  const handleSwap = () => {
    const nextSource = targetLang;
    let nextTarget = sourceLang;
    if (!nextTarget) {
      const fallback = detectedLang && detectedLang !== nextSource ? detectedLang : "en";
      nextTarget = fallback !== nextSource ? fallback : "ja";
    }
    onSwap(nextSource, nextTarget);
  };

  const selectClass =
    "w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 shadow-sm outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-200 disabled:opacity-60";

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-col gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm sm:flex-row sm:items-center">
        <div className="flex-1">
          <label htmlFor="source-lang" className="sr-only">
            原文の言語
          </label>
          <select
            id="source-lang"
            className={selectClass}
            value={sourceLang}
            disabled={disabled}
            onChange={(e) => onSourceChange(e.target.value)}
          >
            <option value="">言語を自動検出</option>
            {languages.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.name_ja}
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          onClick={handleSwap}
          disabled={disabled}
          className="mx-auto flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-slate-50 text-slate-600 transition hover:bg-blue-50 hover:text-blue-700 disabled:opacity-50"
          aria-label="原文と訳文の言語を入れ替える"
          title="言語を入れ替える"
        >
          <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 7h13m0 0-3-3m3 3-3 3M20 17H7m0 0 3 3m-3-3 3-3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>

        <div className="flex-1">
          <label htmlFor="target-lang" className="sr-only">
            訳文の言語
          </label>
          <select
            id="target-lang"
            className={selectClass}
            value={targetLang}
            disabled={disabled}
            onChange={(e) => onTargetChange(e.target.value)}
          >
            {languages.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.name_ja}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-1 text-xs text-slate-500">
        {sourceLang === "" ? (
          <span>
            原文の言語:{" "}
            {detectedName ? (
              <span className="font-medium text-slate-700">自動検出（{detectedName}）</span>
            ) : (
              "モデルが自動判定します"
            )}
          </span>
        ) : (
          <span>
            原文:{" "}
            <span className="font-medium text-slate-700">
              {languages.find((l) => l.code === sourceLang)?.name_ja ?? sourceLang}
            </span>
          </span>
        )}

        {targetLang === "ja" ? (
          <label className="flex items-center gap-1.5">
            <span>文体（日本語）</span>
            <select
              className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-800 outline-none focus:border-blue-500"
              value={form ?? ""}
              disabled={disabled}
              onChange={(e) =>
                onFormChange(
                  e.target.value === "plain" || e.target.value === "polite"
                    ? e.target.value
                    : null,
                )
              }
            >
              <option value="">モデルに委ねる</option>
              <option value="plain">常体 (plain)</option>
              <option value="polite">敬体 (polite)</option>
            </select>
          </label>
        ) : null}
      </div>
    </div>
  );
}
