-- AccountManagement 클라우드 DB 구조와 권한 규칙
-- Supabase 대시보드 → SQL Editor 에 이 파일 전체를 붙여넣고 Run 하세요. (여러 번 실행해도 안전합니다)
--
-- 원칙
--  * 테이블은 읽기만 RLS로 허용하고, 쓰기는 전부 아래 함수(RPC)로만 한다. 함수 안에서 권한을 검사한다.
--  * 첫 번째로 가입한 사용자가 총관리자가 되고, 이후 가입자는 '대기' 상태로 승인을 기다린다.
--  * 데이터(컴퓨터, 계정, 배정, 게임 종류, 변경 기록)는 팀별로 나뉜다. 다른 팀 데이터는 보이지 않는다.
--  * 권한 단계: 총관리자(모든 권한) > 관리자(맡은 팀들, 총관리자가 켜 준 권한 + 관리자 일) > 근무자(팀 1개, 켜 준 권한만)
--  * 비번 암호화 열쇠는 팀마다 다르다. 총관리자는 팀 암호로, 나머지는 각자 개인 열쇠로 받은 팀 열쇠로 푼다.

-- ============================================================ 테이블
create table if not exists public.profiles (
    id                  uuid primary key references auth.users(id) on delete cascade,
    login               text not null default '',
    display_name        text not null default '',
    role                text not null default 'pending',
    can_add_account     boolean not null default false,
    can_edit_account    boolean not null default false,
    can_delete_account  boolean not null default false,
    can_edit_pc         boolean not null default false,
    created_at          timestamptz not null default now()
);

alter table public.profiles add column if not exists can_view_workplace boolean not null default true;
alter table public.profiles add column if not exists can_view_accounts boolean not null default true;
-- 관리자에게만 의미 있음: 가입 승인과 팀 배정을 할 수 있는지 (총관리자가 켜 줌)
alter table public.profiles add column if not exists can_assign_team boolean not null default false;
-- PC 조종: LD CLOUD 실행기에 명령(시작/재시작/로그인 등)을 보내고 실행기 설정을 바꿀 수 있는지
alter table public.profiles add column if not exists can_control_pc boolean not null default false;
-- 실행기 연결: 연결 대기 실행기를 보고 컴퓨터에 연결(=MAC 고정)·지우기·업데이트 (관리자는 항상)
alter table public.profiles add column if not exists can_link_agent boolean not null default false;
-- 컴퓨터 추가 / 삭제 (근무자에게 켜 줄 수 있음. 관리자는 맡은 팀에서 항상 가능)
alter table public.profiles add column if not exists can_add_pc boolean not null default false;
alter table public.profiles add column if not exists can_delete_pc boolean not null default false;

-- 팀: 이름, 게임 종류, 팀 열쇠 확인값(열쇠가 맞는지 확인하는 암호문)
create table if not exists public.teams (
    id          bigint generated always as identity primary key,
    name        text not null unique,
    games       jsonb not null default '["메랜","플래닛"]'::jsonb,
    key_check   text not null default '',
    created_at  timestamptz not null default now()
);

-- 팀 열쇠를 총관리자의 팀 암호로 잠근 것 (총관리자만 읽음)
create table if not exists public.team_master (
    team_id  bigint primary key references public.teams(id) on delete cascade,
    box      text not null
);

-- 누가 어느 팀에 속하는지 (근무자는 1개, 관리자는 여러 개)
create table if not exists public.team_members (
    team_id  bigint not null references public.teams(id) on delete cascade,
    user_id  uuid not null references public.profiles(id) on delete cascade,
    primary key (team_id, user_id)
);
create index if not exists team_members_user_idx on public.team_members(user_id);

-- 개인 열쇠: 공개 열쇠는 관리자가 팀 열쇠를 넘겨줄 때 쓴다
create table if not exists public.user_keys (
    user_id     uuid primary key references public.profiles(id) on delete cascade,
    public_key  text not null,
    updated_at  timestamptz not null default now()
);

-- 개인 열쇠(비공개)를 본인 로그인 비밀번호로 잠근 것 (본인만 읽음, 다른 PC에서 로그인할 때 필요)
create table if not exists public.user_secrets (
    user_id  uuid primary key references public.profiles(id) on delete cascade,
    salt     text not null default '',
    box      text not null default ''
);

-- 총관리자: 팀 암호 열쇠를 본인 로그인 비밀번호로 잠근 것 (본인만 읽음).
-- 그래서 총관리자는 어느 PC에서든 아이디·비밀번호만으로 열린다 (팀 암호는 이 값이 없거나 맞지 않을 때만 물어봄)
create table if not exists public.super_secrets (
    user_id    uuid primary key references public.profiles(id) on delete cascade,
    salt       text not null default '',
    box        text not null default '',
    key_check  text not null default ''
);

-- 팀 열쇠를 각 사람의 공개 열쇠로 잠근 것 (그 사람만 풀 수 있음)
create table if not exists public.team_keys (
    team_id     bigint not null references public.teams(id) on delete cascade,
    user_id     uuid not null references public.profiles(id) on delete cascade,
    public_key  text not null,
    sealed      text not null,
    primary key (team_id, user_id)
);

create table if not exists public.pcs (
    id          bigint generated always as identity primary key,
    no          integer not null,
    name        text not null default '',
    remote_t    text not null default '',
    anydesk_id  text not null default '',
    anydesk_pw  text not null default '',   -- 앱에서 암호화한 값
    vpn         text not null default '',
    ld_cloud    text not null default '',
    slot_count  integer not null default 2 check (slot_count between 1 and 50),
    note        text not null default '',
    worker_id   uuid references public.profiles(id) on delete set null,
    version     integer not null default 1,
    updated_at  timestamptz not null default now()
);

create table if not exists public.accounts (
    id          bigint generated always as identity primary key,
    owner       text not null default '',
    contact     text not null default '',
    provider    text not null default '',
    login_id    text not null,
    login_key   text not null,
    password    text not null default '',   -- 앱에서 암호화한 값
    tag         text not null default '',
    mr_banned   boolean not null default false,
    mr_until    text not null default '',
    pl_banned   boolean not null default false,
    pl_until    text not null default '',
    withdrawn   boolean not null default false,
    note        text not null default '',
    worker_id   uuid references public.profiles(id) on delete set null,
    version     integer not null default 1,
    updated_at  timestamptz not null default now()
);

-- 인증불가: 아이디/비번은 있지만 인증을 못 해서 쓸 수 없는 계정 (탈퇴처럼 취급, 풀면 다시 사용)
alter table public.accounts add column if not exists auth_blocked boolean not null default false;
-- 보안: 우리가 OTP를 갖고 있는 계정 / 지정PC로 갖고 있는 계정 (보기용 표시)
alter table public.accounts add column if not exists has_otp boolean not null default false;
alter table public.accounts add column if not exists fixed_pc boolean not null default false;
-- 메랜/플래닛 말고 나중에 추가한 게임의 정지 정보: {"게임이름": {"banned": true, "until": "2027-01-01 12:00"}}
alter table public.accounts add column if not exists other_bans jsonb not null default '{}'::jsonb;

-- 근무자가 삭제하면 바로 지우지 않고 '삭제 요청'으로 표시 → 관리자가 승인해야 진짜 삭제
alter table public.accounts add column if not exists delete_requested_at timestamptz;
alter table public.accounts add column if not exists delete_requested_by uuid references public.profiles(id) on delete set null;
alter table public.accounts add column if not exists delete_prev_pc bigint;
alter table public.accounts add column if not exists delete_prev_slot integer;

create table if not exists public.characters (
    id          bigint generated always as identity primary key,
    account_id  bigint not null references public.accounts(id) on delete cascade,
    game        text not null,
    nickname    text not null default '',
    level_job   text not null default '',
    sort        integer not null default 0
);
create index if not exists characters_account_idx on public.characters(account_id);

-- 게임 종류는 관리자가 추가할 수 있으므로 이전에 걸어 둔 제한을 푼다
alter table public.characters drop constraint if exists characters_game_check;

-- 캐릭터 이미지 (현황판에 보임). 작게 줄인 PNG/JPEG를 base64로. hash로 바뀐 것만 받아 간다.
create table if not exists public.character_images (
    character_id bigint primary key references public.characters(id) on delete cascade,
    image        text not null,
    hash         text not null,
    updated_at   timestamptz not null default now()
);

create table if not exists public.assignments (
    pc_id       bigint not null references public.pcs(id) on delete cascade,
    slot        integer not null,
    account_id  bigint not null unique references public.accounts(id) on delete cascade,
    assigned_at timestamptz not null default now(),
    primary key (pc_id, slot)
);
-- 자리마다 용도(게임). 한 계정을 같은 컴퓨터의 여러 자리에 용도를 다르게 해서 넣을 수 있다 ('' = 아직 안 정함)
alter table public.assignments add column if not exists game text not null default '';
alter table public.assignments drop constraint if exists assignments_account_id_key;
create unique index if not exists assignments_account_game_idx on public.assignments(account_id, game);
-- 삭제 요청 전에 있던 자리들: [{"pc": 1, "slot": 2, "game": "메랜"}] (delete_prev_pc/slot은 예전 요청용)
alter table public.accounts add column if not exists delete_prev jsonb not null default '[]'::jsonb;

create table if not exists public.audit_log (
    id        bigint generated always as identity primary key,
    at        timestamptz not null default now(),
    actor_id  uuid,
    actor     text not null default '',
    action    text not null,
    detail    text not null default ''
);

create table if not exists public.app_settings (
    key    text primary key,
    value  text not null
);

-- ============================================================ 팀 나누기 (예전 데이터 옮기기)
-- 역할: 가장 먼저 가입한 관리자를 총관리자로
alter table public.profiles drop constraint if exists profiles_role_check;
update public.profiles set role = 'super'
 where id = (select id from public.profiles where role = 'admin' order by created_at limit 1)
   and not exists (select 1 from public.profiles where role = 'super');
alter table public.profiles add constraint profiles_role_check check (role in ('super', 'admin', 'worker', 'pending', 'agent'));

-- 팀이 하나도 없으면 '1팀'을 만들고 지금 게임 종류와 팀 암호 확인값을 그대로 쓴다
insert into public.teams (name, games, key_check)
select '1팀',
       coalesce((select value::jsonb from public.app_settings where key = 'games'), '["메랜","플래닛"]'::jsonb),
       coalesce((select value from public.app_settings where key = 'key_check'), '')
where not exists (select 1 from public.teams);

alter table public.pcs add column if not exists team_id bigint references public.teams(id);
alter table public.accounts add column if not exists team_id bigint references public.teams(id);
alter table public.audit_log add column if not exists team_id bigint;

update public.pcs set team_id = (select min(id) from public.teams) where team_id is null;
update public.accounts set team_id = (select min(id) from public.teams) where team_id is null;
alter table public.pcs alter column team_id set not null;
alter table public.accounts alter column team_id set not null;

do $$
begin
    if not exists (select 1 from public.app_settings where key = 'migrated_teams') then
        -- 예전 변경 기록과 예전 근무자는 1팀으로
        update public.audit_log set team_id = (select min(id) from public.teams) where team_id is null;
        insert into public.team_members (team_id, user_id)
        select (select min(id) from public.teams), id from public.profiles where role in ('admin', 'worker')
        on conflict do nothing;
        insert into public.app_settings (key, value) values ('migrated_teams', '1');
    end if;
end $$;

-- 번호와 아이디는 팀 안에서만 겹치면 안 된다
alter table public.pcs drop constraint if exists pcs_no_key;
create unique index if not exists pcs_team_no_idx on public.pcs(team_id, no);
alter table public.accounts drop constraint if exists accounts_provider_login_key_key;
create unique index if not exists accounts_team_login_idx on public.accounts(team_id, provider, login_key);
create index if not exists pcs_team_idx on public.pcs(team_id);
create index if not exists accounts_team_idx on public.accounts(team_id);
create index if not exists audit_team_idx on public.audit_log(team_id, id);

-- ============================================================ 가입 시 프로필 자동 생성
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
begin
    insert into public.profiles (id, login, display_name, role,
                                 can_add_account, can_edit_account, can_delete_account, can_edit_pc)
    values (new.id,
            coalesce(new.email, ''),
            coalesce(nullif(new.raw_user_meta_data ->> 'display_name', ''), split_part(coalesce(new.email, ''), '@', 1)),
            case when coalesce(new.raw_user_meta_data ->> 'kind', '') = 'agent' then 'agent'
                 when exists (select 1 from public.profiles where role = 'super') then 'pending' else 'super' end,
            false, false, false, false)
    on conflict (id) do nothing;
    return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
    for each row execute function public.handle_new_user();

-- ============================================================ 권한 도우미
create or replace function public.my_role() returns text
language sql stable security definer set search_path = public as $$
    select role from profiles where id = auth.uid()
$$;

create or replace function public.is_super() returns boolean
language sql stable security definer set search_path = public as $$
    select coalesce(my_role() = 'super', false)
$$;

-- 총관리자 또는 관리자
create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
    select coalesce(my_role() in ('super', 'admin'), false)
$$;

create or replace function public.is_member() returns boolean
language sql stable security definer set search_path = public as $$
    select coalesce(my_role() in ('super', 'admin', 'worker'), false)
$$;

