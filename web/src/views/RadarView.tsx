import { useMemo, useState } from "react";
import { RrgChart } from "../components/RrgChart";
import { fmtDateTime, fmtIdr, fmtNum, fmtPrice, fmtRr, fmtSignedPct } from "../format";
import {
  describeSizingBrief,
  expiryLabel,
  horizonMeta,
  isOpenRec,
  outcomeMeta,
  recOutcomeMetrics,
  zonePosition,
} from "../recHelpers";
import type { DashboardPayload, Market, Recommendation } from "../types";

interface Props {
  data: DashboardPayload;
  onInspectSymbol: (symbol: string, market: Market) => void;
  onPrefillBuy: (rec: Recommendation) => void;
  onToggleWatch: (symbol: string, market: Market, watched: boolean) => void;
}

export function RadarView({ data, onInspectSymbol, onPrefillBuy, onToggleWatch }: Props) {
  const [rrgMarket, setRrgMarket] = useState<"IDX" | "US">("IDX");
  const [recTab, setRecTab] = useState<"aktif" | "riwayat">("aktif");
  const [recMarket, setRecMarket] = useState<"SEMUA" | Market>("SEMUA");
  const [recStyle, setRecStyle] = useState<"semua" | "harian" | "swing" | "investasi">("semua");
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  const snap = data.settings.screener_snapshot;
  const macro = data.settings.macro_view;
  const cost = data.settings.deepseek_cost;
  const jobs = data.settings.system_health?.jobs ?? [];
  const watchlist = data.settings.watchlist ?? [];

  const allActiveRecs = useMemo(() => data.recommendations.filter(isOpenRec), [data.recommendations]);
  const allClosedRecs = useMemo(
    () =>
      data.recommendations
        .filter((r) => !isOpenRec(r))
        .sort((a, b) => String(b.status_at ?? b.created_at).localeCompare(String(a.status_at ?? a.created_at))),
    [data.recommendations],
  );

  const visibleRecs = useMemo(() => {
    const base = recTab === "aktif" ? allActiveRecs : allClosedRecs;
    return base
      .filter((r) => (recMarket === "SEMUA" ? true : r.market === recMarket))
      .filter((r) => (recStyle === "semua" ? true : (r.style ?? "swing").toLowerCase() === recStyle));
  }, [recTab, allActiveRecs, allClosedRecs, recMarket, recStyle]);

  const rotationRows = snap?.rotation?.[rrgMarket] ?? [];
  const hmm = snap?.hmm_regimes ?? {};
  const breadth = snap?.breadth ?? {};

  const costMonth = cost?.month_rp ?? data.settings.deepseek_spend?.rp ?? 0;
  const costCap = cost?.cap_rp ?? data.settings.deepseek_cap?.maks_rp ?? 100_000;
  const costPct = costCap > 0 ? Math.min(100, (costMonth / costCap) * 100) : 0;

  function toggleDetail(id: string) {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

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
          <span className="kpi-value mono">{allActiveRecs.length} Sinyal</span>
          <span className="kpi-hint">
            Riwayat Selesai: {allClosedRecs.length} | Pantauan: {watchlist.length}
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
              <h2 className="card-title">Rekomendasi Bot & Riwayat Siklus</h2>
              <div className="card-subtitle">
                Scan multi-sesi (06:30, 15:15 IDX, 20:15 US+Crypto WIB) & promosi /cek /screen — sinyal ditutup otomatis tercatat untuk audit
              </div>
            </div>
            <div className="filter-row" role="tablist" aria-label="Tab rekomendasi">
              <button
                type="button"
                role="tab"
                aria-selected={recTab === "aktif"}
                className="chip"
                aria-pressed={recTab === "aktif"}
                onClick={() => setRecTab("aktif")}
              >
                Aktif ({allActiveRecs.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={recTab === "riwayat"}
                className="chip"
                aria-pressed={recTab === "riwayat"}
                onClick={() => setRecTab("riwayat")}
              >
                Riwayat Selesai ({allClosedRecs.length})
              </button>
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
            <div className="filter-row" role="group" aria-label="Filter pasar rekomendasi">
              {(["SEMUA", "IDX", "US", "CRYPTO"] as const).map((m) => (
                <button key={m} type="button" className="chip" aria-pressed={recMarket === m} onClick={() => setRecMarket(m)}>
                  {m}
                </button>
              ))}
            </div>
            <div className="filter-row" role="group" aria-label="Filter horizon waktu">
              {([
                { id: "semua", label: "Semua Horizon" },
                { id: "harian", label: "Harian (Hari Ini)" },
                { id: "swing", label: "Swing (Maks 3 Minggu)" },
                { id: "investasi", label: "Investasi (Bulan–Tahun)" },
              ] as const).map((h) => (
                <button key={h.id} type="button" className="chip" aria-pressed={recStyle === h.id} onClick={() => setRecStyle(h.id)}>
                  {h.label}
                </button>
              ))}
            </div>
          </div>

          {!visibleRecs.length ? (
            <div className="empty-state">
              {recTab === "aktif"
                ? "Tidak ada rekomendasi yang sedang menunggu atau aktif pada filter ini."
                : "Belum ada rekomendasi selesai pada filter ini."}
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {visibleRecs.map((rec) => {
                const watched = watchlist.some(([m, s]) => m === rec.market && s === rec.symbol);
                const hor = horizonMeta(rec.style);
                const out = outcomeMeta(rec);
                const open = isOpenRec(rec);
                const expanded = Boolean(expandedIds[rec.id]);
                const last = rec.last_price ?? (rec.entry_low + rec.entry_high) / 2;
                const span = Math.max(1e-6, rec.tp1 - rec.sl);
                const prog = Math.max(0, Math.min(100, ((last - rec.sl) / span) * 100));
                const zone = zonePosition(rec);
                const sizingText = open ? describeSizingBrief(rec, data.summary.capital_idr, data.usd_idr) : null;
                const metrics = !open ? recOutcomeMetrics(rec) : null;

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
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "4px 10px", fontWeight: 700 }}
                          onClick={() => onInspectSymbol(rec.symbol, rec.market)}
                        >
                          {rec.symbol}
                        </button>
                        <span className="badge">{rec.market} | {rec.tier}</span>
                        <span className={`badge ${hor.badgeClass}`} title={hor.detail}>{hor.shortLabel}</span>
                        <span className={`badge ${out.badgeClass}`}>{out.label}</span>
                        {rec.origin && rec.origin !== "morning" && (
                          <span className="badge badge-accent">/{rec.origin}</span>
                        )}
                        <span className="badge">Keyakinan {rec.conviction}/10</span>
                      </div>

                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button type="button" className="btn" onClick={() => toggleDetail(rec.id)}>
                          {expanded ? "Tutup Detail" : "Detail"}
                        </button>
                        {open && (
                          <>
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
                          </>
                        )}
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 13 }} className="mono">
                      <span>Terakhir: <strong>{fmtPrice(last, rec.quote_ccy)}</strong></span>
                      <span>Zona Masuk: {fmtPrice(rec.entry_low, rec.quote_ccy)} - {fmtPrice(rec.entry_high, rec.quote_ccy)}</span>
                      <span style={{ color: "var(--down)" }}>SL: {fmtPrice(rec.stop_current || rec.sl, rec.quote_ccy)}</span>
                      <span style={{ color: "var(--up)" }}>TP1: {fmtPrice(rec.tp1, rec.quote_ccy)} | TP2: {fmtPrice(rec.tp2, rec.quote_ccy)}</span>
                      <span>R:R {fmtRr(rec.rr)}</span>
                    </div>

                    {open ? (
                      <>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
                          <span style={{ color: zone.color, fontWeight: 500 }}>{zone.label}</span>
                          <span style={{ color: "var(--text-muted)" }}>{expiryLabel(rec)}</span>
                        </div>
                        <div className="progress-track" aria-label={`Posisi harga ${rec.symbol} di antara SL dan TP1`}>
                          <div className="progress-fill" style={{ width: `${prog}%`, backgroundColor: last >= rec.entry_low ? "var(--up)" : "var(--warn)" }} />
                        </div>
                        {sizingText && (
                          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                            <strong>Saran porsi:</strong> <span className="mono">{sizingText}</span>
                          </div>
                        )}
                      </>
                    ) : (
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12 }}>
                        <span style={{ color: "var(--text-secondary)" }}>{out.reason}</span>
                        <div style={{ display: "flex", gap: 10, alignItems: "center" }} className="mono">
                          {metrics?.filled && metrics.pct != null && (
                            <span style={{ color: metrics.pct >= 0 ? "var(--up)" : "var(--down)", fontWeight: 600 }}>
                              {fmtSignedPct(metrics.pct, 1)}
                              {metrics.estR != null ? ` (${metrics.estR >= 0 ? "+" : ""}${fmtNum(metrics.estR, 2)}R)` : ""}
                            </span>
                          )}
                          <span style={{ color: "var(--text-muted)" }}>
                            Ditutup: {fmtDateTime(rec.status_at ?? rec.expires_at)}
                          </span>
                        </div>
                      </div>
                    )}

                    {(rec.thesis ?? rec.thesis_summary) && (
                      <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>{rec.thesis ?? rec.thesis_summary}</div>
                    )}

                    {expanded && (
                      <div
                        style={{
                          marginTop: 4,
                          padding: 10,
                          borderRadius: 6,
                          backgroundColor: "var(--surface-1)",
                          border: "1px solid var(--border)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                          fontSize: 12,
                        }}
                      >
                        <div style={{ color: "var(--text-muted)" }}>{hor.detail}</div>
                        {rec.bull && <div style={{ color: "var(--up)" }}><strong>Bull:</strong> {rec.bull}</div>}
                        {rec.bear && <div style={{ color: "var(--down)" }}><strong>Bear:</strong> {rec.bear}</div>}
                        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", color: "var(--text-secondary)" }}>
                          <span>Dibuat: {fmtDateTime(rec.created_at)}</span>
                          {rec.filled_at && (
                            <span>
                              Terisi: {fmtDateTime(rec.filled_at)}
                              {rec.fill_price ? ` @ ${fmtPrice(rec.fill_price, rec.quote_ccy)}` : ""}
                            </span>
                          )}
                          {rec.venues && rec.venues.length > 0 && <span>Aplikasi: {rec.venues.join(", ")}</span>}
                          {rec.sources && rec.sources.length > 0 && <span>Sumber: {rec.sources.join("; ")}</span>}
                        </div>
                      </div>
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
