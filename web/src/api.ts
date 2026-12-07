import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { buildPreviewCandles, createPreviewDashboard } from "./previewData";
import type { ActionResult, CandleSeriesResponse, CustomScreenerDef, DashboardPayload, Market, Position } from "./types";

const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.trim() ?? "";
const SUPABASE_ANON_KEY = (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined)?.trim() ?? "";
const EXPLICIT_API_URL = (import.meta.env.VITE_WEB_API_URL as string | undefined)?.trim() ?? "";

export const HAS_SUPABASE_CONFIG = Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);

export const supabase: SupabaseClient | null = HAS_SUPABASE_CONFIG
  ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
  : null;

function resolveApiBase(): string {
  if (EXPLICIT_API_URL) return EXPLICIT_API_URL.replace(/\/+$/, "");
  if (SUPABASE_URL) return `${SUPABASE_URL.replace(/\/+$/, "")}/functions/v1/web-api`;
  return "";
}

export async function getActiveSession(): Promise<Session | null> {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session ?? null;
}

export async function signInWithEmail(email: string, password: string): Promise<{ error: string | null }> {
  if (!supabase) return { error: "Konfigurasi VITE_SUPABASE_URL belum diisi." };
  const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
  return { error: error ? error.message : null };
}

export async function signOut(): Promise<void> {
  if (!supabase) return;
  await supabase.auth.signOut();
}

export async function fetchDashboard(token?: string): Promise<DashboardPayload> {
  const base = resolveApiBase();
  if (!base || !token) return createPreviewDashboard();
  const res = await fetch(`${base}/dashboard`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    const msg = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
    throw new Error(msg.error ?? `Gagal memuat dashboard (HTTP ${res.status})`);
  }
  return (await res.json()) as DashboardPayload;
}

