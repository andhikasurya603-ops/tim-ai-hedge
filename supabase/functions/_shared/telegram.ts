// Kirim pesan Telegram + format angka Indonesia.

export function esc(s: unknown): string {
  return String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

export function fmtNum(x: number, decimals = 0): string {
  const s = Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  return (x < 0 ? "-" : "") + s.replaceAll(",", "_").replaceAll(".", ",").replaceAll("_", ".");
}

function trim(s: string): string {
  return s.includes(",") ? s.replace(/0+$/, "").replace(/,$/, "") : s;
}

export function fmtPrice(x: number, ccy: string): string {
  if (ccy === "USD") return `US$${fmtNum(x, Math.abs(x) >= 1 ? 2 : 4)}`;
  if (Math.abs(x) >= 1000) return `Rp${fmtNum(x, 0)}`;
  if (Math.abs(x) >= 1) return `Rp${trim(fmtNum(x, 2))}`;
  if (x === 0) return "Rp0";
  const decimals = Math.max(2, -Math.floor(Math.log10(Math.abs(x))) + 3);
  return `Rp${trim(fmtNum(x, decimals))}`;
}

export function fmtIdr(x: number): string {
  return `Rp${fmtNum(Math.round(x), 0)}`;
}

export function splitMessage(text: string, limit = 4096): string[] {
  const parts: string[] = [];
  let cur: string | null = null;
  for (let line of text.split("\n")) {
    while (line.length > limit) {
      if (cur !== null) {
        parts.push(cur);
        cur = null;
      }
      parts.push(line.slice(0, limit));
      line = line.slice(limit);
    }
    if (cur === null) cur = line;
    else if (cur.length + 1 + line.length <= limit) cur += "\n" + line;
    else {
      parts.push(cur);
      cur = line;
    }
  }
  if (cur !== null) parts.push(cur);
  return parts;
}

export async function sendTelegram(text: string, chatId?: string, extra: Record<string, unknown> = {}): Promise<void> {
  const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
  const chat = chatId ?? Deno.env.get("TELEGRAM_CHAT_ID");
  if (!token || !chat) throw new Error("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID belum di-set");
  for (const chunk of splitMessage(text)) {
    for (let attempt = 0; ; attempt++) {
      const r = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chat, text: chunk, parse_mode: "HTML", disable_web_page_preview: true, ...extra }),
      });
      if (r.status === 429 && attempt < 2) {
        // deno-lint-ignore no-explicit-any
        const j: any = await r.json().catch(() => ({}));
        const wait = Math.min(Number(j?.parameters?.retry_after ?? 1), 10);
        await new Promise((res) => setTimeout(res, wait * 1000));
        continue;
      }
      if (!r.ok) {
        await r.body?.cancel();
        throw new Error(`Telegram sendMessage gagal: HTTP ${r.status}`);
      }
      await r.body?.cancel();
      break;
    }
  }
}
