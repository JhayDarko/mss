create table tracks (
  id            bigserial primary key,
  raw_artist    text not null,
  raw_album     text,
  raw_title     text not null,
  title         text not null,
  album         text,
  review_reason text,
  unique nulls not distinct (raw_artist, raw_album, raw_title)
);

create table plays (
  id        bigserial primary key,
  played_at timestamptz not null,
  track_id  bigint not null references tracks(id),
  unique (played_at, track_id)
);
create index plays_played_at_idx on plays (played_at);
create index plays_track_idx on plays (track_id);

create table artists (
  id       bigserial primary key,
  name     text not null,
  name_key text not null unique
);

create table track_artists (
  track_id  bigint not null references tracks(id) on delete cascade,
  artist_id bigint not null references artists(id),
  role      text not null check (role in ('primary', 'featuring')),
  position  smallint not null,
  primary key (track_id, artist_id)
);
create index track_artists_artist_idx on track_artists (artist_id);

alter table tracks enable row level security;
alter table plays enable row level security;
alter table artists enable row level security;
alter table track_artists enable row level security;

create table pano_ingest_log (
    id bigserial primary key,
    received_at timestamptz not null default now(),
    listen_type text,
    artist_name text,
    track_name text,
    release_name text,
    listened_at timestamptz,
    payload jsonb not null,
    auth_valid boolean not null default false,
    status_code integer not null,
    accepted integer not null default 0,
    duplicate_plays integer not null default 0,
    error text
);
create index pano_ingest_log_received_at_idx
    on pano_ingest_log (received_at desc);
alter table pano_ingest_log enable row level security;

create table track_enrichment (
    track_id bigint primary key references tracks(id) on delete cascade,
    recording_mbid text,
    release_mbid text,
    release_group_mbid text,
    duration_ms bigint,
    release_year smallint,
    release_type text,
    caa_id bigint,
    source text not null default 'listenbrainz',
    enriched_at timestamptz not null default now()
);
create index track_enrichment_recording_mbid_idx
    on track_enrichment(recording_mbid);
create index track_enrichment_release_year_idx
    on track_enrichment(release_year);
alter table track_enrichment enable row level security;

create table track_storefront_enrichment (
    track_id bigint primary key references tracks(id) on delete cascade,
    status text not null check (
        status in ('deezer_no_match', 'matched', 'no_match', 'review')
    ),
    provider text check (provider in ('deezer', 'itunes')),
    deezer_track_id bigint,
    deezer_album_id bigint,
    deezer_artist_id bigint,
    itunes_track_id bigint,
    itunes_collection_id bigint,
    itunes_artist_id bigint,
    candidates jsonb not null default '[]'::jsonb,
    reason text not null default '',
    deezer_checked_at timestamptz,
    itunes_checked_at timestamptz,
    updated_at timestamptz not null default now(),
    check (status <> 'matched' or provider is not null)
);
create index track_storefront_enrichment_status_idx
    on track_storefront_enrichment(status, updated_at);
alter table track_storefront_enrichment enable row level security;

create table artist_enrichment (
    artist_id bigint primary key references artists(id) on delete cascade,
    artist_mbid text,
    area text,
    artist_type text,
    begin_year smallint,
    end_year smallint,
    gender text,
    country text,
    disambiguation text,
    artist_aliases jsonb not null default '[]'::jsonb,
    artist_tags jsonb not null default '[]'::jsonb,
    source text not null default 'listenbrainz',
    enriched_at timestamptz not null default now()
);
create index artist_enrichment_artist_mbid_idx
    on artist_enrichment(artist_mbid);
alter table artist_enrichment enable row level security;

create table track_tags (
    track_id bigint not null references tracks(id) on delete cascade,
    tag text not null,
    genre_mbid text,
    source_count integer not null default 1,
    primary key (track_id, tag)
);
create index track_tags_tag_idx on track_tags(tag);
alter table track_tags enable row level security;

create table normalization_rule_config (
    singleton_id smallint primary key default 1 check (singleton_id = 1),
    active_rules jsonb not null,
    draft_rules jsonb not null,
    active_version bigint not null default 1,
    draft_version bigint not null default 1,
    updated_at timestamptz not null default now(),
    applied_at timestamptz not null default now()
);
alter table normalization_rule_config enable row level security;

create table track_review_decisions (
    track_id bigint primary key references tracks(id) on delete cascade,
    status text not null check (status in ('accepted')),
    note text not null default '',
    updated_at timestamptz not null default now()
);
create index track_review_decisions_status_idx
    on track_review_decisions(status, updated_at desc);
