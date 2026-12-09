-- 총관리자가 팀 암호 없이 아이디·비밀번호만으로 열리게: 팀 암호 열쇠를 로그인 비밀번호로 잠가 두는 곳 (schema.sql에도 들어 있음)
create table if not exists public.super_secrets (
    user_id    uuid primary key references public.profiles(id) on delete cascade,
    salt       text not null default '',
    box        text not null default '',
    key_check  text not null default ''
);
alter table public.super_secrets enable row level security;
drop policy if exists super_secrets_read on public.super_secrets;
create policy super_secrets_read on public.super_secrets for select to authenticated
    using (user_id = auth.uid() and is_super());
revoke all on public.super_secrets from anon, authenticated;
grant select on public.super_secrets to authenticated;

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
revoke execute on function public.set_super_secret(text, text, text) from public, anon;
grant execute on function public.set_super_secret(text, text, text) to authenticated;
notify pgrst, 'reload schema';
