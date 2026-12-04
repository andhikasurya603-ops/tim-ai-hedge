-- Fase 4: aturan berversi, atribusi agent, usulan aturan dari Auditor.

create table rules (
  version    int primary key,
  params     jsonb not null,
  created_at timestamptz not null default now(),
  created_by text not null check (created_by in ('default', 'auditor', 'andhika')),
  note       text
);

-- Versi 1 = default config.py (dijaga tests/test_rules.py::test_v1_equals_config_defaults).
insert into rules (version, params, created_by, note)
values (1, '{"SL_ATR_MULT": {"harian": 1.0, "swing": 1.5, "investasi": 2.5}, "MIN_RR": {"default": 2.0, "MICIN": 3.0}, "SCANNER_WEIGHTS": {"trend": 0.25, "momentum": 0.25, "volume": 0.25, "breakout": 0.25}, "HEALTH": {"top10_max": 0.5}, "ANOMALY": {"repeat_buys": 3}, "CREDIBILITY_WEIGHTS": {"source_rep": 0.35, "independent_sources": 0.25, "market_confirms": 0.25, "official_followup": 0.15}}'::jsonb,
        'default', 'Nilai awal dari config.py');

-- Rekomendasi lama (sebelum Fase 4) dibuat dengan aturan versi 1.
alter table recommendations add column rule_version int not null default 1 references rules (version);

-- Harga jual yang diisi /jual (posisi user).
alter table positions add column exit_price double precision;

create table agent_opinions (
  rec_id     uuid not null references recommendations (id) on delete cascade,
  agent      text not null,
  stance     text not null check (stance in ('dukung', 'netral', 'tolak')),
  score      double precision,
  notes      text,
  created_at timestamptz not null default now(),
  primary key (rec_id, agent)
);

create table rule_proposals (
  id              uuid primary key default gen_random_uuid(),
  created_at      timestamptz not null default now(),
  params_diff     jsonb not null,
  rationale       text not null,
  backtest        jsonb,
  status          text not null default 'menunggu'
                  check (status in ('menunggu', 'disetujui', 'ditolak', 'kedaluwarsa')),
  decided_at      timestamptz,
  applied_version int references rules (version)
);
create index rule_proposals_status_idx on rule_proposals (status, created_at);

alter table rules          enable row level security;
alter table agent_opinions enable row level security;
alter table rule_proposals enable row level security;
