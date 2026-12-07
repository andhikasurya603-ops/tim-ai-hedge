import { useMemo, useState } from "react";
import { fmtDateTime, fmtIdr, fmtNum, fmtPrice, fmtSignedPct } from "../format";
import type {
  CustomScreenerDef,
  CustomScreenerRule,
  HunterCatalogItem,
  HunterHitItem,
  HunterSnapshot,
  Market,
} from "../types";

interface Props {
  snapshot?: HunterSnapshot;
  customScreeners: CustomScreenerDef[];
  selectedSymbol: string;
  selectedMarket: Market;
  onSelectSymbol: (symbol: string, market: Market) => void;
  onTriggerHunter: () => Promise<void>;
  onSaveCustomScreeners: (next: CustomScreenerDef[]) => Promise<void>;
}

const DEFAULT_CATALOG: HunterCatalogItem[] = [
  { key: "close", label: "Harga Terakhir (Close)", unit: "Rp" },
  { key: "prev_close", label: "Harga Kemarin (Prev Close)", unit: "Rp" },
  { key: "open", label: "Harga Buka (Open)", unit: "Rp" },
  { key: "high", label: "Harga Tertinggi (High)", unit: "Rp" },
  { key: "low", label: "Harga Terendah (Low)", unit: "Rp" },
  { key: "chg_1d_pct", label: "Perubahan Harga 1 Hari", unit: "%" },
  { key: "chg_5d_pct", label: "Perubahan Harga 5 Hari", unit: "%" },
  { key: "dist_to_ara_pct", label: "Jarak ke ARA", unit: "%" },
  { key: "dist_to_arb_pct", label: "Jarak Low ke ARB", unit: "%" },
  { key: "volume", label: "Volume Hari Ini (lbr)", unit: "lbr" },
  { key: "vol_ma20", label: "Volume MA 20", unit: "lbr" },
  { key: "max_down_vol_10d", label: "Max Volume Merah 10H", unit: "lbr" },
  { key: "rvol", label: "RVOL (Volume / MA20)", unit: "×" },
  { key: "value_today", label: "Nilai Transaksi Hari Ini", unit: "Rp" },
  { key: "value_ma5", label: "Nilai Transaksi MA 5", unit: "Rp" },
  { key: "value_ma20", label: "Nilai Transaksi MA20", unit: "Rp" },
  { key: "adtv30", label: "ADTV 30 Hari", unit: "Rp" },
  { key: "rsi14", label: "RSI (14)", unit: "" },
  { key: "adx14", label: "ADX (14)", unit: "" },
  { key: "di_plus", label: "+DI (14)", unit: "" },
  { key: "di_minus", label: "-DI (14)", unit: "" },
  { key: "clv", label: "CLV Penutupan (0–1)", unit: "" },
  { key: "cmf20", label: "CMF (20)", unit: "" },
  { key: "atr5", label: "ATR (5)", unit: "Rp" },
  { key: "atr20", label: "ATR (20)", unit: "Rp" },
  { key: "range_10d_pct", label: "Rentang Harga 10 Hari", unit: "%" },
  { key: "low_52w", label: "52-Week Low", unit: "Rp" },
  { key: "near_52w_high_pct", label: "Jarak dari 52W High", unit: "%" },
  { key: "rs_rank_3m", label: "RS Rank 3M (0–100)", unit: "" },
  { key: "foreign_net_1d", label: "Net Foreign 1 Hari", unit: "Rp" },
  { key: "foreign_net_5d", label: "Net Foreign 5 Hari", unit: "Rp" },
  { key: "foreign_buy_streak", label: "Streak Beli Asing", unit: "hari" },
  { key: "ma50", label: "Price MA 50", unit: "Rp" },
  { key: "ma150", label: "Price MA 150", unit: "Rp" },
  { key: "ma200", label: "Price MA 200", unit: "Rp" },
  { key: "ma200_20d_ago", label: "Price MA 200 (20H lalu)", unit: "Rp" },
  { key: "ema20", label: "EMA 20", unit: "Rp" },
  { key: "ema50", label: "EMA 50", unit: "Rp" },
  { key: "vwap20", label: "VWAP 20", unit: "Rp" },
  { key: "roe_pct", label: "ROE", unit: "%" },
  { key: "eps_growth_pct", label: "Pertumbuhan Laba YoY", unit: "%" },
  { key: "piotroski_f", label: "Piotroski F-Score (0–9)", unit: "" },
];

