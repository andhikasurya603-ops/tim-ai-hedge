import { useMemo, useState } from "react";
import { fmtDateShort, fmtDateTime, fmtNum, fmtPrice, fmtRr } from "../format";
import type { DashboardPayload, Market } from "../types";

interface Props {
  data: DashboardPayload;
  onInspectSymbol: (symbol: string, market: Market) => void;
}

export function IntelView({ data, onInspectSymbol }: Props) {
  const [marketFilter, setMarketFilter] = useState<"SEMUA" | Market>("SEMUA");
  const [sentFilter, setSentFilter] = useState<"semua" | "positif" | "netral" | "negatif">("semua");

  const checks = useMemo(
    () => data.check_history.filter((c) => (marketFilter === "SEMUA" ? true : c.market === marketFilter)),
    [data.check_history, marketFilter],
  );

  const theses = useMemo(
    () => data.theses.filter((t) => (marketFilter === "SEMUA" ? true : t.market === marketFilter)),
    [data.theses, marketFilter],
  );

  const intel = useMemo(
    () =>
      data.intel_items
        .filter((i) => (marketFilter === "SEMUA" ? true : i.market === marketFilter))
        .filter((i) => (sentFilter === "semua" ? true : i.sentiment === sentFilter)),
    [data.intel_items, marketFilter, sentFilter],
  );

  const catalysts = useMemo(
    () => data.catalysts.filter((c) => (marketFilter === "SEMUA" ? true : c.market === marketFilter)),
    [data.catalysts, marketFilter],
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div className="filter-row" role="group" aria-label="Filter pasar intel">
            {(["SEMUA", "IDX", "US", "CRYPTO"] as const).map((m) => (
              <button key={m} type="button" className="chip" aria-pressed={marketFilter === m} onClick={() => setMarketFilter(m)}>
                {m}
              </button>
            ))}
          </div>
          <div className="filter-row" role="group" aria-label="Filter sentimen">
            {(["semua", "positif", "netral", "negatif"] as const).map((s) => (
              <button key={s} type="button" className="chip" aria-pressed={sentFilter === s} onClick={() => setSentFilter(s)}>
                Sentimen: {s}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="grid-split">
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Arsip Analisis /cek Pro ({checks.length})</h2>
                <div className="card-subtitle">Setiap perintah /cek dari Telegram tersimpan otomatis ke database</div>
              </div>
            </div>
            {!checks.length ? (
              <div className="empty-state">Belum ada riwayat /cek tersimpan untuk pasar ini.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {checks.map((c) => {
                  const ccy = c.market === "US" ? "USD" : "IDR";
                  return (
                    <div key={c.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                          <button type="button" className="btn" style={{ padding: "2px 8px", minHeight: 28 }} onClick={() => onInspectSymbol(c.symbol, c.market)}>
                            {c.symbol}
                          </button>
                          <span className="badge">{c.market}</span>
                          <span className="badge badge-accent">{c.stance}</span>
                          {c.conviction != null && <span className="badge">Keyakinan {c.conviction}/10</span>}
                        </div>
                        <span className="card-subtitle">{fmtDateTime(c.created_at)}</span>
                      </div>

                      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12, marginBottom: 6 }} className="mono">
                        <span>Zona: {fmtPrice(c.entry_low, ccy)} - {fmtPrice(c.entry_high, ccy)}</span>
                        <span style={{ color: "var(--down)" }}>SL: {fmtPrice(c.sl, ccy)}</span>
                        <span style={{ color: "var(--up)" }}>TP1: {fmtPrice(c.tp1, ccy)}</span>
                        <span>R:R {fmtRr(c.rr)}</span>
                        {c.win_prob_pct != null && <span>P(Menang): {fmtNum(c.win_prob_pct, 0)}%</span>}
                      </div>

                      {c.thesis && <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>{c.thesis}</div>}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Umpan Intelijen & Whale ({intel.length})</h2>
            </div>
            {!intel.length ? (
              <div className="empty-state">Tidak ada berita atau laporan whale yang sesuai filter.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {intel.map((item) => (
                  <article key={item.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 4, flexWrap: "wrap" }}>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        {item.symbol && <span className="badge">{item.symbol}</span>}
                        {item.market && <span className="badge">{item.market}</span>}
                        {item.sentiment && (
                          <span className={`badge ${item.sentiment === "positif" ? "badge-up" : item.sentiment === "negatif" ? "badge-down" : ""}`}>
                            {item.sentiment}
                          </span>
                        )}
                      </div>
                      <span className="card-subtitle">{item.source_name ?? item.source ?? "Intel"} | {fmtDateTime(item.published_at)}</span>
                    </div>
                    <div style={{ fontWeight: 600, fontSize: 13 }}>{item.title}</div>
                    {item.summary && <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 4 }}>{item.summary}</div>}
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Buku Tesis Hidup ({theses.length})</h2>
            </div>
            {!theses.length ? (
              <div className="empty-state">Belum ada tesis aktif.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {theses.map((t) => (
                  <div key={`${t.market}:${t.symbol}`} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                      <div>
                        <strong>{t.symbol}</strong> <span className="card-subtitle">{t.market}</span>
                      </div>
                      <span className="badge badge-accent">{t.stance ?? "AKTIF"} | K:{t.conviction ?? "-"}/10</span>
                    </div>
                    {t.body?.story && <p style={{ margin: "0 0 6px", fontSize: 13, color: "var(--text-secondary)" }}>{t.body.story}</p>}
                    {(t.body?.invalidations ?? []).length > 0 && (
                      <div style={{ fontSize: 12, color: "var(--warn)" }}>
                        Pembatalan tesis: {t.body!.invalidations!.join("; ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Kalender Katalis 30 Hari ({catalysts.length})</h2>
            </div>
            {!catalysts.length ? (
              <div className="empty-state">Tidak ada jadwal katalis mendatang.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {catalysts.map((cat) => (
                  <div key={cat.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: 10, borderRadius: 6, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>{cat.symbol} | {cat.title}</div>
                      <div className="card-subtitle">{cat.market} {cat.impact ? `| Dampak: ${cat.impact}` : ""}</div>
                    </div>
                    <span className="mono badge">{fmtDateShort(cat.event_date)}</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
