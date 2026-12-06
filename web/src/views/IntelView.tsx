import { useMemo, useState } from "react";
import { fmtDateShort, fmtDateTime, fmtNum, fmtPrice, fmtRr } from "../format";
import type { DashboardPayload, Market } from "../types";

interface Props {
  data: DashboardPayload;
  onInspectSymbol: (symbol: string, market: Market) => void;
  onPromoteRec: (origin: "cek" | "screen", symbol: string, market: Market) => Promise<void>;
}

export function IntelView({ data, onInspectSymbol, onPromoteRec }: Props) {
  const [marketFilter, setMarketFilter] = useState<"SEMUA" | Market>("SEMUA");
  const [sentFilter, setSentFilter] = useState<"semua" | "positif" | "netral" | "negatif">("semua");
  const [scopeFilter, setScopeFilter] = useState<"semua" | "aset" | "makro">("semua");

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
        .filter((i) => {
          if (marketFilter === "SEMUA") return true;
          const m = i.market ?? i.source_market;
          if (m === marketFilter) return true;
          return (i.assets ?? []).some((a) => a.market === marketFilter);
        })
        .filter((i) => {
          const s = (i.sentiment ?? i.direction ?? "netral").toLowerCase();
          return sentFilter === "semua" ? true : s === sentFilter;
        })
        .filter((i) => {
          if (scopeFilter === "semua") return true;
          const hasAssets = Boolean((i.assets && i.assets.length > 0) || i.symbol);
          const sc = i.ai_analysis?.scope;
          if (scopeFilter === "aset") return sc === "aset_spesifik" || (sc == null && hasAssets);
          return sc !== "aset_spesifik" && !hasAssets;
        }),
    [data.intel_items, marketFilter, sentFilter, scopeFilter],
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
          <div className="filter-row" role="group" aria-label="Filter cakupan dampak">
            {([
              { id: "semua", label: "Semua Cakupan" },
              { id: "aset", label: "Khusus Koin/Saham" },
              { id: "makro", label: "Makro / Pasar Luas" },
            ] as const).map((c) => (
              <button key={c.id} type="button" className="chip" aria-pressed={scopeFilter === c.id} onClick={() => setScopeFilter(c.id)}>
                {c.label}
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
                  const lv = c.levels;
                  const waitZ = c.summary?.wait_zone as { entry_low?: number; entry_high?: number; sl?: number; tp1?: number; rr?: number } | undefined;
                  const dec = c.decision ?? c.stance ?? "-";
                  const el = lv?.entry_low ?? c.entry_low;
                  const eh = lv?.entry_high ?? c.entry_high;
                  const sl = lv?.sl ?? c.sl;
                  const tp1 = lv?.tp1 ?? c.tp1;
                  const rr = lv?.rr ?? c.rr;
                  const canPromote = dec === "Layak beli" && el != null && sl != null && tp1 != null;
                  return (
                    <div key={c.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                          <button type="button" className="btn" style={{ padding: "2px 8px", minHeight: 28 }} onClick={() => onInspectSymbol(c.symbol, c.market)}>
                            {c.symbol}
                          </button>
                          <span className="badge">{c.market}</span>
                          <span className={`badge ${dec === "Layak beli" ? "badge-up" : dec === "Hindari" ? "badge-down" : "badge-accent"}`}>
                            {dec}
                          </span>
                          {c.conviction != null && <span className="badge">Keyakinan {c.conviction}/10</span>}
                        </div>
                        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                          {canPromote && (
                            <button
                              type="button"
                              className="btn btn-primary"
                              style={{ minHeight: 30, padding: "2px 10px", fontSize: 12 }}
                              onClick={() => void onPromoteRec("cek", c.symbol, c.market)}
                            >
                              + Rekomendasi
                            </button>
                          )}
                          <span className="card-subtitle">{fmtDateTime(c.created_at)}</span>
                        </div>
                      </div>

                      {el != null ? (
                        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12, marginBottom: 6 }} className="mono">
                          <span>Zona: {fmtPrice(el, ccy)} - {fmtPrice(eh, ccy)}</span>
                          <span style={{ color: "var(--down)" }}>SL: {fmtPrice(sl, ccy)}</span>
                          <span style={{ color: "var(--up)" }}>TP1: {fmtPrice(tp1, ccy)}</span>
                          <span>R:R {fmtRr(rr)}</span>
                          {c.win_prob_pct != null && <span>P(Menang): {fmtNum(c.win_prob_pct, 0)}%</span>}
                        </div>
                      ) : waitZ?.entry_low ? (
                        <div style={{ fontSize: 12, marginBottom: 6, color: "var(--warn)" }} className="mono">
                          Zona Tunggu Ideal: {fmtPrice(waitZ.entry_low, ccy)} - {fmtPrice(waitZ.entry_high, ccy)} | SL {fmtPrice(waitZ.sl, ccy)} | R:R {fmtRr(waitZ.rr)}
                        </div>
                      ) : null}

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
                {intel.map((item) => {
                  const sent = (item.sentiment ?? item.direction ?? "netral").toLowerCase();
                  const marketTag = item.market ?? item.source_market;
                  const assetsList = item.assets?.length
                    ? item.assets
                    : item.symbol && marketTag && marketTag !== "GLOBAL"
                    ? [{ market: marketTag as Market, symbol: item.symbol }]
                    : [];
                  const link = item.url ?? item.source_url;
                  const reason = item.ai_analysis?.reason;
                  const impactLabel = item.ai_analysis?.impact_label;
                  const showSummary = item.summary && item.summary.trim() !== item.title.trim() && item.summary.trim() !== reason?.trim();
                  return (
                    <article key={item.id} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                        <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                          <span className={`badge ${sent === "positif" ? "badge-up" : sent === "negatif" ? "badge-down" : ""}`}>
                            {sent.toUpperCase()}
                          </span>
                          {item.importance && item.importance !== "rendah" && (
                            <span className={`badge ${item.importance === "tinggi" ? "badge-warn" : ""}`}>
                              {item.importance}
                            </span>
                          )}
                          {impactLabel && (
                            <span className="badge badge-accent">{impactLabel}</span>
                          )}
                          {assetsList.slice(0, 4).map((a) => (
                            <button
                              key={`${a.market}:${a.symbol}`}
                              type="button"
                              className="btn"
                              style={{ padding: "1px 7px", minHeight: 24, fontSize: 11.5 }}
                              onClick={() => onInspectSymbol(a.symbol, a.market)}
                            >
                              {a.symbol} ({a.market})
                            </button>
                          ))}
                          {!assetsList.length && marketTag && <span className="badge">{marketTag}</span>}
                        </div>
                        <span className="card-subtitle">{item.source_name ?? item.source ?? "Intel"} | {fmtDateTime(item.published_at)}</span>
                      </div>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>
                        {link ? (
                          <a href={link} target="_blank" rel="noreferrer" style={{ color: "inherit", textDecoration: "none" }}>
                            {item.title} ↗
                          </a>
                        ) : (
                          item.title
                        )}
                      </div>
                      {reason && (
                        <div style={{ fontSize: 12.5, color: sent === "positif" ? "var(--up)" : sent === "negatif" ? "var(--down)" : "var(--text-secondary)", marginTop: 4 }}>
                          <strong>Alasan & Dampak:</strong> {reason}
                        </div>
                      )}
                      {showSummary && (
                        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>{item.summary}</div>
                      )}
                    </article>
                  );
                })}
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
                {theses.map((t) => {
                  const latestCheck = data.check_history.find((c) => c.market === t.market && c.symbol === t.symbol);
                  const activeRec = data.recommendations.find(
                    (r) => r.market === t.market && r.symbol === t.symbol && ["menunggu", "pending", "aktif", "tp1"].includes(r.status),
                  );
                  const badgeText =
                    latestCheck?.decision ??
                    latestCheck?.stance ??
                    (activeRec ? `Rek: ${activeRec.status.toUpperCase()}` : null) ??
                    t.stance ??
                    `Tesis v${t.version ?? 1}`;
                  const conv = latestCheck?.conviction ?? activeRec?.conviction ?? t.conviction;
                  const invList = (t.invalidation?.length ? t.invalidation : (t.body?.invalidations ?? []))
                    .map((r) => (typeof r === "string" ? r : (r.description || r.kind || "")))
                    .filter(Boolean);
                  return (
                    <div key={`${t.market}:${t.symbol}`} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", backgroundColor: "var(--bg)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                        <div>
                          <button type="button" className="btn" style={{ padding: "2px 8px", minHeight: 28, marginRight: 6 }} onClick={() => onInspectSymbol(t.symbol, t.market)}>
                            {t.symbol}
                          </button>
                          <span className="card-subtitle">{t.market}</span>
                        </div>
                        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                          <span className={`badge ${badgeText === "Layak beli" || badgeText === "BELI" ? "badge-up" : badgeText === "Hindari" ? "badge-down" : "badge-accent"}`}>
                            {badgeText}
                          </span>
                          {conv != null && <span className="badge">K:{conv}/10</span>}
                        </div>
                      </div>
                      {t.body?.story && <p style={{ margin: "0 0 6px", fontSize: 13, color: "var(--text-secondary)" }}>{t.body.story}</p>}
                      {(t.body?.catalysts ?? []).length > 0 && (
                        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 2 }}>
                          Katalis: {t.body!.catalysts!.slice(0, 2).join("; ")}
                        </div>
                      )}
                      {(t.body?.risks ?? []).length > 0 && (
                        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
                          Risiko: {t.body!.risks!.slice(0, 2).join("; ")}
                        </div>
                      )}
                      {invList.length > 0 && (
                        <div style={{ fontSize: 12, color: "var(--warn)" }}>
                          Syarat gugur: {invList.join("; ")}
                        </div>
                      )}
                    </div>
                  );
                })}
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
                      <div style={{ fontWeight: 600, fontSize: 13 }}>{cat.symbol ? `${cat.symbol} | ` : ""}{cat.title}</div>
                      <div className="card-subtitle">
                        {cat.market}
                        {cat.impact ? ` | Dampak: ${cat.impact}` : cat.kind ? ` | ${cat.kind.replace(/_/g, " ")}` : ""}
                      </div>
                    </div>
                    <span className="mono badge">{fmtDateShort(cat.date ?? cat.event_date ?? "")}</span>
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
