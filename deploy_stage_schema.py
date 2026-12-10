import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.engine import URL, make_url


PROJECT_DIR = Path(__file__).resolve().parent


def schema_dump(database_url):
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("Expected a PostgreSQL database URL")

    # pg_dump accepts a libpq URL. Pass credentials in the child environment.
    dump_env = os.environ.copy()
    if url.password is not None:
        dump_env["PGPASSWORD"] = url.password
    dump_url = URL.create(
        "postgresql", username=url.username, host=url.host, port=url.port,
        database=url.database, query=url.query,
    )
    result = subprocess.run(
        [
            "pg_dump", "--schema-only", "--no-owner", "--no-privileges",
            "--exclude-table=public.alembic_version", "--no-password",
            "--dbname", dump_url.render_as_string(hide_password=False),
        ],
        env=dump_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return b"\n".join(
        line for line in result.stdout.splitlines()
        if not line.startswith((b"--", b"\\restrict ", b"\\unrestrict "))
    )


def main():
    test_url = os.environ.get("TEST_DATABASE_URL")
    stage_url = os.environ.get("STAGE_DATABASE_URL")
    if not test_url or not stage_url:
        sys.exit("Set TEST_DATABASE_URL and STAGE_DATABASE_URL")

    try:
        test_schema = schema_dump(test_url)
        if test_schema == schema_dump(stage_url):
            print("TEST and STAGE schemas match. No schema deployment needed.")
            return

        print("TEST and STAGE schemas differ. Applying Alembic migrations to STAGE.", flush=True)
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=PROJECT_DIR,
            env={**os.environ, "DATABASE_URL": stage_url},
            check=True,
        )
        if test_schema != schema_dump(stage_url):
            sys.exit("STAGE still differs from TEST after Alembic upgrade")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Schema deployment failed ({type(error).__name__})")

    print("STAGE schema matches TEST after deployment.")


if __name__ == "__main__":
    main()
