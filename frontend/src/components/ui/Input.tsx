import { useId } from "react";
import type { InputHTMLAttributes } from "react";

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: string;
}

export function Input({ label, hint, id, className = "", ...props }: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;

  return (
    <div className="flex flex-col gap-1.5">
      <label
        htmlFor={inputId}
        className="text-xs font-medium uppercase tracking-wide text-mist-400"
      >
        {label}
      </label>
      <input
        id={inputId}
        className={`rounded-lg border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-mist-200 outline-none transition placeholder:text-ink-600 focus:border-emerald-500/70 focus:ring-2 focus:ring-emerald-500/20 ${className}`}
        {...props}
      />
      {hint !== undefined && <p className="text-xs text-mist-400">{hint}</p>}
    </div>
  );
}
