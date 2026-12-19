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
