import { useMemo, useState } from "react";
import type { WebActionPayload } from "../api";
import { EquityChart } from "../components/EquityChart";
import { fmtDateTime, fmtNum, fmtPrice, fmtSignedPct } from "../format";
import { horizonMeta, isOpenRec, outcomeMeta, recOutcomeMetrics } from "../recHelpers";
import type { DashboardPayload, Market } from "../types";

interface Props {
  data: DashboardPayload;
  onAction: (payload: WebActionPayload) => Promise<void>;
  onInspectSymbol: (symbol: string, market: Market) => void;
}

type OutcomeFilter = "semua" | "profit" | "rugi" | "kedaluwarsa" | "tidak_terisi";

export function TrackRecordView({ data, onAction, onInspectSymbol }: Props) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>("semua");
  const [originFilter, setOriginFilter] = useState<"semua" | "morning" | "manual">("semua");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const risk = data.settings.portfolio_risk;
  const snapshots = data.equity_snapshots;
  const proposals = data.rule_proposals;

  const closedRecs = useMemo(
    () =>
      data.recommendations
        .filter((r) => !isOpenRec(r))
        .sort((a, b) => String(b.status_at ?? b.created_at).localeCompare(String(a.status_at ?? a.created_at))),
    [data.recommendations],
  );

  const outcomeCounts = useMemo(() => {
    const c = { profit: 0, rugi: 0, kedaluwarsa: 0, tidak_terisi: 0 };
    for (const r of closedRecs) {
      const b = outcomeMeta(r).bucket;
      if (b !== "aktif") c[b] += 1;
    }
    return c;
  }, [closedRecs]);

  const filteredClosed = useMemo(
    () =>
      closedRecs
        .filter((r) => (outcomeFilter === "semua" ? true : outcomeMeta(r).bucket === outcomeFilter))
        .filter((r) => {
          const org = r.origin ?? "morning";
          if (originFilter === "morning") return org === "morning";
          if (originFilter === "manual") return org !== "morning";
          return true;
        }),
    [closedRecs, outcomeFilter, originFilter],
  );

  async function handleProposal(id: string, ok: boolean) {
    setBusyId(id);
    try {
      await onAction({ type: "decide_proposal", id, ok });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="grid-kpi">
        <div className="kpi-card">
          <span className="kpi-label">Rasio Sharpe & Sortino</span>
          <span className="kpi-value mono">{fmtNum(risk?.sharpe, 2)} | {fmtNum(risk?.sortino, 2)}</span>
          <span className="kpi-hint">Calmar: {fmtNum(risk?.calmar, 2)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Win-Rate & Expectancy</span>
          <span className="kpi-value mono">{fmtNum(risk?.win_rate_pct, 1)}%</span>
          <span className="kpi-hint">Rata-rata {fmtNum(risk?.expectancy_r, 2)} R per transaksi</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Tail Ratio</span>
          <span className="kpi-value mono">{fmtNum(risk?.tail_ratio, 2)}x</span>
          <span className="kpi-hint">Perbandingan ekor profit vs ekor rugi</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Rata-rata Slippage Eksekusi</span>
          <span className="kpi-value mono">{fmtNum(risk?.avg_slippage_bps, 0)} bps</span>
          <span className="kpi-hint">Realisasi vs titik masuk rekomendasi</span>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Kurva Ekuitas vs Benchmark IHSG & S&P 500</h2>
            <div className="card-subtitle">Dirender memakai HTML5 Canvas (60fps)</div>
          </div>
        </div>
        {!snapshots.length ? (
          <div className="empty-state">Belum ada riwayat snapshot ekuitas harian.</div>
        ) : (
          <EquityChart snapshots={snapshots} height={290} />
        )}
      </section>

      <div className="grid-2">
        <section className="card">
          <div className="card-header">
            <h2 className="card-title">Kalibrasi Keyakinan & Akurasi Agen</h2>
          </div>
          {(risk?.conviction_stats ?? []).length > 0 && (
            <div className="table-wrap" style={{ marginBottom: 14 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Kelompok</th>
                    <th>Sampel</th>
                    <th>Win-Rate</th>
                    <th>Rata-rata R</th>
                  </tr>
                </thead>
                <tbody>
                  {risk!.conviction_stats!.map((row) => (
                    <tr key={row.tier}>
                      <td><strong>{row.tier}</strong></td>
                      <td className="mono">{row.count}</td>
                      <td className="mono">{fmtNum(row.win_rate_pct, 1)}%</td>
                      <td className="mono" style={{ color: row.avg_r >= 0 ? "var(--up)" : "var(--down)" }}>{fmtNum(row.avg_r, 2)}R</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {(risk?.top_agents ?? []).length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <h3 className="card-title">Bobot & Akurasi Tim Analisis</h3>
              {risk!.top_agents!.map((ag) => (
                <div key={ag.agent} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 10px", borderRadius: 6, backgroundColor: "var(--bg)", border: "1px solid var(--border)" }}>
                  <span style={{ fontWeight: 600, fontSize: 13 }}>{ag.agent}</span>
                  <span className="mono" style={{ fontSize: 12 }}>
                    Akurasi {fmtNum(ag.hit_rate_pct, 1)}% | Bobot {fmtNum(ag.weight, 2)}x
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Usulan Aturan Auditor ({proposals.length})</h2>
              <div className="card-subtitle">Setuju atau tolak usulan perubahan parameter strategi secara langsung</div>
            </div>
          </div>

          {!proposals.length ? (
            <div className="empty-state">Tidak ada usulan aturan dari Auditor mingguan saat ini.</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {proposals.map((prop) => {
                const pending = prop.status === "menunggu";
                const titleTxt = prop.title ?? (prop.params_diff ? `Ubah ${Object.keys(prop.params_diff).join(", ")}` : "Usulan Aturan Auditor");
                const diffTxt = prop.diff_summary ?? (prop.params_diff ? JSON.stringify(prop.params_diff) : undefined);
                return (
                  <div key={prop.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13 }}>{titleTxt}</strong>
                      <span className={`badge ${prop.status === "disetujui" ? "badge-up" : prop.status === "ditolak" ? "badge-down" : "badge-warn"}`}>
                        {prop.status.toUpperCase()}
                      </span>
                    </div>
                    {prop.rationale && <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginBottom: 6 }}>{prop.rationale}</div>}
                    {diffTxt && (
                      <div className="mono" style={{ fontSize: 12, padding: "6px 8px", borderRadius: 4, backgroundColor: "var(--surface-2)", marginBottom: 6 }}>
                        {diffTxt}
                      </div>
                    )}
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span className="card-subtitle">{prop.expected_impact ?? fmtDateTime(prop.created_at)}</span>
                      {pending && (
                        <div style={{ display: "flex", gap: 8 }}>
                          <button
                            type="button"
                            className="btn btn-down"
                            disabled={busyId === prop.id}
                            onClick={() => void handleProposal(prop.id, false)}
                          >
                            Tolak
                          </button>
                          <button
                            type="button"
                            className="btn btn-up"
                            disabled={busyId === prop.id}
                            onClick={() => void handleProposal(prop.id, true)}
                          >
                            Setuju
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Log Audit Rekomendasi Selesai ({closedRecs.length})</h2>
            <div className="card-subtitle">
              Setiap rekomendasi yang kena SL, TP2, Trailing, Kedaluwarsa, atau Tidak Terisi tersimpan permanen untuk evaluasi kekurangan tim
            </div>
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <span className="badge badge-up">Profit: {outcomeCounts.profit}</span>
            <span className="badge badge-down">Kena SL: {outcomeCounts.rugi}</span>
            <span className="badge badge-warn">Kedaluwarsa: {outcomeCounts.kedaluwarsa}</span>
            <span className="badge">Tidak Terisi: {outcomeCounts.tidak_terisi}</span>
          </div>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 12 }}>
          <div className="filter-row" role="group" aria-label="Filter hasil audit">
            {([
              { id: "semua", label: "Semua Hasil" },
              { id: "profit", label: "Profit (TP2/Trail)" },
              { id: "rugi", label: "Kena SL" },
              { id: "kedaluwarsa", label: "Kedaluwarsa" },
              { id: "tidak_terisi", label: "Tidak Terisi" },
            ] as const).map((f) => (
              <button key={f.id} type="button" className="chip" aria-pressed={outcomeFilter === f.id} onClick={() => setOutcomeFilter(f.id)}>
                {f.label}
              </button>
            ))}
          </div>

          <div className="filter-row" role="group" aria-label="Filter asal rekomendasi">
            {([
              { id: "semua", label: "Semua Asal" },
              { id: "morning", label: "Otomatis (Audit)" },
              { id: "manual", label: "Promosi /cek & /screen" },
            ] as const).map((o) => (
              <button key={o.id} type="button" className="chip" aria-pressed={originFilter === o.id} onClick={() => setOriginFilter(o.id)}>
                {o.label}
              </button>
            ))}
          </div>
        </div>

        {!filteredClosed.length ? (
          <div className="empty-state">Belum ada rekomendasi selesai pada filter ini.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {filteredClosed.map((rec) => {
              const out = outcomeMeta(rec);
              const hor = horizonMeta(rec.style);
              const m = recOutcomeMetrics(rec);
              const expanded = expandedId === rec.id;
              return (
                <div key={rec.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "2px 8px", minHeight: 28, fontWeight: 700 }}
                        onClick={() => onInspectSymbol(rec.symbol, rec.market)}
                      >
                        {rec.symbol}
                      </button>
                      <span className="badge">{rec.market} | {rec.tier}</span>
                      <span className={`badge ${hor.badgeClass}`}>{hor.shortLabel}</span>
                      <span className={`badge ${out.badgeClass}`}>{out.label}</span>
                      <span className="badge">{rec.origin && rec.origin !== "morning" ? `/${rec.origin}` : "Otomatis"}</span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }} className="mono">
                      {m.filled && m.pct != null ? (
                        <span style={{ color: m.pct >= 0 ? "var(--up)" : "var(--down)", fontWeight: 700 }}>
                          {fmtSignedPct(m.pct, 1)}
                          {m.estR != null ? ` (${m.estR >= 0 ? "+" : ""}${fmtNum(m.estR, 2)}R)` : ""}
                        </span>
                      ) : (
                        <span style={{ color: "var(--text-muted)", fontSize: 12 }}>Tidak terisi</span>
                      )}
                      <button
                        type="button"
                        className="btn"
                        style={{ minHeight: 28, padding: "2px 8px", fontSize: 12 }}
                        onClick={() => setExpandedId(expanded ? null : rec.id)}
                      >
                        {expanded ? "Tutup" : "Post-Mortem"}
                      </button>
                    </div>
                  </div>

                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12 }}>
                    <span style={{ color: "var(--text-secondary)" }}>{out.reason}</span>
                    <span className="mono" style={{ color: "var(--text-muted)" }}>
                      {m.filled && m.entryRef ? `Masuk ${fmtPrice(m.entryRef, rec.quote_ccy)} → ` : ""}
                      {m.exitRef ? `Tutup ${fmtPrice(m.exitRef, rec.quote_ccy)} | ` : ""}
                      {fmtDateTime(rec.created_at)} → {fmtDateTime(rec.status_at ?? rec.expires_at)}
                    </span>
                  </div>

                  {expanded && (
                    <div style={{ marginTop: 8, paddingTop: 8, borderTop: "1px solid var(--border)", fontSize: 12, display: "flex", flexDirection: "column", gap: 4 }}>
                      {(rec.thesis ?? rec.thesis_summary) && (
                        <div style={{ color: "var(--text-secondary)" }}>
                          <strong>Tesis awal:</strong> {rec.thesis ?? rec.thesis_summary}
                        </div>
                      )}
                      {rec.bull && <div style={{ color: "var(--up)" }}><strong>Bull:</strong> {rec.bull}</div>}
                      {rec.bear && <div style={{ color: "var(--down)" }}><strong>Bear:</strong> {rec.bear}</div>}
                      <div className="mono" style={{ color: "var(--text-muted)" }}>
                        Zona {fmtPrice(rec.entry_low, rec.quote_ccy)}–{fmtPrice(rec.entry_high, rec.quote_ccy)} | SL {fmtPrice(rec.sl, rec.quote_ccy)} | TP1 {fmtPrice(rec.tp1, rec.quote_ccy)} | TP2 {fmtPrice(rec.tp2, rec.quote_ccy)} | Keyakinan {rec.conviction}/10
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
