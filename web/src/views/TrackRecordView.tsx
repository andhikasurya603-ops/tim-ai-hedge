import { useState } from "react";
import type { WebActionPayload } from "../api";
import { EquityChart } from "../components/EquityChart";
import { fmtDateTime, fmtNum } from "../format";
import type { DashboardPayload } from "../types";

interface Props {
  data: DashboardPayload;
  onAction: (payload: WebActionPayload) => Promise<void>;
}

export function TrackRecordView({ data, onAction }: Props) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const risk = data.settings.portfolio_risk;
  const snapshots = data.equity_snapshots;
  const proposals = data.rule_proposals;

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
    </div>
  );
}
