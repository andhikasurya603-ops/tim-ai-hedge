// Cloudflare Worker gratis (tanpa kartu) sebagai relai kedua ke situs resmi BEI.
// Pasang: dashboard Cloudflare → Workers & Pages → Create Worker → tempel file ini → Deploy.
// Settings → Variables → tambah secret IDX_RELAY_SECRET (sama dengan di GitHub/Supabase).
// Aturannya sama dengan supabase/functions/idx-relay: hanya domain BEI, hanya https, wajib header rahasia.
const ALLOWED = new Set(["www.idx.co.id", "idx.co.id", "www.idx.id", "idx.id"]);
const BROWSER = {
  "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
  "Accept": "application/json, text/plain, */*",
  "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
  "Referer": "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/",
};

function allowedTarget(raw) {
  if (!raw) return null;
  let u;
  try { u = new URL(raw); } catch { return null; }
  if (u.protocol !== "https:" || u.username || u.password || u.port || !ALLOWED.has(u.hostname)) return null;
  return u;
}

export default {
  async fetch(req, env) {
    const secret = env.IDX_RELAY_SECRET || "";
    if (!secret || req.headers.get("x-relay-secret") !== secret) return new Response("unauthorized", { status: 401 });
    if (req.method !== "GET") return new Response("method", { status: 405 });
    const target = allowedTarget(new URL(req.url).searchParams.get("url"));
    if (!target) return new Response("domain tidak diizinkan", { status: 400 });
    const r = await fetch(target.toString(), { headers: BROWSER, redirect: "manual" });
    return new Response(await r.arrayBuffer(), {
      status: r.status,
      headers: { "content-type": r.headers.get("content-type") || "application/octet-stream" },
    });
  },
};
