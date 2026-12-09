"""Create the Disruption Pal database and its roles on Cloud SQL. Safe to re-run.

Roles are created with SQL (not `gcloud sql users create`), because Cloud SQL
makes every gcloud-created user a member of cloudsqlsuperuser, which can create
databases and roles. Roles created here have only the privileges in roles.sql.

Run from the repository root through the Cloud SQL Auth Proxy:

    cloud-sql-proxy --gcloud-auth --port 5433 \
        cloud-project-514312:europe-west2:disruptionpal-db &
    POSTGRES_ADMIN_PASSWORD=... DB_MIGRATOR_PASSWORD=... \
    DB_APP_PASSWORD=... DB_READONLY_PASSWORD=... \
        python deploy/db/setup_roles.py --port 5433
"""

import argparse
import os
from pathlib import Path

import psycopg
from psycopg import sql

DB_NAME = "disruptionpal"
# role name -> environment variable holding its password
ROLES = {
    "migrator": "DB_MIGRATOR_PASSWORD",
    "app_rw": "DB_APP_PASSWORD",
    "app_readonly": "DB_READONLY_PASSWORD",
}
POLICY_FILE = Path(__file__).with_name("roles.sql")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5433)
    args = parser.parse_args()

    admin = {
        "host": args.host,
        "port": args.port,
        "user": "postgres",
        "password": os.environ["POSTGRES_ADMIN_PASSWORD"],
        "autocommit": True,  # CREATE DATABASE cannot run inside a transaction
    }

    with psycopg.connect(dbname="postgres", **admin) as conn:
        for role, env_var in ROLES.items():
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            # New roles default to NOSUPERUSER NOCREATEDB NOCREATEROLE.
            statement = "ALTER ROLE {} WITH LOGIN PASSWORD {}" if exists else "CREATE ROLE {} LOGIN PASSWORD {}"
            conn.execute(sql.SQL(statement).format(sql.Identifier(role), sql.Literal(os.environ[env_var])))
            print(f"{'updated' if exists else 'created'} role {role}")

        # The admin must be a member of migrator to give it the database and to
        # set default privileges for the tables migrator will create.
        conn.execute("GRANT migrator TO postgres")

        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone():
            conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO migrator").format(sql.Identifier(DB_NAME)))
            print(f"database {DB_NAME} exists, owner set to migrator")
        else:
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER migrator").format(sql.Identifier(DB_NAME)))
            print(f"created database {DB_NAME} owned by migrator")

    with psycopg.connect(dbname=DB_NAME, **admin) as conn:
        conn.execute(POLICY_FILE.read_text())
        print(f"applied {POLICY_FILE.name}")


if __name__ == "__main__":
    main()
