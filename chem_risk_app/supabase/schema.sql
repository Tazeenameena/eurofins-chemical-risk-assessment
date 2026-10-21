-- =====================================================================
-- Supabase schema for the Chemical Risk Assessment app
-- Run this once: Supabase dashboard -> SQL Editor -> New query -> paste -> Run
-- Safe to run again (it only creates things that don't exist yet).
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Profiles: one row per user, holds their plan and free-trial usage
-- ---------------------------------------------------------------------
create table if not exists public.profiles (
    id               uuid primary key references auth.users (id) on delete cascade,
    email            text,
    plan             text not null default 'free' check (plan in ('free', 'pro')),
    extractions_used integer not null default 0,
    free_limit       integer not null default 3,   -- free AI extractions per user
    created_at       timestamptz not null default now()
);

alter table public.profiles enable row level security;

-- Users can READ their own profile, but can NOT change it.
-- (Plan and usage are changed only by the functions below or by you
--  in the Supabase dashboard, so nobody can give themselves 'pro'.)
drop policy if exists "read own profile" on public.profiles;
create policy "read own profile" on public.profiles
    for select using (auth.uid() = id);

-- Create a profile automatically whenever someone signs up.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    insert into public.profiles (id, email) values (new.id, new.email)
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- ---------------------------------------------------------------------
-- 2. Assessments: each user's saved risk assessments
-- ---------------------------------------------------------------------
create table if not exists public.assessments (
    id             bigint generated always as identity primary key,
    user_id        uuid not null default auth.uid() references auth.users (id) on delete cascade,
    product_name   text not null,
    manufacturer   text not null,
    risk_rating    text not null,
    template_name  text not null,
    data_json      jsonb not null,
    created_at     timestamptz not null default now()
);

create index if not exists ix_assessments_user_created
    on public.assessments (user_id, created_at desc);

alter table public.assessments enable row level security;

-- Each user can only see, add and delete THEIR OWN assessments.
drop policy if exists "own assessments select" on public.assessments;
create policy "own assessments select" on public.assessments
    for select using (auth.uid() = user_id);

drop policy if exists "own assessments insert" on public.assessments;
create policy "own assessments insert" on public.assessments
    for insert with check (auth.uid() = user_id);

drop policy if exists "own assessments delete" on public.assessments;
create policy "own assessments delete" on public.assessments
    for delete using (auth.uid() = user_id);

-- ---------------------------------------------------------------------
-- 3. Free-trial counter
-- Called by the app before each AI extraction. The limit lives in the
-- user's profile row (free_limit), so users cannot pass their own limit.
-- Returns TRUE and counts
-- one use if the user is allowed, FALSE if the free limit is reached.
-- Runs on the server, so users cannot fake or reset their usage.
-- ---------------------------------------------------------------------
create or replace function public.use_extraction()
returns boolean
language plpgsql
security definer set search_path = public
as $$
declare
    p public.profiles;
begin
    select * into p from public.profiles where id = auth.uid() for update;
    if not found then
        return false;
    end if;
    if p.plan = 'free' and p.extractions_used >= p.free_limit then
        return false;
    end if;
    update public.profiles
       set extractions_used = extractions_used + 1
     where id = auth.uid();
    return true;
end;
$$;

revoke all on function public.use_extraction() from public, anon;
grant execute on function public.use_extraction() to authenticated;

-- ---------------------------------------------------------------------
-- 4. Stripe subscriptions
-- The same statements live in supabase/stripe.sql (for existing projects).
-- Written only by the stripe-webhook Edge Function, never by users.
-- ---------------------------------------------------------------------
alter table public.profiles
    add column if not exists stripe_customer_id     text,
    add column if not exists stripe_subscription_id text,
    add column if not exists subscription_status    text;

create unique index if not exists ux_profiles_stripe_customer
    on public.profiles (stripe_customer_id)
    where stripe_customer_id is not null;
