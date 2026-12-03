-- Tim AI Hedge: skema awal (Fase 1).
-- RLS aktif di semua tabel TANPA policy: anon key tidak bisa membaca apa pun.
-- Python (GitHub Actions) dan Edge Function memakai service key.

create table settings (
  key   text primary key,
  value jsonb
);

insert into settings (key, value) values
  ('capital', '10000000'::jsonb),
  ('sim_capital', '10000000'::jsonb),
  ('monitor_heartbeat', 'null'::jsonb),
  ('last_missing_morning_alert', 'null'::jsonb),
  ('last_monitor_error_alert', 'null'::jsonb);

create table assets (
  symbol     text not null,
  market     text not null check (market in ('IDX', 'US', 'CRYPTO')),
  tier       text not null check (tier in ('L1', 'L2', 'L3', 'MAJOR', 'ALT', 'MICIN')),
  name       text,
  venues     text[] not null default '{}',
  mcap       double precision,
  quote_ccy  text not null default 'IDR' check (quote_ccy in ('IDR', 'USD')),
  updated_at timestamptz not null default now(),
  primary key (symbol, market)
);

create table recommendations (
  id              uuid primary key default gen_random_uuid(),
  created_at      timestamptz not null default now(),
  market          text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol          text not null,
  tier            text not null check (tier in ('L1', 'L2', 'L3', 'MAJOR', 'ALT', 'MICIN')),
  style           text not null check (style in ('harian', 'swing', 'investasi')),
  venues          text[] not null default '{}',
  quote_ccy       text not null check (quote_ccy in ('IDR', 'USD')),
  fx_at_entry     double precision not null default 1,
  -- level (dalam quote_ccy)
  entry_low       double precision not null,
  entry_high      double precision not null,
  sl              double precision not null,
  tp1             double precision not null,
  tp2             double precision not null,
  rr              double precision not null,
  atr             double precision not null,
  trail_mult      double precision not null,
  -- penilaian
  conviction      int not null check (conviction between 1 and 10),
  risk_pct        double precision not null,
  thesis          text,
  bull            text,
  bear            text,
  sources         jsonb not null default '[]',
  price_source    text,
  -- status
  status          text not null default 'menunggu'
                  check (status in ('menunggu', 'aktif', 'tp1', 'tp2', 'trailing', 'sl', 'kedaluwarsa', 'tidak_terisi')),
  status_at       timestamptz not null default now(),
  expires_at      timestamptz not null,
  -- pemantauan
  high_since      double precision,
  stop_current    double precision,
  last_checked_at timestamptz,
  fill_price      double precision,
  filled_at       timestamptz,
  last_price      double precision,
  last_price_at   timestamptz
);
create index recommendations_open_idx on recommendations (status) where status in ('menunggu', 'aktif', 'tp1');
create index recommendations_key_idx on recommendations (market, symbol);

create table positions (
  id              uuid primary key default gen_random_uuid(),
  source          text not null check (source in ('sim', 'user')),
  rec_id          uuid references recommendations (id) on delete set null,
  symbol          text not null,
  market          text not null check (market in ('IDX', 'US', 'CRYPTO')),
  tier            text check (tier in ('L1', 'L2', 'L3', 'MAJOR', 'ALT', 'MICIN')),
  qty             double precision not null,       -- selalu dalam unit (lembar/koin), bukan lot
  qty_open        double precision not null,
  entry_price     double precision not null,       -- dalam quote_ccy
  quote_ccy       text not null default 'IDR' check (quote_ccy in ('IDR', 'USD')),
  fx_at_entry     double precision not null default 1,
  opened_at       timestamptz not null default now(),
  status          text not null default 'aktif' check (status in ('aktif', 'tp1', 'ditutup')),
  stop_current    double precision,
  tp1_hit         boolean not null default false,
  high_since      double precision,
  last_checked_at timestamptz,
  last_price      double precision,
  last_price_at   timestamptz,
  closed_at       timestamptz,
  realized_pnl    double precision not null default 0   -- IDR
);
create index positions_open_idx on positions (source, status) where status <> 'ditutup';

create table events (
  id          bigserial primary key,
  rec_id      uuid references recommendations (id) on delete cascade,
  position_id uuid references positions (id) on delete cascade,
  kind        text not null,
  price       double precision,
  at          timestamptz not null default now(),
  message     text
);
create index events_at_idx on events (at desc);

create table runs (
  id          bigserial primary key,
  job         text not null,
  started_at  timestamptz not null default now(),
  finished_at timestamptz,
  ok          boolean,
  error       text
);
create index runs_job_idx on runs (job, started_at desc);

create table equity_snapshots (
  date       date primary key,
  sim_equity double precision not null,
  user_value double precision
);

alter table settings         enable row level security;
alter table assets           enable row level security;
alter table recommendations  enable row level security;
alter table positions        enable row level security;
alter table events           enable row level security;
alter table runs             enable row level security;
alter table equity_snapshots enable row level security;
