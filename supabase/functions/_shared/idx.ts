// Aturan Auto Rejection Bawah (ARB) BEI. Nilai dibaca dari settings.market_alert.arb supaya bisa
// diperbarui tanpa deploy ketika BEI mengubah aturan.

export type Board = "utama" | "pengembangan" | "akselerasi" | "pemantauan_khusus" | string;

export interface ArbRules {
  temp_pct?: number | null; // aturan sementara untuk harga > Rp10 (mis. 7%)
  temp_until?: string | null; // tanggal terakhir aturan sementara berlaku (WIB, YYYY-MM-DD)
  bands: [number | null, number][]; // [batas atas harga (null = tak terbatas), persen]
  acceleration_pct: number;
}

// SK Kep-00157/BEI/10-2026: ARB 7% (harga > Rp10) sampai 31 Desember 2026; setelah itu rentang normal.
export const DEFAULT_ARB: ArbRules = {
  temp_pct: 0.07,
  temp_until: "2026-12-31",
  bands: [[200, 0.35], [5000, 0.25], [null, 0.20]],
  acceleration_pct: 0.10,
};

function wibDate(at: Date): string {
  return new Date(at.getTime() + 7 * 3600_000).toISOString().slice(0, 10);
}

/** Harga terendah yang diizinkan hari ini (batas ARB) dari harga penutupan kemarin. */
export function arbLimit(prevClose: number, board: Board, rules: ArbRules = DEFAULT_ARB, at = new Date()): number {
  if (prevClose <= 10) return Math.max(prevClose - 1, 1); // Rp1–10: nominal Rp1
  if (board === "akselerasi" || board === "pemantauan_khusus") return prevClose * (1 - rules.acceleration_pct);
  if (rules.temp_pct != null && rules.temp_until && wibDate(at) <= rules.temp_until) {
    return prevClose * (1 - rules.temp_pct);
  }
  for (const [upper, pct] of rules.bands) {
    if (upper === null || prevClose <= upper) return prevClose * (1 - pct);
  }
  return prevClose * (1 - rules.bands[rules.bands.length - 1][1]);
}
