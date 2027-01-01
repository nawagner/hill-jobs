interface KeywordsFieldProps {
  value: string;
  onChange: (value: string) => void;
}

/** Search words for an alert, matched like the home page's search box. */
export function KeywordsField({ value, onChange }: KeywordsFieldProps) {
  return (
    <div>
      <label htmlFor="keywords" className="block text-sm font-body font-medium text-slate-700 mb-1">
        Keywords
      </label>
      <input
        id="keywords"
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="intern"
        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm font-body text-slate-700 placeholder:text-slate-400 focus:border-gold-400 focus:outline-none focus:ring-2 focus:ring-gold-400/30"
      />
    </div>
  );
}
