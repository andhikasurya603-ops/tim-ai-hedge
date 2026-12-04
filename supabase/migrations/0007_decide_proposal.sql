-- Fase 4: keputusan usulan aturan dari tombol Telegram, dalam satu transaksi.
-- Hanya usulan 'menunggu' berumur ≤ 7 hari yang diproses, dan hanya sekali.
-- Usulan 'menunggu' yang lebih tua ditandai 'kedaluwarsa'.

create or replace function public.decide_proposal(p_id uuid, p_ok boolean)
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
  v_diff    jsonb;
  v_base    jsonb;
  v_version int;
  k         text;
begin
  update rule_proposals
     set status = case when p_ok then 'disetujui' else 'ditolak' end,
         decided_at = now()
   where id = p_id
     and status = 'menunggu'
     and created_at > now() - interval '7 days'
  returning params_diff into v_diff;

  if not found then
    update rule_proposals
       set status = 'kedaluwarsa', decided_at = now()
     where id = p_id and status = 'menunggu';
    return 'sudah_diproses';
  end if;

  if not p_ok then
    return 'ditolak';
  end if;

  -- Satu pembuat versi pada satu waktu.
  perform pg_advisory_xact_lock(hashtext('rules_version'));
  select version, params into v_version, v_base from rules order by version desc limit 1;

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
