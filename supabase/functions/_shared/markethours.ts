// Jam bursa. IDX: Senin–Jumat 09.00–16.15 WIB. US: Senin–Jumat 09.30–16.00 New York (DST otomatis).
// Hari libur bursa tidak dihitung (bar kosong saat libur aman: tidak ada perubahan status).

export type Market = "IDX" | "US" | "CRYPTO";

function parts(now: Date, timeZone: string) {
  const f = new Intl.DateTimeFormat("en-US", {
    timeZone, weekday: "short", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit",
    minute: "2-digit", hourCycle: "h23",
  });
  const p = Object.fromEntries(f.formatToParts(now).map((x) => [x.type, x.value]));
  return {
    weekday: p.weekday as string,
    date: `${p.year}-${p.month}-${p.day}`,
    minutes: Number(p.hour) * 60 + Number(p.minute),
  };
}

const WEEKEND = new Set(["Sat", "Sun"]);

export function isOpen(market: Market, now: Date): boolean {
  if (market === "CRYPTO") return true;
  const tz = market === "IDX" ? "Asia/Jakarta" : "America/New_York";
  const p = parts(now, tz);
  if (WEEKEND.has(p.weekday)) return false;
  const [open, close] = market === "IDX" ? [9 * 60, 16 * 60 + 15] : [9 * 60 + 30, 16 * 60];
  return p.minutes >= open && p.minutes < close;
}

export function wibDate(now: Date): string {
  return parts(now, "Asia/Jakarta").date;
}

export function wibHour(now: Date): number {
  return Math.floor(parts(now, "Asia/Jakarta").minutes / 60);
}

/** Awal hari (00.00 WIB) dari tanggal WIB `now`, dalam UTC. */
export function wibMidnight(now: Date): Date {
  return new Date(`${wibDate(now)}T00:00:00+07:00`);
}
