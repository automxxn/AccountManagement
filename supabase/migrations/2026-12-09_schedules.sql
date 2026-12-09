-- AM v1.9.28 시간표 (자체 서버에 2026-12-09 적용 완료)
-- ============================================================ 시간표 (기존 관제탑의 고정 시간표 · 파티 · 시간표 짜기)
-- 팀마다 한 줄. 시간표 = {"7":[{d,w,in,out,next,up,grp}], "7_B":[...]} (기존 관제탑 형식 그대로)
create table if not exists public.team_schedules (
    team_id    bigint primary key references public.teams(id) on delete cascade,
    sched      jsonb not null default '{}'::jsonb,   -- 고정 시간표 (파티 적용 전)
    use_check  jsonb not null default '{}'::jsonb,   -- {"3":{"A_use":"미사용","B_use":"미사용"}}
    settings   jsonb not null default '{}'::jsonb,   -- 가동·휴식 기준 (opMin, opMax, restOn, restMin, restMax, swOn, swMin, swMax, spMin)
    parties    jsonb not null default '[]'::jsonb,   -- 파티 목록 (기존 관제탑 저장 형식 그대로)
    runs       jsonb not null default '[]'::jsonb,   -- 최근 시간표 짜기 기록 (최대 20)
    updated_at timestamptz not null default now()
);
-- 시간표 짜기 전 백업 (되돌리기용, 팀마다 최근 3개)
create table if not exists public.team_schedule_backups (
    id       bigserial primary key,
    team_id  bigint not null references public.teams(id) on delete cascade,
    made_at  timestamptz not null default now(),
    note     text not null default '',
    sched    jsonb not null
);
create index if not exists team_schedule_backups_team on public.team_schedule_backups (team_id, id);

alter table public.team_schedules        enable row level security;
alter table public.team_schedule_backups enable row level security;
drop policy if exists team_schedules_read on public.team_schedules;
create policy team_schedules_read on public.team_schedules for select to authenticated using (in_team(team_id));
drop policy if exists team_schedule_backups_read on public.team_schedule_backups;
create policy team_schedule_backups_read on public.team_schedule_backups for select to authenticated using (in_team(team_id));

-- 시간표 저장 (시간표 짜기): 지금 시간표를 백업하고(최근 3개만) 새 시간표로 바꾼다
create or replace function public.schedule_save(p_team bigint, p_sched jsonb, p_note text, p_run jsonb) returns void
language plpgsql security definer set search_path = public as $$
declare v_old jsonb;
begin
    if not is_team_admin(p_team) then raise exception '관리자만 할 수 있어요.'; end if;
    if jsonb_typeof(p_sched) <> 'object' then raise exception '시간표 형식이 아니에요.'; end if;
    select sched into v_old from team_schedules where team_id = p_team;
    if v_old is not null then
        insert into team_schedule_backups (team_id, note, sched) values (p_team, coalesce(p_note, ''), v_old);
        delete from team_schedule_backups where team_id = p_team
           and id not in (select id from team_schedule_backups where team_id = p_team order by id desc limit 3);
    end if;
    insert into team_schedules (team_id, sched) values (p_team, p_sched)
        on conflict (team_id) do update set sched = excluded.sched, updated_at = now();
    if p_run is not null and jsonb_typeof(p_run) = 'object' then
        update team_schedules set runs = (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
                select x from jsonb_array_elements(jsonb_build_array(p_run) || runs) with ordinality e(x, n) order by n limit 20) s)
         where team_id = p_team;
    end if;
    perform _log('시간표 짜기', coalesce(p_note, ''), p_team);
end $$;

-- 되돌리기: 가장 최근 백업으로 시간표를 돌려놓고 그 백업은 지운다
create or replace function public.schedule_undo(p_team bigint) returns text
language plpgsql security definer set search_path = public as $$
declare v_b team_schedule_backups%rowtype;
begin
    if not is_team_admin(p_team) then raise exception '관리자만 할 수 있어요.'; end if;
    select * into v_b from team_schedule_backups where team_id = p_team order by id desc limit 1;
    if not found then raise exception '되돌릴 백업이 없어요.'; end if;
    update team_schedules set sched = v_b.sched, updated_at = now(),
           runs = (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
                select x from jsonb_array_elements(jsonb_build_array(jsonb_build_object(
                    'kind', 'undo', 'at', to_char(now() at time zone 'Asia/Seoul', 'YYYY-MM-DD HH24:MI'),
                    'by', coalesce((select display_name from profiles where id = auth.uid()), '?'),
                    'note', '되돌리기: ' || v_b.note)) || runs) with ordinality e(x, n) order by n limit 20) s)
     where team_id = p_team;
    delete from team_schedule_backups where id = v_b.id;
    perform _log('시간표 되돌리기', v_b.note, p_team);
    return v_b.note;
end $$;

-- 사용 체크 · 기준 · 파티 저장
create or replace function public.schedule_set(p_team bigint, p_field text, p jsonb, p_note text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_team_admin(p_team) then raise exception '관리자만 할 수 있어요.'; end if;
    if p_field not in ('use_check', 'settings', 'parties') then raise exception '알 수 없는 항목이에요.'; end if;
    if (p_field = 'parties') <> (jsonb_typeof(p) = 'array') or jsonb_typeof(p) not in ('array', 'object') then
        raise exception '형식이 맞지 않아요.';
    end if;
    insert into team_schedules (team_id) values (p_team) on conflict (team_id) do nothing;
    execute format('update team_schedules set %I = $1, updated_at = now() where team_id = $2', p_field) using p, p_team;
    perform _log(case p_field when 'parties' then '파티 변경' when 'settings' then '시간표 기준 변경' else '시간표 사용 체크 변경' end,
                 coalesce(p_note, ''), p_team);
end $$;

revoke all on public.team_schedules, public.team_schedule_backups from anon, authenticated;
grant select on public.team_schedules, public.team_schedule_backups to authenticated;
revoke execute on function public.schedule_save(bigint, jsonb, text, jsonb), public.schedule_undo(bigint),
    public.schedule_set(bigint, text, jsonb, text) from public, anon;
grant execute on function public.schedule_save(bigint, jsonb, text, jsonb), public.schedule_undo(bigint),
    public.schedule_set(bigint, text, jsonb, text) to authenticated;

