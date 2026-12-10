import { NavLink } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import { useI18n } from "../hooks/useI18n";
import { LanguageSwitch } from "./LanguageSwitch";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

const links = [
  { to: "/", labelKey: "nav.dashboard" },
  { to: "/data", labelKey: "nav.data" },
  { to: "/signals", labelKey: "nav.signals" },
  { to: "/strategies", labelKey: "nav.strategies" },
  { to: "/ml", labelKey: "nav.ml" },
  { to: "/backtests", labelKey: "nav.backtests" },
  { to: "/optimizations", labelKey: "nav.optimizations" },
  { to: "/paper", labelKey: "nav.paper" },
  { to: "/live", labelKey: "nav.live" },
] as const;

export function AppHeader() {
  const { user, logout } = useAuth();
  const { t } = useI18n();

  return (
    <header className="border-b border-ink-700/70 bg-ink-900/60 backdrop-blur">
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-emerald-500/15 font-mono text-sm font-bold text-emerald-300">
            QD
          </div>
          <div>
            <p className="text-sm font-semibold text-white">{t("app.name")}</p>
            <p className="text-[11px] text-mist-400">{t("app.tagline")}</p>
          </div>
          <Badge tone="info">{t("badge.paper")}</Badge>
          <Badge tone="warning">{t("badge.liveOff")}</Badge>
          <nav className="flex items-center gap-1">
            {links.map((link) => (
              <NavLink
                key={link.to}
                to={link.to}
                end={link.to === "/"}
                className={({ isActive }) =>
                  `rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    isActive ? "bg-ink-700 text-white" : "text-mist-400 hover:text-mist-200"
                  }`
                }
              >
                {t(link.labelKey)}
              </NavLink>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <LanguageSwitch />
          <div className="text-right text-xs leading-tight">
            <p className="text-mist-200">{user?.email ?? t("common.unknown")}</p>
            <p className="text-mist-400">{user?.role ?? ""}</p>
          </div>
          <Button variant="ghost" onClick={logout}>
            {t("nav.logout")}
          </Button>
        </div>
      </div>
    </header>
  );
}
