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

const TAG_RE = /<(\/?)(b|i|code|u|s|pre|a)(\s[^>]*)?>/gi;

function updateStack(stack: [string, string][], s: string): [string, string][] {
  const out = [...stack];
  for (const m of s.matchAll(TAG_RE)) {
    const closing = m[1] === "/";
    const name = m[2].toLowerCase();
    if (closing) {
      for (let i = out.length - 1; i >= 0; i--) {
        if (out[i][0] === name) {
          out.splice(i, 1);
          break;
        }
      }
    } else {
      out.push([name, m[0]]);
    }
  }
  return out;
}

const closeTags = (stack: [string, string][]) => [...stack].reverse().map(([n]) => `</${n}>`).join("");
const openTags = (stack: [string, string][]) => stack.map(([, raw]) => raw).join("");

function safeCut(s: string, maxLen: number): number {
  if (s.length <= maxLen) return s.length;
  let cut = maxLen;
  const lt = s.lastIndexOf("<", cut - 1);
  const gt = s.lastIndexOf(">", cut - 1);
  if (lt > gt && lt > 0) cut = lt;
  const amp = s.lastIndexOf("&", cut - 1);
  const semi = s.lastIndexOf(";", cut - 1);
  if (amp > semi && cut - amp < 12 && amp > 0) cut = amp;
  return cut > 0 ? cut : maxLen;
}

export function splitMessage(text: string, limit = 4096): string[] {
  const parts: string[] = [];
  let cur: string | null = null;
  let stack: [string, string][] = [];
  const flush = () => {
    if (cur === null) return;
    parts.push(stack.length ? cur + closeTags(stack) : cur);
    cur = null;
  };
  for (let line of text.split("\n")) {
    while (true) {
      const prefix: string = cur === null ? openTags(stack) : "";
      if (cur === null) {
        const cand: string = prefix + line;
        const candStack = updateStack(stack, line);
        if (cand.length + closeTags(candStack).length <= limit) {
          cur = cand;
          stack = candStack;
          break;
        }
        const budgetLen = Math.max(1, limit - prefix.length - closeTags(stack).length);
        let cut = safeCut(line, budgetLen);
        let piece = line.slice(0, cut);
        let newStack = updateStack(stack, piece);
        while (cut > 1 && prefix.length + piece.length + closeTags(newStack).length > limit) {
          cut = safeCut(line, cut - 1);
          piece = line.slice(0, cut);
          newStack = updateStack(stack, piece);
        }
        parts.push(prefix + piece + closeTags(newStack));
        stack = newStack;
        line = line.slice(cut);
        if (!line) break;
      } else {
        const candStack = updateStack(stack, line);
        if (cur.length + 1 + line.length + closeTags(candStack).length <= limit) {
          cur += "\n" + line;
          stack = candStack;
          break;
        }
        flush();
      }
    }
  }
  flush();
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
