-- Tim AI Hedge: tabel riwayat hasil /cek untuk web pendamping (terpisah dari recommendations agar rapor murni).
-- RLS aktif tanpa policy publik: hanya service_role (Python & Edge Function web-api) yang memiliki akses.

create table if not exists public.check_history (
  id          uuid primary key default gen_random_uuid(),
  created_at  timestamptz not null default now(),
  market      text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol      text not null,
  tier        text not null,
  style       text not null check (style in ('harian', 'swing', 'investasi')),
  decision    text not null check (decision in ('Layak beli', 'Tunggu', 'Hindari')),
  conviction  int,
  available   boolean not null default true,
  quote_ccy   text not null default 'IDR',
  venues      text[] not null default '{}',
  basis       text[] not null default '{}',
  levels      jsonb,
  summary     jsonb not null default '{}'::jsonb,
  fund        jsonb,
  tokenomics  jsonb,
  whale       jsonb,
  bull        text,
  bear        text,
  thesis      text,
  sources     jsonb not null default '[]'::jsonb
);

create index if not exists check_history_created_idx on public.check_history (created_at desc);
create index if not exists check_history_asset_idx on public.check_history (market, symbol, created_at desc);

alter table public.check_history enable row level security;
