-- AM v1.9.33 시간표 '처리할 일' 처리 체크 (자체 서버에 2026-12-10 적용 완료)
-- 키는 기존 관제탑과 같음: "날짜|번호|in/out" (A군), "날짜|번호_B|in/out" (B군). 같은 날 두 번째 접속은 "날짜~2", 파티는 "날짜~pt"
-- 처리한 사람·시각은 서버가 적는다 (PC 시계가 틀려도 같은 기준). 14일 지난 기록은 저절로 지움.
create table if not exists public.team_schedule_checks (
    team_id  bigint not null references public.teams(id) on delete cascade,
    k        text   not null,
    by_name  text   not null default '',
    at       text   not null default '',     -- 처리한 한국 시각 YYYY-MM-DDTHH:MM:SS
    tm       text   not null default '',     -- 처리한 일정의 시각 YYYY-MM-DDTHH:MM (일정이 크게 바뀌면 예전 체크를 안 씀)
    made     timestamptz not null default now(),
    primary key (team_id, k)
);
alter table public.team_schedule_checks enable row level security;
drop policy if exists team_schedule_checks_read on public.team_schedule_checks;
create policy team_schedule_checks_read on public.team_schedule_checks for select to authenticated using (in_team(team_id));

-- 처리 / 처리 취소: 팀 사람 누구나
create or replace function public.schedule_check(p_team bigint, p_key text, p_done boolean, p_tm text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not in_team(p_team) then raise exception '이 팀 사람만 할 수 있어요.'; end if;
    if p_key is null or length(p_key) > 80 or p_key !~ '^\d{4}-\d{2}-\d{2}[^|]*\|\d+(_B)?\|(in|out)$' then
        raise exception '처리 키 형식이 맞지 않아요.';
    end if;
    if p_done then
        insert into team_schedule_checks (team_id, k, by_name, at, tm)
        values (p_team, p_key, coalesce((select display_name from profiles where id = auth.uid()), '?'),
                to_char(now() at time zone 'Asia/Seoul', 'YYYY-MM-DD"T"HH24:MI:SS'), left(coalesce(p_tm, ''), 16))
        on conflict (team_id, k) do update set by_name = excluded.by_name, at = excluded.at, tm = excluded.tm, made = now();
    else
        delete from team_schedule_checks where team_id = p_team and k = p_key;
    end if;
    delete from team_schedule_checks where team_id = p_team and made < now() - interval '14 days';
end $$;

revoke all on public.team_schedule_checks from anon, authenticated;
grant select on public.team_schedule_checks to authenticated;
revoke execute on function public.schedule_check(bigint, text, boolean, text) from public, anon;
grant execute on function public.schedule_check(bigint, text, boolean, text) to authenticated;
notify pgrst, 'reload schema';
