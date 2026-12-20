create table if not exists public.stats_meta (
    id smallint primary key default 1 check (id = 1),
    data_version bigint not null default 1,
    history_version bigint not null default 1
);

insert into public.stats_meta (id)
values (1)
on conflict (id) do nothing;

create table if not exists public.api_cache (
    cache_key text primary key,
    scope text not null check (scope in ('data', 'history')),
    version bigint not null,
    payload jsonb not null,
    computed_at timestamptz not null default now()
);

create index if not exists api_cache_computed_at_idx
    on public.api_cache (computed_at);

alter table public.stats_meta enable row level security;
alter table public.api_cache enable row level security;
