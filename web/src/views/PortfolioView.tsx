import { useEffect, useState } from "react";
import type { WebActionPayload } from "../api";
import { fmtDateShort, fmtIdr, fmtNum, fmtPrice, fmtQty, fmtSignedPct } from "../format";
import type { DashboardPayload, Market, Position } from "../types";

interface PrefillBuy {
  symbol: string;
  market: Market;
  price: number;
  sl?: number | null;
  tp1?: number | null;
  tp2?: number | null;
}

interface Props {
  data: DashboardPayload;
  prefill: PrefillBuy | null;
  onAction: (payload: WebActionPayload) => Promise<void>;
  onInspectSymbol: (symbol: string, market: Market) => void;
}

export function PortfolioView({ data, prefill, onAction, onInspectSymbol }: Props) {
  const openPositions = data.positions.filter((p) => p.status !== "ditutup");
  const closedPositions = data.positions.filter((p) => p.status === "ditutup");
  const watchlist = data.settings.watchlist ?? [];
  const riskSnap = data.settings.portfolio_risk;

  // Form /beli
  const [buySym, setBuySym] = useState(prefill?.symbol ?? "");
  const [buyMkt, setBuyMkt] = useState<Market>(prefill?.market ?? "IDX");
  const [buyPrice, setBuyPrice] = useState(prefill?.price ? String(prefill.price) : "");
  const [buyQty, setBuyQty] = useState("1");
  const [buyLots, setBuyLots] = useState(true);
  const [buySl, setBuySl] = useState(prefill?.sl ? String(prefill.sl) : "");
  const [buyTp1, setBuyTp1] = useState(prefill?.tp1 ? String(prefill.tp1) : "");
  const [buyTp2, setBuyTp2] = useState(prefill?.tp2 ? String(prefill.tp2) : "");
  const [busy, setBusy] = useState(false);

  // Watchlist input
  const [watchSym, setWatchSym] = useState("");
  const [watchMkt, setWatchMkt] = useState<Market>("IDX");

  // Modal jual / sl inline
  const [sellTarget, setSellTarget] = useState<Position | null>(null);
  const [sellPrice, setSellPrice] = useState("");
  const [sellQty, setSellQty] = useState("");
  const [slTarget, setSlTarget] = useState<Position | null>(null);
  const [slPrice, setSlPrice] = useState("");

  useEffect(() => {
    if (!prefill) return;
    setBuySym(prefill.symbol);
    setBuyMkt(prefill.market);
    setBuyPrice(String(prefill.price));
    setBuyLots(prefill.market === "IDX");
    setBuySl(prefill.sl ? String(prefill.sl) : "");
    setBuyTp1(prefill.tp1 ? String(prefill.tp1) : "");
    setBuyTp2(prefill.tp2 ? String(prefill.tp2) : "");
  }, [prefill]);

  async function submitBuy(e: React.FormEvent) {
    e.preventDefault();
    const sym = buySym.trim().toUpperCase().replace(/\.JK$/i, "");
    const price = Number(buyPrice);
    const qty = Number(buyQty);
    if (!sym || !Number.isFinite(price) || price <= 0 || !Number.isFinite(qty) || qty <= 0) return;
    setBusy(true);
    try {
      await onAction({
        type: "beli",
        symbol: sym,
        market: buyMkt,
        price,
        qty,
        lots: buyMkt === "IDX" ? buyLots : false,
        sl: buySl ? Number(buySl) : null,
        tp1: buyTp1 ? Number(buyTp1) : null,
        tp2: buyTp2 ? Number(buyTp2) : null,
      });
      setBuySym("");
      setBuyPrice("");
      setBuySl("");
      setBuyTp1("");
      setBuyTp2("");
    } finally {
      setBusy(false);
    }
  }

  async function submitWatch(e: React.FormEvent) {
    e.preventDefault();
    const sym = watchSym.trim().toUpperCase().replace(/\.JK$/i, "");
    if (!sym) return;
    setBusy(true);
    try {
      await onAction({ type: "pantau_add", symbol: sym, market: watchMkt });
      setWatchSym("");
    } finally {
      setBusy(false);
    }
  }

  async function submitSell(e: React.FormEvent) {
    e.preventDefault();
    if (!sellTarget) return;
    const price = Number(sellPrice);
    const qtyNum = sellQty.trim() ? Number(sellQty) : null;
    if (!Number.isFinite(price) || price <= 0) return;
    setBusy(true);
    try {
      await onAction({
        type: "jual",
        symbol: sellTarget.symbol,
        market: sellTarget.market,
        price,
        qty: qtyNum,
        lots: sellTarget.market === "IDX" && qtyNum != null,
      });
      setSellTarget(null);
    } finally {
      setBusy(false);
    }
  }

  async function submitSl(e: React.FormEvent) {
    e.preventDefault();
    if (!slTarget) return;
    const price = Number(slPrice);
    if (!Number.isFinite(price) || price <= 0) return;
    setBusy(true);
    try {
      await onAction({ type: "sl", symbol: slTarget.symbol, market: slTarget.market, price });
      setSlTarget(null);
    } finally {
      setBusy(false);
    }
  }

  const riskPct = Math.min(100, (data.summary.open_risk_pct / Math.max(0.01, data.summary.max_risk_pct)) * 100);
  const symbols = riskSnap?.symbols ?? [];
  const matrix = riskSnap?.corr_matrix ?? [];
  const hrp = riskSnap?.hrp_weights ?? {};
  const curW = riskSnap?.current_weights ?? {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="grid-kpi">
        <div className="kpi-card">
          <span className="kpi-label">Modal Kerja</span>
          <span className="kpi-value mono">{fmtIdr(data.summary.capital_idr)}</span>
          <span className="kpi-hint">Eksposur Terbuka: {fmtIdr(data.summary.open_exposure_idr)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">PnL Belum Terealisasi</span>
          <span className="kpi-value mono" style={{ color: data.summary.unrealized_pnl_idr >= 0 ? "var(--up)" : "var(--down)" }}>
            {fmtIdr(data.summary.unrealized_pnl_idr)}
          </span>
          <span className="kpi-hint">{data.summary.open_count} posisi aktif</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">PnL Terealisasi</span>
          <span className="kpi-value mono" style={{ color: data.summary.realized_pnl_idr >= 0 ? "var(--up)" : "var(--down)" }}>
            {fmtIdr(data.summary.realized_pnl_idr)}
          </span>
          <span className="kpi-hint">{data.summary.closed_count} transaksi ditutup</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Anggaran Risiko SL (Maks 8%)</span>
          <span className="kpi-value mono">{fmtNum(data.summary.open_risk_pct * 100, 1)}%</span>
          <div className="progress-track" style={{ marginTop: 4 }}>
            <div className="progress-fill" style={{ width: `${riskPct}%`, backgroundColor: riskPct > 90 ? "var(--down)" : "var(--up)" }} />
          </div>
          <span className="kpi-hint">{fmtIdr(data.summary.open_risk_idr)} berisiko ke SL</span>
        </div>
      </section>

      <div className="grid-split">
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Posisi Nyata Saya (Terbuka)</h2>
              <div className="card-subtitle">Sinkron langsung dengan /beli, /jual, /sl, /batal di Telegram</div>
            </div>
          </div>

          {!openPositions.length ? (
            <div className="empty-state">Belum ada posisi terbuka. Catat pembelian lewat formulir di sebelah kanan.</div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Aset</th>
                    <th>Jumlah</th>
                    <th>Beli</th>
                    <th>Terakhir</th>
                    <th>SL</th>
                    <th>PnL</th>
                    <th>Aksi</th>
                  </tr>
                </thead>
                <tbody>
                  {openPositions.map((p) => {
                    const last = p.last_price ?? p.entry_price;
                    const fx = p.fx_at_entry || 1;
                    const pnlIdr = p.qty_open * (last - p.entry_price) * fx;
                    const pct = p.entry_price > 0 ? ((last - p.entry_price) / p.entry_price) * 100 : 0;
                    return (
                      <tr key={p.id}>
                        <td>
                          <button type="button" className="btn" style={{ padding: "2px 8px", minHeight: 28 }} onClick={() => onInspectSymbol(p.symbol, p.market)}>
                            {p.symbol}
                          </button>{" "}
                          <span className="card-subtitle">{p.market}</span>
                        </td>
                        <td className="mono">{fmtQty(p.qty_open, p.market)}</td>
                        <td className="mono">{fmtPrice(p.entry_price, p.quote_ccy)}</td>
                        <td className="mono">{fmtPrice(last, p.quote_ccy)}</td>
                        <td className="mono" style={{ color: p.stop_current ? "var(--warn)" : "var(--text-muted)" }}>
                          {p.stop_current ? fmtPrice(p.stop_current, p.quote_ccy) : "Belum"}
                        </td>
                        <td className="mono" style={{ color: pnlIdr >= 0 ? "var(--up)" : "var(--down)" }}>
                          {fmtIdr(pnlIdr, true)} ({fmtSignedPct(pct, 1)})
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: 6 }}>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => {
                                setSlTarget(p);
                                setSlPrice(String(p.stop_current ?? p.entry_price));
                              }}
                            >
                              Ubah SL
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary"
                              onClick={() => {
                                setSellTarget(p);
                                setSellPrice(String(last));
                                setSellQty(p.market === "IDX" ? String(Math.round(p.qty_open / 100)) : String(p.qty_open));
                              }}
                            >
                              Jual
                            </button>
                            <button
                              type="button"
                              className="btn btn-down"
                              onClick={() => void onAction({ type: "batal", id: p.id })}
                              title="Batalkan pencatatan posisi"
                            >
                              Batal
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {closedPositions.length > 0 && (
            <div style={{ marginTop: 18 }}>
              <h3 className="card-title" style={{ marginBottom: 8 }}>Riwayat Transaksi Selesai ({closedPositions.length})</h3>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Aset</th>
                      <th>Beli</th>
                      <th>Keluar</th>
                      <th>PnL Realisasi</th>
                      <th>Ditutup</th>
                    </tr>
                  </thead>
                  <tbody>
                    {closedPositions.slice(0, 12).map((p) => (
                      <tr key={p.id}>
                        <td><strong>{p.symbol}</strong> <span className="card-subtitle">{p.market}</span></td>
                        <td className="mono">{fmtPrice(p.entry_price, p.quote_ccy)}</td>
                        <td className="mono">{fmtPrice(p.exit_price ?? p.last_price, p.quote_ccy)}</td>
                        <td className="mono" style={{ color: p.realized_pnl >= 0 ? "var(--up)" : "var(--down)" }}>{fmtIdr(p.realized_pnl)}</td>
                        <td className="card-subtitle">{fmtDateShort(p.closed_at ?? p.opened_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Catat Pembelian (/beli)</h2>
            </div>
            <form onSubmit={submitBuy} style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 10 }}>
              <div className="field">
                <label htmlFor="buy-sym">Simbol</label>
                <input id="buy-sym" className="input mono" required value={buySym} onChange={(e) => setBuySym(e.target.value.toUpperCase())} placeholder="BBCA" />
              </div>
              <div className="field">
                <label htmlFor="buy-mkt">Pasar</label>
                <select id="buy-mkt" className="select" value={buyMkt} onChange={(e) => setBuyMkt(e.target.value as Market)}>
                  <option value="IDX">IDX</option>
                  <option value="US">US</option>
                  <option value="CRYPTO">CRYPTO</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="buy-price">Harga Beli</label>
                <input id="buy-price" className="input mono" type="number" step="any" required value={buyPrice} onChange={(e) => setBuyPrice(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="buy-qty">{buyMkt === "IDX" && buyLots ? "Jumlah (Lot)" : "Jumlah (Unit)"}</label>
                <input id="buy-qty" className="input mono" type="number" step="any" required value={buyQty} onChange={(e) => setBuyQty(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="buy-sl">Stop-Loss (Opsional)</label>
                <input id="buy-sl" className="input mono" type="number" step="any" value={buySl} onChange={(e) => setBuySl(e.target.value)} placeholder="Otomatis dari rec" />
              </div>
              <div className="field">
                <label htmlFor="buy-tp1">Target TP1 (Opsional)</label>
                <input id="buy-tp1" className="input mono" type="number" step="any" value={buyTp1} onChange={(e) => setBuyTp1(e.target.value)} />
              </div>
              {buyMkt === "IDX" && (
                <label style={{ gridColumn: "1 / -1", display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                  <input type="checkbox" checked={buyLots} onChange={(e) => setBuyLots(e.target.checked)} />
                  Input jumlah dalam satuan Lot (1 lot = 100 lembar)
                </label>
              )}
              <button type="submit" className="btn btn-primary" style={{ gridColumn: "1 / -1" }} disabled={busy}>
                Simpan Posisi Beli
              </button>
            </form>
          </section>

          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Saham Pantauan (/pantau)</h2>
                <div className="card-subtitle">{watchlist.length} aset sedang diawasi</div>
              </div>
            </div>
            <form onSubmit={submitWatch} style={{ display: "flex", gap: 8, marginBottom: 12 }}>
              <input
                aria-label="Tambah simbol pantauan"
                className="input mono"
                style={{ flex: 1 }}
                value={watchSym}
                onChange={(e) => setWatchSym(e.target.value.toUpperCase())}
                placeholder="Tambah simbol..."
              />
              <select aria-label="Pasar pantauan" className="select" value={watchMkt} onChange={(e) => setWatchMkt(e.target.value as Market)}>
                <option value="IDX">IDX</option>
                <option value="US">US</option>
                <option value="CRYPTO">CRYPTO</option>
              </select>
              <button type="submit" className="btn btn-primary" disabled={busy}>+ Pantau</button>
            </form>

            {!watchlist.length ? (
              <div className="empty-state">Daftar pantauan kosong.</div>
            ) : (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {watchlist.map(([m, s]) => (
                  <div key={`${m}:${s}`} className="badge" style={{ padding: "5px 8px", gap: 8 }}>
                    <button
                      type="button"
                      style={{ background: "none", border: "none", cursor: "pointer", fontWeight: 700, padding: 0 }}
                      onClick={() => onInspectSymbol(s, m)}
                    >
                      {s} ({m})
                    </button>
                    <button
                      type="button"
                      aria-label={`Hapus ${s} dari pantauan`}
                      style={{ background: "none", border: "none", cursor: "pointer", color: "var(--down)", fontWeight: 700, padding: "0 2px" }}
                      onClick={() => void onAction({ type: "pantau_remove", symbol: s, market: m })}
                    >
                      x
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          {symbols.length > 0 && (
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Bobot HRP & Korelasi Risiko</h2>
                  <div className="card-subtitle">Ledoit-Wolf + Hierarchical Risk Parity</div>
                </div>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
                {symbols.map((sym) => {
                  const target = (hrp[sym] ?? 0) * 100;
                  const actual = (curW[sym] ?? 0) * 100;
                  return (
                    <div key={sym} style={{ fontSize: 12 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 2 }}>
                        <strong>{sym}</strong>
                        <span className="mono">Aktual {fmtNum(actual, 0)}% | Target HRP {fmtNum(target, 0)}%</span>
                      </div>
                      <div className="progress-track">
                        <div className="progress-fill" style={{ width: `${Math.min(100, actual)}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>

              {matrix.length === symbols.length && (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Korelasi</th>
                        {symbols.map((s) => <th key={s}>{s}</th>)}
                      </tr>
                    </thead>
                    <tbody>
                      {symbols.map((s, rIdx) => (
                        <tr key={s}>
                          <td><strong>{s}</strong></td>
                          {matrix[rIdx].map((val, cIdx) => (
                            <td
                              key={`${s}-${cIdx}`}
                              className="mono"
                              style={{
                                backgroundColor: val > 0.6 && rIdx !== cIdx ? "var(--down-bg)" : "transparent",
                                color: val > 0.6 && rIdx !== cIdx ? "var(--down)" : "var(--text-primary)",
                              }}
                            >
                              {fmtNum(val, 2)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {sellTarget && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="sell-modal-title">
          <form className="modal-card" onSubmit={submitSell}>
            <h2 id="sell-modal-title" style={{ margin: 0, fontSize: 16 }}>
              Jual Posisi {sellTarget.symbol} ({sellTarget.market})
            </h2>
            <div className="field">
              <label htmlFor="sell-price">Harga Jual</label>
              <input id="sell-price" className="input mono" type="number" step="any" required value={sellPrice} onChange={(e) => setSellPrice(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="sell-qty">{sellTarget.market === "IDX" ? "Jumlah (Lot, kosong = semua)" : "Jumlah (Unit, kosong = semua)"}</label>
              <input id="sell-qty" className="input mono" type="number" step="any" value={sellQty} onChange={(e) => setSellQty(e.target.value)} />
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={() => setSellTarget(null)}>Batal</button>
              <button type="submit" className="btn btn-primary" disabled={busy}>Konfirmasi Jual</button>
            </div>
          </form>
        </div>
      )}

      {slTarget && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="sl-modal-title">
          <form className="modal-card" onSubmit={submitSl}>
            <h2 id="sl-modal-title" style={{ margin: 0, fontSize: 16 }}>
              Geser Stop-Loss {slTarget.symbol} ({slTarget.market})
            </h2>
            <div className="field">
              <label htmlFor="sl-new-price">Harga Stop-Loss Baru</label>
              <input id="sl-new-price" className="input mono" type="number" step="any" required value={slPrice} onChange={(e) => setSlPrice(e.target.value)} />
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={() => setSlTarget(null)}>Batal</button>
              <button type="submit" className="btn btn-primary" disabled={busy}>Simpan SL</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
