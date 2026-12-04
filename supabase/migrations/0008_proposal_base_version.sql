-- Fase 4 (perbaikan review): usulan menyimpan versi aturan asal backtest-nya.
-- Kalau aturan terbaru sudah berbeda saat tombol Setuju ditekan, usulan itu basi: tidak diterapkan,
-- supaya perubahan yang sudah disetujui tidak tertimpa dan gabungan yang belum di-backtest tidak lahir.

alter table rule_proposals add column base_version int references rules (version);

create or replace function public.decide_proposal(p_id uuid, p_ok boolean)
returns text
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
  v_diff    jsonb;
  v_basev   int;
  v_base    jsonb;
  v_version int;
  k         text;
begin
  -- Satu pembuat keputusan pada satu waktu (versi terbaru dibaca dan ditulis di bawah kunci ini).
  perform pg_advisory_xact_lock(hashtext('rules_version'));

  update rule_proposals
     set status = case when p_ok then 'disetujui' else 'ditolak' end,
         decided_at = now()
   where id = p_id
     and status = 'menunggu'
     and created_at > now() - interval '7 days'
  returning params_diff, base_version into v_diff, v_basev;

  if not found then
    update rule_proposals
       set status = 'kedaluwarsa', decided_at = now()
     where id = p_id and status = 'menunggu';
    return 'sudah_diproses';
  end if;

  if not p_ok then
    return 'ditolak';
  end if;

  select version, params into v_version, v_base from rules order by version desc limit 1;

  if v_basev is not null and v_basev <> v_version then
    update rule_proposals set status = 'kedaluwarsa' where id = p_id;
    return 'aturan_berubah';
  end if;

  for k in select jsonb_object_keys(v_diff) loop
    v_base := jsonb_set(v_base, string_to_array(k, '.'), v_diff -> k, true);
  end loop;

  insert into rules (version, params, created_by, note)
  values (v_version + 1, v_base, 'andhika', 'Usulan Auditor ' || p_id::text);

  update rule_proposals set applied_version = v_version + 1 where id = p_id;
  return 'disetujui';
end;
$$;

revoke execute on function public.decide_proposal(uuid, boolean) from public, anon, authenticated;
grant execute on function public.decide_proposal(uuid, boolean) to service_role;
