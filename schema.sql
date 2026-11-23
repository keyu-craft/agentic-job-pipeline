-- Opportunity Desk schema for Supabase.
-- The dashboard uses the public anon key, so these policies allow public read/write access.
-- Only use this setup for data you are comfortable exposing publicly.

create table if not exists public.opportunities (
    id text primary key,
    tier integer not null check (tier in (1, 2)),
    title text not null,
    company text not null,
    location text not null,
    country text not null,
    role_type text not null check (role_type in ('Thesis', 'Internship', 'Part-time')),
    match_score double precision,
    language text not null,
    deadline date,
    url text unique not null,
    summary text not null,
    matching_projects text[] not null default '{}',
    tailoring_angle text not null,
    status text not null default 'To Review',
    applied_date date,
    notes text not null default '',
    is_new boolean not null default false,
    discovered_date date
);

alter table public.opportunities enable row level security;

drop policy if exists "Public users can manage opportunities" on public.opportunities;
create policy "Public users can manage opportunities"
    on public.opportunities
    for all
    to anon, authenticated
    using (true)
    with check (true);

grant all on table public.opportunities to anon, authenticated, service_role;
