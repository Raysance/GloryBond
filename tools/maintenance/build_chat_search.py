"""Install/repair the private group history index using the archive owner's DSN."""
import argparse
import os
from pathlib import Path
import time

from dotenv import dotenv_values
import psycopg
from psycopg.rows import dict_row

from glorybond.storage.chat_search import install, populate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Also replace existing token sets")
    parser.add_argument("--batch-size", type=int, default=512, choices=range(1, 2001), metavar="1..2000")
    args = parser.parse_args()
    dsn = os.environ.get("HOK_DATABASE_DSN") or dotenv_values(os.environ.get("HOK_ENV_FILE", Path(".env")))["HOK_DATABASE_DSN"]
    start = time.monotonic()

    def progress(seen, written):
        if seen % (args.batch_size * 40) == 0:
            print(f"scanned={seen} indexed={written} elapsed={time.monotonic()-start:.1f}s", flush=True)

    with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row, autocommit=True) as conn:
        install(conn)
        seen, written = populate(conn, rebuild=args.rebuild, batch_size=args.batch_size, progress=progress)
    print(f"ready scanned={seen} indexed={written} elapsed={time.monotonic()-start:.1f}s")


if __name__ == "__main__":
    main()
