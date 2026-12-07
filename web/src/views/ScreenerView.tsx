import { useDeferredValue, useEffect, useMemo, useState } from "react";
import { CandleChart } from "../components/CandleChart";
import { HunterPanel } from "../components/HunterPanel";
import { fmtNum, fmtPrice, fmtRr, fmtSignedPct } from "../format";
import type {
  CandleSeriesResponse,
  CustomScreenerDef,
  DashboardPayload,
  Market,
  ScreenerCandidate,
} from "../types";

interface Props {
  data: DashboardPayload;
  selectedSymbol: string;
  selectedMarket: Market;
  onSelectSymbol: (symbol: string, market: Market) => void;
  loadCandles: (symbol: string, market: Market, range: string, interval: string) => Promise<CandleSeriesResponse>;
  onTriggerTask: (type: "trigger_cek" | "trigger_screen", symbol: string, market: Market) => Promise<void>;
  onTriggerHunter: () => Promise<void>;
  onSaveCustomScreeners: (screeners: CustomScreenerDef[]) => Promise<void>;
  onPromoteRec: (origin: "cek" | "screen", symbol: string, market: Market) => Promise<void>;
  onToggleWatch: (symbol: string, market: Market, watched: boolean) => void;
  onPrefillBuyCandidate: (cand: ScreenerCandidate) => void;
}

const STRATEGIES = ["semua", "pullback", "breakout", "rebound", "swing", "harian", "investasi", "micin"] as const;

const RULE_LABEL: Record<string, string> = {
  laba_turun_2q: "Laba turun 2 kuartal berturut-turut",
  unlock_besar: "Unlock token besar",
  intel_negatif_resmi: "Kabar resmi negatif",
  harga_tutup_di_bawah: "Harga tutup di bawah level",
};

function formatInvalidations(
  rules?: Array<string | { kind?: string; description?: string }>,
  legacy?: string[],
): string[] {
  const raw = rules?.length ? rules : (legacy ?? []);
  return raw
    .map((r) => (typeof r === "string" ? r : (r.description || (r.kind ? RULE_LABEL[r.kind] ?? r.kind : ""))))
    .filter(Boolean);
}

function decisionBadgeClass(label: string): string {
  const low = label.toLowerCase();
  if (low.includes("layak beli") || low === "beli" || low.includes("aktif") || low.includes("tp1")) return "badge-up";
  if (low.includes("hindari") || low.includes("sl")) return "badge-down";
  if (low.includes("tunggu") || low.includes("menunggu")) return "badge-warn";
  return "badge-accent";
}

