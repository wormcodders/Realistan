import argparse
import asyncio
import json
import sys
from pathlib import Path

# Allow running directly as `python scripts/migrate_sqlite_to_supabase.py`
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.services.db_migration import migrate_database


async def _run() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate local SQLite episodes/characters/scenes (+ optional Catbox media) into Supabase PostgreSQL."
    )
    parser.add_argument(
        "--source",
        default=settings.get_local_database_url(),
        help="Source SQLite database URL (defaults to local realistan.db)",
    )
    parser.add_argument(
        "--target",
        default=settings.SUPABASE_DB_URL,
        required=not bool(settings.SUPABASE_DB_URL),
        help="Target Supabase PostgreSQL connection string",
    )
    parser.add_argument(
        "--upload-media",
        action="store_true",
        help="Upload local images/audio/clips to Catbox.moe and rewrite URLs",
    )
    parser.add_argument(
        "--catbox-userhash",
        default=settings.CATBOX_USERHASH,
        help="Mandatory Catbox userhash when --upload-media is enabled",
    )

    args = parser.parse_args()
    result = await migrate_database(
        source_url=args.source,
        target_url=args.target,
        upload_media_to_catbox=args.upload_media,
        catbox_userhash=args.catbox_userhash or None,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
