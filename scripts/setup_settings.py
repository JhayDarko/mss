"""Initialize persistent dashboard rule settings and review decisions."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.rule_documents import rule_document_from_directory


def setup_settings(database_url: str) -> bool:
    document = rule_document_from_directory(PROJECT_ROOT / "core" / "rules")
    serialized_document = json.dumps(document, ensure_ascii=False)
    with (
        psycopg.connect(
            database_url,
            sslmode="require",
            connect_timeout=10,
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            """
            create table if not exists public.normalization_rule_config (
                singleton_id smallint primary key default 1
                    check (singleton_id = 1),
                active_rules jsonb not null,
                draft_rules jsonb not null,
                active_version bigint not null default 1,
                draft_version bigint not null default 1,
                updated_at timestamptz not null default now(),
                applied_at timestamptz not null default now()
            )
            """
        )
        cursor.execute(
            "alter table public.normalization_rule_config enable row level security"
        )
        cursor.execute(
            """
            create table if not exists public.track_review_decisions (
                track_id bigint primary key
                    references public.tracks(id) on delete cascade,
                status text not null check (status in ('accepted')),
                note text not null default '',
                updated_at timestamptz not null default now()
            )
            """
        )
        cursor.execute(
            """
            create index if not exists track_review_decisions_status_idx
                on public.track_review_decisions(status, updated_at desc)
            """
        )
        cursor.execute(
            "alter table public.track_review_decisions enable row level security"
        )
        cursor.execute(
            """
            insert into public.normalization_rule_config (
                singleton_id, active_rules, draft_rules
            )
            values (1, %s::jsonb, %s::jsonb)
            on conflict (singleton_id) do nothing
            """,
            (serialized_document, serialized_document),
        )
        return cursor.rowcount == 1


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN")
    if not database_url:
        print(
            "DATABASE_URL_ADMIN no está configurada en el entorno ni en .env.",
            file=sys.stderr,
        )
        return 2
    try:
        initialized = setup_settings(database_url)
    except (OSError, ValueError) as error:
        print(f"No se pudo validar la configuración de reglas: {error}", file=sys.stderr)
        return 1
    except psycopg.Error:
        print(
            "No se pudo inicializar Ajustes en Supabase. "
            "Verifica la conexión y el esquema; se omiten los detalles por seguridad.",
            file=sys.stderr,
        )
        return 1
    print(
        "Configuración inicializada desde core/rules."
        if initialized
        else "La configuración de Ajustes ya existía; no se modificó."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
