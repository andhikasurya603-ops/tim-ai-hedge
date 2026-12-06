import { fmtDateShort, fmtIdr, fmtNum, fmtQty, fmtSignedPct } from "./format";
import type { Recommendation } from "./types";

export const OPEN_REC_STATUSES = new Set(["menunggu", "pending", "aktif", "tp1"]);

export function isOpenRec(rec: Recommendation): boolean {
  return OPEN_REC_STATUSES.has((rec.status ?? "").toLowerCase());
}

export function horizonMeta(style?: string | null): {
  key: "harian" | "swing" | "investasi";
  label: string;
  shortLabel: string;
  detail: string;
  badgeClass: string;
} {
  const s = (style ?? "swing").toLowerCase();
  if (s === "harian") {
    return {
      key: "harian",
      label: "Harian (Hari Ini)",
      shortLabel: "Harian · Hari Ini",
      detail: "Setup intraday / 1 sesi perdagangan (24 jam untuk crypto).",
      badgeClass: "badge-warn",
    };
  }
  if (s === "investasi") {
    return {
      key: "investasi",
      label: "Investasi (Bulan–Tahun)",
      shortLabel: "Investasi · Bln–Thn",
      detail: "Setup jangka panjang berdasar fundamental; evaluasi ulang per 90 hari.",
      badgeClass: "badge-up",
    };
  }
  return {
    key: "swing",
    label: "Swing (Maks 3 Minggu)",
    shortLabel: "Swing · ≤3 Minggu",
    detail: "Setup multi-hari hingga maksimal 3 minggu (15 hari bursa / 21 hari crypto).",
    badgeClass: "badge-accent",
  };
}

export function outcomeMeta(rec: Recommendation): {
  label: string;
  badgeClass: string;
  reason: string;
  bucket: "profit" | "rugi" | "kedaluwarsa" | "tidak_terisi" | "aktif";
} {
  const st = (rec.status ?? "").toLowerCase();
  if (st === "tp2") {
    return { label: "TP2 TERCAPAI", badgeClass: "badge-up", reason: "Target profit maksimal (TP2) tercapai.", bucket: "profit" };
  }
  if (st === "trailing") {
    return { label: "TRAILING PROFIT", badgeClass: "badge-up", reason: "Trailing stop mengamankan profit setelah harga berbalik dari puncak.", bucket: "profit" };
  }
  if (st === "sl") {
    return { label: "KENA SL", badgeClass: "badge-down", reason: "Batas risiko (Stop-Loss) tersentuh.", bucket: "rugi" };
  }
  if (st === "kedaluwarsa") {
    const why = rec.force_exit_reason === "delist"
      ? "Koin delist dari seluruh aplikasi terhubung."
      : "Tenggat waktu horizon berakhir saat posisi masih terbuka.";
    return { label: "KEDALUWARSA", badgeClass: "badge-warn", reason: why, bucket: "kedaluwarsa" };
  }
  if (st === "tidak_terisi") {
    const why = rec.force_exit_reason === "delist"
      ? "Dibatalkan karena koin delist sebelum tersentuh."
      : "Harga tidak menyentuh zona masuk sampai batas waktu berakhir.";
    return { label: "TIDAK TERISI", badgeClass: "", reason: why, bucket: "tidak_terisi" };
  }
  if (st === "tp1") {
    return { label: "TP1 (SEBAGIAN)", badgeClass: "badge-up", reason: "Target profit pertama tercapai; sisa posisi diamankan trailing SL.", bucket: "aktif" };
  }
  if (st === "aktif") {
    return { label: "AKTIF", badgeClass: "badge-up", reason: "Harga sudah menyentuh zona masuk dan sedang diawasi SL/TP.", bucket: "aktif" };
  }
  return { label: "MENUNGGU ZONA", badgeClass: "badge-warn", reason: "Menunggu harga masuk ke zona beli.", bucket: "aktif" };
}