const DEFAULT_PRESETS = [
  { id: "ara_hunter", name: "ARA Hunter", icon: "🚀", schedule: "market_open" },
  { id: "bsjp_hunter", name: "BSJP Edge", icon: "🌆", schedule: "24h" },
  { id: "arb_intraday", name: "ARB Pantul", icon: "🧲", schedule: "market_open" },
  { id: "arb_besok", name: "ARB Besok", icon: "🌅", schedule: "24h" },
  { id: "open_low_hunter", name: "Open = Low", icon: "⚡", schedule: "market_open" },
  { id: "pocket_pivot", name: "Pocket Pivot", icon: "🎯", schedule: "24h" },
  { id: "minervini_vcp", name: "Minervini VCP", icon: "💎", schedule: "24h" },
  { id: "volume_hunter", name: "Volume Spike", icon: "📊", schedule: "market_open" },
  { id: "breakout_hunter", name: "Breakout RS", icon: "🔥", schedule: "24h" },
  { id: "foreign_hunter", name: "Foreign Flow", icon: "🐋", schedule: "24h" },
  { id: "canslim_id", name: "CANSLIM IDX", icon: "🏆", schedule: "24h" },
];

const TEMPLATE_PRESETS: { label: string; name: string; rules: CustomScreenerRule[] }[] = [
  {
    label: "BSJP Edge",
    name: "BSJP Institutional",
    rules: [
      { metric: "chg_1d_pct", op: ">=", value: 3 },
      { metric: "clv", op: ">=", value: 0.75 },
      { metric: "close", op: ">", value_metric: "vwap20" },
      { metric: "value_today", op: ">", value_metric: "value_ma5" },
      { metric: "value_today", op: ">=", value: 2_000_000_000 },
    ],
  },
  {
    label: "Open = Low",
    name: "Open=Low HAKA",
    rules: [
      { metric: "open", op: "<=", value_metric: "low", scale: 1.003 },
      { metric: "close", op: ">", value_metric: "open" },
      { metric: "chg_1d_pct", op: ">=", value: 2 },
      { metric: "rvol", op: ">=", value: 1.3 },
    ],
  },
  {
    label: "Pocket Pivot",
    name: "Pocket Pivot O'Neil",
    rules: [
      { metric: "volume", op: ">", value_metric: "max_down_vol_10d" },
      { metric: "close", op: ">", value_metric: "ema20" },
      { metric: "ema20", op: ">", value_metric: "ema50" },
      { metric: "cmf20", op: ">", value: 0 },
    ],
  },
  {
    label: "Minervini VCP",
    name: "Minervini VCP + RS",
    rules: [
      { metric: "atr5", op: "<", value_metric: "atr20", scale: 0.85 },
      { metric: "close", op: ">=", value_metric: "low_52w", scale: 1.25 },
      { metric: "rs_rank_3m", op: ">=", value: 75 },
      { metric: "close", op: ">", value_metric: "ma50" },
    ],
  },
];

function matchRule(row: Record<string, unknown>, rule: CustomScreenerRule): boolean {
  const lhsRaw = row[rule.metric];
  if (typeof lhsRaw !== "number" || !Number.isFinite(lhsRaw)) return false;
  let rhs: number | undefined;
  if (rule.value_metric) {
    const rhsRaw = row[rule.value_metric];
    if (typeof rhsRaw !== "number" || !Number.isFinite(rhsRaw)) return false;
    rhs = rhsRaw * (rule.scale ?? 1);
  } else {
    rhs = rule.value;
  }
  if (typeof rhs !== "number" || !Number.isFinite(rhs)) return false;
  switch (rule.op) {
    case ">": return lhsRaw > rhs;
    case ">=": return lhsRaw >= rhs;
    case "<": return lhsRaw < rhs;
    case "<=": return lhsRaw <= rhs;
    case "==": return Math.abs(lhsRaw - rhs) <= 1e-9;
  }
}

