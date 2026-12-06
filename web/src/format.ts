// Format angka, tanggal, dan rasio standar Bahasa Indonesia (`Rp9.500`, `1:2,4`, `+12,4%`).

const idrFormatter = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 0 });
const idrCompactFormatter = new Intl.NumberFormat("id-ID", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const usdFormatter = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function fmtIdr(value: number | null | undefined, compact = false): string {
  if (value == null || !Number.isFinite(value)) return "-";
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  return `${sign}Rp${(compact ? idrCompactFormatter : idrFormatter).format(abs)}`;
}

export function fmtPrice(value: number | null | undefined, ccy: "IDR" | "USD" | string = "IDR"): string {
  if (value == null || !Number.isFinite(value)) return "-";
  if (ccy === "USD") return `$${usdFormatter.format(value)}`;
  if (value >= 1000) return `Rp${idrFormatter.format(Math.round(value))}`;
  return `Rp${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(value)}`;
}

export function fmtSignedPct(pctValue: number | null | undefined, decimals = 1): string {
  if (pctValue == null || !Number.isFinite(pctValue)) return "-";
  const sign = pctValue > 0 ? "+" : pctValue < 0 ? "-" : "";
  const formatted = new Intl.NumberFormat("id-ID", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Math.abs(pctValue));
  return `${sign}${formatted}%`;
}

export function fmtNum(value: number | null | undefined, decimals = 1): string {
  if (value == null || !Number.isFinite(value)) return "-";
  return new Intl.NumberFormat("id-ID", {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function fmtRr(rr: number | null | undefined): string {
  if (rr == null || !Number.isFinite(rr)) return "-";
  return `1:${new Intl.NumberFormat("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(rr)}`;
}

export function fmtQty(qty: number, market: "IDX" | "US" | "CRYPTO"): string {
  if (!Number.isFinite(qty)) return "-";
  if (market === "IDX") {
    const lots = Math.round(qty / 100);
    return `${idrFormatter.format(lots)} lot (${idrFormatter.format(qty)} lbr)`;
  }
  return `${fmtNum(qty, market === "CRYPTO" ? 4 : 2)} unit`;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("id-ID", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Jakarta",
  }).format(d) + " WIB";
}

export function fmtDateShort(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("id-ID", { day: "2-digit", month: "short", year: "numeric" }).format(d);
}