export function zonePosition(rec: Recommendation): { label: string; color: string } {
  const last = rec.last_price;
  if (last == null || !Number.isFinite(last)) return { label: "Harga belum tersedia", color: "var(--text-muted)" };
  if (last >= rec.entry_low && last <= rec.entry_high) {
    return { label: "Di dalam zona beli", color: "var(--up)" };
  }
  if (last > rec.entry_high) {
    const diffPct = ((last - rec.entry_high) / rec.entry_high) * 100;
    return { label: `Di atas zona (${fmtSignedPct(diffPct, 1)})`, color: diffPct > 3 ? "var(--warn)" : "var(--text-secondary)" };
  }
  const diffPct = ((last - rec.entry_low) / rec.entry_low) * 100;
  return { label: `Di bawah zona (${fmtSignedPct(diffPct, 1)})`, color: "var(--warn)" };
}

export function expiryLabel(rec: Recommendation, nowMs = Date.now()): string {
  if (!rec.expires_at) {
    return rec.style === "harian" ? "Akhir sesi hari ini" : rec.style === "investasi" ? "Evaluasi 90 hari" : "Maks 3 minggu";
  }
  const expMs = new Date(rec.expires_at).getTime();
  if (Number.isNaN(expMs)) return "-";
  const diffMs = expMs - nowMs;
  const dateTxt = fmtDateShort(rec.expires_at);
  if (diffMs <= 0) return `Lewat tenggat (${dateTxt})`;
  const hours = Math.round(diffMs / 3600_000);
  if (hours < 24) return `s/d ${dateTxt} (${hours} jam lagi)`;
  const days = Math.ceil(diffMs / 86400_000);
  const prefix = rec.style === "investasi" ? "Evaluasi" : "Tenggat";
  return `${prefix} ${dateTxt} (${days} hari lagi)`;
}

export function recOutcomeMetrics(rec: Recommendation): {
  filled: boolean;
  entryRef: number | null;
  exitRef: number | null;
  pct: number | null;
  estR: number | null;
} {
  const st = (rec.status ?? "").toLowerCase();
  if (st === "tidak_terisi") {
    return { filled: false, entryRef: null, exitRef: rec.last_price, pct: null, estR: null };
  }
  const entryRef = rec.fill_price ?? (rec.entry_low + rec.entry_high) / 2;
  const exitRef = rec.last_price ?? (st === "tp2" ? rec.tp2 : st === "sl" ? rec.sl : null);
  if (entryRef <= 0 || exitRef == null || !Number.isFinite(exitRef)) {
    return { filled: Boolean(rec.filled_at || rec.fill_price), entryRef, exitRef, pct: null, estR: null };
  }
  const pct = ((exitRef - entryRef) / entryRef) * 100;
  const riskPerUnit = entryRef - rec.sl;
  const estR = riskPerUnit > 0 ? (exitRef - entryRef) / riskPerUnit : null;
  return { filled: true, entryRef, exitRef, pct, estR };
}

export function estimatePositionSizing(
  rec: Recommendation,
  capitalIdr: number,
  usdIdr: number,
): { qtyText: string; valueIdr: number; riskIdr: number; riskPct: number } | null {
  if (!capitalIdr || capitalIdr <= 0) return null;
  const entryMid = (rec.entry_low + rec.entry_high) / 2;
  const stop = rec.stop_current || rec.sl;
  const perUnitRisk = entryMid - stop;
  if (entryMid <= 0 || perUnitRisk <= 0) return null;
  const fx = rec.quote_ccy === "USD" ? (rec.fx_at_entry > 1 ? rec.fx_at_entry : usdIdr || 16200) : 1;
  const riskPct = rec.risk_pct && rec.risk_pct > 0 ? rec.risk_pct : 0.015;
  const targetRiskIdr = capitalIdr * riskPct;
  let units = targetRiskIdr / (perUnitRisk * fx);
  if (rec.market === "IDX") {
    const lots = Math.max(1, Math.floor(units / 100));
    units = lots * 100;
  }
  const valueIdr = units * entryMid * fx;
  const riskIdr = units * perUnitRisk * fx;
  return {
    qtyText: fmtQty(units, rec.market),
    valueIdr,
    riskIdr,
    riskPct: (riskIdr / capitalIdr) * 100,
  };
}

export function describeSizingBrief(rec: Recommendation, capitalIdr: number, usdIdr: number): string | null {
  const s = estimatePositionSizing(rec, capitalIdr, usdIdr);
  if (!s) return null;
  return `${s.qtyText} ≈ ${fmtIdr(s.valueIdr)} (risiko ${fmtIdr(s.riskIdr)} / ${fmtNum(s.riskPct, 1)}%)`;
}
