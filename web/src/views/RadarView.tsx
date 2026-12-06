import { useState } from "react";
import { RrgChart } from "../components/RrgChart";
import { fmtDateTime, fmtIdr, fmtNum, fmtPrice, fmtRr } from "../format";
import type { DashboardPayload, Market, Recommendation } from "../types";

interface Props {
  data: DashboardPayload;
  onInspectSymbol: (symbol: string, market: Market) => void;
  onPrefillBuy: (rec: Recommendation) => void;
  onToggleWatch: (symbol: string, market: Market, watched: boolean) => void;
}

export function RadarView({ data, onInspectSymbol, onPrefillBuy, onToggleWatch }: Props) {
  const [rrgMarket, setRrgMarket] = useState<"IDX" | "US">("IDX");
  const snap = data.settings.screener_snapshot;
  const macro = data.settings.macro_view;
  const cost = data.settings.deepseek_cost;
  const jobs = data.settings.system_health?.jobs ?? [];
  const watchlist = data.settings.watchlist ?? [];
  const recs = data.recommendations.filter((r) => ["menunggu", "pending", "aktif", "tp1"].includes(r.status));
  const rotationRows = snap?.rotation?.[rrgMarket] ?? [];
  const hmm = snap?.hmm_regimes ?? {};
  const breadth = snap?.breadth ?? {};

  const costMonth = cost?.month_rp ?? data.settings.deepseek_spend?.rp ?? 0;
  const costCap = cost?.cap_rp ?? data.settings.deepseek_cap?.maks_rp ?? 100_000;
  const costPct = costCap > 0 ? Math.min(100, (costMonth / costCap) * 100) : 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="grid-kpi" aria-label="Ringkasan status utama">
        <div className="kpi-card">
          <span className="kpi-label">Postur Makro</span>
          <span className="kpi-value">{macro?.stance ?? "NORMAL"}</span>
          <span className="kpi-hint">
            Fear & Greed {macro?.fear_greed ?? "-"} | Dom. BTC {fmtNum(macro?.btc_dom_pct, 1)}%
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">Rekomendasi Aktif</span>
          <span className="kpi-value mono">{recs.length} Sinyal</span>
          <span className="kpi-hint">
            Posisi Saya Terbuka: {data.summary.open_count} | Pantauan: {watchlist.length}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">Risiko Terbuka ke SL</span>
          <span className="kpi-value mono">{fmtIdr(data.summary.open_risk_idr, true)}</span>
          <span className="kpi-hint">
            {fmtNum(data.summary.open_risk_pct * 100, 1)}% dari batas {fmtNum(data.summary.max_risk_pct * 100, 0)}% modal
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">Biaya DeepSeek Bulan Ini</span>
          <span className="kpi-value mono">{fmtIdr(costMonth)}</span>
          <div className="progress-track" style={{ marginTop: 4 }}>
            <div className="progress-fill" style={{ width: `${costPct}%`, backgroundColor: costPct > 85 ? "var(--warn)" : "var(--accent)" }} />
          </div>
          <span className="kpi-hint">
            Batas keras {fmtIdr(costCap)} ({cost?.calls_month ?? 0} panggilan)
          </span>
        </div>
      </section>

      {macro?.summary && (
        <div className="notice-banner">
          <div>
            <strong style={{ fontSize: 13 }}>Catatan Makro Harian:</strong>{" "}
            <span style={{ color: "var(--text-secondary)", fontSize: 13 }}>{macro.summary}</span>
          </div>
          <span className="card-subtitle">Pembaruan {fmtDateTime(macro.updated_at)}</span>
        </div>
      )}

      <div className="grid-split">
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Rekomendasi Aktif Bot (06:30 WIB)</h2>
              <div className="card-subtitle">Klik simbol untuk membuka grafik Canvas & analisis lengkap di Screener</div>
            </div>
            <span className="badge badge-accent">{recs.length} Terbuka</span>
          </div>

          {!recs.length ? (
            <div className="empty-state">Tidak ada rekomendasi pagi yang sedang menunggu atau aktif saat ini.</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {recs.map((rec) => {
                const watched = watchlist.some(([m, s]) => m === rec.market && s === rec.symbol);
                const last = rec.last_price ?? (rec.entry_low + rec.entry_high) / 2;
                const span = Math.max(1e-6, rec.tp1 - rec.sl);
                const prog = Math.max(0, Math.min(100, ((last - rec.sl) / span) * 100));
                return (
                  <div
                    key={rec.id}
                    style={{
                      padding: 14,
                      borderRadius: 8,
                      border: "1px solid var(--border)",
                      backgroundColor: "var(--bg)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "4px 10px", fontWeight: 700 }}
                          onClick={() => onInspectSymbol(rec.symbol, rec.market)}
                        >
                          {rec.symbol}
                        </button>
                        <span className="badge">{rec.market} | {rec.tier}</span>
                        <span className={`badge ${rec.status === "aktif" || rec.status === "tp1" ? "badge-up" : "badge-warn"}`}>{rec.status.toUpperCase()}</span>
                        {rec.origin && rec.origin !== "morning" && (
                          <span className="badge badge-accent">/{rec.origin}</span>
                        )}
                        <span className="badge badge-accent">Keyakinan {rec.conviction}/10</span>
                      </div>

                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => onToggleWatch(rec.symbol, rec.market, watched)}
                        >
                          {watched ? "Hapus Pantau" : "+ Pantau"}
                        </button>
                        <button type="button" className="btn btn-primary" onClick={() => onPrefillBuy(rec)}>
                          Catat Beli
                        </button>
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 13 }} className="mono">
                      <span>Terakhir: <strong>{fmtPrice(last, rec.quote_ccy)}</strong></span>
                      <span>Zona Masuk: {fmtPrice(rec.entry_low, rec.quote_ccy)} - {fmtPrice(rec.entry_high, rec.quote_ccy)}</span>
                      <span style={{ color: "var(--down)" }}>SL: {fmtPrice(rec.stop_current || rec.sl, rec.quote_ccy)}</span>
                      <span style={{ color: "var(--up)" }}>TP1: {fmtPrice(rec.tp1, rec.quote_ccy)} | TP2: {fmtPrice(rec.tp2, rec.quote_ccy)}</span>
                      <span>R:R {fmtRr(rec.rr)}</span>
                    </div>

                    <div className="progress-track" aria-label={`Posisi harga ${rec.symbol} di antara SL dan TP1`}>
                      <div className="progress-fill" style={{ width: `${prog}%`, backgroundColor: last >= rec.entry_low ? "var(--up)" : "var(--warn)" }} />
                    </div>

                    {(rec.thesis ?? rec.thesis_summary) && (
                      <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>{rec.thesis ?? rec.thesis_summary}</div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Rotasi Sektor RRG</h2>
                <div className="card-subtitle">Perbandingan RS-Ratio vs RS-Momentum</div>
              </div>
              <div className="filter-row">
                {(["IDX", "US"] as const).map((m) => (
                  <button key={m} type="button" className="chip" aria-pressed={rrgMarket === m} onClick={() => setRrgMarket(m)}>
                    {m}
                  </button>
                ))}
              </div>
            </div>
            <RrgChart items={rotationRows} />
          </section>

          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Rezim HMM, Breadth & Kesehatan Bot</h2>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {(["IDX", "US", "CRYPTO"] as const).map((m) => {
                const b = breadth[m];
                const h = hmm[m];
                return (
                  <div key={m} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 10px", borderRadius: 6, backgroundColor: "var(--bg)", border: "1px solid var(--border)" }}>
                    <div>
                      <strong>{m}</strong>{" "}
                      <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        HMM: {h?.label ?? h?.state ?? "Normal"} ({h?.prob ? `${Math.round(h.prob * 100)}%` : "-"})
                      </span>
                    </div>
                    <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      &gt;EMA20 {b?.ema20_pct ?? "-"}% | &gt;EMA50 {b?.ema50_pct ?? "-"}%
                    </span>
                  </div>
                );
              })}

              {jobs.length > 0 && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8, marginTop: 4 }}>
                  {jobs.map((j) => (
                    <div key={j.name} style={{ padding: "8px 10px", borderRadius: 6, backgroundColor: "var(--bg)", border: "1px solid var(--border)", fontSize: 12 }}>
                      <div style={{ fontWeight: 600 }}>{j.name}</div>
                      <div style={{ color: j.status === "ok" ? "var(--up)" : "var(--warn)" }}>
                        {j.status === "ok" ? "Normal" : "Cek"} | {j.age_min} mnt lalu
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
