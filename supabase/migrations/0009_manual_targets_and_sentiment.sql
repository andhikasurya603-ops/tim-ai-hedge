-- Migrasi 0009: target SL/TP manual pada positions + riwayat alert sentimen untuk rapor akurasi.

alter table public.positions
  add column if not exists tp1_target numeric,
  add column if not exists tp2_target numeric;

create table if not exists public.sentiment_alert_history (
  id uuid primary key default gen_random_uuid(),
  alerted_at timestamptz not null default now(),
  market text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol text not null,
  direction text not null check (direction in ('naik', 'turun')),
  score numeric not null,
  price_at_alert numeric,
  evaluated boolean not null default false,
  ret_1d numeric,
  ret_3d numeric,
  ret_5d numeric,
  bench_1d numeric,
  bench_3d numeric,
  bench_5d numeric,
  evaluated_at timestamptz
);

create index if not exists idx_sentiment_alert_history_eval
  on public.sentiment_alert_history (evaluated, alerted_at);

alter table public.sentiment_alert_history enable row level security;

grant select, insert, update, delete on public.sentiment_alert_history to service_role;
