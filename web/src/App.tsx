import { useCallback, useEffect, useState } from "react";
import {
  applyPreviewAction,
  fetchCandles,
  fetchDashboard,
  getActiveSession,
  sendLiveAction,
  supabase,
  type WebActionPayload,
} from "./api";
import { AppShell } from "./components/AppShell";
import { createPreviewDashboard } from "./previewData";
import type { DashboardPayload, Market, Recommendation, ScreenerCandidate, TabId } from "./types";
import { IntelView } from "./views/IntelView";
import { PortfolioView } from "./views/PortfolioView";
import { RadarView } from "./views/RadarView";
import { ScreenerView } from "./views/ScreenerView";
import { TrackRecordView } from "./views/TrackRecordView";

interface PrefillBuy {
  symbol: string;
  market: Market;
  price: number;
  sl?: number | null;
  tp1?: number | null;
  tp2?: number | null;
}

export function App() {
  const [activeTab, setActiveTab] = useState<TabId>("radar");
  const [token, setToken] = useState<string | undefined>(undefined);
  const [data, setData] = useState<DashboardPayload>(() => createPreviewDashboard());
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ text: string; isErr?: boolean } | null>(null);

  const [selectedSymbol, setSelectedSymbol] = useState("BBCA");
  const [selectedMarket, setSelectedMarket] = useState<Market>("IDX");
  const [prefillBuy, setPrefillBuy] = useState<PrefillBuy | null>(null);

  const showToast = useCallback((text: string, isErr = false) => {
    setToast({ text, isErr });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4500);
    return () => clearTimeout(t);
  }, [toast]);

  const refresh = useCallback(async (overrideToken?: string) => {
    const activeTok = overrideToken ?? token;
    setLoading(true);
    setLoadError(null);
    try {
      const next = await fetchDashboard(activeTok);
      setData(next);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Gagal memuat data dashboard");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    getActiveSession().then((sess) => {
      const tok = sess?.access_token;
      setToken(tok);
      void refresh(tok);
    });
    if (!supabase) return;
    const { data: sub } = supabase.auth.onAuthStateChange((_ev, sess) => {
      const tok = sess?.access_token;
      setToken(tok);
      void refresh(tok);
    });
    return () => sub.subscription.unsubscribe();
  }, [refresh]);

  const handleLoadCandles = useCallback(
    (symbol: string, market: Market, range: string, interval: string) =>
      fetchCandles(symbol, market, range, interval, data.mode === "live" ? token : undefined),
    [data.mode, token],
  );

  const handleAction = useCallback(
    async (payload: WebActionPayload) => {
      if (data.mode === "live" && token) {
        try {
          const res = await sendLiveAction(payload, token);
          const warnTxt = res.warnings?.length ? ` (${res.warnings.join(" ")})` : "";
          showToast(`${res.message}${warnTxt}`);
          await refresh(token);
        } catch (e) {
          showToast(e instanceof Error ? e.message : "Aksi gagal dijalankan.", true);
        }
        return;
      }
      const { next, result } = applyPreviewAction(data, payload);
      setData(next);
      showToast(result.message, !result.ok);
    },
    [data, token, refresh, showToast],
  );

  const handleInspectSymbol = useCallback((symbol: string, market: Market) => {
    setSelectedSymbol(symbol);
    setSelectedMarket(market);
    setActiveTab("screener");
  }, []);

  const handlePrefillRec = useCallback((rec: Recommendation) => {
    setPrefillBuy({
      symbol: rec.symbol,
      market: rec.market,
      price: rec.last_price ?? rec.entry_high,
      sl: rec.stop_current || rec.sl,
      tp1: rec.tp1,
      tp2: rec.tp2,
    });
    setActiveTab("portofolio");
  }, []);

  const handlePrefillCand = useCallback((cand: ScreenerCandidate) => {
    setPrefillBuy({
      symbol: cand.symbol,
      market: cand.market,
      price: Number(cand.metrics.close ?? cand.levels.entry_high),
      sl: cand.levels.sl,
      tp1: cand.levels.tp1,
      tp2: cand.levels.tp2,
    });
    setActiveTab("portofolio");
  }, []);

  const handleToggleWatch = useCallback(
    (symbol: string, market: Market, watched: boolean) => {
      void handleAction({ type: watched ? "pantau_remove" : "pantau_add", symbol, market });
    },
    [handleAction],
  );

  const handleTriggerTask = useCallback(
    async (type: "trigger_cek" | "trigger_screen", symbol: string, market: Market) => {
      await handleAction({ type, symbol, market });
    },
    [handleAction],
  );

  const handlePromoteRec = useCallback(
    async (origin: "cek" | "screen", symbol: string, market: Market) => {
      await handleAction({ type: "promote_rec", origin, symbol, market });
    },
    [handleAction],
  );

  return (
    <AppShell
      activeTab={activeTab}
      onTabChange={setActiveTab}
      data={data}
      loading={loading}
      onRefresh={() => void refresh()}
      isLiveAuth={Boolean(token)}
    >
      {data.mode === "preview" && (
        <div className="notice-banner" style={{ borderColor: "var(--warn)" }}>
          <span style={{ fontSize: 13 }}>
            <strong>Mode Pratinjau (Data Contoh):</strong> Seluruh tombol pantau, catat beli/jual, ubah SL, dan grafik Canvas berjalan interaktif di browser. Hubungkan <code>web/.env.local</code> dan klik <strong>Masuk Live</strong> untuk sinkronisasi ke Telegram & Supabase nyata.
          </span>
        </div>
      )}

      {loadError && (
        <div className="notice-banner" style={{ borderColor: "var(--down)" }}>
          <span style={{ color: "var(--down)", fontSize: 13 }}>{loadError}</span>
          <button type="button" className="btn" onClick={() => void refresh()}>
            Coba Lagi
          </button>
        </div>
      )}

      {activeTab === "radar" && (
        <RadarView
          data={data}
          onInspectSymbol={handleInspectSymbol}
          onPrefillBuy={handlePrefillRec}
          onToggleWatch={handleToggleWatch}
        />
      )}

      {activeTab === "screener" && (
        <ScreenerView
          data={data}
          selectedSymbol={selectedSymbol}
          selectedMarket={selectedMarket}
          onSelectSymbol={(sym, mkt) => {
            setSelectedSymbol(sym);
            setSelectedMarket(mkt);
          }}
          loadCandles={handleLoadCandles}
          onTriggerTask={handleTriggerTask}
          onTriggerHunter={() => handleAction({ type: "trigger_hunter" })}
          onSaveCustomScreeners={(screeners) => handleAction({ type: "save_custom_screeners", screeners })}
          onPromoteRec={handlePromoteRec}
          onToggleWatch={handleToggleWatch}
          onPrefillBuyCandidate={handlePrefillCand}
        />
      )}

      {activeTab === "portofolio" && (
        <PortfolioView
          data={data}
          prefill={prefillBuy}
          onAction={handleAction}
          onInspectSymbol={handleInspectSymbol}
        />
      )}

      {activeTab === "intel" && (
        <IntelView
          data={data}
          onInspectSymbol={handleInspectSymbol}
          onPromoteRec={handlePromoteRec}
        />
      )}

      {activeTab === "rapor" && <TrackRecordView data={data} onAction={handleAction} onInspectSymbol={handleInspectSymbol} />}

      {toast && (
        <div className="toast" role="status" style={{ borderColor: toast.isErr ? "var(--down)" : "var(--up)" }}>
          <span style={{ fontSize: 13 }}>{toast.text}</span>
          <button type="button" className="btn icon-btn" aria-label="Tutup notifikasi" onClick={() => setToast(null)}>
            X
          </button>
        </div>
      )}
    </AppShell>
  );
}
export default App;
