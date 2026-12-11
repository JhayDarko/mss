"""Check that the Supabase schema exists, is empty, and has RLS enabled."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from core.config import load_env_file

TABLES = ("tracks", "plays", "artists", "track_artists")


def main() -> int:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    load_env_file(env_path)
    database_url = os.environ.get("DATABASE_URL_ADMIN")
    if not database_url:
        print("DATABASE_URL_ADMIN no está configurada en el entorno ni en .env.", file=sys.stderr)
        return 2

    try:
        with (
            psycopg.connect(database_url, sslmode="require", connect_timeout=10) as connection,
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """
                select c.relname, c.relrowsecurity
                from pg_catalog.pg_class as c
                join pg_catalog.pg_namespace as n on n.oid = c.relnamespace
                where n.nspname = 'public'
                  and c.relkind = 'r'
                  and c.relname = any(%s)
                """,
                (list(TABLES),),
            )
            table_security = dict(cursor.fetchall())

            missing = [table for table in TABLES if table not in table_security]
            if missing:
                print(
                    "Faltan tablas en el esquema public: "
                    + ", ".join(missing)
                    + ". Ejecuta db/schema.sql en Supabase."
                )
                return 1

            results: list[tuple[str, int, bool]] = []
            for table in TABLES:
                cursor.execute(
                    sql.SQL("select count(*) from {}.{}").format(
                        sql.Identifier("public"),
                        sql.Identifier(table),
                    )
                )
                row_count = cursor.fetchone()[0]
                results.append((table, row_count, table_security[table]))
    except psycopg.Error:
        print(
            "No se pudo consultar Supabase. Verifica DATABASE_URL_ADMIN y la conectividad; "
            "los detalles se omiten por seguridad.",
            file=sys.stderr,
        )
        return 1

    print("Tabla          Filas  RLS")
    for table, row_count, rls_enabled in results:
        print(f"{table:<14} {row_count:<6} {'activo' if rls_enabled else 'inactivo'}")

    if any(row_count != 0 or not rls_enabled for _, row_count, rls_enabled in results):
        print("La base responde, pero las tablas deben estar vacías y tener RLS activo.")
        return 1

    print("M0: comprobación de base de datos correcta.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
