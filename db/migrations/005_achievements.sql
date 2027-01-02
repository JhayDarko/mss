create table public.artist_metric (
    artist_id bigint primary key references public.artists(id) on delete cascade,
    name text not null,
    plays bigint not null,
    active_days integer not null,
    active_months integer not null,
    first_day date not null,
    last_day date not null,
    days_to_100 integer,
    hundredth_day date,
    loyalty_years integer not null default 0,
    longest_streak integer not null,
    streak_start date,
    streak_end date,
    peak_day_plays integer not null,
    peak_day date not null,
    tracks integer not null,
    hit_tracks integer not null,
    gold_tracks integer not null,
    collaborators integer not null default 0,
    week_wins integer not null default 0,
    month_wins integer not null default 0,
    year_top10 integer not null default 0,
    year_wins integer not null default 0,
    computed_at timestamptz not null default now()
);

create table public.track_metric (
    group_id bigint primary key references public.track_group(id) on delete cascade,
    title text not null,
    artist_names text[] not null,
    plays bigint not null,
    active_days integer not null,
    active_months integer not null,
    longest_streak integer not null,
    streak_start date,
    streak_end date,
    peak_day_plays integer not null,
    peak_day date not null,
    first_day date not null,
    last_day date not null,
    computed_at timestamptz not null default now()
);

create table public.global_metric (
    id smallint primary key default 1 check (id = 1),
    history_start date,
    plays bigint not null default 0,
    artists integer not null default 0,
    tracks integer not null default 0,
    active_days integer not null default 0,
    active_years integer not null default 0,
    longest_streak integer not null default 0,
    streak_start date,
    streak_end date,
    peak_day_plays bigint not null default 0,
    peak_day date,
    devotees integer not null default 0,
    computed_at timestamptz not null default now()
);

create table public.achievement_unlock (
    entity_type text not null check (entity_type in ('artist', 'track', 'global')),
    entity_id bigint not null,
    code text not null,
    tier smallint not null check (tier between 1 and 6),
    value numeric not null,
    unlocked_on date not null,
    evidence jsonb not null default '{}'::jsonb,
    catalog_version integer not null,
    detected_at timestamptz not null default now(),
    seen_at timestamptz,
    primary key (entity_type, entity_id, code, tier)
);
create index achievement_unlock_recent_idx
    on public.achievement_unlock (detected_at desc);
create index achievement_unlock_entity_idx
    on public.achievement_unlock (entity_type, entity_id);
create index achievement_unlock_unseen_idx
    on public.achievement_unlock (seen_at)
    where seen_at is null;

create table public.achievement_stat (
    code text not null,
    tier smallint not null,
    holders integer not null,
    population integer not null,
    pct numeric(6, 3) not null,
    rarity text not null,
    record_entity_id bigint,
    record_value numeric,
    primary key (code, tier)
);

create table public.achievement_score (
    entity_type text not null check (entity_type in ('artist', 'track', 'global')),
    entity_id bigint not null,
    points integer not null,
    level smallint not null,
    medals integer not null,
    primary key (entity_type, entity_id)
);
create index achievement_score_rank_idx
    on public.achievement_score (entity_type, points desc);

create table public.achievement_tag (
    artist_id bigint not null references public.artists(id) on delete cascade,
    code text not null,
    value numeric not null,
    global_value numeric not null,
    computed_at timestamptz not null default now(),
    primary key (artist_id, code)
);

create table public.achievement_state (
    id smallint primary key default 1 check (id = 1),
    catalog_version integer not null,
    computed_for_data_version bigint,
    computed_at timestamptz
);

alter table public.artist_metric enable row level security;
alter table public.track_metric enable row level security;
alter table public.global_metric enable row level security;
alter table public.achievement_unlock enable row level security;
alter table public.achievement_stat enable row level security;
alter table public.achievement_score enable row level security;
alter table public.achievement_tag enable row level security;
alter table public.achievement_state enable row level security;