alter table track_review_decisions enable row level security;

create table metadata_enrichment_reviews (
    id bigserial primary key,
    entity_type text not null check (entity_type in ('track', 'artist')),
    entity_id bigint not null,
    display_name text not null,
    query_context jsonb not null default '{}'::jsonb,
    candidates jsonb not null default '[]'::jsonb,
    reason text not null,
    status text not null default 'pending'
        check (status in ('pending', 'accepted', 'dismissed', 'no_match')),
    selected_mbid text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    resolved_at timestamptz,
    unique (entity_type, entity_id)
);
create index metadata_enrichment_reviews_status_idx
    on metadata_enrichment_reviews(status, entity_type, created_at);
alter table metadata_enrichment_reviews enable row level security;

create table musicbrainz_enrichment_queue (
    id bigserial primary key,
    entity_type text not null check (entity_type in ('track', 'artist')),
    entity_id bigint not null,
    priority bigint not null default 0,
    attempts integer not null default 0,
    available_at timestamptz not null default now(),
    locked_until timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (entity_type, entity_id)
);
create index musicbrainz_queue_available_idx
    on musicbrainz_enrichment_queue(available_at, created_at desc);
alter table musicbrainz_enrichment_queue enable row level security;

create table musicbrainz_request_state (
    singleton_id smallint primary key default 1 check (singleton_id = 1),
    last_request_at timestamptz not null
);
insert into musicbrainz_request_state (singleton_id, last_request_at)
values (1, now() - interval '2 seconds')
on conflict (singleton_id) do nothing;
alter table musicbrainz_request_state enable row level security;

create table stats_meta (
    id smallint primary key default 1 check (id = 1),
    data_version bigint not null default 1,
    history_version bigint not null default 1
);
insert into stats_meta (id) values (1) on conflict (id) do nothing;
alter table stats_meta enable row level security;

create table api_cache (
    cache_key text primary key,
    scope text not null check (scope in ('data', 'history')),
    version bigint not null,
    payload jsonb not null,
    computed_at timestamptz not null default now()
);
create index api_cache_computed_at_idx on api_cache (computed_at);
alter table api_cache enable row level security;

create table track_group (
    id bigserial primary key,
    title_key text not null,
    artist_keys text[] not null,
    title text not null,
    artist_names text[] not null,
    unique (title_key, artist_keys)
);

create table track_group_map (
    track_id bigint primary key references tracks(id) on delete cascade,
    group_id bigint not null references track_group(id)
);

create table daily_total (
    day date primary key,
    plays bigint not null
);

create table daily_hour (
    day date not null,
    hour smallint not null check (hour between 0 and 23),
    plays bigint not null,
    primary key (day, hour)
);

create table daily_artist (
    day date not null,
    artist_id bigint not null references artists(id),
    role text not null check (role in ('primary', 'featuring')),
    plays bigint not null,
    primary key (day, artist_id, role)
);
create index daily_artist_artist_idx on daily_artist (artist_id, day);

create table daily_artist_group (
    day date not null,
    artist_id bigint not null references artists(id),
    role text not null check (role in ('primary', 'featuring')),
    group_id bigint not null references track_group(id),
    plays bigint not null,
    primary key (day, artist_id, role, group_id)
);

create table daily_artist_album (
    day date not null,
    artist_id bigint not null references artists(id),
    role text not null check (role in ('primary', 'featuring')),
    album_key text not null,
    primary key (day, artist_id, role, album_key)
);

create table daily_album_group (
    day date not null,
    album_key text not null,
    group_id bigint not null references track_group(id),
    primary key (day, album_key, group_id)
);

create table daily_discovery (
    day date primary key,
    plays bigint not null
);

create table daily_group (
    day date not null,
    group_id bigint not null references track_group(id),
    title text not null,
    plays bigint not null,
    primary key (day, group_id)
);
create index daily_group_group_idx on daily_group (group_id, day);

create table daily_album (
    day date not null,
    album_key text not null,
    album_name text not null,
    album_sort_key text not null,
    plays bigint not null,
    primary key (day, album_key)
);
create index daily_album_key_idx on daily_album (album_key, day);

