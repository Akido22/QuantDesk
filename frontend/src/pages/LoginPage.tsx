import { useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../api/client";
import { useAuth } from "../hooks/useAuth";
import { useI18n } from "../hooks/useI18n";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Input } from "../components/ui/Input";

export function LoginPage() {
  const { login, isSubmitting } = useAuth();
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    setError(null);
    try {
      await login(email.trim(), password);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setError(t("login.error.credentials"));
      } else {
        setError(t("login.error.generic"));
      }
    }
  };

  return (
    <div className="grid min-h-full place-items-center bg-[radial-gradient(circle_at_50%_-10%,rgba(16,185,129,0.16),transparent_55%)] px-4 py-12">
      <div className="w-full max-w-md">
        <div className="mb-8 text-center">
          <div className="mx-auto grid h-12 w-12 place-items-center rounded-xl bg-emerald-500/15 font-mono text-base font-bold text-emerald-300">
            QD
          </div>
          <h1 className="mt-4 text-2xl font-semibold text-white">{t("login.title")}</h1>
          <p className="mt-1 text-sm text-mist-400">{t("login.subtitle")}</p>
        </div>

        <Card>
          <form
            className="flex flex-col gap-4"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            <Input
              label={t("login.email")}
              type="email"
              name="email"
              autoComplete="username"
              required
              autoFocus
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
            />
            <Input
              label={t("login.password")}
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
            />

            {error !== null && (
              <p
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300"
              >
                {error}
              </p>
            )}

            <Button
              type="submit"
              disabled={isSubmitting || email.trim() === "" || password === ""}
            >
              {isSubmitting ? t("login.submitting") : t("login.submit")}
            </Button>
          </form>

          <p className="mt-4 text-xs leading-relaxed text-mist-400">{t("login.hint")}</p>
        </Card>

        <p className="mt-6 text-center text-[11px] leading-relaxed text-mist-400">
          {t("app.disclaimer")}
        </p>
      </div>
    </div>
  );
}
