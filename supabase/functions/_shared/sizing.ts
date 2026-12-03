// Porsi modal. Aturan IDENTIK dengan hedge/risk/sizing.py (dijaga fixture tests/fixtures/sizing_cases.json).

export type Market = "IDX" | "US" | "CRYPTO";
export type Tier = "L1" | "L2" | "L3" | "MAJOR" | "ALT" | "MICIN";

export const RISK_PCT: Record<Tier, number> = { L1: 0.02, MAJOR: 0.02, L2: 0.015, ALT: 0.015, L3: 0.01, MICIN: 0.005 };
export const FULL_CONVICTION = 7;
export const MAX_POSITION_VALUE = 0.2;
export const MICIN_MAX_EXPOSURE = 0.1;

export interface Sizing {
  risk_pct: number;
  units: number;
  lots: number | null;
  value: number;
  flag: string | null;
}

/** `entry` = entry_mid (atau harga isi untuk posisi simulasi). Level dalam quote_ccy, modal & nilai dalam IDR. */
export function sizePosition(
  capitalIdr: number, market: Market, tier: Tier, conviction: number, entry: number, sl: number, fxToIdr = 1,
): Sizing {
  const risk_pct = RISK_PCT[tier] * (conviction >= FULL_CONVICTION ? 1 : 0.5);
  const perUnitRisk = (entry - sl) * fxToIdr;
  if (perUnitRisk <= 0) throw new Error("entry harus di atas sl");
  let units = (capitalIdr * risk_pct) / perUnitRisk;
  let flag: string | null = null;
  const cap = MAX_POSITION_VALUE * capitalIdr;
  if (units * entry * fxToIdr > cap + 1e-9) {
    units = cap / (entry * fxToIdr);
    flag = "batas_posisi";
  }
  let lots: number | null = null;
  if (market === "IDX") {
    lots = Math.floor(units / 100 + 1e-9);
    if (lots === 0) flag = "lot_melebihi_risiko";
    units = lots * 100;
  }
  return { risk_pct, units, lots, value: units * entry * fxToIdr, flag };
}

export function applyMicinCap(sizings: Sizing[], tiers: Tier[], capital: number, existingMicinValue: number): Sizing[] {
  let room = MICIN_MAX_EXPOSURE * capital - existingMicinValue;
  return sizings.map((s, i) => {
    if (tiers[i] !== "MICIN") return s;
    if (room <= 1e-9) return { ...s, units: 0, value: 0, lots: s.lots === null ? null : 0, flag: "batas_micin" };
    let out = s;
    if (s.value > room) out = { ...s, units: s.units * (room / s.value), value: room, flag: "dipangkas_batas_micin" };
    room -= out.value;
    return out;
  });
}