-- 이 팀 데이터를 볼 수 있는 사람인지 (총관리자는 모든 팀)
create or replace function public.in_team(t bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select is_super() or (coalesce(my_role() in ('admin', 'worker'), false)
        and exists (select 1 from team_members where team_id = t and user_id = auth.uid()))
$$;

-- 이 팀을 관리하는 사람인지 (총관리자, 또는 이 팀을 맡은 관리자)
create or replace function public.is_team_admin(t bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select is_super() or (coalesce(my_role() = 'admin', false)
        and exists (select 1 from team_members where team_id = t and user_id = auth.uid()))
$$;

-- 총관리자는 전부, 관리자와 근무자는 켜 준 권한만
create or replace function public.has_perm(perm_name text) returns boolean
language sql stable security definer set search_path = public as $$
    select coalesce((
        select case
            when pr.role = 'super' then true
            when pr.role not in ('admin', 'worker') then false
            when perm_name = 'assign_team' then pr.role = 'admin' and pr.can_assign_team
            when perm_name = 'add_account' then pr.can_add_account
            when perm_name = 'edit_account' then pr.can_edit_account
            when perm_name = 'delete_account' then pr.can_delete_account
            when perm_name = 'edit_pc' then pr.can_edit_pc
            when perm_name = 'view_workplace' then pr.can_view_workplace
            when perm_name = 'view_accounts' then pr.can_view_accounts
            when perm_name = 'control_pc' then pr.can_control_pc
            when perm_name = 'link_agent' then pr.role = 'admin' or pr.can_link_agent
            when perm_name = 'add_pc' then pr.role = 'admin' or pr.can_add_pc
            when perm_name = 'delete_pc' then pr.role = 'admin' or pr.can_delete_pc
            else false end
        from profiles pr where pr.id = auth.uid()), false)
$$;

-- 계정 행을 볼 수 있는지: 같은 팀 + 작업장 보기나 계정 보기 권한 (삭제 요청 중인 계정은 관리자만)
create or replace function public._acc_visible(t bigint, del timestamptz) returns boolean
language sql stable security definer set search_path = public as $$
    select is_super() or (in_team(t) and (has_perm('view_workplace') or has_perm('view_accounts'))
                          and (del is null or my_role() = 'admin'))
$$;

create or replace function public.can_see_account(a_id bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select exists (select 1 from accounts a where a.id = a_id and _acc_visible(a.team_id, a.delete_requested_at))
$$;

create or replace function public._pc_visible(t bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select is_super() or (in_team(t) and has_perm('view_workplace'))
$$;

create or replace function public.owns_pc(p_id bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select exists (select 1 from pcs where id = p_id and _pc_visible(team_id))
$$;

-- 이 사람이 나와 같은 팀에 있는지 (관리자가 근무자 목록과 공개 열쇠를 볼 때)
create or replace function public._shares_team(u uuid) returns boolean
language sql stable security definer set search_path = public as $$
    select exists (select 1 from team_members m1 join team_members m2 on m1.team_id = m2.team_id
                   where m1.user_id = auth.uid() and m2.user_id = u)
$$;

create or replace function public._can_see_profile(u uuid) returns boolean
language sql stable security definer set search_path = public as $$
    select u = auth.uid() or is_super()
        or (coalesce(my_role() = 'admin', false)
            and (_shares_team(u)
                 or (has_perm('assign_team') and exists (select 1 from profiles where id = u and role = 'pending'))))
$$;

-- ============================================================ 읽기 권한 (RLS)
alter table public.profiles      enable row level security;
alter table public.teams         enable row level security;
alter table public.team_master   enable row level security;
alter table public.team_members  enable row level security;
alter table public.user_keys     enable row level security;
alter table public.user_secrets  enable row level security;
alter table public.super_secrets enable row level security;
alter table public.team_keys     enable row level security;
alter table public.pcs           enable row level security;
alter table public.accounts      enable row level security;
alter table public.characters    enable row level security;
alter table public.character_images enable row level security;
alter table public.assignments   enable row level security;
alter table public.audit_log     enable row level security;
alter table public.app_settings  enable row level security;

drop policy if exists profiles_read on public.profiles;
create policy profiles_read on public.profiles for select to authenticated
    using (_can_see_profile(id));

drop policy if exists teams_read on public.teams;
create policy teams_read on public.teams for select to authenticated
    using (in_team(id));

drop policy if exists team_master_read on public.team_master;
create policy team_master_read on public.team_master for select to authenticated
    using (is_super());

drop policy if exists team_members_read on public.team_members;
create policy team_members_read on public.team_members for select to authenticated
    using (user_id = auth.uid() or is_team_admin(team_id));

drop policy if exists user_keys_read on public.user_keys;
create policy user_keys_read on public.user_keys for select to authenticated
    using (_can_see_profile(user_id));

drop policy if exists user_secrets_read on public.user_secrets;
create policy user_secrets_read on public.user_secrets for select to authenticated
    using (user_id = auth.uid());

drop policy if exists super_secrets_read on public.super_secrets;
create policy super_secrets_read on public.super_secrets for select to authenticated
    using (user_id = auth.uid() and is_super());

drop policy if exists team_keys_read on public.team_keys;
create policy team_keys_read on public.team_keys for select to authenticated
    using (user_id = auth.uid() or is_team_admin(team_id));

drop policy if exists pcs_read on public.pcs;
create policy pcs_read on public.pcs for select to authenticated
    using (_pc_visible(team_id));

drop policy if exists accounts_read on public.accounts;
create policy accounts_read on public.accounts for select to authenticated
    using (_acc_visible(team_id, delete_requested_at));

drop policy if exists character_images_read on public.character_images;
create policy character_images_read on public.character_images for select to authenticated
    using (exists (select 1 from characters c where c.id = character_id and can_see_account(c.account_id)));

drop policy if exists characters_read on public.characters;
create policy characters_read on public.characters for select to authenticated
    using (can_see_account(account_id));

drop policy if exists assignments_read on public.assignments;
create policy assignments_read on public.assignments for select to authenticated
    using (owns_pc(pc_id));

drop policy if exists audit_read on public.audit_log;
create policy audit_read on public.audit_log for select to authenticated
    using (is_super() or actor_id = auth.uid() or (team_id is not null and is_team_admin(team_id)));

-- 팀 암호 정보는 총관리자만
drop policy if exists settings_read on public.app_settings;
create policy settings_read on public.app_settings for select to authenticated
    using (is_super());

-- 쓰기 정책은 일부러 만들지 않는다 → 테이블 직접 수정 불가, 아래 함수로만 가능

-- ============================================================ 내부 도우미
drop function if exists public._log(text, text);
create or replace function public._log(p_action text, p_detail text, p_team bigint default null) returns void
language sql security definer set search_path = public as $$
    insert into audit_log (actor_id, actor, action, detail, team_id)
    select auth.uid(), coalesce((select display_name from profiles where id = auth.uid()), '?'), p_action, p_detail, p_team
$$;

create or replace function public._acc_label(a_id bigint) returns text
language sql stable security definer set search_path = public as $$
    select coalesce((select format('[%s] %s (%s)', provider, login_id, owner) from accounts where id = a_id), '계정#' || a_id)
$$;

create or replace function public._pc_label(p_id bigint, p_slot integer) returns text
language sql stable security definer set search_path = public as $$
    select coalesce((select format('%s번 컴퓨터 %s자리', no, p_slot) from pcs where id = p_id), '컴퓨터#' || p_id)
$$;

create or replace function public._pc_no_label(p_id bigint) returns text
language sql stable security definer set search_path = public as $$
    select coalesce((select format('%s번 컴퓨터', no) from pcs where id = p_id), '컴퓨터#' || p_id)
$$;

create or replace function public._team_name(t bigint) returns text
language sql stable security definer set search_path = public as $$
    select coalesce((select name from teams where id = t), '팀#' || t)
$$;

-- ============================================================ 계정
create or replace function public.save_account(p jsonb) returns bigint
language plpgsql security definer set search_path = public as $$
declare
    v_id      bigint := nullif(p ->> 'id', '')::bigint;
    v_team    bigint := nullif(p ->> 'team_id', '')::bigint;
    v_key     text := lower(trim(coalesce(p ->> 'login_id', '')));
    v_prov    text := trim(coalesce(p ->> 'provider', ''));
    v_cur     accounts%rowtype;
    c         jsonb;
    i         integer := 0;
    v_cid     bigint;
    v_keep    bigint[] := '{}';
begin
    if not is_member() then raise exception '권한이 없어요. 관리자 승인을 기다려 주세요.'; end if;
    if v_key = '' then raise exception '아이디를 입력하세요.'; end if;

    if v_id is null then
        if v_team is null or not in_team(v_team) then raise exception '이 팀에 계정을 추가할 수 없어요.'; end if;
        if not has_perm('add_account') then raise exception '계정 추가 권한이 없어요.'; end if;
    else
        select * into v_cur from accounts where id = v_id for update;
        if not found then raise exception '없는 계정이에요. 새로고침한 뒤 다시 시도하세요.'; end if;
        v_team := v_cur.team_id;
        if not (can_see_account(v_id) and has_perm('edit_account')) then
            raise exception '이 계정을 수정할 권한이 없어요.';
        end if;
        if v_cur.version <> coalesce((p ->> 'version')::integer, -1) then
            raise exception '다른 사람이 먼저 이 계정을 수정했어요. 새로고침한 뒤 다시 수정하세요.';
        end if;
    end if;

    if exists (select 1 from accounts where team_id = v_team and provider = v_prov and login_key = v_key
               and id is distinct from v_id and delete_requested_at is not null) then
        raise exception '같은 아이디가 삭제 요청 중이에요. 관리자가 승인하거나 거절한 뒤 다시 시도하세요.';
    end if;
    if exists (select 1 from accounts where team_id = v_team and provider = v_prov and login_key = v_key
               and id is distinct from v_id) then
        raise exception '같은 아이디가 이미 등록돼 있어요: [%] %', v_prov, trim(p ->> 'login_id');
    end if;

    if v_id is null then
        insert into accounts (team_id, owner, contact, provider, login_id, login_key, password, tag,
                              mr_banned, mr_until, pl_banned, pl_until, withdrawn, note,
                              auth_blocked, other_bans, has_otp, fixed_pc)
        values (v_team, trim(coalesce(p ->> 'owner', '')), trim(coalesce(p ->> 'contact', '')), v_prov,
                trim(p ->> 'login_id'), v_key, coalesce(p ->> 'password', ''), trim(coalesce(p ->> 'tag', '')),
                coalesce((p ->> 'mr_banned')::boolean, false), coalesce(p ->> 'mr_until', ''),
                coalesce((p ->> 'pl_banned')::boolean, false), coalesce(p ->> 'pl_until', ''),
                coalesce((p ->> 'withdrawn')::boolean, false), coalesce(p ->> 'note', ''),
                coalesce((p ->> 'auth_blocked')::boolean, false), coalesce(p -> 'other_bans', '{}'::jsonb),
                coalesce((p ->> 'has_otp')::boolean, false), coalesce((p ->> 'fixed_pc')::boolean, false))
        returning id into v_id;
        perform _log('계정 추가', _acc_label(v_id), v_team);
    else
        update accounts set
            owner = trim(coalesce(p ->> 'owner', '')), contact = trim(coalesce(p ->> 'contact', '')),
            provider = v_prov, login_id = trim(p ->> 'login_id'), login_key = v_key,
            password = coalesce(p ->> 'password', ''), tag = trim(coalesce(p ->> 'tag', '')),
            mr_banned = coalesce((p ->> 'mr_banned')::boolean, false), mr_until = coalesce(p ->> 'mr_until', ''),
            pl_banned = coalesce((p ->> 'pl_banned')::boolean, false), pl_until = coalesce(p ->> 'pl_until', ''),
            withdrawn = coalesce((p ->> 'withdrawn')::boolean, false), note = coalesce(p ->> 'note', ''),
            auth_blocked = coalesce((p ->> 'auth_blocked')::boolean, false),
            other_bans = coalesce(p -> 'other_bans', '{}'::jsonb),
            -- 예전 AM은 이 값을 안 보낸다 → 그대로 둠
            has_otp = coalesce((p ->> 'has_otp')::boolean, has_otp),
            fixed_pc = coalesce((p ->> 'fixed_pc')::boolean, fixed_pc),
            version = version + 1, updated_at = now()
        where id = v_id;
        perform _log('계정 수정', _acc_label(v_id), v_team);
    end if;

    -- 캐릭터는 지우고 새로 만들지 않고 같은 줄을 고친다 (붙여 둔 이미지가 남게).
    -- id가 없으면(예전 AM) 같은 게임·닉네임의 캐릭터를 찾아 이어 쓴다.
    for c in select * from jsonb_array_elements(coalesce(p -> 'characters', '[]'::jsonb)) loop
        if trim(coalesce(c ->> 'nickname', '')) <> '' or trim(coalesce(c ->> 'level_job', '')) <> '' then
            v_cid := null;
            if nullif(c ->> 'id', '') is not null then
                select id into v_cid from characters
                 where id = (c ->> 'id')::bigint and account_id = v_id and id <> all(v_keep);
            end if;
            if v_cid is null then
                select id into v_cid from characters
                 where account_id = v_id and game = c ->> 'game' and nickname = trim(coalesce(c ->> 'nickname', ''))
                   and id <> all(v_keep)
                 order by sort, id limit 1;
            end if;
            if v_cid is null then
                insert into characters (account_id, game, nickname, level_job, sort)
                values (v_id, c ->> 'game', trim(coalesce(c ->> 'nickname', '')), trim(coalesce(c ->> 'level_job', '')), i)
                returning id into v_cid;
            else
                update characters set game = c ->> 'game', nickname = trim(coalesce(c ->> 'nickname', '')),
                    level_job = trim(coalesce(c ->> 'level_job', '')), sort = i
                where id = v_cid;
            end if;
            v_keep := v_keep || v_cid;
            i := i + 1;
        end if;
    end loop;
    delete from characters where account_id = v_id and id <> all(v_keep);

    if coalesce((p ->> 'withdrawn')::boolean, false) or coalesce((p ->> 'auth_blocked')::boolean, false) then
        delete from assignments where account_id = v_id;
    end if;
    return v_id;
end $$;

-- 관리자(삭제 권한이 있을 때)는 바로 삭제, 근무자는 삭제 요청
create or replace function public.delete_account(p_id bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_label text;
    v_team  bigint;
    v_prev  jsonb;
begin
    select team_id into v_team from accounts where id = p_id for update;
    if not found then raise exception '없는 계정이에요. 새로고침하세요.'; end if;
    if not (can_see_account(p_id) and has_perm('delete_account')) then
        raise exception '이 계정을 삭제할 권한이 없어요.';
    end if;
    v_label := _acc_label(p_id);
    if is_team_admin(v_team) then
        delete from accounts where id = p_id;
        perform _log('계정 삭제', v_label, v_team);
        return;
    end if;
    -- 근무자: 삭제 요청으로 표시하고 자리에서 뺀다 (거절되면 비어 있을 때 원래 자리로 돌아감)
    select coalesce(jsonb_agg(jsonb_build_object('pc', pc_id, 'slot', slot, 'game', game) order by slot), '[]'::jsonb)
      into v_prev from assignments where account_id = p_id;
    update accounts set delete_requested_at = now(), delete_requested_by = auth.uid(),
        delete_prev = v_prev, delete_prev_pc = null, delete_prev_slot = null,
        version = version + 1, updated_at = now()
    where id = p_id;
    delete from assignments where account_id = p_id;
    perform _log('삭제 요청', v_label, v_team);
end $$;

create or replace function public.approve_delete(p_id bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_label text;
    v_team  bigint;
begin
    select team_id into v_team from accounts where id = p_id and delete_requested_at is not null;
    if not found then raise exception '삭제 요청이 없는 계정이에요. 새로고침하세요.'; end if;
    if not is_team_admin(v_team) then raise exception '관리자만 할 수 있어요.'; end if;
    v_label := _acc_label(p_id);
    delete from accounts where id = p_id;
    perform _log('삭제 승인', v_label, v_team);
end $$;

create or replace function public.reject_delete(p_id bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_acc  accounts%rowtype;
    v_prev jsonb;
    x      jsonb;
    v_back text := '';
begin
    select * into v_acc from accounts where id = p_id and delete_requested_at is not null for update;
    if not found then raise exception '삭제 요청이 없는 계정이에요. 새로고침하세요.'; end if;
    if not is_team_admin(v_acc.team_id) then raise exception '관리자만 할 수 있어요.'; end if;
    update accounts set delete_requested_at = null, delete_requested_by = null,
        delete_prev = '[]'::jsonb, delete_prev_pc = null, delete_prev_slot = null,
        version = version + 1, updated_at = now()
    where id = p_id;
    -- 원래 자리들이 아직 비어 있으면 되돌려 놓는다 (용도도 그대로)
    v_prev := v_acc.delete_prev;
    if jsonb_array_length(v_prev) = 0 and v_acc.delete_prev_pc is not null then   -- 예전 버전에서 요청한 것
        v_prev := jsonb_build_array(jsonb_build_object('pc', v_acc.delete_prev_pc, 'slot', v_acc.delete_prev_slot, 'game', ''));
    end if;
    for x in select * from jsonb_array_elements(v_prev) loop
        if exists (select 1 from pcs where id = (x ->> 'pc')::bigint and team_id = v_acc.team_id
                   and slot_count >= (x ->> 'slot')::integer)
           and not exists (select 1 from assignments where pc_id = (x ->> 'pc')::bigint
                           and slot = (x ->> 'slot')::integer) then
            begin
                perform _check_owner_rule(p_id, (x ->> 'pc')::bigint);
                insert into assignments (pc_id, slot, account_id, game)
                values ((x ->> 'pc')::bigint, (x ->> 'slot')::integer, p_id, coalesce(x ->> 'game', ''));
                v_back := v_back || ' (원래 자리 ' || _pc_label((x ->> 'pc')::bigint, (x ->> 'slot')::integer) || '로 되돌림)';
            exception when others then
                v_back := v_back || ' (원래 자리로는 못 돌아감)';
            end;
        end if;
    end loop;
    perform _log('삭제 거절', _acc_label(p_id) || v_back, v_acc.team_id);
end $$;

-- 캐릭터 이미지 넣기/바꾸기 ('' = 지우기). 계정 수정 권한이 있어야 한다.
create or replace function public.set_char_image(p_char bigint, p_image text) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_acc  bigint;
    v_team bigint;
    v_nick text;
    v_game text;
begin
    select c.account_id, a.team_id, c.nickname, c.game into v_acc, v_team, v_nick, v_game
      from characters c join accounts a on a.id = c.account_id where c.id = p_char;
    if not found then raise exception '없는 캐릭터예요. 새로고침한 뒤 다시 시도하세요.'; end if;
    if not (can_see_account(v_acc) and has_perm('edit_account')) then
        raise exception '이 캐릭터의 이미지를 바꿀 권한이 없어요.';
    end if;
    if coalesce(p_image, '') = '' then
        delete from character_images where character_id = p_char;
        perform _log('캐릭터 이미지 지움', format('%s [%s] %s', _acc_label(v_acc), v_game, v_nick), v_team);
        return;
    end if;
    if length(p_image) > 600000 then raise exception '이미지가 너무 커요.'; end if;
    insert into character_images (character_id, image, hash) values (p_char, p_image, md5(p_image))
    on conflict (character_id) do update set image = excluded.image, hash = excluded.hash, updated_at = now();
    perform _log('캐릭터 이미지', format('%s [%s] %s', _acc_label(v_acc), v_game, v_nick), v_team);
end $$;

-- ============================================================ 컴퓨터
create or replace function public.save_pc(p jsonb) returns bigint
language plpgsql security definer set search_path = public as $$
declare
    v_id     bigint := nullif(p ->> 'id', '')::bigint;
    v_team   bigint := nullif(p ->> 'team_id', '')::bigint;
    v_no     integer := (p ->> 'no')::integer;
    v_slots  integer := coalesce((p ->> 'slot_count')::integer, 2);
    v_cur    pcs%rowtype;
    v_over   text;
begin
    if v_slots < 1 then raise exception '자리 수는 1 이상이어야 해요.'; end if;
    if v_id is null then
        if v_team is null or not (is_team_admin(v_team) or (in_team(v_team) and has_perm('add_pc'))) then
            raise exception '컴퓨터 추가 권한이 없어요.';
        end if;
    else
        select * into v_cur from pcs where id = v_id for update;
        if not found then raise exception '없는 컴퓨터예요. 새로고침한 뒤 다시 시도하세요.'; end if;
        v_team := v_cur.team_id;
        if not (owns_pc(v_id) and has_perm('edit_pc')) then
            raise exception '이 컴퓨터 정보를 수정할 권한이 없어요.';
        end if;
        if v_cur.version <> coalesce((p ->> 'version')::integer, -1) then
            raise exception '다른 사람이 먼저 이 컴퓨터 정보를 수정했어요. 새로고침한 뒤 다시 수정하세요.';
        end if;
        select string_agg(slot || '자리', ', ' order by slot) into v_over
            from assignments where pc_id = v_id and slot > v_slots;
        if v_over is not null then
            raise exception '줄이려는 자리에 계정이 들어 있어요. 먼저 그 계정을 빼세요: %', v_over;
        end if;
    end if;
    if exists (select 1 from pcs where team_id = v_team and no = v_no and id is distinct from v_id) then
        raise exception '%번 컴퓨터가 이미 있어요.', v_no;
    end if;

    if v_id is null then
        insert into pcs (team_id, no, name, remote_t, anydesk_id, anydesk_pw, vpn, ld_cloud, slot_count, note)
        values (v_team, v_no, trim(coalesce(p ->> 'name', '')), trim(coalesce(p ->> 'remote_t', '')),
                trim(coalesce(p ->> 'anydesk_id', '')), coalesce(p ->> 'anydesk_pw', ''), trim(coalesce(p ->> 'vpn', '')),
                '', v_slots, coalesce(p ->> 'note', ''))
        returning id into v_id;
        perform _log('컴퓨터 추가', format('%s. %s', v_no, p ->> 'name'), v_team);
    else
        update pcs set no = v_no, name = trim(coalesce(p ->> 'name', '')), remote_t = trim(coalesce(p ->> 'remote_t', '')),
            anydesk_id = trim(coalesce(p ->> 'anydesk_id', '')), anydesk_pw = coalesce(p ->> 'anydesk_pw', ''),
            vpn = trim(coalesce(p ->> 'vpn', '')),   -- ld_cloud는 실행기가 정함
            slot_count = v_slots, note = coalesce(p ->> 'note', ''),
            version = version + 1, updated_at = now()
        where id = v_id;
        perform _log('컴퓨터 수정', format('%s. %s', v_no, p ->> 'name'), v_team);
    end if;
    return v_id;
end $$;

create or replace function public.delete_pc(p_id bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_label text;
    v_team  bigint;
begin
    select format('%s. %s', no, name), team_id into v_label, v_team from pcs where id = p_id;
    if not found then raise exception '없는 컴퓨터예요. 새로고침하세요.'; end if;
    if not (is_team_admin(v_team) or (in_team(v_team) and has_perm('delete_pc'))) then
        raise exception '컴퓨터 삭제 권한이 없어요.';
    end if;
    delete from pcs where id = p_id;
    perform _log('컴퓨터 삭제', coalesce(v_label, '') || ' (들어 있던 계정은 사용가능으로 돌아감)', v_team);
end $$;

-- 두 컴퓨터의 번호를 서로 바꾸기 (자리 계정, 컴퓨터 정보, 실행기 연결은 각 컴퓨터에 그대로 붙어서 함께 움직임)
create or replace function public.swap_pc_numbers(p_a bigint, p_b bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    a   pcs%rowtype;
    b   pcs%rowtype;
    tmp integer;
begin
    select * into a from pcs where id = p_a for update;
    select * into b from pcs where id = p_b for update;
    if a.id is null or b.id is null then raise exception '없는 컴퓨터예요. 새로고침하세요.'; end if;
    if a.id = b.id then raise exception '다른 컴퓨터를 고르세요.'; end if;
    if a.team_id <> b.team_id then raise exception '같은 팀 컴퓨터끼리만 바꿀 수 있어요.'; end if;
    if not (owns_pc(p_a) and has_perm('edit_pc')) then raise exception '컴퓨터 정보 수정 권한이 없어요.'; end if;
    select coalesce(min(no), 0) - 1 into tmp from pcs where team_id = a.team_id;   -- 잠깐 비켜 둘 번호
    update pcs set no = tmp where id = a.id;
    update pcs set no = a.no, version = version + 1, updated_at = now() where id = b.id;
    update pcs set no = b.no, version = version + 1, updated_at = now() where id = a.id;
    perform _log('컴퓨터 번호 바꾸기', format('%s. %s ↔ %s. %s (이제 %s번 = %s, %s번 = %s)',
        a.no, a.name, b.no, b.name, a.no, b.name, b.no, a.name), a.team_id);
end $$;

-- ============================================================ 명의자 규칙
-- 같은 명의자 계정은 팀 작업장 전체에 최대 2개까지, 그리고 그 2개는 같은 컴퓨터에만 넣을 수 있다.
-- 명의자 이름이 비어 있으면 연락처로 판단하고, 둘 다 없으면 규칙을 적용하지 않는다.
-- 이미 그 컴퓨터에 들어 있는 계정은 따지지 않는다 (용도만 다르게 한 자리 더 쓰거나, 그 안에서 자리만 옮기는 것).
create or replace function public._owner_key(p_owner text, p_contact text) returns text
language sql immutable as $$
    select coalesce(nullif(trim(coalesce(p_owner, '')), ''), nullif(trim(coalesce(p_contact, '')), ''))
$$;

create or replace function public._check_owner_rule(p_account bigint, p_pc bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_key   text;
    v_team  bigint;
    v_cnt   integer;
    v_other bigint;
begin
    select _owner_key(owner, contact), team_id into v_key, v_team from accounts where id = p_account;
    if v_key is null or exists (select 1 from assignments where account_id = p_account and pc_id = p_pc) then
        return;
    end if;
    select count(distinct a.id), min(s.pc_id) filter (where s.pc_id <> p_pc)
      into v_cnt, v_other
      from assignments s join accounts a on a.id = s.account_id
     where a.id <> p_account and a.team_id = v_team and _owner_key(a.owner, a.contact) = v_key;
    if v_cnt >= 2 then
        raise exception '명의자 ''%''의 계정이 이미 %개 들어가 있어요. 같은 명의 계정은 최대 2개까지예요.', v_key, v_cnt;
    end if;
    if v_other is not null then
        raise exception '명의자 ''%''의 계정이 이미 %번 컴퓨터에 있어요. 같은 명의 계정은 같은 컴퓨터에만 넣을 수 있어요.',
            v_key, (select no from pcs where id = v_other);
    end if;
end $$;

-- 용도(게임)가 그 팀의 게임 목록에 있는지
create or replace function public._check_game(p_team bigint, p_game text) returns void
language plpgsql stable security definer set search_path = public as $$
begin
    if p_game <> '' and p_game not in ('메랜', '플래닛')
       and not exists (select 1 from teams t, jsonb_array_elements_text(t.games) g where t.id = p_team and g = p_game) then
        raise exception '게임 목록에 없는 용도예요: %', p_game;
    end if;
end $$;

-- ============================================================ 배정
-- p_game: 이 자리에서 쓸 용도. 이미 자리에 있는 계정은 같은 컴퓨터에, 다른 용도로만 한 자리 더 넣을 수 있다.
-- 예전 AM은 용도를 안 보낸다 → 예전처럼 자리에 없는 계정만.
drop function if exists public.assign_account(bigint, integer, bigint);
create or replace function public.assign_account(p_pc bigint, p_slot integer, p_account bigint, p_game text default '')
returns void language plpgsql security definer set search_path = public as $$
declare
    v_pc    pcs%rowtype;
    v_acc   accounts%rowtype;
    v_game  text := trim(coalesce(p_game, ''));
    v_where record;
begin
    select * into v_pc from pcs where id = p_pc;
    if not found or p_slot < 1 or p_slot > v_pc.slot_count then
        raise exception '없는 자리예요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    if not owns_pc(p_pc) then raise exception '작업장을 볼 권한이 없어요.'; end if;
    select * into v_acc from accounts where id = p_account for update;   -- 같은 계정을 동시에 넣으면 한 명씩 차례로
    if not found then raise exception '없는 계정이에요. 새로고침한 뒤 다시 시도하세요.'; end if;
    if not can_see_account(p_account) or v_acc.team_id <> v_pc.team_id then
        raise exception '이 계정을 넣을 수 없어요. 새로고침하세요.';
    end if;
    if v_acc.withdrawn then raise exception '탈퇴한 계정은 넣을 수 없어요.'; end if;
    if v_acc.auth_blocked then raise exception '인증불가 계정은 넣을 수 없어요.'; end if;
    if v_acc.delete_requested_at is not null then raise exception '삭제 요청 중인 계정은 넣을 수 없어요.'; end if;
    perform _check_game(v_pc.team_id, v_game);
    for v_where in select pc_id, slot, game from assignments where account_id = p_account order by slot loop
        if v_game = '' then
            raise exception '이 계정은 이미 %에 들어 있어요.', _pc_label(v_where.pc_id, v_where.slot);
        elsif v_where.pc_id <> p_pc then
            raise exception '이 계정은 이미 %에 있어요. 같은 계정은 한 컴퓨터에만 넣을 수 있어요.',
                _pc_label(v_where.pc_id, v_where.slot);
        elsif v_where.game = '' then
            raise exception '먼저 %의 용도를 정해 주세요.', _pc_label(v_where.pc_id, v_where.slot);
        elsif v_where.game = v_game then
            raise exception '이 계정은 이미 %에서 ''%''(으)로 쓰고 있어요.', _pc_label(v_where.pc_id, v_where.slot), v_game;
        end if;
    end loop;
    perform _check_owner_rule(p_account, p_pc);
    begin
        insert into assignments (pc_id, slot, account_id, game) values (p_pc, p_slot, p_account, v_game);
    exception when unique_violation then
        raise exception '그 자리에 이미 다른 계정이 들어갔어요. 새로고침한 뒤 다시 시도하세요.';
    end;
    perform _log('배정', _pc_label(p_pc, p_slot) || ' ← ' || _acc_label(p_account)
                 || case when v_game = '' then '' else ' · ' || v_game end, v_pc.team_id);
end $$;

-- 자리의 용도(게임) 바꾸기. p_old: 화면에 보이던 용도 (그 사이에 달라졌으면 바꾸지 않는다)
create or replace function public.set_slot_game(p_pc bigint, p_slot integer, p_account bigint, p_old text, p_game text)
returns void language plpgsql security definer set search_path = public as $$
declare
    v_team bigint;
    v_game text := trim(coalesce(p_game, ''));
    v_cur  record;
    v_dup  integer;
begin
    if not owns_pc(p_pc) then raise exception '작업장을 볼 권한이 없어요.'; end if;
    select team_id into v_team from accounts where id = p_account for update;
    if not found or not can_see_account(p_account) then
        raise exception '이 계정의 용도는 바꿀 수 없어요. 새로고침하세요.';
    end if;
    select account_id, game into v_cur from assignments where pc_id = p_pc and slot = p_slot for update;
    if not found or v_cur.account_id <> p_account or v_cur.game <> coalesce(p_old, '') then
        raise exception '그 사이에 자리의 계정이나 용도가 바뀌었어요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    if v_game = v_cur.game then return; end if;
    perform _check_game(v_team, v_game);
    if v_game = '' and (select count(*) from assignments where account_id = p_account) > 1 then
        raise exception '여러 자리에 넣은 계정은 용도를 비울 수 없어요.';
    end if;
    select slot into v_dup from assignments where account_id = p_account and game = v_game;
    if found then
        raise exception '이 계정은 이미 %자리에서 ''%''(으)로 쓰고 있어요.', v_dup, v_game;
    end if;
    update assignments set game = v_game where pc_id = p_pc and slot = p_slot;
    perform _log('용도 변경', format('%s %s: %s → %s', _pc_label(p_pc, p_slot), _acc_label(p_account),
        coalesce(nullif(v_cur.game, ''), '미정'), coalesce(nullif(v_game, ''), '미정')), v_team);
end $$;

-- p_account / p_game: 빼려는 계정과 용도 (그 사이 자리가 바뀌었으면 엉뚱한 자리를 빼지 않게 거절). 예전 AM은 안 보냄.
drop function if exists public.unassign_slot(bigint, integer);
drop function if exists public.unassign_slot(bigint, integer, bigint);
create or replace function public.unassign_slot(p_pc bigint, p_slot integer, p_account bigint default null,
                                                p_game text default null) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_acc  bigint;
    v_game text;
begin
    if not owns_pc(p_pc) then raise exception '작업장을 볼 권한이 없어요.'; end if;
    select account_id, game into v_acc, v_game from assignments where pc_id = p_pc and slot = p_slot for update;
    if (p_account is not null and v_acc is distinct from p_account)
       or (p_game is not null and v_game is distinct from p_game) then
        raise exception '그 사이에 자리의 계정이 바뀌었어요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    if v_acc is not null and not can_see_account(v_acc) then
        raise exception '이 계정은 뺄 수 없어요. 새로고침하세요.';
    end if;
    delete from assignments where pc_id = p_pc and slot = p_slot returning account_id into v_acc;
    if v_acc is not null then
        perform _log('빼기', _pc_label(p_pc, p_slot) || ' → ' || _acc_label(v_acc), (select team_id from pcs where id = p_pc));
    end if;
end $$;

-- p_from_pc / p_from_slot: 옮길 자리 (한 계정이 여러 자리에 있을 수 있어서). 예전 AM은 안 보냄 → 한 자리에만 있을 때만.
drop function if exists public.move_account(bigint, bigint, integer);
create or replace function public.move_account(p_account bigint, p_pc bigint, p_slot integer,
                                               p_from_pc bigint default null, p_from_slot integer default null)
returns void language plpgsql security definer set search_path = public as $$
declare
    v_src record;
    v_pc  pcs%rowtype;
    v_n   integer;
begin
    perform 1 from accounts where id = p_account for update;
    select count(*) into v_n from assignments where account_id = p_account;
    if v_n = 0 then raise exception '이 계정은 어느 자리에도 없어요.'; end if;
    if p_from_pc is null and v_n > 1 then
        raise exception '이 계정은 여러 자리에 있어요. AM을 새 버전으로 업데이트한 뒤 옮기세요.';
    end if;
    select pc_id, slot into v_src from assignments
     where account_id = p_account and (p_from_pc is null or (pc_id = p_from_pc and slot = p_from_slot)) for update;
    if not found then
        raise exception '그 사이에 자리의 계정이 바뀌었어요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    if not (owns_pc(v_src.pc_id) and owns_pc(p_pc)) then raise exception '작업장을 볼 권한이 없어요.'; end if;
    if not can_see_account(p_account) then raise exception '이 계정은 옮길 수 없어요. 새로고침하세요.'; end if;
    select * into v_pc from pcs where id = p_pc;
    if not found or p_slot < 1 or p_slot > v_pc.slot_count then raise exception '없는 자리예요.'; end if;
    if v_pc.team_id <> (select team_id from accounts where id = p_account) then
        raise exception '다른 팀 컴퓨터로는 옮길 수 없어요.';
    end if;
    if v_n > 1 and v_src.pc_id <> p_pc then
        raise exception '이 계정은 같은 컴퓨터의 다른 자리에도 있어요. 같은 계정은 한 컴퓨터에만 넣을 수 있어요.';
    end if;
    perform _check_owner_rule(p_account, p_pc);
    begin
        update assignments set pc_id = p_pc, slot = p_slot, assigned_at = now()
         where pc_id = v_src.pc_id and slot = v_src.slot;
    exception when unique_violation then
        raise exception '옮길 자리에 이미 계정이 있어요. 새로고침한 뒤 다시 시도하세요.';
    end;
    perform _log('옮기기', _acc_label(p_account) || ': ' || _pc_label(v_src.pc_id, v_src.slot) || ' → ' || _pc_label(p_pc, p_slot),
                 v_pc.team_id);
end $$;

-- 한 컴퓨터 안에서 두 자리를 서로 바꾸기 (한쪽이 비어 있어도 됨). 전부 되거나 전부 안 되거나 둘 중 하나.
-- 용도는 계정을 따라간다. p_acc_* / p_game_*: 누른 사람 화면에 보이던 두 자리의 계정과 용도
-- (빈 자리는 null / ''). 그 사이에 달라졌으면 바꾸지 않는다.
drop function if exists public.swap_slots(bigint, integer, integer, bigint, bigint);
create or replace function public.swap_slots(p_pc bigint, p_a integer, p_b integer, p_acc_a bigint, p_acc_b bigint,
                                             p_game_a text, p_game_b text)
returns void language plpgsql security definer set search_path = public as $$
declare
    v_pc pcs%rowtype;
    v_a  bigint;
    v_b  bigint;
    g_a  text;
    g_b  text;
begin
    if not owns_pc(p_pc) then raise exception '작업장을 볼 권한이 없어요.'; end if;
    select * into v_pc from pcs where id = p_pc for no key update;   -- 같은 컴퓨터를 동시에 바꾸면 한 명씩 차례로
    if not found or p_a is null or p_b is null or p_a = p_b
       or least(p_a, p_b) < 1 or greatest(p_a, p_b) > v_pc.slot_count then
        raise exception '없는 자리예요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    select account_id, game into v_a, g_a from assignments where pc_id = p_pc and slot = p_a for update;
    select account_id, game into v_b, g_b from assignments where pc_id = p_pc and slot = p_b for update;
    if v_a is distinct from p_acc_a or v_b is distinct from p_acc_b
       or coalesce(g_a, '') <> coalesce(p_game_a, '') or coalesce(g_b, '') <> coalesce(p_game_b, '') then
        raise exception '그 사이에 자리의 계정이 바뀌었어요. 새로고침한 뒤 다시 시도하세요.';
    end if;
    if v_a is null and v_b is null then raise exception '두 자리가 모두 비어 있어요.'; end if;
    if (v_a is not null and not can_see_account(v_a)) or (v_b is not null and not can_see_account(v_b)) then
        raise exception '이 자리의 계정은 옮길 수 없어요. 새로고침하세요.';
    end if;
    begin
        update assignments set slot = -p_a where pc_id = p_pc and slot = p_a;   -- 잠깐 비켜 둘 번호
        update assignments set slot = p_a where pc_id = p_pc and slot = p_b;
        update assignments set slot = p_b where pc_id = p_pc and slot = -p_a;
    exception when unique_violation then
        raise exception '그 자리에 이미 다른 계정이 들어갔어요. 새로고침한 뒤 다시 시도하세요.';
    end;
    perform _log('자리 바꾸기', format('%s번 컴퓨터 %s자리 ↔ %s자리 (이제 %s자리 = %s, %s자리 = %s)',
        v_pc.no, p_a, p_b,
        p_a, case when v_b is null then '빈 자리' else _acc_label(v_b) end,
        p_b, case when v_a is null then '빈 자리' else _acc_label(v_a) end), v_pc.team_id);
end $$;

-- ============================================================ 근무자 관리
-- 총관리자: 누구든(총관리자 자신 제외) 역할, 팀, 권한을 바꿀 수 있다.
-- 관리자: 맡은 팀의 근무자만. 자기가 가진 권한까지만 켜고 끌 수 있고,
--         가입 승인과 팀 바꾸기는 '팀 배정' 권한이 있을 때 맡은 팀으로만.
create or replace function public.save_profile(p jsonb) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_id    uuid := (p ->> 'id')::uuid;
    v_role  text := p ->> 'role';
    v_me    profiles%rowtype;
    v_cur   profiles%rowtype;
    v_teams bigint[];
    v_old   bigint[];
    v_super boolean;
begin
    select * into v_me from profiles where id = auth.uid();
    if not found or v_me.role not in ('super', 'admin') then raise exception '관리자만 할 수 있어요.'; end if;
    v_super := v_me.role = 'super';
    select * into v_cur from profiles where id = v_id for update;
    if not found then raise exception '없는 사용자예요. 새로고침하세요.'; end if;
    if v_id = auth.uid() then raise exception '자기 자신의 역할과 권한은 바꿀 수 없어요.'; end if;
    if v_cur.role = 'super' then raise exception '총관리자는 바꿀 수 없어요.'; end if;
    if v_cur.role = 'agent' then raise exception 'PC 실행기 계정은 여기서 바꿀 수 없어요.'; end if;
    if v_role is null or v_role not in ('admin', 'worker', 'pending') then raise exception '알 수 없는 역할이에요.'; end if;

    select coalesce(array_agg(distinct x::bigint order by x::bigint), '{}') into v_teams
      from jsonb_array_elements_text(coalesce(p -> 'teams', '[]'::jsonb)) x;
    select coalesce(array_agg(team_id order by team_id), '{}') into v_old from team_members where user_id = v_id;
    if v_role = 'pending' then v_teams := '{}'; end if;
    if v_role = 'worker' and cardinality(v_teams) <> 1 then raise exception '근무자는 팀을 하나 정해야 해요.'; end if;
    if v_role = 'admin' and cardinality(v_teams) = 0 then raise exception '관리자가 맡을 팀을 하나 이상 정하세요.'; end if;
    if exists (select 1 from unnest(v_teams) t where not exists (select 1 from teams where id = t)) then
        raise exception '없는 팀이에요. 새로고침하세요.';
    end if;

    if not v_super then
        if v_cur.role = 'admin' or v_role = 'admin' then
            raise exception '관리자 지정은 총관리자만 할 수 있어요.';
        end if;
        if v_cur.role = 'pending' then
            if not has_perm('assign_team') then raise exception '가입 승인은 팀 배정 권한이 있어야 해요.'; end if;
        elsif cardinality(v_old) = 0 or exists (select 1 from unnest(v_old) t where not is_team_admin(t)) then
            raise exception '맡은 팀의 근무자만 바꿀 수 있어요.';
        end if;
        if v_teams is distinct from v_old then
            if not has_perm('assign_team') then raise exception '팀 배정 권한이 없어요.'; end if;
            if exists (select 1 from unnest(v_teams) t where not is_team_admin(t)) then
                raise exception '맡은 팀에만 넣을 수 있어요.';
            end if;
        end if;
    end if;

    update profiles set
        display_name = coalesce(nullif(trim(p ->> 'display_name'), ''), display_name),
        role = v_role,
        can_add_account = case when v_super or has_perm('add_account')
            then coalesce((p ->> 'can_add_account')::boolean, false) else v_cur.can_add_account end,
        can_edit_account = case when v_super or has_perm('edit_account')
            then coalesce((p ->> 'can_edit_account')::boolean, false) else v_cur.can_edit_account end,
        can_delete_account = case when v_super or has_perm('delete_account')
            then coalesce((p ->> 'can_delete_account')::boolean, false) else v_cur.can_delete_account end,
        can_edit_pc = case when v_super or has_perm('edit_pc')
            then coalesce((p ->> 'can_edit_pc')::boolean, false) else v_cur.can_edit_pc end,
        can_view_workplace = case when v_super or has_perm('view_workplace')
            then coalesce((p ->> 'can_view_workplace')::boolean, true) else v_cur.can_view_workplace end,
        can_view_accounts = case when v_super or has_perm('view_accounts')
            then coalesce((p ->> 'can_view_accounts')::boolean, true) else v_cur.can_view_accounts end,
        can_control_pc = case when v_super or has_perm('control_pc')
            then coalesce((p ->> 'can_control_pc')::boolean, false) else v_cur.can_control_pc end,
        can_link_agent = case when v_super or has_perm('link_agent')
            then coalesce((p ->> 'can_link_agent')::boolean, false) else v_cur.can_link_agent end,
        can_add_pc = case when v_super or has_perm('add_pc')
            then coalesce((p ->> 'can_add_pc')::boolean, false) else v_cur.can_add_pc end,
        can_delete_pc = case when v_super or has_perm('delete_pc')
            then coalesce((p ->> 'can_delete_pc')::boolean, false) else v_cur.can_delete_pc end,
        can_assign_team = case when v_super
            then v_role = 'admin' and coalesce((p ->> 'can_assign_team')::boolean, false) else v_cur.can_assign_team end
    where id = v_id;

    -- 팀 바꾸기: 빠진 팀의 열쇠도 회수
    delete from team_members where user_id = v_id and not (team_id = any (v_teams));
    insert into team_members (team_id, user_id) select t, v_id from unnest(v_teams) t on conflict do nothing;
    delete from team_keys where user_id = v_id and not (team_id = any (v_teams));

    perform _log('근무자 설정', format('%s: %s (%s)', coalesce(nullif(trim(p ->> 'display_name'), ''), v_cur.display_name),
        v_role, coalesce((select string_agg(name, ', ' order by id) from teams where id = any (v_teams)), '팀 없음')),
        case when cardinality(v_teams) = 1 then v_teams[1] end);
end $$;

-- ============================================================ 팀 관리 (총관리자)
-- p_check: 새 팀 열쇠로 만든 확인값, p_box: 새 팀 열쇠를 총관리자의 팀 암호로 잠근 것
-- 팀 암호를 바꾼 적이 있으면, 지금 팀 암호로 연 프로그램만 새 팀 열쇠를 저장할 수 있다.
-- (예전 암호로 열어 둔 프로그램이 예전 열쇠로 잠근 팀을 만들면 새 암호로 열 수 없으므로)
-- p_master = 그 프로그램이 열 때 쓴 확인값(app_settings.key_check). 팀 암호 바꾸기와 동시에 일어나지 않게 줄을 잠근다.
create or replace function public._check_master(p_master text) returns void
language plpgsql set search_path = public as $$
declare v_check text;
begin
    select value into v_check from app_settings where key = 'key_check' for share;
    if exists (select 1 from app_settings where key = 'key_changed') and p_master is distinct from v_check then
        raise exception '팀 암호가 바뀌었어요. 이 PC의 AM을 최신 버전으로 업데이트하고 다시 켠 뒤, 새 팀 암호를 입력하세요.';
    end if;
end $$;

drop function if exists public.create_team(text, text, text);
create or replace function public.create_team(p_name text, p_check text, p_box text, p_master text default null) returns bigint
language plpgsql security definer set search_path = public as $$
declare v_id bigint;
begin
    if not is_super() then raise exception '팀은 총관리자만 만들 수 있어요.'; end if;
    perform _check_master(p_master);
    if trim(coalesce(p_name, '')) = '' then raise exception '팀 이름을 입력하세요.'; end if;
    if exists (select 1 from teams where name = trim(p_name)) then raise exception '같은 이름의 팀이 이미 있어요.'; end if;
    insert into teams (name, key_check, join_code) values (trim(p_name), p_check, _new_join_code()) returning id into v_id;
    insert into team_master (team_id, box) values (v_id, p_box);
    perform _log('팀 추가', trim(p_name));
    return v_id;
end $$;

create or replace function public.rename_team(p_id bigint, p_name text) returns void
language plpgsql security definer set search_path = public as $$
declare v_old text;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    if trim(coalesce(p_name, '')) = '' then raise exception '팀 이름을 입력하세요.'; end if;
    select name into v_old from teams where id = p_id;
    if not found then raise exception '없는 팀이에요. 새로고침하세요.'; end if;
    if exists (select 1 from teams where name = trim(p_name) and id <> p_id) then raise exception '같은 이름의 팀이 이미 있어요.'; end if;
    update teams set name = trim(p_name) where id = p_id;
    perform _log('팀 이름 변경', v_old || ' → ' || trim(p_name));
end $$;

create or replace function public.delete_team(p_id bigint) returns void
language plpgsql security definer set search_path = public as $$
declare v_name text;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    select name into v_name from teams where id = p_id;
    if not found then raise exception '없는 팀이에요. 새로고침하세요.'; end if;
    if exists (select 1 from pcs where team_id = p_id) or exists (select 1 from accounts where team_id = p_id) then
        raise exception '팀에 컴퓨터나 계정이 남아 있어요. 먼저 비운 뒤 삭제하세요.';
    end if;
    if (select count(*) from teams) <= 1 then raise exception '팀이 하나는 있어야 해요.'; end if;
    -- 이 팀에만 속한 근무자는 승인 대기로 돌린다
    update profiles set role = 'pending'
     where role in ('worker', 'admin') and id in (select user_id from team_members where team_id = p_id)
       and not exists (select 1 from team_members m where m.user_id = profiles.id and m.team_id <> p_id);
    delete from teams where id = p_id;
    perform _log('팀 삭제', v_name);
end $$;

-- 총관리자 프로그램이 처음 팀 열쇠를 정하거나(확인값이 빈 팀) 팀 암호로 잠근 사본을 저장할 때
drop function if exists public.set_team_secret(bigint, text, text);
create or replace function public.set_team_secret(p_id bigint, p_check text, p_box text, p_master text default null) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    -- 이미 다 정해진 팀이면 아무것도 바꾸지 않는다 (예전 암호로 열어 둔 프로그램이 불러도 안전)
    if exists (select 1 from team_master where team_id = p_id)
       and exists (select 1 from teams where id = p_id and key_check <> '') then
        return;
    end if;
    perform _check_master(p_master);
    update teams set key_check = p_check where id = p_id and key_check = '';
    insert into team_master (team_id, box) values (p_id, p_box) on conflict (team_id) do nothing;
end $$;

-- ============================================================ 개인 열쇠와 팀 열쇠 넘겨주기
create or replace function public.register_key(p_public text, p_salt text, p_box text) returns void
language plpgsql security definer set search_path = public as $$
declare v_old text;
begin
    if auth.uid() is null or not exists (select 1 from profiles where id = auth.uid()) then
        raise exception '로그인이 필요해요.';
    end if;
    select public_key into v_old from user_keys where user_id = auth.uid();
    if v_old is distinct from p_public then
        insert into user_keys (user_id, public_key) values (auth.uid(), p_public)
        on conflict (user_id) do update set public_key = excluded.public_key, updated_at = now();
        delete from team_keys where user_id = auth.uid();  -- 예전 열쇠로 잠근 팀 열쇠는 못 쓰니 다시 받는다
    end if;
    if coalesce(p_box, '') <> '' then
        insert into user_secrets (user_id, salt, box) values (auth.uid(), p_salt, p_box)
        on conflict (user_id) do update set salt = excluded.salt, box = excluded.box;
    elsif v_old is distinct from p_public then
        delete from user_secrets where user_id = auth.uid();
    end if;
end $$;

create or replace function public.grant_team_key(p_team bigint, p_user uuid, p_public text, p_sealed text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_team_admin(p_team) then raise exception '이 팀 관리자만 할 수 있어요.'; end if;
    if not exists (select 1 from team_members where team_id = p_team and user_id = p_user) then
        raise exception '이 팀에 없는 사람이에요.';
    end if;
    if not exists (select 1 from user_keys where user_id = p_user and public_key = p_public) then
        raise exception '개인 열쇠가 바뀌었어요. 새로고침하세요.';
    end if;
    insert into team_keys (team_id, user_id, public_key, sealed) values (p_team, p_user, p_public, p_sealed)
    on conflict (team_id, user_id) do update set public_key = excluded.public_key, sealed = excluded.sealed;
end $$;

-- ============================================================ 팀 암호(총관리자) 설정
create or replace function public.set_team_key(p_salt text, p_check text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    if exists (select 1 from app_settings where key = 'key_salt') then
        raise exception '팀 암호가 이미 설정돼 있어요.';
    end if;
    insert into app_settings (key, value) values ('key_salt', p_salt), ('key_check', p_check);
    perform _log('팀 암호 설정', '');
end $$;

-- 총관리자: 팀 암호 열쇠를 로그인 비밀번호로 잠가 저장 (지금 팀 암호의 확인값과 같을 때만)
create or replace function public.set_super_secret(p_salt text, p_box text, p_check text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    if coalesce(p_salt, '') = '' or coalesce(p_box, '') not like 'enc1:_%' then
        raise exception '잠근 열쇠가 올바르지 않아요.';
    end if;
    if p_check is distinct from (select value from app_settings where key = 'key_check') then
        raise exception '팀 암호가 그 사이에 바뀌었어요. AM을 다시 켜 주세요.';
    end if;
    insert into super_secrets (user_id, salt, box, key_check) values (auth.uid(), p_salt, p_box, p_check)
    on conflict (user_id) do update set salt = excluded.salt, box = excluded.box, key_check = excluded.key_check;
end $$;

-- 팀 암호 바꾸기: 팀 열쇠는 그대로 두고, 그 열쇠를 새 암호로 다시 잠근 것(p_boxes = {팀 id: 잠근 열쇠})으로 한 번에 바꾼다.
-- 하나라도 맞지 않으면 전부 취소된다. 계정 비밀번호와 사람들에게 넘겨준 열쇠는 건드리지 않는다.
create or replace function public.change_team_key(p_old_check text, p_salt text, p_check text, p_boxes jsonb) returns void
language plpgsql security definer set search_path = public as $$
declare v_check text; v_teams bigint[]; v_given bigint[]; v_n integer;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    select value into v_check from app_settings where key = 'key_check' for update;
    if v_check is null then raise exception '팀 암호가 아직 설정되지 않았어요.'; end if;
    if v_check is distinct from p_old_check then
        raise exception '다른 PC에서 팀 암호를 이미 바꿨어요. AM을 다시 켜고 새 팀 암호를 입력하세요.';
    end if;
    if coalesce(p_salt, '') = '' or coalesce(p_check, '') not like 'enc1:_%' or p_check = v_check
       or p_boxes is null or jsonb_typeof(p_boxes) <> 'object' then
        raise exception '새 팀 암호 정보가 올바르지 않아서 바꾸지 않았어요.';
    end if;
    if exists (select 1 from jsonb_each(p_boxes) b
                where b.key !~ '^[0-9]+$' or jsonb_typeof(b.value) <> 'string' or (b.value #>> '{}') not like 'enc1:_%') then
        raise exception '새 팀 암호 정보가 올바르지 않아서 바꾸지 않았어요.';
    end if;
    if exists (select 1 from teams where key_check = '') then
        raise exception '열쇠가 아직 없는 팀이 있어요. 새로고침(F5)한 뒤 다시 하세요. (바뀐 것은 없어요)';
    end if;
    select array_agg(id order by id) into v_teams from teams;
    select array_agg(k::bigint order by k::bigint) into v_given from jsonb_object_keys(p_boxes) k;
    if v_teams is null or v_teams is distinct from v_given then
        raise exception '그 사이에 팀 목록이 바뀌었어요. 다시 해 주세요. (바뀐 것은 없어요)';
    end if;
    insert into team_master (team_id, box)
    select b.key::bigint, b.value from jsonb_each_text(p_boxes) b
    on conflict (team_id) do update set box = excluded.box;
    get diagnostics v_n = row_count;
    if v_n <> cardinality(v_teams) then raise exception '팀 열쇠를 다 바꾸지 못해서 취소했어요.'; end if;
    update app_settings set value = p_salt where key = 'key_salt';
    get diagnostics v_n = row_count;
    if v_n <> 1 then raise exception '팀 암호를 바꾸지 못해서 취소했어요.'; end if;
    update app_settings set value = p_check where key = 'key_check';
    insert into app_settings (key, value) values ('key_changed', now()::text)
    on conflict (key) do update set value = excluded.value;
    perform _log('팀 암호 변경', '');
end $$;

-- ============================================================ 게임 종류 (팀 관리자)
-- teams.games = ["메랜","플래닛", ...]  (계정 표의 닉/레벨직업/정지 열이 이 순서대로 생김)
drop function if exists public.set_games(jsonb);
create or replace function public.set_games(p_team bigint, p jsonb) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not is_team_admin(p_team) then raise exception '관리자만 할 수 있어요.'; end if;
    if jsonb_typeof(p) <> 'array' or jsonb_array_length(p) = 0 then raise exception '게임이 하나 이상 있어야 해요.'; end if;
    update teams set games = p where id = p_team;
    perform _log('게임 종류 변경', (select string_agg(x, ', ') from jsonb_array_elements_text(p) x), p_team);
end $$;

-- ============================================================ 변경 감지 (자동 새로고침용)
drop function if exists public.last_change();
create or replace function public.last_change(p_team bigint) returns bigint
language sql stable security definer set search_path = public as $$
    select case when in_team(p_team) then
        greatest(coalesce((select max(id) from audit_log where team_id = p_team), 0),
                 coalesce((select max(id) from audit_log where team_id is null), 0))
    else 0 end
$$;

-- ============================================================ 엑셀/로컬 데이터 한꺼번에 올리기 (총관리자, 팀 하나)
-- p = {"accounts":[{..., "characters":[...]}], "pcs":[{...}], "links":[{"pc_no":1,"slot":1,"acc":0}]}
drop function if exists public.import_data(jsonb);
create or replace function public.import_data(p_team bigint, p jsonb) returns integer
language plpgsql security definer set search_path = public as $$
declare
    a      jsonb;
    pc     jsonb;
    l      jsonb;
    c      jsonb;
    k      integer;
    v_id   bigint;
    ids    bigint[] := '{}';
    n_link integer := 0;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    if not exists (select 1 from teams where id = p_team) then raise exception '없는 팀이에요.'; end if;
    delete from accounts where team_id = p_team;   -- 캐릭터와 배정도 같이 지워진다
    delete from pcs where team_id = p_team;

    for a in select * from jsonb_array_elements(p -> 'accounts') loop
        insert into accounts (team_id, owner, contact, provider, login_id, login_key, password, tag,
                              mr_banned, mr_until, pl_banned, pl_until, withdrawn, note,
                              auth_blocked, other_bans, has_otp, fixed_pc)
        values (p_team, coalesce(a ->> 'owner', ''), coalesce(a ->> 'contact', ''), coalesce(a ->> 'provider', ''),
                trim(a ->> 'login_id'), lower(trim(a ->> 'login_id')), coalesce(a ->> 'password', ''),
                coalesce(a ->> 'tag', ''), coalesce((a ->> 'mr_banned')::boolean, false), coalesce(a ->> 'mr_until', ''),
                coalesce((a ->> 'pl_banned')::boolean, false), coalesce(a ->> 'pl_until', ''),
                coalesce((a ->> 'withdrawn')::boolean, false), coalesce(a ->> 'note', ''),
                coalesce((a ->> 'auth_blocked')::boolean, false), coalesce(a -> 'other_bans', '{}'::jsonb),
                coalesce((a ->> 'has_otp')::boolean, false), coalesce((a ->> 'fixed_pc')::boolean, false))
        returning id into v_id;
        ids := ids || v_id;
        k := 0;
        for c in select * from jsonb_array_elements(coalesce(a -> 'characters', '[]'::jsonb)) loop
            insert into characters (account_id, game, nickname, level_job, sort)
            values (v_id, c ->> 'game', coalesce(c ->> 'nickname', ''), coalesce(c ->> 'level_job', ''), k);
            k := k + 1;
        end loop;
    end loop;

    for pc in select * from jsonb_array_elements(p -> 'pcs') loop
        insert into pcs (team_id, no, name, remote_t, anydesk_id, anydesk_pw, vpn, ld_cloud, slot_count, note)
        values (p_team, (pc ->> 'no')::integer, coalesce(pc ->> 'name', ''), coalesce(pc ->> 'remote_t', ''),
                coalesce(pc ->> 'anydesk_id', ''), coalesce(pc ->> 'anydesk_pw', ''), coalesce(pc ->> 'vpn', ''),
                '', coalesce((pc ->> 'slot_count')::integer, 2), coalesce(pc ->> 'note', ''));
    end loop;

    for l in select * from jsonb_array_elements(p -> 'links') loop
        insert into assignments (pc_id, slot, account_id, game)
        select id, (l ->> 'slot')::integer, ids[(l ->> 'acc')::integer + 1], coalesce(l ->> 'game', '')
        from pcs where team_id = p_team and no = (l ->> 'pc_no')::integer
        on conflict do nothing;
        get diagnostics k = row_count;
        n_link := n_link + k;
    end loop;

    perform _log('데이터 올리기', format('계정 %s개, 컴퓨터 %s대, 배정 %s건',
        jsonb_array_length(p -> 'accounts'), jsonb_array_length(p -> 'pcs'), n_link), p_team);
    return n_link;
end $$;


-- ============================================================ PC 실행기 (LD CLOUD 실행기 원격 조종)
-- 각 PC의 실행기는 스스로 가입(역할 agent)하고, 관리자가 작업장의 컴퓨터와 연결해 준다.
-- 명령은 pc_commands에 쌓이고 실행기가 가져가서 실행한 뒤 결과를 적는다.
-- 자리 계정의 아이디/비번은 그 PC 실행기만 열 수 있게 잠가서 pc_creds에 둔다 (1자리 = A, 2자리 = B, 3자리부터 번호).
create table if not exists public.agents (
    user_id     uuid primary key references public.profiles(id) on delete cascade,
    pc_id       bigint unique references public.pcs(id) on delete set null,
    machine     text not null default '',      -- Windows 컴퓨터 이름
    public_key  text not null default '',      -- 계정 비번을 잠글 때 쓰는 열쇠 (P-256)
    version     text not null default '',
    last_seen   timestamptz,
    state       jsonb not null default '{}'::jsonb,   -- {"busy":true,"job":"A 로그인","last":"..."}
    devices     jsonb not null default '[]'::jsonb,   -- LD CLOUD 기기 목록 ["이름 #ID", ...]
    created_at  timestamptz not null default now()
);

-- 팀 실행 코드: 각 PC 실행기를 처음 켤 때 입력하면 그 팀 실행기가 된다 (팀 관리에서 보고 새로 만들 수 있음)
alter table public.teams add column if not exists join_code text;
create unique index if not exists teams_join_code_idx on public.teams(join_code);

create or replace function public._new_join_code() returns text
language plpgsql volatile as $$
declare
    chars text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';   -- 헷갈리는 0/O, 1/I 빼고
    c     text;
begin
    loop
        c := '';
        for i in 1..6 loop
            c := c || substr(chars, 1 + floor(random() * length(chars))::int, 1);
        end loop;
        exit when not exists (select 1 from public.teams where join_code = c);
    end loop;
    return c;
end $$;

update public.teams set join_code = public._new_join_code() where coalesce(join_code, '') = '';

-- 실행기가 속한 팀 (연결 대기 실행기를 그 팀 관리자에게만 보이게). 연결하면 그 컴퓨터의 팀
alter table public.agents add column if not exists team_id bigint references public.teams(id) on delete set null;

-- 실행기 설정 (열 클라우드, 재시작 옵션, 단축키 등). 작업장 프로그램에서만 바꾼다
alter table public.pcs add column if not exists agent_settings jsonb not null default '{}'::jsonb;
-- 실행기 MAC 고정: 실행기를 이 컴퓨터에 연결(=확인)하면 그 PC의 MAC 주소가 저장되고,
-- 그 뒤로 그 MAC의 실행기는 (다시 깔아도) 항상 이 컴퓨터로 연결된다. '' = 아직 안 정함
alter table public.pcs add column if not exists mac text not null default '';
-- 연결 안 된 실행기에 보낼 한 번짜리 요청 (지금은 'restart_agent' = 다시 켜기 → 새 버전으로 업데이트)
alter table public.agents add column if not exists poke text not null default '';

create table if not exists public.pc_creds (
    pc_id        bigint not null references public.pcs(id) on delete cascade,
    slot         integer not null,
    sealed       text not null,
    fingerprint  text not null,
    updated_at   timestamptz not null default now(),
    primary key (pc_id, slot)
);

create table if not exists public.pc_commands (
    id           bigint generated always as identity primary key,
    pc_id        bigint not null references public.pcs(id) on delete cascade,
    kind         text not null check (kind in ('start', 'restart', 'close', 'login_a', 'login_b', 'stop',
                                        'amp_run', 'amp_stop', 'map_run', 'map_stop', 'amp_folder', 'map_folder',
                                        'amp_clear', 'map_clear', 'reload_devices', 'find_ld', 'restart_agent', 'amp_find')),
    status       text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed', 'cancelled')),
    result       text not null default '',
    log          text not null default '',
    created_by   uuid,
    created_name text not null default '',
    created_at   timestamptz not null default now(),
    started_at   timestamptz,
    finished_at  timestamptz
);
create index if not exists pc_commands_pc_idx on public.pc_commands(pc_id, id);
-- 명령에 붙는 값 (예: AMP 실행 → 어느 게임의 AMP)
alter table public.pc_commands add column if not exists arg text not null default '';
-- 명령 종류가 늘어나면 제한을 다시 건다
alter table public.pc_commands drop constraint if exists pc_commands_kind_check;
alter table public.pc_commands add constraint pc_commands_kind_check check (kind in ('start', 'restart', 'close', 'login_a', 'login_b', 'stop',
                                        'amp_run', 'amp_stop', 'map_run', 'map_stop', 'amp_folder', 'map_folder',
                                        'amp_clear', 'map_clear', 'reload_devices', 'find_ld', 'restart_agent', 'amp_find',
                                        'window_show', 'window_hide', 'memreduct_run', 'memreduct_clean', 'memreduct_stop',
                                        'login_slot',     -- login_slot: arg = 자리 번호 (3자리부터 로그인)
                                        'pc_reboot',      -- pc_reboot: 그 컴퓨터를 15초 뒤 다시 시작 (실행기 26.12.8.2부터)
                                        'set_wallpaper',  -- set_wallpaper: arg = '번호|IP' → 검은 바탕 바탕화면 (실행기 26.12.8.3부터)
                                        'msw_run', 'msw_stop', 'msw_login', -- MSW PC 버전. msw_login: arg = 자리 번호 (실행기 26.12.29.1부터)
                                        'msi_stop'));     -- MSI.exe(MSW Live HUD) 종료 (실행기 27.1.2.1부터)

-- LD 클라우드 표기 '이름 #ID' 나누기
create or replace function public._cloud_id(c text) returns text
language sql immutable as $$
    select nullif(trim(split_part(coalesce(c, ''), '#', 2)), '')
$$;

create or replace function public._cloud_name(c text) returns text
language sql immutable as $$
    select trim(split_part(coalesce(c, ''), ' #', 1))
$$;

create or replace function public._agent_cloud_ids(p_devices jsonb, p_cloud text) returns text[]
language sql immutable as $$
    select array_remove(array_agg(distinct x), null) from (
        select _cloud_id(d) as x from jsonb_array_elements_text(
            case when jsonb_typeof(coalesce(p_devices, '[]'::jsonb)) = 'array' then p_devices else '[]'::jsonb end) d
        union all select _cloud_id(p_cloud)) t
$$;

-- MAC 주소 표기 맞추기: 'aa:bb:cc:dd:ee:ff' → 'AA-BB-CC-DD-EE-FF' (12자리 16진수가 아니면 '')
create or replace function public._norm_mac(m text) returns text
language sql immutable as $$
    select case when length(x) = 12 then substr(x, 1, 2) || '-' || substr(x, 3, 2) || '-' || substr(x, 5, 2) || '-'
                                         || substr(x, 7, 2) || '-' || substr(x, 9, 2) || '-' || substr(x, 11, 2)
                else '' end
      from (select upper(regexp_replace(coalesce(m, ''), '[^0-9A-Fa-f]', '', 'g')) as x) t
$$;

-- 실행기가 알려 준 이 PC의 MAC들 (대표 + 랜카드/와이파이 전부)
create or replace function public._agent_macs(p_state jsonb) returns text[]
language sql immutable as $$
    select coalesce(array_agg(distinct m) filter (where m <> ''), '{}'::text[]) from (
        select _norm_mac(p_state ->> 'mac') as m
        union all
        select _norm_mac(x) from jsonb_array_elements_text(
            case when jsonb_typeof(p_state -> 'macs') = 'array' then p_state -> 'macs' else '[]'::jsonb end) x) t
$$;

-- 이 실행기(로그인한 agent)가 연결된 컴퓨터
create or replace function public._my_agent_pc() returns bigint
language sql stable security definer set search_path = public as $$
    select pc_id from agents where user_id = auth.uid()
$$;

create or replace function public._pc_team(p bigint) returns bigint
language sql stable security definer set search_path = public as $$
    select team_id from pcs where id = p
$$;

-- 이 컴퓨터를 조종할 수 있는지: 같은 팀 + PC 조종 권한
create or replace function public._can_control(p bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select is_super() or (in_team(_pc_team(p)) and has_perm('control_pc'))
$$;

-- 이 팀의 실행기를 연결·정리할 수 있는지: 그 팀 관리자, 또는 '실행기 연결' 권한이 있는 그 팀 사람
create or replace function public._can_link(t bigint) returns boolean
language sql stable security definer set search_path = public as $$
    select t is not null and (is_team_admin(t) or (in_team(t) and has_perm('link_agent')))
$$;

alter table public.agents       enable row level security;
alter table public.pc_creds     enable row level security;
alter table public.pc_commands  enable row level security;

drop policy if exists agents_read on public.agents;
create policy agents_read on public.agents for select to authenticated
    using (user_id = auth.uid()
           or (pc_id is null and (is_super() or (team_id is not null and _can_link(team_id))))
           or (pc_id is not null and (_pc_visible(_pc_team(pc_id)) or _can_control(pc_id))));

drop policy if exists pc_creds_read on public.pc_creds;
create policy pc_creds_read on public.pc_creds for select to authenticated
    using (pc_id = _my_agent_pc() or _can_control(pc_id) or _can_link(_pc_team(pc_id)));

drop policy if exists pc_commands_read on public.pc_commands;
create policy pc_commands_read on public.pc_commands for select to authenticated
    using (pc_id = _my_agent_pc() or _pc_visible(_pc_team(pc_id)) or _can_control(pc_id));

-- 실행기: 처음 켤 때와 열쇠가 바뀔 때 등록
create or replace function public.agent_register(p_machine text, p_public text, p_version text) returns void
language plpgsql security definer set search_path = public as $$
declare v_old agents%rowtype;
begin
    if my_role() is distinct from 'agent' then raise exception 'PC 실행기 계정만 할 수 있어요.'; end if;
    select * into v_old from agents where user_id = auth.uid();
    insert into agents (user_id, machine, public_key, version, last_seen)
    values (auth.uid(), coalesce(p_machine, ''), coalesce(p_public, ''), coalesce(p_version, ''), now())
    on conflict (user_id) do update set machine = excluded.machine, public_key = excluded.public_key,
        version = excluded.version, last_seen = now();
    -- 열쇠가 바뀌면 예전 열쇠로 잠근 계정은 못 여니 지운다 (작업장 프로그램이 다시 잠가서 올림)
    if v_old.pc_id is not null and v_old.public_key is distinct from p_public then
        delete from pc_creds where pc_id = v_old.pc_id;
    end if;
end $$;

-- 실행기: 주기적으로 상태를 알리고, 설정과 다음 명령을 받는다
-- 돌려주는 값: {"pc_id":..,"pc_no":..,"pc_name":..,"settings":{..},"creds":"지문들","command":{"id":..,"kind":".."} 또는 null}
create or replace function public.agent_sync(p_state jsonb, p_devices jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
    v_ag      agents%rowtype;
    v_pc      pcs%rowtype;
    v_cmd     pc_commands%rowtype;
    v_cloud   text;
    v_cid     text;
    v_cands   bigint[];
    v_changed bigint;
    v_ids     text[];
    v_teams   bigint[];
    v_macs    text[];
    v_mpc     bigint;
begin
    if my_role() is distinct from 'agent' then raise exception 'PC 실행기 계정만 할 수 있어요.'; end if;
    update agents set last_seen = now(), state = coalesce(p_state, state),
        devices = case when p_devices is null or jsonb_typeof(p_devices) <> 'array' or jsonb_array_length(p_devices) = 0
                       then devices else p_devices end
    where user_id = auth.uid() returning * into v_ag;
    if not found then raise exception '먼저 등록해야 해요.'; end if;
    v_cloud := v_ag.state -> 'cfg' ->> 'cloud';
    v_cid := _cloud_id(v_cloud);
    -- MAC 고정이 가장 먼저: 이 PC의 MAC이 저장된 컴퓨터가 있으면 그 컴퓨터로 (지금 다른 곳에 붙어 있어도 옮김).
    -- 단, 같은 MAC의 다른 실행기(같은 PC에서 두 번 등록)가 이미 켜진 채 붙어 있으면 그대로 둔다 (서로 뺏지 않게)
    v_macs := _agent_macs(v_ag.state);
    if cardinality(v_macs) > 0 then
        select id into v_mpc from pcs where mac <> '' and mac = any (v_macs) order by id limit 1;
        if v_mpc is not null and v_ag.pc_id is distinct from v_mpc
           and not exists (select 1 from agents o where o.pc_id = v_mpc and o.user_id <> v_ag.user_id
                           and _agent_macs(o.state) && v_macs and o.last_seen > now() - interval '3 minutes') then
            update agents set pc_id = null where pc_id = v_mpc and user_id <> v_ag.user_id;  -- MAC 다른 실행기는 연결 대기로
            delete from pc_creds where pc_id = v_mpc;
            if v_ag.pc_id is not null then
                delete from pc_creds where pc_id = v_ag.pc_id;
                update pcs set ld_cloud = '', updated_at = now() where id = v_ag.pc_id;
            end if;
            update agents set pc_id = v_mpc, team_id = _pc_team(v_mpc) where user_id = v_ag.user_id;
            perform _log('실행기 자동 연결 (MAC)', v_ag.machine || ' → ' || _pc_no_label(v_mpc)
                         || ' (MAC ' || (select mac from pcs where id = v_mpc) || ')', _pc_team(v_mpc));
            v_ag.pc_id := v_mpc;
            v_ag.team_id := _pc_team(v_mpc);
        end if;
    end if;
    -- 팀이 아직 없으면 추측: 이 실행기의 LD 클라우드들이 어느 팀 컴퓨터(정한 클라우드/예전 클라우드)나
    -- 그 팀에 연결된 다른 실행기의 LD 목록과 겹치는지. 딱 한 팀일 때만 정한다 (아니면 총관리자가 정함)
    if v_ag.pc_id is null and v_ag.team_id is null then
        v_ids := _agent_cloud_ids(v_ag.devices, v_cloud);
        if cardinality(v_ids) > 0 then
            select array_agg(distinct t) into v_teams from (
                select p.team_id as t from pcs p
                 where _cloud_id(p.agent_settings ->> 'cloud') = any (v_ids)
                    or _cloud_id(p.agent_settings ->> 'prev_cloud') = any (v_ids)
                union
                select p.team_id from agents a join pcs p on p.id = a.pc_id
                 where a.user_id <> v_ag.user_id and _agent_cloud_ids(a.devices, a.state -> 'cfg' ->> 'cloud') && v_ids
            ) q;
            if cardinality(v_teams) = 1 then
                update agents set team_id = v_teams[1] where user_id = v_ag.user_id;
                v_ag.team_id := v_teams[1];
            end if;
        end if;
    end if;
    -- 자동 연결: 작업장 PC 조종에서 이 클라우드를 정해 둔 컴퓨터가 딱 하나 있고, 거기에 다른 실행기가 없고,
    -- 같은 클라우드를 여는 다른 연결 대기 실행기도 없으면 그 컴퓨터에 연결한다
    if v_ag.pc_id is null and v_cid is not null then
        select array_agg(id) into v_cands from pcs where _cloud_id(agent_settings ->> 'cloud') = v_cid
            and mac = ''          -- MAC이 정해진 컴퓨터는 MAC이 같은 실행기만
            and (v_ag.team_id is null or team_id = v_ag.team_id);
        if cardinality(v_cands) = 1
           and not exists (select 1 from agents where pc_id = v_cands[1])
           and not exists (select 1 from agents a where a.pc_id is null and a.user_id <> v_ag.user_id
                           and a.last_seen > now() - interval '10 minutes'
                           and _cloud_id(a.state -> 'cfg' ->> 'cloud') = v_cid) then
            update agents set pc_id = v_cands[1], team_id = _pc_team(v_cands[1]) where user_id = v_ag.user_id;
            v_ag.pc_id := v_cands[1];
            delete from pc_creds where pc_id = v_cands[1];
            perform _log('실행기 자동 연결', v_ag.machine || ' → ' || _pc_no_label(v_cands[1]) || ' (' || _cloud_name(v_cloud) || ')',
                         _pc_team(v_cands[1]));
        end if;
    end if;
    if v_ag.pc_id is null then
        -- 연결 안 된 실행기에 다시 켜기 요청이 있으면: 예전 실행기도 알아듣게 '연결된 것처럼' 다시 켜기 명령 하나만 준다
        -- (컴퓨터 번호 -1, 설정·계정 없음, 명령 번호 0 → 결과 보고는 아무 데도 안 적힘). 받으면 요청은 지운다
        if v_ag.poke = 'restart_agent' then
            update agents set poke = '' where user_id = v_ag.user_id;
            return jsonb_build_object('pc_id', -1, 'pc_no', 0, 'pc_name', '실행기 다시 켜기', 'ld_cloud', '',
                                      'team_id', v_ag.team_id, 'team_name', _team_name(v_ag.team_id),
                                      'settings', '{}'::jsonb, 'creds', '',
                                      'command', jsonb_build_object('id', 0, 'kind', 'restart_agent', 'arg', ''));
        end if;
        return jsonb_build_object('pc_id', null, 'team_id', v_ag.team_id, 'team_name', _team_name(v_ag.team_id));
    end if;
    -- 작업장 LD클라우드 칸 = 이 실행기가 실제로 여는 클라우드 (바뀌면 기록을 남겨 다른 화면도 새로고침되게)
    if _cloud_name(v_cloud) <> '' then
        update pcs set ld_cloud = _cloud_name(v_cloud), updated_at = now()
         where id = v_ag.pc_id and ld_cloud is distinct from _cloud_name(v_cloud)
        returning id into v_changed;
        if v_changed is not null then
            perform _log('실행기 클라우드', _pc_no_label(v_ag.pc_id) || ': ' || _cloud_name(v_cloud), _pc_team(v_ag.pc_id));
        end if;
    end if;
    select * into v_pc from pcs where id = v_ag.pc_id;
    -- 대기 중인 명령 하나를 가져가며 '실행 중'으로 (중지 명령이 있으면 그것 먼저)
    select * into v_cmd from pc_commands
     where pc_id = v_ag.pc_id and status = 'queued'
     order by (kind = 'stop') desc, id limit 1 for update skip locked;
    if found then
        update pc_commands set status = 'running', started_at = now() where id = v_cmd.id;
    end if;
    return jsonb_build_object(
        'pc_id', v_pc.id, 'pc_no', v_pc.no, 'pc_name', v_pc.name, 'ld_cloud', v_pc.ld_cloud,
        'settings', v_pc.agent_settings,
        'creds', coalesce((select string_agg(slot || ':' || fingerprint, ',' order by slot) from pc_creds where pc_id = v_pc.id), ''),
        'command', case when v_cmd.id is null then null
                        else jsonb_build_object('id', v_cmd.id, 'kind', v_cmd.kind, 'arg', v_cmd.arg) end);
end $$;

-- 실행기: 명령 진행 상황/결과 적기 (p_log는 덧붙일 줄)
create or replace function public.agent_report(p_id bigint, p_status text, p_result text, p_log text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if my_role() is distinct from 'agent' then raise exception 'PC 실행기 계정만 할 수 있어요.'; end if;
    if p_status not in ('running', 'done', 'failed', 'cancelled') then raise exception '알 수 없는 상태예요.'; end if;
    update pc_commands set
        status = p_status,
        result = coalesce(p_result, result),
        log = right(log || coalesce(p_log, ''), 20000),
        finished_at = case when p_status in ('done', 'failed', 'cancelled') then now() else finished_at end
    where id = p_id and pc_id = _my_agent_pc();
end $$;

-- 관리자: 실행기를 작업장 컴퓨터에 연결 (p_pc = null 이면 연결 끊기)
create or replace function public.link_agent(p_agent uuid, p_pc bigint) returns void
language plpgsql security definer set search_path = public as $$
declare
    v_ag   agents%rowtype;
    v_team bigint;
begin
    select * into v_ag from agents where user_id = p_agent for update;
    if not found then raise exception '없는 실행기예요. 새로고침하세요.'; end if;
    -- 관리자는 자기 팀 실행기만 (팀이 안 정해진 실행기는 총관리자가 먼저 팀을 정함)
    if not is_super() then
        if v_ag.team_id is null then raise exception '이 실행기는 아직 팀이 없어요. 총관리자가 먼저 팀을 정해야 해요.'; end if;
        if not _can_link(v_ag.team_id) then raise exception '다른 팀 실행기예요 (또는 실행기 연결 권한이 없어요).'; end if;
    end if;
    if v_ag.pc_id is not null and not _can_link(_pc_team(v_ag.pc_id)) then
        raise exception '이 실행기는 다른 팀 컴퓨터에 연결돼 있어요.';
    end if;
    if p_pc is not null then
        v_team := _pc_team(p_pc);
        if v_team is null then raise exception '없는 컴퓨터예요.'; end if;
        if not _can_link(v_team) then raise exception '이 팀 관리자나 실행기 연결 권한이 있는 사람만 연결할 수 있어요.'; end if;
        update agents set pc_id = null where pc_id = p_pc and user_id <> p_agent;  -- 예전 실행기는 연결 끊음
    elsif not (is_super() or (coalesce(v_ag.team_id, _pc_team(v_ag.pc_id)) is not null
                              and _can_link(coalesce(v_ag.team_id, _pc_team(v_ag.pc_id))))) then
        raise exception '관리자만 할 수 있어요.';
    end if;
    if v_ag.pc_id is not null then delete from pc_creds where pc_id = v_ag.pc_id; end if;
    if p_pc is not null then delete from pc_creds where pc_id = p_pc; end if;
    update agents set pc_id = p_pc, team_id = coalesce(v_team, team_id) where user_id = p_agent;
    -- MAC 고정: 연결 = 이 실행기가 이 컴퓨터가 맞다는 확인. 그 PC의 MAC을 저장 (다른 컴퓨터에 있던 같은 MAC은 지움).
    -- 연결을 풀면 떠나는 컴퓨터의 MAC도 지운다 (안 그러면 바로 다시 자동 연결됨)
    if v_ag.pc_id is not null and v_ag.pc_id is distinct from p_pc then
        update pcs set mac = '' where id = v_ag.pc_id;
    end if;
    if p_pc is not null then
        if cardinality(_agent_macs(v_ag.state)) > 0 then
            update pcs set mac = '' where mac = any (_agent_macs(v_ag.state)) and id <> p_pc;
            update pcs set mac = coalesce(nullif(_norm_mac(v_ag.state ->> 'mac'), ''), (_agent_macs(v_ag.state))[1])
             where id = p_pc;
        else
            update pcs set mac = '' where id = p_pc;   -- MAC을 모르는 예전 실행기: 다른 PC의 MAC이 남아 있지 않게
        end if;
    end if;
    -- 작업장 LD클라우드 칸은 실행기가 여는 클라우드만 보여준다: 떠나는 컴퓨터는 비우고, 새 컴퓨터는 그 실행기 값으로
    if v_ag.pc_id is not null and v_ag.pc_id is distinct from p_pc then
        update pcs set ld_cloud = '', updated_at = now() where id = v_ag.pc_id;
    end if;
    if p_pc is not null then
        update pcs set ld_cloud = _cloud_name(v_ag.state -> 'cfg' ->> 'cloud'), updated_at = now() where id = p_pc;
        -- 이 컴퓨터에 클라우드가 아직 안 정해져 있으면 이 실행기의 클라우드를 기억 (다음에 켜지면 자동 연결)
        if _cloud_id(v_ag.state -> 'cfg' ->> 'cloud') is not null then
            update pcs set agent_settings = coalesce(agent_settings, '{}'::jsonb)
                                           || jsonb_build_object('cloud', v_ag.state -> 'cfg' ->> 'cloud')
             where id = p_pc and coalesce(agent_settings ->> 'cloud', '') = ''
               and not exists (select 1 from pcs q where q.id <> p_pc
                               and _cloud_id(q.agent_settings ->> 'cloud') = _cloud_id(v_ag.state -> 'cfg' ->> 'cloud'));
        end if;
    end if;
    perform _log(case when p_pc is null then '실행기 연결 끊기' else '실행기 연결' end,
                 v_ag.machine || coalesce(' → ' || _pc_no_label(p_pc), ''), coalesce(v_team, _pc_team(v_ag.pc_id)));
end $$;

-- 관리자: 연결 안 된 실행기 지우기 (잘못 등록된 것)
create or replace function public.forget_agent(p_agent uuid) returns void
language plpgsql security definer set search_path = public as $$
declare v_ag agents%rowtype;
begin
    select * into v_ag from agents where user_id = p_agent;
    if not found then return; end if;
    if v_ag.pc_id is not null then raise exception '컴퓨터에 연결된 실행기는 먼저 연결을 끊으세요.'; end if;
    if not (is_super() or (v_ag.team_id is not null and _can_link(v_ag.team_id))) then
        raise exception '관리자만 할 수 있어요.';
    end if;
    delete from agents where user_id = p_agent;
end $$;

-- 총관리자: 팀 실행 코드 새로 만들기 (예전 코드는 더 이상 안 됨)
create or replace function public.new_join_code(p_team bigint) returns text
language plpgsql security definer set search_path = public as $$
declare v text;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    v := _new_join_code();
    update teams set join_code = v where id = p_team;
    if not found then raise exception '없는 팀이에요.'; end if;
    perform _log('팀 실행 코드 새로 만듦', _team_name(p_team), p_team);
    return v;
end $$;

-- 실행기: 팀 실행 코드 입력 → 그 팀 실행기가 된다. 팀 이름을 돌려준다
create or replace function public.agent_join_team(p_code text) returns text
language plpgsql security definer set search_path = public as $$
declare
    v_team teams%rowtype;
    v_ag   agents%rowtype;
begin
    if my_role() is distinct from 'agent' then raise exception 'PC 실행기 계정만 할 수 있어요.'; end if;
    select * into v_team from teams where join_code = upper(trim(coalesce(p_code, '')));
    if not found then raise exception '코드가 맞지 않아요. 관리자에게 다시 확인하세요.'; end if;
    select * into v_ag from agents where user_id = auth.uid();
    if not found then raise exception '먼저 등록해야 해요.'; end if;
    if v_ag.pc_id is not null and _pc_team(v_ag.pc_id) <> v_team.id then
        raise exception '이미 다른 팀 컴퓨터에 연결돼 있어요. 관리자가 연결을 끊은 뒤 다시 입력하세요.';
    end if;
    update agents set team_id = v_team.id where user_id = auth.uid();
    perform _log('실행기 팀 코드', v_ag.machine || ' → ' || v_team.name, v_team.id);
    return v_team.name;
end $$;

-- 총관리자: 연결 대기 실행기의 팀 정하기 (자동으로 못 정한 경우)
create or replace function public.set_agent_team(p_agent uuid, p_team bigint) returns void
language plpgsql security definer set search_path = public as $$
declare v_ag agents%rowtype;
begin
    if not is_super() then raise exception '총관리자만 할 수 있어요.'; end if;
    select * into v_ag from agents where user_id = p_agent;
    if not found then raise exception '없는 실행기예요. 새로고침하세요.'; end if;
    if v_ag.pc_id is not null then raise exception '컴퓨터에 연결된 실행기는 팀을 바꿀 수 없어요. 먼저 연결을 끊으세요.'; end if;
    update agents set team_id = p_team where user_id = p_agent;
    perform _log('실행기 팀', v_ag.machine || ' → ' || coalesce(_team_name(p_team), '팀 없음'), p_team);
end $$;

-- PC 조종: 명령 보내기
drop function if exists public.send_pc_command(bigint, text);
create or replace function public.send_pc_command(p_pc bigint, p_kind text, p_arg text default '') returns bigint
language plpgsql security definer set search_path = public as $$
declare v_id bigint;
begin
    if not _can_control(p_pc) then raise exception 'PC 조종 권한이 없어요.'; end if;
    if not exists (select 1 from agents where pc_id = p_pc) then raise exception '이 컴퓨터에 연결된 실행기가 없어요.'; end if;
    if p_kind = 'stop' then
        update pc_commands set status = 'cancelled', finished_at = now(), result = '중지 요청으로 취소'
         where pc_id = p_pc and status = 'queued';
    elsif exists (select 1 from pc_commands where pc_id = p_pc and status = 'queued' and kind = p_kind
                  and arg = coalesce(p_arg, '')) then
        raise exception '같은 명령이 이미 기다리고 있어요.';
    end if;
    insert into pc_commands (pc_id, kind, arg, created_by, created_name)
    values (p_pc, p_kind, coalesce(p_arg, ''), auth.uid(), coalesce((select display_name from profiles where id = auth.uid()), ''))
    returning id into v_id;
    perform _log('PC 명령', _pc_no_label(p_pc) || ' ' || p_kind || case when coalesce(p_arg, '') <> '' then ' (' || p_arg || ')' else '' end,
                 _pc_team(p_pc));
    return v_id;
end $$;

-- 관리자: 연결 안 된 실행기 다시 켜기 (켜질 때 새 버전으로 업데이트). 연결된 실행기는 보통 명령(restart_agent)으로
create or replace function public.request_agent_restart(p_agent uuid) returns void
language plpgsql security definer set search_path = public as $$
declare v_ag agents%rowtype;
begin
    select * into v_ag from agents where user_id = p_agent;
    if not found then raise exception '없는 실행기예요. 새로고침하세요.'; end if;
    if v_ag.pc_id is not null then raise exception '연결된 실행기는 위 표에서 체크하고 [실행기 다시 켜기]를 누르세요.'; end if;
    if not (is_super() or (v_ag.team_id is not null and _can_link(v_ag.team_id))) then
        raise exception '이 팀 관리자만 할 수 있어요.';
    end if;
    update agents set poke = 'restart_agent' where user_id = p_agent;
    perform _log('실행기 다시 켜기 요청', v_ag.machine || ' (v' || v_ag.version || ', 연결 대기)', v_ag.team_id);
end $$;

-- PC 조종: 컴퓨터의 MAC 고정/지우기 (p_mac = '' 이면 지움)
create or replace function public.set_pc_mac(p_pc bigint, p_mac text) returns void
language plpgsql security definer set search_path = public as $$
declare v text := _norm_mac(p_mac);
begin
    if _pc_team(p_pc) is null then raise exception '없는 컴퓨터예요.'; end if;
    if not _can_link(_pc_team(p_pc)) then raise exception '이 팀 관리자나 실행기 연결 권한이 있는 사람만 할 수 있어요.'; end if;
    if coalesce(trim(p_mac), '') <> '' and v = '' then raise exception 'MAC 주소 형식이 잘못됐어요 (예: 00-1A-2B-3C-4D-5E).'; end if;
    if v <> '' then
        update pcs set mac = '' where mac = v and id <> p_pc;
    end if;
    update pcs set mac = v, updated_at = now() where id = p_pc;
    perform _log(case when v = '' then '실행기 MAC 지움' else '실행기 MAC 고정' end,
                 _pc_no_label(p_pc) || case when v <> '' then ' = ' || v else '' end, _pc_team(p_pc));
end $$;

-- PC 조종: 실행기 설정 바꾸기
create or replace function public.set_agent_settings(p_pc bigint, p jsonb) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not _can_control(p_pc) then raise exception 'PC 조종 권한이 없어요.'; end if;
    if jsonb_typeof(p) <> 'object' then raise exception '설정 형식이 잘못됐어요.'; end if;
    update pcs set agent_settings = p, updated_at = now() where id = p_pc;
    perform _log('실행기 설정', _pc_no_label(p_pc), _pc_team(p_pc));
end $$;

-- 자리 계정을 그 PC 실행기 열쇠로 잠가서 올리기 (작업장 프로그램이 자동으로 함). p_sealed = '' 이면 지움
create or replace function public.set_pc_creds(p_pc bigint, p_slot integer, p_sealed text, p_fp text) returns void
language plpgsql security definer set search_path = public as $$
begin
    if not (_can_control(p_pc) or _can_link(_pc_team(p_pc))) then raise exception 'PC 조종 권한이 없어요.'; end if;
    if coalesce(p_sealed, '') = '' then
        delete from pc_creds where pc_id = p_pc and slot = p_slot;
    else
        insert into pc_creds (pc_id, slot, sealed, fingerprint) values (p_pc, p_slot, p_sealed, p_fp)
        on conflict (pc_id, slot) do update set sealed = excluded.sealed, fingerprint = excluded.fingerprint, updated_at = now();
    end if;
end $$;

-- 실행기: 잠긴 자리 계정 받기
create or replace function public.agent_creds() returns jsonb
language sql stable security definer set search_path = public as $$
    select coalesce(jsonb_agg(jsonb_build_object('slot', slot, 'sealed', sealed, 'fingerprint', fingerprint) order by slot), '[]'::jsonb)
      from pc_creds where pc_id = _my_agent_pc() and my_role() = 'agent'
$$;

-- 연결된 실행기는 그 컴퓨터의 팀 (여러 번 실행해도 안전)
update public.agents a set team_id = p.team_id from public.pcs p
 where a.pc_id = p.id and a.team_id is distinct from p.team_id;

-- 한 번만: 모든 팀의 게임 목록에 '어스' 넣기 (나중에 게임 종류 관리에서 빼면 다시 안 생김)
alter table public.teams alter column games set default '["메랜","플래닛","어스","바람","아르테일"]'::jsonb;
do $$
begin
    if not exists (select 1 from public.app_settings where key = 'game_earth_added') then
        update public.teams set games = games || '["어스"]'::jsonb where not games @> '["어스"]'::jsonb;
        insert into public.app_settings (key, value) values ('game_earth_added', '1');
    end if;
end $$;

-- 한 번만: 모든 팀의 게임 목록에 '바람'(바람의나라) 넣기 (빼면 다시 안 생김)
do $$
begin
    if not exists (select 1 from public.app_settings where key = 'game_baram_added') then
        update public.teams set games = games || '["바람"]'::jsonb where not games @> '["바람"]'::jsonb;
        insert into public.app_settings (key, value) values ('game_baram_added', '1');
    end if;
end $$;

-- 한 번만: 모든 팀의 게임 목록에 '아르테일' 넣기 (빼면 다시 안 생김)
do $$
begin
    if not exists (select 1 from public.app_settings where key = 'game_artale_added') then
        update public.teams set games = games || '["아르테일"]'::jsonb where not games @> '["아르테일"]'::jsonb;
        insert into public.app_settings (key, value) values ('game_artale_added', '1');
    end if;
end $$;

-- 한 번만: 작업장 LD클라우드 칸을 엑셀 값 대신 실행기가 여는 클라우드로 바꾼다
do $$
begin
    if not exists (select 1 from public.app_settings where key = 'ld_cloud_from_agents') then
        update public.pcs p set ld_cloud = coalesce((select public._cloud_name(a.state -> 'cfg' ->> 'cloud')
                                                     from public.agents a where a.pc_id = p.id), '')
         where true;
        insert into public.app_settings (key, value) values ('ld_cloud_from_agents', '1');
    end if;
end $$;

-- 실행기가 명령을 바로 알 수 있게 (Supabase Realtime). 시험용 DB처럼 없으면 건너뛴다
do $$
begin
    if exists (select 1 from pg_publication where pubname = 'supabase_realtime')
       and not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and tablename = 'pc_commands') then
        alter publication supabase_realtime add table public.pc_commands;
    end if;
end $$;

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

-- ============================================================ 테이블 접근 권한
-- 프로젝트 생성 시 'Grant API access to new tables automatically'를 끈 경우에도 동작하도록 직접 지정한다.
-- 로그인한 사용자(authenticated)는 읽기만 가능(실제로 보이는 행은 위의 RLS가 결정), 로그인 안 한 사용자(anon)는 접근 불가.
grant usage on schema public to authenticated;
revoke all on public.profiles, public.teams, public.team_master, public.team_members, public.user_keys,
              public.user_secrets, public.super_secrets, public.team_keys, public.pcs, public.accounts, public.characters,
              public.assignments, public.audit_log, public.app_settings, public.character_images,
              public.agents, public.pc_creds, public.pc_commands,
              public.team_schedules, public.team_schedule_backups from anon, authenticated;
grant select on public.profiles, public.teams, public.team_master, public.team_members, public.user_keys,
                public.user_secrets, public.super_secrets, public.team_keys, public.pcs, public.accounts, public.characters,
                public.assignments, public.audit_log, public.app_settings, public.character_images,
                public.agents, public.pc_creds, public.pc_commands,
                public.team_schedules, public.team_schedule_backups to authenticated;

-- ============================================================ 실행 권한
revoke execute on all functions in schema public from public, anon;
grant execute on function
    public.my_role(), public.is_super(), public.is_admin(), public.is_member(), public.in_team(bigint),
    public.is_team_admin(bigint), public.has_perm(text), public._acc_visible(bigint, timestamptz),
    public.can_see_account(bigint), public._pc_visible(bigint), public.owns_pc(bigint),
    public._shares_team(uuid), public._can_see_profile(uuid),
    public.save_account(jsonb), public.delete_account(bigint), public.approve_delete(bigint), public.reject_delete(bigint),
    public.save_pc(jsonb), public.delete_pc(bigint), public.swap_pc_numbers(bigint, bigint),
    public.assign_account(bigint, integer, bigint, text), public.unassign_slot(bigint, integer, bigint, text),
    public.move_account(bigint, bigint, integer, bigint, integer),
    public.swap_slots(bigint, integer, integer, bigint, bigint, text, text),
    public.set_slot_game(bigint, integer, bigint, text, text), public.set_char_image(bigint, text),
    public.save_profile(jsonb), public.create_team(text, text, text, text), public.rename_team(bigint, text),
    public.delete_team(bigint), public.set_team_secret(bigint, text, text, text),
    public.register_key(text, text, text), public.grant_team_key(bigint, uuid, text, text),
    public.set_team_key(text, text), public.change_team_key(text, text, text, jsonb), public.set_games(bigint, jsonb),
    public.set_super_secret(text, text, text),
    public.last_change(bigint), public.import_data(bigint, jsonb),
    public._my_agent_pc(), public._pc_team(bigint), public._can_control(bigint), public._cloud_id(text), public._cloud_name(text),
    public.agent_register(text, text, text), public.agent_sync(jsonb, jsonb), public.agent_report(bigint, text, text, text),
    public.link_agent(uuid, bigint), public.forget_agent(uuid), public.send_pc_command(bigint, text, text),
    public.set_agent_team(uuid, bigint), public._agent_cloud_ids(jsonb, text),
    public.new_join_code(bigint), public.agent_join_team(text),
    public.set_agent_settings(bigint, jsonb), public.set_pc_creds(bigint, integer, text, text), public.agent_creds(),
    public._norm_mac(text), public._agent_macs(jsonb), public.set_pc_mac(bigint, text),
    public.request_agent_restart(uuid), public._can_link(bigint),
    public.schedule_save(bigint, jsonb, text, jsonb), public.schedule_undo(bigint), public.schedule_set(bigint, text, jsonb, text)
to authenticated;