export async function fetchCandles(
  symbol: string,
  market: Market,
  range = "6mo",
  interval = "1d",
  token?: string,
): Promise<CandleSeriesResponse> {
  const qs = new URLSearchParams({ symbol, market, range, interval });
  const base = resolveApiBase();
  if (base && token) {
    const res = await fetch(`${base}/candles?${qs.toString()}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      const msg = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
      throw new Error(msg.error ?? `Gagal memuat grafik ${symbol}`);
    }
    const payload = (await res.json()) as CandleSeriesResponse;
    return { ...payload, live: true, source: payload.source ?? "Supabase Live" };
  }

  // Pada Vercel (Mode Pratinjau tanpa login), hubungkan grafik langsung ke Vercel Function /api/candles (harga saham/crypto asli)
  try {
    const res = await fetch(`/api/candles?${qs.toString()}`);
    if (res.ok) {
      const ct = res.headers.get("content-type") ?? "";
      if (ct.includes("application/json")) {
        const payload = (await res.json()) as CandleSeriesResponse;
        if (payload.candles?.length) return { ...payload, live: true };
      }
    }
  } catch {
    // Fallback ke simulasi contoh bila dijalankan murni via vite preview lokal tanpa endpoint /api/candles
  }
  return buildPreviewCandles(symbol, market, range, interval);
}

export type WebActionPayload =
  | { type: "pantau_add"; symbol: string; market: Market }
  | { type: "pantau_remove"; symbol: string; market: Market }
  | { type: "beli"; symbol: string; market: Market; price: number; qty: number; lots?: boolean; sl?: number | null; tp1?: number | null; tp2?: number | null }
  | { type: "jual"; symbol: string; market: Market; price: number; qty?: number | null; lots?: boolean }
  | { type: "sl"; symbol: string; market: Market; price: number }
  | { type: "batal"; id?: string; symbol?: string; market?: Market }
  | { type: "decide_proposal"; id: string; ok: boolean }
  | { type: "promote_rec"; origin: "cek" | "screen"; symbol: string; market: Market }
  | { type: "trigger_cek" | "trigger_screen"; symbol: string; market: Market }
  | { type: "trigger_hunter" }
  | { type: "save_custom_screeners"; screeners: CustomScreenerDef[] };

export async function sendLiveAction(payload: WebActionPayload, token: string): Promise<ActionResult> {
  const base = resolveApiBase();
  if (!base) throw new Error("Endpoint web-api belum dikonfigurasi.");
  const res = await fetch(`${base}/action`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error ?? `Aksi gagal (HTTP ${res.status})`);
  return { ok: true, message: data.message ?? "Tersimpan.", warnings: data.warnings };
}

// Mutasi stateful khusus Mode Pratinjau agar pengguna dapat mencoba beli/jual/SL/batal/pantau/proposal secara instan.
export function applyPreviewAction(
  prev: DashboardPayload,
  payload: WebActionPayload,
): { next: DashboardPayload; result: ActionResult } {
  const next: DashboardPayload = structuredClone(prev);
  const curWatch = [...(next.settings.watchlist ?? [])] as [Market, string][];

  if (payload.type === "pantau_add") {
    const sym = payload.symbol.trim().toUpperCase().replace(/\.JK$/i, "");
    if (!curWatch.some(([m, s]) => m === payload.market && s === sym)) {
      curWatch.push([payload.market, sym]);
    }
    next.settings.watchlist = curWatch;
    return { next, result: { ok: true, message: `${sym} (${payload.market}) masuk daftar pantauan pratinjau.` } };
  }

  if (payload.type === "pantau_remove") {
    const sym = payload.symbol.trim().toUpperCase();
    next.settings.watchlist = curWatch.filter(([m, s]) => !(m === payload.market && s === sym));
    return { next, result: { ok: true, message: `${sym} (${payload.market}) dihapus dari pantauan.` } };
  }

  if (payload.type === "beli") {
    const sym = payload.symbol.trim().toUpperCase().replace(/\.JK$/i, "");
    const qty = payload.lots ? Math.round(payload.qty) * 100 : payload.qty;
    const rec = next.recommendations.find((r) => r.symbol === sym && r.market === payload.market);
    const fx = payload.market === "US" ? next.usd_idr : 1;
    const pos: Position = {
      id: `pos-preview-${Date.now()}`,
      source: "user",
      rec_id: rec?.id ?? null,
      symbol: sym,
      market: payload.market,
      tier: rec?.tier ?? (payload.market === "CRYPTO" ? "MAJOR" : "L2"),
      qty,
      qty_open: qty,
      entry_price: payload.price,
      quote_ccy: payload.market === "US" ? "USD" : "IDR",
      fx_at_entry: fx,
      status: "aktif",
      stop_current: payload.sl ?? rec?.sl ?? null,
      tp1_target: payload.tp1 ?? rec?.tp1 ?? null,
      tp2_target: payload.tp2 ?? rec?.tp2 ?? null,
      last_price: payload.price,
      realized_pnl: 0,
      opened_at: new Date().toISOString(),
    };
    next.positions.unshift(pos);
    recalcPreviewSummary(next);
    return { next, result: { ok: true, message: `Posisi beli ${sym} (${payload.market}) dicatat di pratinjau.` } };
  }

  if (payload.type === "jual") {
    const sym = payload.symbol.trim().toUpperCase();
    const open = next.positions
      .filter((p) => p.status !== "ditutup" && p.symbol === sym && p.market === payload.market)
      .sort((a, b) => a.opened_at.localeCompare(b.opened_at));
    if (!open.length) return { next, result: { ok: false, message: `Tidak ada posisi terbuka ${sym}.` } };
    const totalOpen = open.reduce((a, p) => a + p.qty_open, 0);
    let rem = payload.qty == null ? totalOpen : payload.lots ? Math.round(payload.qty) * 100 : payload.qty;
    rem = Math.min(rem, totalOpen);
    for (const p of open) {
      if (rem <= 1e-12) break;
      const take = Math.min(rem, p.qty_open);
      const piece = take * (payload.price - p.entry_price) * (p.fx_at_entry || 1);
      p.qty_open -= take;
      p.realized_pnl += piece;
      p.last_price = payload.price;
      p.exit_price = payload.price;
      if (p.qty_open <= 1e-12) {
        p.status = "ditutup";
        p.closed_at = new Date().toISOString();
      }
      rem -= take;
    }
    recalcPreviewSummary(next);
    return { next, result: { ok: true, message: `Penjualan ${sym} (${payload.market}) tercatat.` } };
  }

  if (payload.type === "sl") {
    const sym = payload.symbol.trim().toUpperCase();
    for (const p of next.positions) {
      if (p.status !== "ditutup" && p.symbol === sym && p.market === payload.market) {
        p.stop_current = payload.price;
      }
    }
    recalcPreviewSummary(next);
    return { next, result: { ok: true, message: `Stop-loss ${sym} digeser ke ${payload.price}.` } };
  }

  if (payload.type === "batal") {
    if (payload.id) {
      next.positions = next.positions.filter((p) => p.id !== payload.id);
    } else if (payload.symbol) {
      const sym = payload.symbol.trim().toUpperCase();
      const idx = next.positions.findIndex((p) => p.status !== "ditutup" && p.symbol === sym && p.market === payload.market);
      if (idx >= 0) next.positions.splice(idx, 1);
    }
    recalcPreviewSummary(next);
    return { next, result: { ok: true, message: "Posisi dibatalkan dan dihapus dari daftar." } };
  }

  if (payload.type === "decide_proposal") {
    const prop = next.rule_proposals.find((x) => x.id === payload.id);
    if (prop) prop.status = payload.ok ? "disetujui" : "ditolak";
    return { next, result: { ok: true, message: payload.ok ? "Usulan aturan disetujui (pratinjau)." : "Usulan aturan ditolak (pratinjau)." } };
  }

  if (payload.type === "promote_rec") {
    const sym = payload.symbol.trim().toUpperCase();
    const exists = next.recommendations.some((r) => r.symbol === sym && r.market === payload.market && ["menunggu", "pending", "aktif", "tp1"].includes(r.status));
    if (exists) {
      return { next, result: { ok: false, message: `${sym} (${payload.market}) sudah ada di rekomendasi aktif.` } };
    }
    const chk = next.check_history.find((c) => c.symbol === sym && c.market === payload.market);
    const cand = next.settings.screener_snapshot?.candidates.find((c) => c.symbol === sym && c.market === payload.market);
    const lv = chk?.levels ?? (chk?.entry_low && chk?.sl && chk?.tp1 && chk?.tp2 ? { entry_low: chk.entry_low, entry_high: chk.entry_high ?? chk.entry_low, sl: chk.sl, tp1: chk.tp1, tp2: chk.tp2, rr: chk.rr ?? 2 } : null) ?? cand?.levels;
    if (!lv) {
      return { next, result: { ok: false, message: `Data level ${sym} tidak ditemukan untuk dipromosikan.` } };
    }
    const style = chk?.style ?? cand?.style ?? "swing";
    const expDays = style === "investasi" ? 90 : style === "harian" ? 1 : 21;
    next.recommendations.unshift({
      id: `rec-${Date.now()}`,
      market: payload.market,
      symbol: sym,
      tier: chk?.tier ?? cand?.tier ?? "L2",
      style,
      origin: payload.origin,
      quote_ccy: payload.market === "US" ? "USD" : "IDR",
      fx_at_entry: payload.market === "US" ? next.usd_idr : 1,
      entry_low: lv.entry_low,
      entry_high: lv.entry_high,
      sl: lv.sl,
      tp1: lv.tp1,
      tp2: lv.tp2,
      rr: lv.rr,
      atr: lv.atr ?? 0,
      conviction: chk?.conviction ?? 7,
      status: "menunggu",
      status_at: new Date().toISOString(),
      stop_current: lv.sl,
      last_price: Number(cand?.metrics.close ?? lv.entry_high),
      risk_pct: 0.015,
      thesis: chk?.thesis ?? `Setup ${cand?.strategy ?? "swing"} dipromosikan dari /${payload.origin}.`,
      bull: chk?.bull ?? chk?.bull_case ?? null,
      bear: chk?.bear ?? chk?.bear_case ?? null,
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + expDays * 86400_000).toISOString(),
    });
    return { next, result: { ok: true, message: `${sym} (${payload.market}) dipromosikan ke Rekomendasi Aktif.` } };
  }

  if (payload.type === "save_custom_screeners") {
    next.settings.custom_screeners = payload.screeners;
    return { next, result: { ok: true, message: `${payload.screeners.length} screener kustom tersimpan di pratinjau.` } };
  }

  if (payload.type === "trigger_hunter") {
    return {
      next,
      result: {
        ok: true,
        message: "Simulasi pemicu IDX Hunter selesai. Sambungkan ke server live atau jalankan `python -m hedge.pipeline.hunter --loop --force` di komputermu.",
      },
    };
  }

  return {
    next,
    result: {
      ok: true,
      message: `Simulasi pemicu /${payload.type === "trigger_cek" ? "cek" : "screen"} ${payload.symbol} (${payload.market}) selesai. Sambungkan ke server live untuk eksekusi antrean nyata.`,
    },
  };
}

function recalcPreviewSummary(data: DashboardPayload) {
  const open = data.positions.filter((p) => p.status !== "ditutup");
  const closed = data.positions.filter((p) => p.status === "ditutup");
  let exposure = 0;
  let risk = 0;
  let unrealized = 0;
  let micin = 0;
  for (const p of open) {
    const fx = p.fx_at_entry || 1;
    exposure += p.qty_open * p.entry_price * fx;
    unrealized += p.qty_open * ((p.last_price ?? p.entry_price) - p.entry_price) * fx;
    if (p.stop_current != null) risk += Math.max(0, (p.entry_price - p.stop_current) * p.qty_open * fx);
    if (p.tier === "MICIN") micin += p.qty_open * p.entry_price * fx;
  }
  const cap = data.summary.capital_idr || 1;
  data.summary = {
    ...data.summary,
    open_count: open.length,
    closed_count: closed.length,
    open_exposure_idr: Math.round(exposure),
    open_risk_idr: Math.round(risk),
    open_risk_pct: risk / cap,
    micin_exposure_idr: Math.round(micin),
    unrealized_pnl_idr: Math.round(unrealized),
    realized_pnl_idr: Math.round(closed.reduce((a, p) => a + (p.realized_pnl || 0), 0)),
  };
}
