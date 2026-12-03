// Edge Function `idx-relay`: relai GET ke situs resmi BEI saat IP runner GitHub diblokir.
// Hanya domain BEI di daftar putih, hanya https, wajib header `x-relay-secret` = IDX_RELAY_SECRET.
const ALLOWED = new Set(["www.idx.co.id", "idx.co.id", "www.idx.id", "idx.id"]);
const BROWSER = {
  "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
  "Accept": "application/json, text/plain, */*",
  "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
  "Referer": "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/",
};

export function allowedTarget(raw: string | null): URL | null {
  if (!raw) return null;
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return null;
  }
  if (u.protocol !== "https:" || u.username || u.password || u.port || !ALLOWED.has(u.hostname)) return null;
  return u;
}

export async function handleRelay(req: Request, secret: string, f: typeof fetch = fetch): Promise<Response> {
  if (!secret || req.headers.get("x-relay-secret") !== secret) return new Response("unauthorized", { status: 401 });
  if (req.method !== "GET") return new Response("method", { status: 405 });
  const target = allowedTarget(new URL(req.url).searchParams.get("url"));
  if (!target) return new Response("domain tidak diizinkan", { status: 400 });
  const r = await f(target.toString(), { headers: BROWSER, redirect: "manual" });
  const body = await r.arrayBuffer();
  return new Response(body, {
    status: r.status,
    headers: { "content-type": r.headers.get("content-type") ?? "application/octet-stream" },
  });
}

if (import.meta.main) {
  Deno.serve((req) => handleRelay(req, Deno.env.get("IDX_RELAY_SECRET") ?? ""));
}
