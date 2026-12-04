// Pengurai perintah bot (format angka Indonesia).

export type MarketArg = "IDX" | "US" | "CRYPTO";

export type Command =
  | { cmd: "modal"; amount: number }
  | { cmd: "beli"; symbol: string; price: number; qty: number; lots: boolean; market: MarketArg | null }
  | { cmd: "jual"; symbol: string; price: number; qty: number | null; lots: boolean; market: MarketArg | null }
  | { cmd: "cek"; symbol: string; market: MarketArg | null }
  | { cmd: "tesis"; symbol: string; market: MarketArg | null }
  | { cmd: "tugas"; mode: TaskMode; symbol: string; market: MarketArg | null }
  | { cmd: "biaya" }
  | { cmd: "posisi" }
  | { cmd: "bantuan" };

/** Perintah ringan yang dijalankan workflow `cek` dengan input `mode`. */
export type TaskMode = "whale" | "berita" | "whitepaper" | "bandingkan";

export type ParseError = { error: string; usage: string };

export const USAGE: Record<string, string> = {
  modal: "/modal 10jt  (atau /modal 2,5 juta)",
  beli: "/beli BBCA 9.500 1lot  ·  /beli NVDA 120,5 0,25  ·  /beli PEPE 0,06 1000000 crypto",
  jual: "/jual BBCA 9.600  (semua)  ·  /jual BBCA 9.600 1lot",
  cek: "/cek BBCA  ·  /cek NVDA  ·  /cek SOL crypto",
  posisi: "/posisi",
  tesis: "/tesis BBCA  ·  /tesis SOL crypto",
  whale: "/whale BBCA  ·  /whale BTC crypto",
  berita: "/berita BBCA  ·  /berita NVDA",
  whitepaper: "/whitepaper SOL",
  bandingkan: "/bandingkan BBCA BBRI  ·  /bandingkan BTC ETH crypto",
  biaya: "/biaya",
};

export const HELP = [
  "Perintah:",
  `• ${USAGE.cek}: analisis lengkap satu aset`,
  `• ${USAGE.modal}: set modal untuk hitung porsi`,
  `• ${USAGE.beli}: catat pembelian nyata`,
  `• ${USAGE.jual}: catat penjualan`,
  `• ${USAGE.posisi}: daftar posisi terbuka`,
  `• ${USAGE.tesis}: tesis terbaru satu aset`,
  `• ${USAGE.whale}: jejak pemain besar + bacaan tim AI`,
  `• ${USAGE.berita}: berita, keterbukaan informasi, katalis + bacaan tim AI`,
  `• ${USAGE.whitepaper}: tokenomics & whitepaper crypto + kesimpulan tim AI`,
  `• ${USAGE.bandingkan}: dua aset berdampingan`,
  `• ${USAGE.biaya}: biaya DeepSeek bulan ini`,
].join("\n");

const MULT: [RegExp, number][] = [
  [/(miliar|milyar|m)$/, 1e9],
  [/(juta|jt)$/, 1e6],
  [/(ribu|rb|k)$/, 1e3],
];

export function parseNumber(input: string): number | null {
  let s = (input ?? "").toLowerCase().replace(/\s+/g, "").replace(/^rp/, "").replace(/^us\$/, "");
  if (!s) return null;
  let mult = 1;
  for (const [re, m] of MULT) {
    if (re.test(s)) {
      s = s.replace(re, "");
      mult = m;
      break;
    }
  }
  if (!/^[0-9.,]+$/.test(s)) return null;
  let norm: string;
  if (s.includes(".") && s.includes(",")) norm = s.replaceAll(".", "").replace(",", ".");
  else if (s.includes(",")) norm = s.replace(",", ".");
  else if (/^\d{1,3}(\.\d{3})+$/.test(s)) norm = s.replaceAll(".", "");
  else norm = s;
  if ((norm.match(/\./g) ?? []).length > 1) return null;
  const n = Number(norm);
  if (!Number.isFinite(n)) return null;
  return Math.round(n * mult * 1e9) / 1e9;
}

const MARKET_WORDS: Record<string, MarketArg> = {
  saham: "IDX", idx: "IDX", indo: "IDX", bei: "IDX",
  us: "US", amerika: "US", as: "US",
  crypto: "CRYPTO", kripto: "CRYPTO", koin: "CRYPTO",
};

