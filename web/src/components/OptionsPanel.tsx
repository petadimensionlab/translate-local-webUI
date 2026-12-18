import type { GlossaryTerm } from "../lib/types";

interface OptionsPanelProps {
  context: string;
  onContextChange: (value: string) => void;
  glossary: GlossaryTerm[];
  onGlossaryChange: (terms: GlossaryTerm[]) => void;
  useHistory: boolean;
  onUseHistoryChange: (value: boolean) => void;
  disabled?: boolean;
  compactNote?: string;
}

export function OptionsPanel({
  context,
  onContextChange,
  glossary,
  onGlossaryChange,
  useHistory,
  onUseHistoryChange,
  disabled = false,
  compactNote,
}: OptionsPanelProps) {
  const activeGlossary = glossary.filter((g) => g.source.trim() && g.target.trim());

  const updateTerm = (index: number, patch: Partial<GlossaryTerm>) => {
    onGlossaryChange(glossary.map((term, i) => (i === index ? { ...term, ...patch } : term)));
  };

  const removeTerm = (index: number) => {
    onGlossaryChange(glossary.filter((_, i) => i !== index));
  };

  const addTerm = () => {
    onGlossaryChange([...glossary, { source: "", target: "" }]);
  };

  return (
    <details className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 text-sm font-semibold text-slate-800">
        <span className="flex items-center gap-2">
          <svg viewBox="0 0 24 24" className="h-4 w-4 text-slate-500" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1" strokeLinecap="round" />
            <circle cx="12" cy="12" r="3" />
          </svg>
          翻訳オプション（文脈・用語集・履歴）
        </span>
        <span className="flex flex-wrap items-center gap-1.5 text-[11px] font-medium">
          {context.trim() ? (
            <span className="rounded-full bg-blue-100 px-2 py-0.5 text-blue-800">文脈あり</span>
          ) : null}
          {activeGlossary.length > 0 ? (
            <span className="rounded-full bg-blue-100 px-2 py-0.5 text-blue-800">
              用語集 {activeGlossary.length} 件
            </span>
          ) : null}
          {useHistory ? (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">履歴 ON</span>
          ) : (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">履歴 OFF</span>
          )}
        </span>
      </summary>

      <div className="space-y-4 border-t border-slate-100 px-4 py-4">
        {compactNote ? <p className="text-xs text-slate-500">{compactNote}</p> : null}

        <div>
          <label htmlFor="context-input" className="text-xs font-semibold text-slate-700">
            文脈・分野（任意）
          </label>
          <textarea
            id="context-input"
            rows={2}
            value={context}
            disabled={disabled}
            onChange={(e) => onContextChange(e.target.value)}
            placeholder="例: 医療分野の患者向け説明文。専門用語は一般的な日本語訳語を使ってください。"
            className="mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-200 disabled:opacity-60"
          />
          <p className="mt-1 text-[11px] text-slate-500">
            文体・分野・話者の意図などをモデルに伝えます。原文や用語集に <code>&lt;|plamo:</code> を含む場合は利用できません。
          </p>
        </div>

        <div>
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-semibold text-slate-700">用語集（任意）</p>
            <button
              type="button"
              onClick={addTerm}
              disabled={disabled || glossary.length >= 500}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
            >
              + 用語を追加
            </button>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            原文に含まれる語を指定した訳語へ統一します。原文・訳語の両方を入力した行のみ送信されます（最大 500 件）。
          </p>

          {glossary.length === 0 ? (
            <p className="mt-2 rounded-lg border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">
              用語は登録されていません。
            </p>
          ) : (
            <div className="mt-2 space-y-2">
              {glossary.map((term, index) => (
                <div key={index} className="flex items-center gap-2">
                  <label className="sr-only" htmlFor={`glossary-source-${index}`}>
                    原文の用語
                  </label>
                  <input
                    id={`glossary-source-${index}`}
                    value={term.source}
                    disabled={disabled}
                    onChange={(e) => updateTerm(index, { source: e.target.value })}
                    placeholder="原文の用語"
                    className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200 disabled:opacity-60"
                  />
                  <span className="text-slate-400" aria-hidden="true">
                    →
                  </span>
                  <label className="sr-only" htmlFor={`glossary-target-${index}`}>
                    訳語
                  </label>
                  <input
                    id={`glossary-target-${index}`}
                    value={term.target}
                    disabled={disabled}
                    onChange={(e) => updateTerm(index, { target: e.target.value })}
                    placeholder="訳語"
                    className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200 disabled:opacity-60"
                  />
                  <button
                    type="button"
                    onClick={() => removeTerm(index)}
                    disabled={disabled}
                    aria-label={`${index + 1} 行目の用語を削除`}
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                  >
                    <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                      <path d="M6 6l12 12M18 6 6 18" strokeLinecap="round" />
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <label className="flex items-start gap-2.5 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={useHistory}
            disabled={disabled}
            onChange={(e) => onUseHistoryChange(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-blue-600"
          />
          <span>
            <span className="font-medium">直前の翻訳を文脈として使う</span>
            <span className="mt-0.5 block text-[11px] text-slate-500">
              テキスト翻訳では直前の（原文, 訳文）1 対を、ファイル翻訳では直前セグメントの対を履歴として参照します。トークン予算に収まらない場合は自動で省略されます。
            </span>
          </span>
        </label>
      </div>
    </details>
  );
}
