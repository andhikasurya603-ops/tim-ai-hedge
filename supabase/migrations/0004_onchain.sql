-- Fase 3: on-chain, listing, kesehatan koin, alert darurat pasar.

create table token_contracts (
  symbol    text not null,
  chain     text not null,
  address   text not null,
  decimals  int,
  monitored boolean not null default true,   -- false = jaringan tidak didukung free tier ("tidak terpantau")
  updated_at timestamptz not null default now(),
  primary key (symbol, chain)
);

create table wallets (
  chain      text not null,
  address    text not null,
  label      text not null check (label in ('smart_money', 'anomali', 'tim', 'exchange', 'burn', 'pool', 'lainnya')),
  score      numeric,
  first_seen timestamptz not null default now(),
  notes      text,
  updated_at timestamptz not null default now(),
  primary key (chain, address)
);

create table wallet_activity (
  id        bigint generated always as identity primary key,
  chain     text not null,
  address   text not null,
  symbol    text not null,
  direction text not null check (direction in ('beli', 'jual', 'ke_exchange', 'dari_exchange', 'transfer')),
  amount    double precision not null,
  value_idr double precision,
  tx_hash   text not null,
  at        timestamptz not null,
  unique (chain, tx_hash, address, symbol)
);
create index wallet_activity_symbol_at_idx on wallet_activity (symbol, at desc);
create index wallet_activity_address_idx on wallet_activity (chain, address, at desc);

create table onchain_cursors (
  chain             text not null,
  address_or_mint   text not null,
  last_block_or_sig text,
  updated_at        timestamptz not null default now(),
  primary key (chain, address_or_mint)
);

create table listings (
  exchange     text not null,
  symbol       text not null,
  status       text not null check (status in ('diumumkan', 'aktif', 'delist')),
  announced_at timestamptz,
  live_at      timestamptz,
  delisted_at  timestamptz,
  source_url   text,
  missing_runs int not null default 0,
  seeded       boolean not null default false,
  updated_at   timestamptz not null default now(),
  primary key (exchange, symbol)
);

create table coin_health (
  symbol         text primary key,
  top10_pct      double precision,
  unlock_30d_pct double precision,
  volume_24h_idr double precision,
  security_flags jsonb not null default '{}',
  ok             boolean not null,
  reasons        jsonb not null default '[]',
  checked_at     timestamptz not null default now()
);

alter table recommendations add column force_exit_reason text;

alter table token_contracts enable row level security;
alter table wallets enable row level security;
alter table wallet_activity enable row level security;
alter table onchain_cursors enable row level security;
alter table listings enable row level security;
alter table coin_health enable row level security;

-- Anggaran API on-chain: Etherscan per hari (WIB), Helius per bulan (WIB). Default = 80% kuota free tier.
insert into settings (key, value) values
  ('onchain_budget', '{"etherscan": 80000, "helius": 800000}'),
  ('onchain_used', '{}'),
  -- Alert darurat pasar (dibaca monitor). ARB BEI: aturan sementara 7% (harga > Rp10) sampai 31 Des 2026
  -- (SK Kep-00157/BEI/10-2026); setelah itu tabel normal per rentang harga. Perbarui bila BEI mengubah aturan.
  ('market_alert', '{"btc_drop_1h": -0.05, "cooldown_h": 6,
     "arb": {"temp_pct": 0.07, "temp_until": "2026-12-31",
             "bands": [[200, 0.35], [5000, 0.25], [null, 0.20]], "acceleration_pct": 0.10}}')
on conflict (key) do nothing;

create or replace function public.take_onchain(provider text, n int default 1, p_at timestamptz default now())
returns boolean
language plpgsql
set search_path = public
as $$
declare
  today text := to_char(p_at at time zone 'Asia/Jakarta', 'YYYY-MM-DD');
  month text := to_char(p_at at time zone 'Asia/Jakarta', 'YYYY-MM');
  used  jsonb;
  lim   jsonb;
  cur   int;
begin
  select value into used from settings where key = 'onchain_used' for update;
  if not found then
    insert into settings (key, value) values ('onchain_used', '{}'::jsonb);
    used := '{}'::jsonb;
  end if;
  if used is null or jsonb_typeof(used) <> 'object' then
    used := '{}'::jsonb;
  end if;
  -- Etherscan direset tiap hari WIB, Helius tiap bulan WIB.
  if (used ->> 'day') is distinct from today then
    used := jsonb_set(used - 'etherscan', '{day}', to_jsonb(today));
  end if;
  if (used ->> 'month') is distinct from month then
    used := jsonb_set(used - 'helius', '{month}', to_jsonb(month));
  end if;
  select value -> provider into lim from settings where key = 'onchain_budget';
  cur := coalesce((used ->> provider)::int, 0);
  if lim is not null and jsonb_typeof(lim) = 'number' and cur + n > (lim #>> '{}')::int then
    update settings set value = used where key = 'onchain_used';
    return false;
  end if;
  used := jsonb_set(used, array[provider], to_jsonb(cur + n));
  update settings set value = used where key = 'onchain_used';
  return true;
end;
$$;

revoke all on function public.take_onchain(text, int, timestamptz) from public, anon, authenticated;
grant execute on function public.take_onchain(text, int, timestamptz) to service_role;
