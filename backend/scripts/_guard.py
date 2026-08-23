"""Refuse to run a destructive script against anything that is not the local database.

Every script in this directory reads DATABASE_URL and does exactly what it is told. That
is fine until the environment points somewhere else -- a stale .env, a copied connection
string, an SSH session in the wrong window -- at which point `--confirm` is no protection,
because the operator *did* mean to confirm. They just did not mean to do it *there*.

`--confirm` guards against an accidental run. This guards against a run against the wrong
target, which is the failure that actually destroys a production database.

The rule is an allow-list, not a block-list: these scripts may only ever touch a database
on the local machine. Blocking the one known production IP would leave a future server,
a replica, or a colleague's machine unprotected -- an allow-list is safe by default.

There is deliberately NO override flag. If you genuinely need to reset production, do it
by hand, having thought about it, with a fresh backup -- not by passing --force to a
script whose whole purpose is to delete things.

Usage -- one line, immediately after the --confirm check in main():

    from _guard import refuse_if_not_local
    refuse_if_not_local()
"""
import sys
from urllib.parse import urlparse

# Hosts that are unambiguously this machine. Anything else is refused.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}

# Named only so the error message can be specific about what was nearly hit. Absence from
# this set does NOT make a host allowed -- LOCAL_HOSTS above is what decides.
KNOWN_PRODUCTION = {"192.168.18.194", "192.168.18.193", "silkmis.assam.gov.in"}


def database_host(url: str) -> str:
    """The hostname out of a SQLAlchemy URL, with the +driver suffix stripped."""
    cleaned = url.replace("postgresql+psycopg://", "postgresql://")
    return (urlparse(cleaned).hostname or "").strip()


def refuse_if_not_local() -> None:
    """Exit non-zero unless DATABASE_URL points at a database on this machine."""
    # Imported here rather than at module scope: callers do sys.path.insert() before
    # importing this module, so `app` is not importable until that has happened.
    from app.core.config import settings

    host = database_host(settings.DATABASE_URL)

    if host in LOCAL_HOSTS:
        return

    print(f"\nREFUSING TO RUN - this script deletes data, and DATABASE_URL points at {host!r}.",
          file=sys.stderr)
    if host in KNOWN_PRODUCTION:
        print("\n  That is the PRODUCTION database. Running this would destroy live farmer,\n"
              "  FIG and submission records that are not recoverable from anywhere except\n"
              "  the most recent dump in ~/backups on the app server.", file=sys.stderr)
    else:
        print("\n  That is not a local database. These scripts are only ever meant to run\n"
              "  against your own machine.", file=sys.stderr)
    print("\n  Point DATABASE_URL in backend/.env at your local PostgreSQL and try again.\n"
          "  To work with real data locally:  python backend/scripts/sync_prod_to_local.py --confirm\n",
          file=sys.stderr)
    raise SystemExit(1)
