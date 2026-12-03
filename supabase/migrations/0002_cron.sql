-- Monitor harga tiap menit lewat pg_cron + pg_net.
-- Rahasia TIDAK ditulis di sini: simpan di Vault (lihat docs/runbook.md):
--   select vault.create_secret('https://<ref>.supabase.co', 'project_url');
--   select vault.create_secret('<MONITOR_SECRET>', 'monitor_secret');
-- pg_cron yang jalan tiap menit juga menjaga proyek Supabase free tidak di-pause.

create extension if not exists pg_cron;
create extension if not exists pg_net;

-- Status siklus khusus alert posisi user (monitor tidak pernah mengubah qty_open/status posisi user).
alter table positions add column if not exists alert_status text
  check (alert_status in ('menunggu', 'aktif', 'tp1', 'tp2', 'trailing', 'sl', 'kedaluwarsa', 'tidak_terisi'));

create or replace function public.call_monitor() returns bigint
language plpgsql security definer set search_path = public, extensions
as $$
declare
  base text;
  secret text;
begin
  select decrypted_secret into base from vault.decrypted_secrets where name = 'project_url';
  select decrypted_secret into secret from vault.decrypted_secrets where name = 'monitor_secret';
  if base is null or secret is null then
    raise notice 'call_monitor: secret Vault project_url/monitor_secret belum diisi';
    return null;
  end if;
  return net.http_post(
    url := base || '/functions/v1/monitor',
    headers := jsonb_build_object('Content-Type', 'application/json', 'Authorization', 'Bearer ' || secret),
    body := '{}'::jsonb,
    timeout_milliseconds := 55000
  );
end;
$$;

revoke all on function public.call_monitor() from public, anon, authenticated;

select cron.schedule('monitor', '* * * * *', 'select public.call_monitor()');
