// Mesin siklus rekomendasi/posisi (fungsi murni).
// menunggu → aktif → (tp1 → tp2 | trailing) | sl | kedaluwarsa; menunggu → tidak_terisi.
// Dalam satu bar: SL dicek dulu, baru TP (konservatif). Gap melewati SL keluar di open.

export type Status =
  | "menunggu"
  | "aktif"
  | "tp1"
  | "tp2"
  | "trailing"
  | "sl"
  | "kedaluwarsa"
  | "tidak_terisi";

export type EventKind = "aktif" | "tp1" | "tp2" | "trailing" | "sl" | "kedaluwarsa" | "tidak_terisi";

export interface Bar {
  open: number;
  high: number;
  low: number;
  close: number;
  last_t?: number; // ms, awal candle terakhir yang tercakup
}

export interface RecState {
  status: Status;
  entry_low: number;
  entry_high: number;
  sl: number;
  tp1: number;
  tp2: number;
  atr: number;
  trail_mult: number;
  high_since: number;
  stop_current: number;
  expires_at: string;
  entry_price: number | null;
  fill_price?: number | null;
  filled_at?: string | null;
  last_price?: number | null;
  force_exit_reason?: string | null; // mis. "delist": ditutup di harga terakhir tanpa menunggu batas waktu
}

export interface LifeEvent {
  kind: EventKind;
  price: number;
}

export const OPEN_STATUSES: Status[] = ["menunggu", "aktif", "tp1"];

export function isOpen(status: Status): boolean {
  return OPEN_STATUSES.includes(status);
}

export function step(rec: RecState, bar: Bar | null, now: Date): { rec: RecState; events: LifeEvent[] } {
  const r: RecState = { ...rec };
  const events: LifeEvent[] = [];
  if (!isOpen(r.status)) return { rec: r, events };

  // Kedaluwarsa (atau tutup paksa, mis. delist) diproses lebih dulu, sebelum TP/SL dari bar sesudahnya.
  if (r.force_exit_reason || now.getTime() >= new Date(r.expires_at).getTime()) {
    const price = bar?.close ?? r.last_price ?? r.entry_price ?? r.entry_high;
    const kind: EventKind = r.status === "menunggu" ? "tidak_terisi" : "kedaluwarsa";
    r.status = kind;
    events.push({ kind, price });
    return { rec: r, events };
  }
  if (!bar) return { rec: r, events };

  let justFilled = false;
  if (r.status === "menunggu") {
    if (bar.low > r.entry_high) return { rec: r, events };
    const fill = Math.min(r.entry_high, bar.open);
    r.status = "aktif";
    r.entry_price = fill;
    r.fill_price = fill;
    r.filled_at = now.toISOString();
    r.high_since = fill;
    events.push({ kind: "aktif", price: fill });
    justFilled = true;
  }

  // SL / trailing stop dulu.
  if (bar.low <= r.stop_current) {
    const kind: EventKind = r.status === "tp1" ? "trailing" : "sl";
    // Bar pengisian: keluar tidak mungkin di atas harga isi (gap di bawah SL → keluar di open).
    const price = justFilled ? Math.min(r.stop_current, r.entry_price ?? r.stop_current) : Math.min(r.stop_current, bar.open);
    r.status = kind;
    events.push({ kind, price });
    return { rec: r, events };
  }
  if (justFilled) {
    // Urutan di dalam bar tidak diketahui: TP tidak dihitung pada bar pengisian.
    return { rec: r, events };
  }

  let tp1ThisBar = false;
  if (r.status === "aktif" && bar.high >= r.tp1) {
    tp1ThisBar = true;
    r.status = "tp1";
    events.push({ kind: "tp1", price: r.tp1 });
    r.stop_current = Math.max(r.stop_current, r.entry_price ?? r.stop_current);
  }
  if (r.status === "tp1" && bar.high >= r.tp2) {
    r.status = "tp2";
    events.push({ kind: "tp2", price: r.tp2 });
    return { rec: r, events };
  }

  r.high_since = Math.max(r.high_since, bar.high);
  // Trailing mulai bar berikutnya setelah TP1 (urutan di dalam bar TP1 tidak diketahui).
  if (r.status === "tp1" && !tp1ThisBar) {
    r.stop_current = Math.max(r.stop_current, r.high_since - r.trail_mult * r.atr);
  }
  return { rec: r, events };
}
