// Cloudflare Worker gratis (tanpa kartu) sebagai relai kedua (BEI, Tokocrypto, Indodax, Binance market data).
// Pasang: dashboard Cloudflare → Workers & Pages → Create Worker → tempel file ini → Deploy.
// Settings → Variables → tambah secret IDX_RELAY_SECRET (sama dengan di GitHub/Supabase).
// Aturannya sama dengan supabase/functions/idx-relay: hanya host di REFERER, hanya https, wajib header rahasia.
const IDX_REFERER = "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/";
const TOKO_REFERER = "https://www.tokocrypto.com/id/markets";
const REFERER = {
  "www.idx.co.id": IDX_REFERER,
  "idx.co.id": IDX_REFERER,
  "www.idx.id": IDX_REFERER,
  "idx.id": IDX_REFERER,
  "www.tokocrypto.com": TOKO_REFERER,
  "cloudme-toko.2meta.app": TOKO_REFERER,
  "indodax.com": "https://indodax.com/market/BTCIDR",
  "data-api.binance.vision": "https://www.binance.com/",
};
const BROWSER = {
  "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
  "Accept": "application/json, text/plain, */*",
  "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
};

function allowedTarget(raw) {
  if (!raw) return null;
  let u;
  try { u = new URL(raw); } catch { return null; }
  if (u.protocol !== "https:" || u.username || u.password || u.port || !Object.hasOwn(REFERER, u.hostname)) return null;
  return u;
}

export default {
  async fetch(req, env) {
    const secret = env.IDX_RELAY_SECRET || "";
    if (!secret || req.headers.get("x-relay-secret") !== secret) return new Response("unauthorized", { status: 401 });
    if (req.method !== "GET") return new Response("method", { status: 405 });
    const target = allowedTarget(new URL(req.url).searchParams.get("url"));
    if (!target) return new Response("domain tidak diizinkan", { status: 400 });
    const r = await fetch(target.toString(), { headers: { ...BROWSER, Referer: REFERER[target.hostname] }, redirect: "manual" });
    return new Response(await r.arrayBuffer(), {
      status: r.status,
      headers: { "content-type": r.headers.get("content-type") || "application/octet-stream" },
    });
  },
};