export function ScreenerView({
  data,
  selectedSymbol,
  selectedMarket,
  onSelectSymbol,
  loadCandles,
  onTriggerTask,
  onTriggerHunter,
  onSaveCustomScreeners,
  onPromoteRec,
  onToggleWatch,
  onPrefillBuyCandidate,
}: Props) {
  const [screenerTab, setScreenerTab] = useState<"hunter" | "multi">("hunter");
  const [marketFilter, setMarketFilter] = useState<"SEMUA" | Market>("SEMUA");
  const [stratFilter, setStratFilter] = useState<string>("semua");
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query);

  const [range, setRange] = useState<"1mo" | "3mo" | "6mo" | "1y">("6mo");
  const [interval, setInterval] = useState<"1d" | "1h">("1d");
  const [series, setSeries] = useState<CandleSeriesResponse | null>(null);
  const [chartLoading, setChartLoading] = useState(false);
  const [chartErr, setChartErr] = useState<string | null>(null);

  const [cekInput, setCekInput] = useState(selectedSymbol);
  const [cekMarket, setCekMarket] = useState<Market>(selectedMarket);
  const [busyTrigger, setBusyTrigger] = useState(false);

  const candidates = data.settings.screener_snapshot?.candidates ?? [];
  const nearMisses = data.settings.screener_snapshot?.near_misses ?? [];
  const watchlist = data.settings.watchlist ?? [];

  const filtered = useMemo(() => {
    const q = deferredQuery.trim().toUpperCase();
    return candidates
      .filter((c) => (marketFilter === "SEMUA" ? true : c.market === marketFilter))
      .filter((c) => (stratFilter === "semua" ? true : c.strategy === stratFilter))
      .filter((c) => (!q ? true : c.symbol.includes(q) || (c.name ?? "").toUpperCase().includes(q)))
      .sort((a, b) => b.score - a.score);
  }, [candidates, marketFilter, stratFilter, deferredQuery]);

  const activeCand = useMemo(
    () => candidates.find((c) => c.symbol === selectedSymbol && c.market === selectedMarket) ?? filtered[0] ?? null,
    [candidates, filtered, selectedSymbol, selectedMarket],
  );

  const activeRec = useMemo(
    () => data.recommendations.find((r) => r.symbol === selectedSymbol && r.market === selectedMarket),
    [data.recommendations, selectedSymbol, selectedMarket],
  );

  const activeThesis = useMemo(
    () => data.theses.find((t) => t.symbol === selectedSymbol && t.market === selectedMarket),
    [data.theses, selectedSymbol, selectedMarket],
  );

  const activeCheck = useMemo(
    () => data.check_history.find((c) => c.symbol === selectedSymbol && c.market === selectedMarket),
    [data.check_history, selectedSymbol, selectedMarket],
  );

  useEffect(() => {
    setCekInput(selectedSymbol);
    setCekMarket(selectedMarket);
  }, [selectedSymbol, selectedMarket]);

  useEffect(() => {
    let alive = true;
    setChartLoading(true);
    setChartErr(null);
    loadCandles(selectedSymbol, selectedMarket, range, interval)
      .then((res) => {
        if (alive) setSeries(res);
      })
      .catch((e) => {
        if (alive) setChartErr(e instanceof Error ? e.message : "Gagal memuat data grafik");
      })
      .finally(() => {
        if (alive) setChartLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedSymbol, selectedMarket, range, interval, loadCandles]);

  const overlayLevels = useMemo(() => {
    if (activeCand) {
      return {
        entryLow: activeCand.levels.entry_low,
        entryHigh: activeCand.levels.entry_high,
        sl: activeCand.levels.sl,
        tp1: activeCand.levels.tp1,
        tp2: activeCand.levels.tp2,
      };
    }
    if (activeRec) {
      return {
        entryLow: activeRec.entry_low,
        entryHigh: activeRec.entry_high,
        sl: activeRec.stop_current || activeRec.sl,
        tp1: activeRec.tp1,
        tp2: activeRec.tp2,
      };
    }
    if (activeCheck) {
      const lv = activeCheck.levels;
      return {
        entryLow: lv?.entry_low ?? activeCheck.entry_low,
        entryHigh: lv?.entry_high ?? activeCheck.entry_high,
        sl: lv?.sl ?? activeCheck.sl,
        tp1: lv?.tp1 ?? activeCheck.tp1,
        tp2: lv?.tp2 ?? activeCheck.tp2,
      };
    }
    return undefined;
  }, [activeCand, activeRec, activeCheck]);

  const watched = watchlist.some(([m, s]) => m === selectedMarket && s === selectedSymbol);

  async function handleRunCek(e: React.FormEvent) {
    e.preventDefault();
    const sym = cekInput.trim().toUpperCase().replace(/\.JK$/i, "");
    if (!sym) return;
    onSelectSymbol(sym, cekMarket);
    setBusyTrigger(true);
    try {
      await onTriggerTask("trigger_cek", sym, cekMarket);
    } finally {
      setBusyTrigger(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="card">
        <form onSubmit={handleRunCek} style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 160 }}>
            <label htmlFor="cek-symbol-input">Simbol / Ticker</label>
            <input
              id="cek-symbol-input"
              className="input mono"
              value={cekInput}
              onChange={(e) => setCekInput(e.target.value.toUpperCase())}
              placeholder="BBCA / NVDA / BTC"
            />
          </div>

          <div className="field">
            <label htmlFor="cek-market-select">Pasar</label>
            <select
              id="cek-market-select"
              className="select"
              value={cekMarket}
              onChange={(e) => setCekMarket(e.target.value as Market)}
            >
              <option value="IDX">IDX (Indonesia)</option>
              <option value="US">US (Saham AS)</option>
              <option value="CRYPTO">CRYPTO</option>
            </select>
          </div>

          <button type="button" className="btn" onClick={() => onSelectSymbol(cekInput.trim().toUpperCase() || selectedSymbol, cekMarket)}>
            Tampilkan Chart
          </button>

          <button type="submit" className="btn btn-primary" disabled={busyTrigger}>
            {busyTrigger ? "Mengirim..." : "Jalankan /cek Pro"}
          </button>

          <button
            type="button"
            className="btn"
            disabled={busyTrigger}
            onClick={() => void onTriggerTask("trigger_screen", stratFilter === "semua" ? "swing" : stratFilter, cekMarket)}
          >
            Picu /screen Baru
          </button>
        </form>
      </section>

      <div className="filter-row" role="group" aria-label="Mode screener">
        <button
          type="button"
          className="chip"
          aria-pressed={screenerTab === "hunter"}
          onClick={() => setScreenerTab("hunter")}
        >
          ⚡ Momentum Hunter & Custom ({data.settings.hunter_snapshot?.hits.length ?? 0})
        </button>
        <button
          type="button"
          className="chip"
          aria-pressed={screenerTab === "multi"}
          onClick={() => setScreenerTab("multi")}
        >
          📊 Screener Multi-Strategi ({filtered.length})
        </button>
      </div>

      <div className="grid-screener">
        {screenerTab === "hunter" ? (
          <HunterPanel
            snapshot={data.settings.hunter_snapshot}
            customScreeners={data.settings.custom_screeners ?? []}
            selectedSymbol={selectedSymbol}
            selectedMarket={selectedMarket}
            onSelectSymbol={onSelectSymbol}
            onTriggerHunter={onTriggerHunter}
            onSaveCustomScreeners={onSaveCustomScreeners}
          />
        ) : (
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Daftar Kandidat Screener ({filtered.length})</h2>
              <div className="card-subtitle">Hasil gabungan Pagi 06:30 WIB dan /screen terakhir</div>
            </div>
            <input
              aria-label="Cari simbol kandidat"
              className="input"
              style={{ width: 170 }}
              placeholder="Cari kode aset..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
            <div className="filter-row" role="group" aria-label="Filter pasar">
              {(["SEMUA", "IDX", "US", "CRYPTO"] as const).map((m) => (
                <button key={m} type="button" className="chip" aria-pressed={marketFilter === m} onClick={() => setMarketFilter(m)}>
                  {m}
                </button>
              ))}
            </div>
            <div className="filter-row" role="group" aria-label="Filter strategi">
              {STRATEGIES.map((s) => (
                <button key={s} type="button" className="chip" aria-pressed={stratFilter === s} onClick={() => setStratFilter(s)}>
                  {s === "semua" ? "Semua Strategi" : s}
                </button>
              ))}
            </div>
          </div>

          {!filtered.length ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="empty-state">Tidak ada kandidat lolos penuh pada filter saat ini.</div>
              {nearMisses.length > 0 && (
                <div>
                  <div className="card-subtitle" style={{ marginBottom: 6 }}>Kandidat Terdekat (Near-Miss):</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {nearMisses.map((nm) => (
                      <div key={`${nm.market}:${nm.symbol}`} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 10px", borderRadius: 6, backgroundColor: "var(--bg)", border: "1px solid var(--border)" }}>
                        <div>
                          <button type="button" className="btn" style={{ padding: "2px 8px", minHeight: 28 }} onClick={() => onSelectSymbol(nm.symbol, nm.market)}>
                            {nm.symbol}
                          </button>{" "}
                          <span className="card-subtitle">{nm.reason}</span>
                        </div>
                        <span className="mono" style={{ fontSize: 12 }}>{fmtPrice(nm.close, nm.market === "US" ? "USD" : "IDR")}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Simbol</th>
                    <th>Strategi</th>
                    <th>Harga</th>
                    <th>P(Menang)</th>
                    <th>R:R</th>
                    <th>Skor</th>
                    <th>Piotroski</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((c) => {
                    const isSel = c.symbol === selectedSymbol && c.market === selectedMarket;
                    const wp = c.metrics.win_prob_pct as number | undefined;
                    const piot = c.fund?.piotroski as number | undefined;
                    return (
                      <tr
                        key={`${c.market}:${c.symbol}:${c.strategy}`}
                        className={`row-clickable${isSel ? " row-selected" : ""}`}
                        onClick={() => onSelectSymbol(c.symbol, c.market)}
                      >
                        <td>
                          <strong>{c.symbol}</strong>{" "}
                          <span className="card-subtitle">{c.market} | {c.tier}</span>
                        </td>
                        <td><span className="badge">{c.strategy}</span></td>
                        <td className="mono">{fmtPrice(Number(c.metrics.close ?? c.levels.entry_high), c.quote_ccy ?? (c.market === "US" ? "USD" : "IDR"))}</td>
                        <td className="mono" style={{ color: wp && wp >= 60 ? "var(--up)" : "var(--text-primary)" }}>
                          {wp != null ? `${fmtNum(wp, 0)}%` : "-"}
                        </td>
                        <td className="mono">{fmtRr(c.levels.rr)}</td>
                        <td className="mono">{fmtNum(c.score * 100, 0)}</td>
                        <td className="mono">{piot != null ? `${piot}/9` : "-"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
        )}

        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h2 className="card-title mono">{selectedSymbol} ({selectedMarket})</h2>
                {series && (
                  <span className={`badge ${series.live ? "badge-up" : "badge-warn"}`}>
                    {series.live ? `Harga Pasar Asli (${series.source ?? "Live"})` : "Simulasi Contoh Lokal"}
                  </span>
                )}
              </div>
              <div className="card-subtitle">
                {activeCand?.name ?? "Grafik Canvas 60fps TradingView"}
                {series?.candles.length ? ` | Penutupan terakhir: ${fmtPrice(series.candles[series.candles.length - 1].close, selectedMarket === "US" ? "USD" : "IDR")}` : ""}
              </div>
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button type="button" className="btn" onClick={() => onToggleWatch(selectedSymbol, selectedMarket, watched)}>
                {watched ? "Hapus Pantau" : "+ Pantau"}
              </button>
              {activeCand && (
                <>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => void onPromoteRec("screen", activeCand.symbol, activeCand.market)}
                  >
                    + Rekomendasi
                  </button>
                  <button type="button" className="btn btn-primary" onClick={() => onPrefillBuyCandidate(activeCand)}>
                    Catat Beli Setup
                  </button>
                </>
              )}
            </div>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div className="filter-row">
              {(["1mo", "3mo", "6mo", "1y"] as const).map((r) => (
                <button key={r} type="button" className="chip" aria-pressed={range === r} onClick={() => setRange(r)}>
                  {r}
                </button>
              ))}
            </div>
            <div className="filter-row">
              {(["1d", "1h"] as const).map((iv) => (
                <button key={iv} type="button" className="chip" aria-pressed={interval === iv} onClick={() => setInterval(iv)}>
                  {iv === "1d" ? "Harian" : "1 Jam"}
                </button>
              ))}
            </div>
          </div>

          {chartErr ? (
            <div className="empty-state" style={{ color: "var(--down)" }}>{chartErr}</div>
          ) : chartLoading && !series ? (
            <div className="empty-state">Memuat candlestick & EMA...</div>
          ) : (
            <CandleChart series={series} levels={overlayLevels} height={380} />
          )}

          {activeCand && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 8 }}>
              <div className="kpi-card" style={{ padding: 10 }}>
                <span className="kpi-label">RSI(14) & RVOL</span>
                <span className="mono" style={{ fontWeight: 600 }}>
                  {fmtNum(Number(activeCand.metrics.rsi14 ?? 0), 1)} | {fmtNum(Number(activeCand.metrics.vol_ratio ?? 1), 2)}x
                </span>
              </div>
              <div className="kpi-card" style={{ padding: 10 }}>
                <span className="kpi-label">RS 20H & CMF</span>
                <span className="mono" style={{ fontWeight: 600 }}>
                  {fmtSignedPct(Number(activeCand.metrics.rs_20d_pct ?? 0), 1)} | {fmtNum(Number(activeCand.metrics.cmf20 ?? 0), 2)}
                </span>
              </div>
              <div className="kpi-card" style={{ padding: 10 }}>
                <span className="kpi-label">SMC & Squeeze</span>
                <span style={{ fontSize: 12, fontWeight: 600 }}>
                  {String(activeCand.metrics.smc_ob ?? activeCand.metrics.smc_fvg ?? "Netral")}
                  {activeCand.metrics.squeeze ? " (Squeeze Aktif)" : ""}
                </span>
              </div>
            </div>
          )}

          {(activeCheck || activeRec || activeThesis) && (() => {
            const statusLabel =
              activeCheck?.decision ??
              activeCheck?.stance ??
              (activeRec ? `Rekomendasi ${activeRec.status.toUpperCase()}` : null) ??
              activeThesis?.stance ??
              `Tesis Aktif${activeThesis?.version ? ` v${activeThesis.version}` : ""}`;
            const conv = activeCheck?.conviction ?? activeRec?.conviction ?? activeThesis?.conviction;
            const story = activeCheck?.thesis ?? activeRec?.thesis ?? activeRec?.thesis_summary ?? activeThesis?.body?.story;
            const bull = activeCheck?.bull ?? activeCheck?.bull_case ?? activeRec?.bull ?? activeThesis?.body?.bull;
            const bear = activeCheck?.bear ?? activeCheck?.bear_case ?? activeRec?.bear ?? activeThesis?.body?.bear;
            const catalysts = activeThesis?.body?.catalysts ?? [];
            const risks = activeThesis?.body?.risks ?? [];
            const invalidations = formatInvalidations(activeThesis?.invalidation, activeThesis?.body?.invalidations);
            return (
              <div style={{ padding: 12, borderRadius: 8, backgroundColor: "var(--bg)", border: "1px solid var(--border)", fontSize: 13 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                  <span style={{ fontWeight: 600 }}>Ringkasan /cek & Tesis</span>
                  <span className={`badge ${decisionBadgeClass(statusLabel)}`}>{statusLabel}</span>
                  {conv != null && <span className="badge">Keyakinan {conv}/10</span>}
                </div>
                {story && (
                  <p style={{ margin: "0 0 6px", color: "var(--text-secondary)" }}>
                    {story}
                  </p>
                )}
                {bull && (
                  <div style={{ color: "var(--up)", fontSize: 12 }}>
                    Bull: {bull}
                  </div>
                )}
                {bear && (
                  <div style={{ color: "var(--down)", fontSize: 12, marginTop: 2 }}>
                    Bear: {bear}
                  </div>
                )}
                {catalysts.length > 0 && (
                  <div style={{ color: "var(--text-secondary)", fontSize: 12, marginTop: 4 }}>
                    Katalis: {catalysts.slice(0, 2).join("; ")}
                  </div>
                )}
                {risks.length > 0 && (
                  <div style={{ color: "var(--text-secondary)", fontSize: 12, marginTop: 2 }}>
                    Risiko: {risks.slice(0, 2).join("; ")}
                  </div>
                )}
                {invalidations.length > 0 && (
                  <div style={{ color: "var(--warn)", fontSize: 12, marginTop: 4 }}>
                    Syarat gugur: {invalidations.slice(0, 2).join("; ")}
                  </div>
                )}
              </div>
            );
          })()}
        </section>
      </div>
    </div>
  );
}
