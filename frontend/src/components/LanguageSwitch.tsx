import { useI18n } from "../hooks/useI18n";
import type { Locale } from "../hooks/useI18n";

const options: { locale: Locale; label: string }[] = [
  { locale: "ru", label: "RU" },
  { locale: "en", label: "EN" },
];

export function LanguageSwitch() {
  const { locale, setLocale } = useI18n();

  return (
    <div
      className="flex items-center gap-1 rounded-lg border border-ink-700 bg-ink-900 p-0.5"
      role="group"
      aria-label="Language"
    >
      {options.map((option) => {
        const active = option.locale === locale;
        return (
          <button
            key={option.locale}
            type="button"
            onClick={() => {
              setLocale(option.locale);
            }}
            aria-pressed={active}
            className={`rounded-md px-2 py-1 text-[11px] font-semibold transition ${
              active ? "bg-ink-700 text-white" : "text-mist-400 hover:text-mist-200"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
