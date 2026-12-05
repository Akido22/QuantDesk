import type { TranslationKey } from "../i18n/ru";

export function formatTs(iso: string | null): string {
  if (iso === null) {
    return "—";
  }
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) {
    return "—";
  }
  return `${moment.toISOString().slice(0, 16).replace("T", " ")}Z`;
}

export function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`;
}

const ASSET_KEYS: Record<string, TranslationKey> = {
  ru_stocks: "asset.ru_stocks",
  us_stocks: "asset.us_stocks",
  forex: "asset.forex",
  crypto: "asset.crypto",
  index: "asset.index",
  cfd: "asset.cfd",
  metal: "asset.metal",
};

export function assetClassKey(assetClass: string): TranslationKey | null {
  return ASSET_KEYS[assetClass] ?? null;
}
