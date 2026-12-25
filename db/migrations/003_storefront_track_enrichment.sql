create table if not exists public.track_storefront_enrichment (
    track_id bigint primary key references public.tracks(id) on delete cascade,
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

create index if not exists track_storefront_enrichment_status_idx
    on public.track_storefront_enrichment(status, updated_at);

alter table public.track_storefront_enrichment enable row level security;