function parseQty(tokens: string[]): { qty: number; lots: boolean } | null {
  if (!tokens.length) return null;
  const joined = tokens.join("").toLowerCase();
  const lots = /lot$/.test(joined);
  const n = parseNumber(joined.replace(/lot$/, ""));
  return n && n > 0 ? { qty: n, lots } : null;
}

export function parseCommand(text: string): Command | ParseError {
  const parts = (text ?? "").trim().split(/\s+/);
  const head = (parts[0] ?? "").toLowerCase().replace(/@\S+$/, "");
  let args = parts.slice(1);
  const err = (key: string, error: string): ParseError => ({ error, usage: USAGE[key] ?? HELP });

  // Hanya ambil kata pasar di ujung jika masih ada argumen minimal sebelum pasar (supaya `/cek AS` tidak memakan simbol AS).
  const minBeforeMarket: Record<string, number> = {
    "/cek": 1, "/tesis": 1, "/whale": 1, "/berita": 1, "/whitepaper": 1,
    "/bandingkan": 2, "/beli": 3, "/jual": 2,
  };
  let market: MarketArg | null = null;
  const needBefore = minBeforeMarket[head];
  if (needBefore !== undefined && args.length > needBefore && MARKET_WORDS[args[args.length - 1].toLowerCase()]) {
    market = MARKET_WORDS[args[args.length - 1].toLowerCase()];
    args = args.slice(0, -1);
  }

  switch (head) {
    case "/start":
    case "/help":
    case "/bantuan":
      return { cmd: "bantuan" };
    case "/posisi":
      return { cmd: "posisi" };
    case "/modal": {
      const amount = parseNumber(args.join(" "));
      if (!amount || amount <= 0) return err("modal", "Jumlah modal tidak terbaca.");
      return { cmd: "modal", amount };
    }
    case "/cek": {
      if (args.length !== 1) return err("cek", "Sebutkan satu simbol.");
      return { cmd: "cek", symbol: args[0].toUpperCase().replace(/\.JK$/, ""), market };
    }
    case "/tesis": {
      if (args.length !== 1) return err("tesis", "Sebutkan satu simbol.");
      return { cmd: "tesis", symbol: args[0].toUpperCase().replace(/\.JK$/, ""), market };
    }
    case "/biaya":
      return { cmd: "biaya" };
    case "/whale":
    case "/berita":
    case "/whitepaper": {
      const mode = head.slice(1) as TaskMode;
      if (args.length !== 1) return err(mode, "Sebutkan satu simbol.");
      if (mode === "whitepaper") market = "CRYPTO";
      return { cmd: "tugas", mode, symbol: args[0].toUpperCase().replace(/\.JK$/, ""), market };
    }
    case "/bandingkan": {
      const syms = args.map((a) => a.toUpperCase().replace(/\.JK$/, ""));
      if (syms.length !== 2 || syms[0] === syms[1]) return err("bandingkan", "Sebutkan dua simbol berbeda.");
      return { cmd: "tugas", mode: "bandingkan", symbol: syms.join(","), market };
    }
    case "/beli": {
      if (args.length < 3) return err("beli", "Format: simbol, harga, jumlah.");
      const price = parseNumber(args[1]);
      const q = parseQty(args.slice(2));
      if (!price || price <= 0 || !q) return err("beli", "Harga atau jumlah tidak terbaca.");
      if (q.lots && !Number.isInteger(q.qty)) return err("beli", "Jumlah lot saham Indo harus bilangan bulat.");
      return { cmd: "beli", symbol: args[0].toUpperCase(), price, qty: q.qty, lots: q.lots, market };
    }
    case "/jual": {
      if (args.length < 2) return err("jual", "Format: simbol, harga, [jumlah].");
      const price = parseNumber(args[1]);
      if (!price || price <= 0) return err("jual", "Harga tidak terbaca.");
      if (args.length === 2) return { cmd: "jual", symbol: args[0].toUpperCase(), price, qty: null, lots: false, market };
      const q = parseQty(args.slice(2));
      if (!q) return err("jual", "Jumlah tidak terbaca.");
      if (q.lots && !Number.isInteger(q.qty)) return err("jual", "Jumlah lot saham Indo harus bilangan bulat.");
      return { cmd: "jual", symbol: args[0].toUpperCase(), price, qty: q.qty, lots: q.lots, market };
    }
    default:
      return { error: "Perintah tidak dikenal.", usage: HELP };
  }
}
