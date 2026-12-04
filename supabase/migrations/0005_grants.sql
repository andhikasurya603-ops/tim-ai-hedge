-- Proyek Supabase baru (2026) tidak lagi otomatis memberi hak tabel di schema public ke role Data API.
-- Hanya service_role (dipakai Edge Function dan job Python) yang diberi akses; anon/authenticated tidak.
-- Semua tabel tetap ber-RLS tanpa policy; service_role melewati RLS.

grant usage on schema public to service_role;
grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on all functions in schema public to service_role;

-- Tabel, sequence, dan fungsi dari migrasi berikutnya ikut mendapat hak yang sama.
alter default privileges in schema public grant select, insert, update, delete on tables to service_role;
alter default privileges in schema public grant usage, select on sequences to service_role;
alter default privileges in schema public grant execute on functions to service_role;
