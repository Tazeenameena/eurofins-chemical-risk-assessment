-- =====================================================================
-- Stripe subscriptions — run once AFTER schema.sql
-- Supabase dashboard -> SQL Editor -> New query -> paste -> Run
-- Safe to run again.
--
-- Adds the Stripe details to each user's profile. Only the
-- `stripe-webhook` Edge Function (which uses the service-role key on
-- Supabase's servers) writes these columns; users can read their own row
-- but can't change it (see "read own profile" in schema.sql).
-- =====================================================================

alter table public.profiles
    add column if not exists stripe_customer_id     text,
    add column if not exists stripe_subscription_id text,
    add column if not exists subscription_status    text;   -- active, trialing, past_due, canceled, unpaid ...

create unique index if not exists ux_profiles_stripe_customer
    on public.profiles (stripe_customer_id)
    where stripe_customer_id is not null;