create table period_report (
    period text not null check (period in ('week', 'month', 'quarter', 'year')),
    period_start date not null,
    plays bigint not null,
    active_days bigint not null,
    artists bigint not null,
    tracks bigint not null,
    albums bigint not null,
    top_artist_id bigint references artists(id),
    top_artist_plays bigint,
    top_group_id bigint references track_group(id),
    top_group_title text,
    top_group_plays bigint,
    top_album_key text,
    top_album_name text,
    top_album_plays bigint,
    primary key (period, period_start)
);

create table stats_rollup_state (
    singleton_id smallint primary key default 1 check (singleton_id = 1),
    timezone_name text not null,
    refreshed_at timestamptz not null default now()
);

create table play_session (
    started_at timestamptz primary key,
    ended_at timestamptz not null,
    plays bigint not null,
    span_seconds bigint not null
);
create index play_session_started_at_idx on play_session (started_at);

create table total_artist (
    artist_id bigint not null references artists(id),
    role text not null check (role in ('all', 'primary', 'featuring')),
    plays bigint not null,
    active_days bigint not null,
    tracks bigint not null,
    albums bigint not null,
    primary key (artist_id, role)
);

create table total_group (
    group_id bigint primary key references track_group(id),
    plays bigint not null,
    active_days bigint not null
);

create table total_album (
    album_key text primary key,
    album_name text not null,
    plays bigint not null,
    active_days bigint not null,
    tracks bigint not null
);

create table stats_rollup_totals (
    singleton_id smallint primary key default 1 check (singleton_id = 1),
    total_plays bigint not null,
    active_days bigint not null,
    unique_tracks bigint not null,
    unique_artists bigint not null,
    unique_albums bigint not null,
    first_play timestamptz,
    last_play timestamptz,
    discovery_plays bigint not null,
    top10_artist_plays bigint not null,
    single_track_artists bigint not null,
    median_plays_per_active_day double precision not null
);

alter table track_group enable row level security;
alter table track_group_map enable row level security;
alter table daily_total enable row level security;
alter table daily_hour enable row level security;
alter table daily_artist enable row level security;
alter table daily_artist_group enable row level security;
alter table daily_artist_album enable row level security;
alter table daily_album_group enable row level security;
alter table daily_discovery enable row level security;
alter table daily_group enable row level security;
alter table daily_album enable row level security;
alter table period_report enable row level security;
alter table stats_rollup_state enable row level security;
alter table play_session enable row level security;
alter table total_artist enable row level security;
alter table total_group enable row level security;
alter table total_album enable row level security;
alter table stats_rollup_totals enable row level security;

create table artist_metric (
    artist_id bigint primary key references artists(id) on delete cascade,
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

create table track_metric (
    group_id bigint primary key references track_group(id) on delete cascade,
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
    month_wins integer not null default 0,
    year_wins integer not null default 0,
    year_top10 integer not null default 0,
    computed_at timestamptz not null default now()
);

create table album_metric (
    album_id bigint generated by default as identity primary key,
    album_key text not null unique,
    album_name text not null,
    plays bigint not null,
    active_days integer not null,
    first_day date not null,
    last_day date not null,
    computed_at timestamptz not null default now()
);

create table global_metric (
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

create table achievement_unlock (
    entity_type text not null check (entity_type in ('artist', 'track', 'album', 'global')),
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
    on achievement_unlock (detected_at desc);
create index achievement_unlock_entity_idx
    on achievement_unlock (entity_type, entity_id);
create index achievement_unlock_unseen_idx
    on achievement_unlock (seen_at)
    where seen_at is null;

create table achievement_stat (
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

create table achievement_score (
    entity_type text not null check (entity_type in ('artist', 'track', 'album', 'global')),
    entity_id bigint not null,
    points integer not null,
    level smallint not null,
    medals integer not null,
    primary key (entity_type, entity_id)
);
create index achievement_score_rank_idx
    on achievement_score (entity_type, points desc);

create table achievement_tag (
    artist_id bigint not null references artists(id) on delete cascade,
    code text not null,
    value numeric not null,
    global_value numeric not null,
    computed_at timestamptz not null default now(),
    primary key (artist_id, code)
);

create table achievement_state (
    id smallint primary key default 1 check (id = 1),
    catalog_version integer not null,
    computed_for_data_version bigint,
    computed_at timestamptz
);

alter table artist_metric enable row level security;
alter table track_metric enable row level security;
alter table album_metric enable row level security;
alter table global_metric enable row level security;
alter table achievement_unlock enable row level security;
alter table achievement_stat enable row level security;
alter table achievement_score enable row level security;
alter table achievement_tag enable row level security;
alter table achievement_state enable row level security;