export function HunterPanel({
  snapshot,
  customScreeners,
  selectedSymbol,
  selectedMarket,
  onSelectSymbol,
  onTriggerHunter,
  onSaveCustomScreeners,
}: Props) {
  const presets = snapshot?.presets?.length ? snapshot.presets : DEFAULT_PRESETS;
  const catalog = snapshot?.catalog?.length ? snapshot.catalog : DEFAULT_CATALOG;
  const hits = snapshot?.hits ?? [];
  const universeRows = snapshot?.universe_metrics ?? [];

  const [hunterFilter, setHunterFilter] = useState<string>("semua");
  const [busyScan, setBusyScan] = useState(false);

  const [showBuilder, setShowBuilder] = useState(false);
  const [editId, setEditId] = useState<string>("");
  const [draftName, setDraftName] = useState<string>("Momentum Kustom");
  const [draftAlert, setDraftAlert] = useState<boolean>(true);
  const [draftSchedule, setDraftSchedule] = useState<"24h" | "market_open">("24h");
  const [draftRules, setDraftRules] = useState<CustomScreenerRule[]>([
    { metric: "rvol", op: ">=", value: 2.0 },
    { metric: "value_today", op: ">=", value: 2_000_000_000 },
    { metric: "close", op: ">", value_metric: "ema20" },
  ]);
  const [busySave, setBusySave] = useState(false);

  const autoMinScore = snapshot?.auto_rec_min_score ?? 0.8;
  const autoSymbols = useMemo(() => new Set(snapshot?.auto_rec_symbols ?? []), [snapshot?.auto_rec_symbols]);

  const visibleHits = useMemo(() => {
    return hits
      .filter((h) => (hunterFilter === "semua" ? true : h.hunter_id === hunterFilter))
      .sort((a, b) => b.score - a.score);
  }, [hits, hunterFilter]);

  const livePreviewMatches = useMemo(() => {
    if (!showBuilder || !universeRows.length || !draftRules.length) return [];
    return universeRows.filter((row) => draftRules.every((r) => matchRule(row, r))).slice(0, 15);
  }, [showBuilder, universeRows, draftRules]);

  function openNewBuilder() {
    setEditId("");
    setDraftName("Momentum Kustom");
    setDraftAlert(true);
    setDraftSchedule("24h");
    setDraftRules([
      { metric: "rvol", op: ">=", value: 2.0 },
      { metric: "value_today", op: ">=", value: 2_000_000_000 },
      { metric: "close", op: ">", value_metric: "ema20" },
    ]);
    setShowBuilder(true);
  }

  function openEditBuilder(scr: CustomScreenerDef) {
    setEditId(scr.id);
    setDraftName(scr.name);
    setDraftAlert(scr.alert_telegram);
    setDraftSchedule(scr.schedule === "market_open" ? "market_open" : "24h");
    setDraftRules(scr.rules.map((r) => ({ ...r })));
    setShowBuilder(true);
  }

  async function handleSaveBuilder(e: React.FormEvent) {
    e.preventDefault();
    const cleanName = draftName.trim();
    if (!cleanName || !draftRules.length) return;
    const id = editId || cleanName.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 32) || `scr_${Date.now()}`;
    const item: CustomScreenerDef = {
      id,
      name: cleanName,
      enabled: true,
      alert_telegram: draftAlert,
      schedule: draftSchedule,
      rules: draftRules,
    };
    const next = editId
      ? customScreeners.map((x) => (x.id === editId ? item : x))
      : [...customScreeners.filter((x) => x.id !== id), item];
    setBusySave(true);
    try {
      await onSaveCustomScreeners(next);
      setShowBuilder(false);
    } finally {
      setBusySave(false);
    }
  }

  async function handleToggleCustom(id: string, field: "enabled" | "alert_telegram") {
    const next = customScreeners.map((x) => (x.id === id ? { ...x, [field]: !x[field] } : x));
    await onSaveCustomScreeners(next);
  }

  async function handleDeleteCustom(id: string) {
    await onSaveCustomScreeners(customScreeners.filter((x) => x.id !== id));
  }

  async function handleScanNow() {
    setBusyScan(true);
    try {
      await onTriggerHunter();
    } finally {
      setBusyScan(false);
    }
  }

  function formatRuleText(r: CustomScreenerRule): string {
    if (r.value_metric) {
      const sc = r.scale && Math.abs(r.scale - 1) > 1e-6 ? `${r.scale}×` : "";
      return `${r.metric} ${r.op} ${sc}${r.value_metric}`;
    }
    return `${r.metric} ${r.op} ${r.value}`;
  }

  function renderHitRow(h: HunterHitItem) {
    const isSel = h.symbol === selectedSymbol && h.market === selectedMarket;
    const m = h.metrics;
    const chg = Number(m.chg_1d_pct ?? 0);
    const f1 = m.foreign_net_1d as number | null | undefined;
    const rsRank = m.rs_rank_3m as number | null | undefined;
    const isAutoRec = h.score >= autoMinScore || autoSymbols.has(h.symbol);
    return (
      <tr
        key={`${h.hunter_id}:${h.symbol}`}
        className={`row-clickable${isSel ? " row-selected" : ""}`}
        onClick={() => onSelectSymbol(h.symbol, h.market)}
      >
        <td>
          <strong>{h.symbol}</strong>{" "}
          <span className="card-subtitle">{h.tier}</span>
          {isAutoRec && (
            <div>
              <span className="badge badge-up" style={{ fontSize: 10 }}>★ Auto-Rek</span>
            </div>
          )}
        </td>
        <td>
          <span className="badge">{h.icon} {h.hunter_name}</span>
          <div className="card-subtitle" style={{ fontSize: 11 }}>
            {h.schedule === "market_open" ? "Jam Bursa" : "24 Jam"}
          </div>
        </td>
        <td className="mono">
          {fmtPrice(Number(m.close ?? 0), "IDR")}{" "}
          <span style={{ color: chg >= 0 ? "var(--up)" : "var(--down)", fontSize: 12 }}>
            {fmtSignedPct(chg, 1)}
          </span>
        </td>
        <td className="mono" style={{ fontWeight: 600, color: h.score >= autoMinScore ? "var(--up)" : "var(--text-primary)" }}>
          {fmtNum(h.score * 100, 0)}
        </td>
        <td className="mono">{fmtNum(Number(m.rvol ?? 0), 1)}×</td>
        <td className="mono">{fmtIdr(Number(m.value_today ?? 0), true)}</td>
        <td className="mono">{rsRank != null ? fmtNum(rsRank, 0) : "-"}</td>
        <td className="mono" style={{ color: f1 && f1 > 0 ? "var(--up)" : f1 && f1 < 0 ? "var(--down)" : "var(--text-secondary)" }}>
          {f1 != null ? fmtIdr(f1, true) : "-"}
        </td>
      </tr>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">⚡ IDX Momentum Hunter & Auto-Alert ({visibleHits.length})</h2>
            <div className="card-subtitle">
              {snapshot?.updated_at
                ? `Terakhir dipindai ${fmtDateTime(snapshot.updated_at)} (${snapshot.source ?? "lokal"}, ${snapshot.universe_count ?? 0} emiten IDX)`
                : "Belum ada hasil pemindaian Hunter tersimpan"}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="btn" onClick={openNewBuilder}>
              + Buat Screener Kustom
            </button>
            <button type="button" className="btn btn-primary" disabled={busyScan} onClick={() => void handleScanNow()}>
              {busyScan ? "Memindai..." : "Scan Hunter Sekarang"}
            </button>
          </div>
        </div>

        <div className="filter-row" role="group" aria-label="Filter jenis hunter" style={{ marginBottom: 10 }}>
          <button type="button" className="chip" aria-pressed={hunterFilter === "semua"} onClick={() => setHunterFilter("semua")}>
            Semua ({hits.length})
          </button>
          {presets.map((p) => {
            const cnt = hits.filter((h) => h.hunter_id === p.id).length;
            return (
              <button key={p.id} type="button" className="chip" aria-pressed={hunterFilter === p.id} onClick={() => setHunterFilter(p.id)}>
                {p.icon} {p.name.replace(" Hunter", "")} ({cnt})
              </button>
            );
          })}
          {customScreeners.filter((c) => c.enabled).map((c) => {
            const hid = `custom:${c.id}`;
            const cnt = hits.filter((h) => h.hunter_id === hid).length;
            return (
              <button key={hid} type="button" className="chip" aria-pressed={hunterFilter === hid} onClick={() => setHunterFilter(hid)}>
                🎯 {c.name} ({cnt})
              </button>
            );
          })}
        </div>

        {!visibleHits.length ? (
          <div className="empty-state">Belum ada saham IDX yang memenuhi syarat Hunter terpilih pada putaran ini.</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Simbol</th>
                  <th>Hunter</th>
                  <th>Harga & 1H</th>
                  <th>Skor</th>
                  <th>RVOL</th>
                  <th>Nilai</th>
                  <th>RS 3M</th>
                  <th>Asing 1H</th>
                </tr>
              </thead>
              <tbody>{visibleHits.map(renderHitRow)}</tbody>
            </table>
          </div>
        )}

        <div className="card-subtitle" style={{ marginTop: 10 }}>
          Jalan terus selama jam bursa IDX (cloud tiap 5 mnt, langsung alert begitu memenuhi kriteria; skor ≥ {fmtNum(autoMinScore * 100, 0)} otomatis masuk Rekomendasi Telegram &amp; Web). Runner lokal:{" "}
          <code className="mono">python -m hedge.pipeline.hunter --loop --interval 60</code>
        </div>
      </section>

      {(customScreeners.length > 0 || showBuilder) && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">🎯 Screener Kustom (Ratio vs Angka & Ratio vs Ratio)</h3>
              <div className="card-subtitle">Aturan kustom ikut dipantau otomatis & mengirim alert ke Telegram</div>
            </div>
            {!showBuilder && (
              <button type="button" className="btn" onClick={openNewBuilder}>+ Tambah Screener</button>
            )}
          </div>

          {customScreeners.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: showBuilder ? 14 : 0 }}>
              {customScreeners.map((scr) => (
                <div
                  key={scr.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                    padding: "8px 10px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    backgroundColor: "var(--bg)",
                  }}
                >
                  <div>
                    <strong>{scr.name}</strong>{" "}
                    <span className="badge">{scr.schedule === "market_open" ? "Jam Bursa" : "24 Jam"}</span>{" "}
                    <span className="card-subtitle">
                      ({scr.rules.map(formatRuleText).join(" · ")})
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <button type="button" className="chip" aria-pressed={scr.enabled} onClick={() => void handleToggleCustom(scr.id, "enabled")}>
                      {scr.enabled ? "Aktif" : "Nonaktif"}
                    </button>
                    <button type="button" className="chip" aria-pressed={scr.alert_telegram} onClick={() => void handleToggleCustom(scr.id, "alert_telegram")}>
                      {scr.alert_telegram ? "🔔 Alert On" : "🔕 Alert Off"}
                    </button>
                    <button type="button" className="btn" onClick={() => openEditBuilder(scr)}>Ubah</button>
                    <button type="button" className="btn" onClick={() => void handleDeleteCustom(scr.id)}>Hapus</button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {showBuilder && (
            <form onSubmit={handleSaveBuilder} style={{ display: "flex", flexDirection: "column", gap: 10, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
                <div className="field" style={{ minWidth: 200, flex: 1 }}>
                  <label htmlFor="custom-scr-name">Nama Screener</label>
                  <input
                    id="custom-scr-name"
                    className="input"
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                    placeholder="mis. BSJP Institutional"
                  />
                </div>
                <div className="field" style={{ minWidth: 150 }}>
                  <label htmlFor="custom-scr-sched">Jadwal Jalan</label>
                  <select
                    id="custom-scr-sched"
                    className="select"
                    value={draftSchedule}
                    onChange={(e) => setDraftSchedule(e.target.value as "24h" | "market_open")}
                  >
                    <option value="24h">24 Jam (Terus)</option>
                    <option value="market_open">Jam Bursa IDX Saja</option>
                  </select>
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, paddingBottom: 8 }}>
                  <input type="checkbox" checked={draftAlert} onChange={(e) => setDraftAlert(e.target.checked)} />
                  Kirim alert Telegram otomatis
                </label>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", paddingBottom: 4 }}>
                  {TEMPLATE_PRESETS.map((tpl) => (
                    <button
                      key={tpl.label}
                      type="button"
                      className="chip"
                      onClick={() => {
                        setDraftName(tpl.name);
                        setDraftRules(tpl.rules.map((r) => ({ ...r })));
                      }}
                    >
                      {tpl.label}
                    </button>
                  ))}
                </div>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {draftRules.map((rule, idx) => {
                  const isCompareMetric = Boolean(rule.value_metric);
                  return (
                    <div key={idx} style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      <select
                        className="select"
                        value={rule.metric}
                        onChange={(e) => {
                          const next = [...draftRules];
                          next[idx] = { ...rule, metric: e.target.value };
                          setDraftRules(next);
                        }}
                      >
                        {catalog.map((c) => (
                          <option key={c.key} value={c.key}>{c.label}</option>
                        ))}
                      </select>

                      <select
                        className="select"
                        value={rule.op}
                        onChange={(e) => {
                          const next = [...draftRules];
                          next[idx] = { ...rule, op: e.target.value as CustomScreenerRule["op"] };
                          setDraftRules(next);
                        }}
                      >
                        {[">", ">=", "<", "<=", "=="].map((op) => (
                          <option key={op} value={op}>{op}</option>
                        ))}
                      </select>

                      <select
                        className="select"
                        value={isCompareMetric ? "metric" : "number"}
                        onChange={(e) => {
                          const next = [...draftRules];
                          if (e.target.value === "metric") {
                            next[idx] = { metric: rule.metric, op: rule.op, value_metric: "ema20", scale: 1 };
                          } else {
                            next[idx] = { metric: rule.metric, op: rule.op, value: 0 };
                          }
                          setDraftRules(next);
                        }}
                      >
                        <option value="number">Angka</option>
                        <option value="metric">Indikator Lain</option>
                      </select>

                      {isCompareMetric ? (
                        <>
                          <input
                            type="number"
                            step="any"
                            min="0.001"
                            title="Pengali rasio (mis. 1.003 atau 0.85)"
                            className="input mono"
                            style={{ width: 78 }}
                            value={rule.scale ?? 1}
                            onChange={(e) => {
                              const next = [...draftRules];
                              next[idx] = { ...rule, scale: Number(e.target.value) || 1 };
                              setDraftRules(next);
                            }}
                          />
                          <span className="card-subtitle">×</span>
                          <select
                            className="select"
                            value={rule.value_metric ?? "ema20"}
                            onChange={(e) => {
                              const next = [...draftRules];
                              next[idx] = { ...rule, value_metric: e.target.value };
                              setDraftRules(next);
                            }}
                          >
                            {catalog.map((c) => (
                              <option key={c.key} value={c.key}>{c.label}</option>
                            ))}
                          </select>
                        </>
                      ) : (
                        <input
                          type="number"
                          step="any"
                          className="input mono"
                          style={{ width: 150 }}
                          value={rule.value ?? 0}
                          onChange={(e) => {
                            const next = [...draftRules];
                            next[idx] = { metric: rule.metric, op: rule.op, value: Number(e.target.value) };
                            setDraftRules(next);
                          }}
                        />
                      )}

                      {draftRules.length > 1 && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => setDraftRules(draftRules.filter((_, j) => j !== idx))}
                        >
                          Hapus
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setDraftRules([...draftRules, { metric: "rsi14", op: ">=", value: 50 }])}
                >
                  + Tambah Rule
                </button>
                <button type="submit" className="btn btn-primary" disabled={busySave}>
                  {busySave ? "Menyimpan..." : "Simpan Screener"}
                </button>
                <button type="button" className="btn" onClick={() => setShowBuilder(false)}>
                  Batal
                </button>
              </div>

              {universeRows.length > 0 && (
                <div style={{ padding: 10, borderRadius: 8, backgroundColor: "var(--bg)", border: "1px solid var(--border)" }}>
                  <div className="card-subtitle" style={{ marginBottom: 6 }}>
                    Pratinjau Instan dari {universeRows.length} saham aktif terakhir: <strong>{livePreviewMatches.length} lolos</strong>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {livePreviewMatches.map((row) => (
                      <button
                        key={String(row.symbol)}
                        type="button"
                        className="chip"
                        onClick={() => onSelectSymbol(String(row.symbol), "IDX")}
                      >
                        {String(row.symbol)} ({fmtSignedPct(Number(row.chg_1d_pct ?? 0), 1)})
                      </button>
                    ))}
                    {!livePreviewMatches.length && <span className="card-subtitle">Tidak ada yang cocok dengan aturan di atas.</span>}
                  </div>
                </div>
              )}
            </form>
          )}
        </section>
      )}
    </div>
  );
}
