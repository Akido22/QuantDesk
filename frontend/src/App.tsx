import { Navigate, Outlet, Route, Routes } from "react-router-dom";

import { AppLayout } from "./components/AppLayout";
import { RequireAuth } from "./components/RequireAuth";
import { useAuth } from "./hooks/useAuth";
import { useI18n } from "./hooks/useI18n";
import { BacktestReportPage } from "./pages/BacktestReportPage";
import { BacktestsPage } from "./pages/BacktestsPage";
import { OptimizationReportPage } from "./pages/OptimizationReportPage";
import { OptimizationsPage } from "./pages/OptimizationsPage";
import { LivePage } from "./pages/LivePage";
import { MLPage } from "./pages/MLPage";
import { PaperPage } from "./pages/PaperPage";
import { ChartPage } from "./pages/ChartPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DataPage } from "./pages/DataPage";
import { LoginPage } from "./pages/LoginPage";
import { SignalsPage } from "./pages/SignalsPage";
import { StrategiesPage } from "./pages/StrategiesPage";

function LoadingScreen() {
  const { t } = useI18n();
  return (
    <div className="grid min-h-full place-items-center bg-ink-950">
      <p className="text-sm text-mist-400">{t("common.loading")}</p>
    </div>
  );
}

export function App() {
  const { status } = useAuth();

  if (status === "loading") {
    return <LoadingScreen />;
  }

  return (
    <Routes>
      <Route
        path="/login"
        element={status === "authenticated" ? <Navigate to="/" replace /> : <LoginPage />}
      />
      <Route
        element={
          <RequireAuth>
            <AppLayout>
              <Outlet />
            </AppLayout>
          </RequireAuth>
        }
      >
        <Route path="/" element={<DashboardPage />} />
        <Route path="/data" element={<DataPage />} />
        <Route path="/charts/:instrumentId" element={<ChartPage />} />
        <Route path="/signals" element={<SignalsPage />} />
        <Route path="/strategies" element={<StrategiesPage />} />
        <Route path="/ml" element={<MLPage />} />
        <Route path="/backtests" element={<BacktestsPage />} />
        <Route path="/backtests/:runId" element={<BacktestReportPage />} />
        <Route path="/optimizations" element={<OptimizationsPage />} />
        <Route path="/optimizations/:jobId" element={<OptimizationReportPage />} />
        <Route path="/paper" element={<PaperPage />} />
        <Route path="/live" element={<LivePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
