import { Link } from "react-router-dom";

import { StatusPanel } from "../components/StatusPanel";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import { useStatusChannel } from "../hooks/useStatusChannel";

export function DashboardPage() {
  const { connection, report, isLoading, refresh } = useStatusChannel();
  const { t } = useI18n();

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold text-white">{t("dashboard.title")}</h1>
        <p className="text-sm text-mist-400">{t("dashboard.subtitle")}</p>
      </div>

      <StatusPanel
        connection={connection}
        report={report}
        isLoading={isLoading}
        onRefresh={refresh}
      />

      <Card>
        <h2 className="text-base font-semibold text-white">{t("data.title")}</h2>
        <p className="mt-2 text-sm leading-relaxed text-mist-400">{t("data.subtitle")}</p>
        <p className="mt-3 text-xs text-mist-400">{t("dashboard.empty.next")}</p>
        <Link
          to="/data"
          className="mt-4 inline-flex text-sm font-medium text-emerald-300 hover:text-emerald-200"
        >
          {t("nav.data")} →
        </Link>
      </Card>
    </>
  );
}
