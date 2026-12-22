export const languageNames: Record<string, string> = {
  en: "English",
  hi: "हिन्दी (Hindi)",
  bn: "বাংলা (Bengali)",
  ta: "தமிழ் (Tamil)",
  te: "తెలుగు (Telugu)",
  mr: "मराठी (Marathi)",
  ar: "العربية (Arabic)",
  ur: "اردو (Urdu)",
  es: "Español (Spanish)",
  fr: "Français (French)",
  de: "Deutsch (German)",
  pt: "Português (Portuguese)",
  it: "Italiano (Italian)",
  ru: "Русский (Russian)",
  zh: "中文 (Chinese)",
  ja: "日本語 (Japanese)",
  ko: "한국어 (Korean)",
};

export function configuredLanguages(values?: string[]) {
  const codes = [
    ...new Set(
      (values ?? [])
        .map((value) => value.trim().toLowerCase().split("-")[0])
        .filter((code) => Object.hasOwn(languageNames, code)),
    ),
  ].slice(0, 10);
  return codes.length ? codes : ["en"];
}

export function LanguageSettings({
  values,
  onChange,
}: {
  values: string[];
  onChange: (values: string[]) => void;
}) {
  const languages = configuredLanguages(values);
  return (
    <fieldset>
      <legend>AI response languages</legend>
      <p className="fine">
        Choose up to 10 languages. Automatic detection uses the question and
        falls back to your default when uncertain. Source passages and exact
        FAQs keep their original language. Your AI model must support the
        selected languages.
      </p>
      <label>
        Default response language
        <select
          value={languages[0]}
          onChange={(event) =>
            onChange([
              event.target.value,
              ...languages.filter((code) => code !== event.target.value),
            ])
          }
        >
          {languages.map((code) => (
            <option key={code} value={code}>
              {languageNames[code]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Add response language
        <select
          value=""
          disabled={languages.length >= 10}
          onChange={(event) => {
            if (event.target.value)
              onChange([...languages, event.target.value]);
          }}
        >
          <option value="">Choose a language</option>
          {Object.entries(languageNames)
            .filter(([code]) => !languages.includes(code))
            .map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
        </select>
      </label>
      <div className="button-row">
        {languages.map((code) => (
          <button
            key={code}
            type="button"
            disabled={languages.length === 1}
            aria-label={"Remove " + languageNames[code]}
            onClick={() =>
              onChange(languages.filter((value) => value !== code))
            }
          >
            {languageNames[code]} {languages.length > 1 ? "×" : ""}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
