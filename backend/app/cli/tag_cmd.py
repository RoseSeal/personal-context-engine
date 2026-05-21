from __future__ import annotations

import argparse
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.legacy_guard import install_legacy_guard
from app.topics.tagger import tag_conversations, upsert_topics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tag imported conversations with v0.1 topics.")
    parser.add_argument("--db-url", help="Override DATABASE_URL")
    parser.add_argument("--dry-run", action="store_true", help="Calculate topic matches without writing")
    args = parser.parse_args(argv)

    engine = create_engine(args.db_url or settings.database_url, pool_pre_ping=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(session_factory, engine)

    with session_factory() as session:
        if args.dry_run:
            print("Dry run: topics are loaded from code config; no database writes will be made.")
        else:
            topic_count = upsert_topics(session)
            print(f"Seeding topics: {topic_count} topics upserted.")

        print("Tagging conversations...")
        result = tag_conversations(session, dry_run=args.dry_run)

    print(
        "Done. "
        f"{result.total} conversations processed: "
        f"{result.tagged} tagged, {result.untagged} untagged."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
