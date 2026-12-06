-- Kolom origin untuk membedakan rekomendasi pagi otomatis vs promosi dari /cek dan /screen.
-- Tetap menjaga rekam jejak Auditor tetap bersih sambil mengizinkan monitor mengawasi semua rekomendasi aktif.

alter table public.recommendations
  add column if not exists origin text not null default 'morning';

alter table public.recommendations
  drop constraint if exists recommendations_origin_check;

alter table public.recommendations
  add constraint recommendations_origin_check check (origin in ('morning', 'cek', 'screen'));

create index if not exists recommendations_origin_status_idx
  on public.recommendations (origin, status, created_at desc);
