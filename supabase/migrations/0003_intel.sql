-- Tim AI Hedge Fase 2: intel, tesis, katalis, reputasi sumber, cache tokenomics, anggaran kuota AI.
-- RLS aktif di semua tabel TANPA policy (hanya service key).

create table intel_items (
  id                  uuid primary key default gen_random_uuid(),
  kind                text not null check (kind in ('fakta_resmi', 'berita', 'rumor', 'onchain')),
  source              text not null,
  source_market       text check (source_market in ('IDX', 'US', 'CRYPTO')),
  source_url          text not null,
  hash                text not null unique,
  title               text not null,
  summary             text not null default '',
  published_at        timestamptz,
  fetched_at          timestamptz not null default now(),
  credibility         numeric check (credibility between 0 and 1),
  independent_sources int not null default 1,
  importance          text check (importance in ('rendah', 'sedang', 'tinggi')),
  direction           text check (direction in ('positif', 'negatif', 'netral')),
  data                jsonb,
  story_id            uuid,
  alerted             boolean not null default false
);
create index intel_items_published_idx on intel_items (published_at desc);
create index intel_items_story_idx on intel_items (story_id);

create table intel_assets (
  intel_id uuid not null references intel_items (id) on delete cascade,
  market   text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol   text not null,
  primary key (intel_id, market, symbol)
);
create index intel_assets_asset_idx on intel_assets (market, symbol);

create table theses (
  market       text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol       text not null,
  version      int not null default 1,
  body         jsonb not null,
  invalidation jsonb not null default '[]'::jsonb,
  updated_at   timestamptz not null default now(),
  primary key (market, symbol)
);

create table thesis_history (
  id            bigserial primary key,
  market        text not null,
  symbol        text not null,
  version       int not null,
  body          jsonb not null,
  change_reason text,
  sources       jsonb not null default '[]'::jsonb,
  at            timestamptz not null default now()
);
create index thesis_history_asset_idx on thesis_history (market, symbol, version);

create table catalysts (
  id         bigserial primary key,
  date       date not null,
  market     text not null check (market in ('IDX', 'US', 'CRYPTO')),
  symbol     text,
  kind       text not null check (kind in ('laporan_keuangan', 'dividen', 'rups', 'ipo', 'listing', 'unlock',
                                           'fomc', 'inflasi', 'lainnya')),
  title      text not null,
  source_url text,
  data       jsonb,
  constraint catalysts_uniq unique nulls not distinct (date, market, symbol, kind, title)
);
create index catalysts_date_idx on catalysts (date);

create table source_reputation (
  source text primary key,
  prior  numeric not null default 0.5 check (prior between 0 and 1),
  hits   int not null default 0,
  misses int not null default 0
);

create table tokenomics_cache (
  symbol text primary key,
  view   jsonb not null,
  at     timestamptz not null default now()
);

alter table intel_items enable row level security;
alter table intel_assets enable row level security;
alter table theses enable row level security;
alter table thesis_history enable row level security;
alter table catalysts enable row level security;
alter table source_reputation enable row level security;
alter table tokenomics_cache enable row level security;

-- Anggaran kuota AI harian. morning total 40 = 34 umum + 6 cadangan CIO.
insert into settings (key, value) values
  ('ai_budget', '{"morning":34,"morning_cio":6,"cek":60,"intel":80,"evening":10}'::jsonb),
  ('ai_used', '{}'::jsonb)
on conflict (key) do nothing;

-- Ambil n panggilan dari anggaran `job`. Atomik (kunci baris ai_used), reset saat tanggal Asia/Jakarta berganti.
-- Job tanpa batas di ai_budget selalu diizinkan.
create or replace function public.take_budget(job text, n int default 1, p_at timestamptz default now())
returns boolean
language plpgsql
set search_path = public
as $$
declare
  today text := to_char(p_at at time zone 'Asia/Jakarta', 'YYYY-MM-DD');
  used  jsonb;
  lim   jsonb;
  cur   int;
begin
  select value into used from settings where key = 'ai_used' for update;
  if not found then
    insert into settings (key, value) values ('ai_used', '{}'::jsonb);
    used := '{}'::jsonb;
  end if;
  if used is null or jsonb_typeof(used) <> 'object' or (used ->> 'date') is distinct from today then
    used := jsonb_build_object('date', today);
  end if;
  select value -> job into lim from settings where key = 'ai_budget';
  cur := coalesce((used ->> job)::int, 0);
  if lim is not null and jsonb_typeof(lim) = 'number' and cur + n > (lim #>> '{}')::int then
    update settings set value = used where key = 'ai_used';
    return false;
  end if;
  used := jsonb_set(used, array[job], to_jsonb(cur + n));
  update settings set value = used where key = 'ai_used';
  return true;
end;
$$;

-- Catat token terpakai per provider per hari (ai_used.tokens.<provider>).
create or replace function public.add_ai_tokens(provider text, tokens int, p_at timestamptz default now())
returns void
language plpgsql
set search_path = public
as $$
declare
  today text := to_char(p_at at time zone 'Asia/Jakarta', 'YYYY-MM-DD');
  used  jsonb;
begin
  select value into used from settings where key = 'ai_used' for update;
  if used is null or jsonb_typeof(used) <> 'object' or (used ->> 'date') is distinct from today then
    used := jsonb_build_object('date', today);
  end if;
  used := jsonb_set(used, '{tokens}', coalesce(used -> 'tokens', '{}'::jsonb));
  used := jsonb_set(used, array['tokens', provider], to_jsonb(coalesce((used #>> array['tokens', provider])::int, 0) + tokens));
  update settings set value = used where key = 'ai_used';
end;
$$;

revoke all on function public.take_budget(text, int, timestamptz) from public, anon, authenticated;
revoke all on function public.add_ai_tokens(text, int, timestamptz) from public, anon, authenticated;
grant execute on function public.take_budget(text, int, timestamptz) to service_role;
grant execute on function public.add_ai_tokens(text, int, timestamptz) to service_role;
