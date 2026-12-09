import type { ReactNode } from "react";

import { useI18n } from "../hooks/useI18n";
import { useMarketStream } from "../hooks/useMarketStream";
import { AppHeader } from "./AppHeader";

export function AppLayout({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  useMarketStream();
  return (
    <div className="min-h-full bg-ink-950">
      <AppHeader />
      <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-8">{children}</main>
      <footer className="mx-auto w-full max-w-6xl px-4 pb-8 text-xs leading-relaxed text-mist-400">
        {t("app.disclaimer")}
      </footer>
    </div>
  );
}
