from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.legacy_guard import install_legacy_guard
from app.ingest.base import ParseError
from app.ingest.gemini_web import GeminiWebParser
from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.models.raw_archive_item import RawArchiveItem


@dataclass(frozen=True)
class ImportSummary:
    checksum: str
    raw_archive_status: str
    conversations_created: int = 0
    conversations_skipped: int = 0
    messages_created: int = 0
    messages_skipped: int = 0
    dry_run: bool = False


def import_gemini_web_file(
    path: Path,
    db_url: str | None = None,
    dry_run: bool = False,
    account_label: str | None = None,
) -> ImportSummary:
    if not path.exists():
        raise ParseError(f"file not found: {path}")

    checksum = _source_checksum(path)
    parse_result = GeminiWebParser(account_label=account_label).parse(path)

    if dry_run:
        return ImportSummary(
            checksum=checksum,
            raw_archive_status="dry-run",
            conversations_created=len(parse_result.conversations),
            messages_created=sum(len(conversation.messages) for conversation in parse_result.conversations),
            dry_run=True,
        )

    engine = create_engine(db_url or settings.database_url, pool_pre_ping=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(session_factory, engine)
    with session_factory() as session:
        return _import_parse_result(session, parse_result, checksum, account_label)


def _import_parse_result(
    session: Session,
    parse_result,
    checksum: str,
    account_label: str | None = None,
) -> ImportSummary:
    existing_raw_archive_id = session.scalar(
        select(RawArchiveItem.id).where(RawArchiveItem.checksum == checksum)
    )
    if existing_raw_archive_id is not None:
        return ImportSummary(checksum=checksum, raw_archive_status="already_imported")

    raw_archive_id = str(uuid4())
    summary = ImportSummary(checksum=checksum, raw_archive_status="created")

    try:
        session.add(
            RawArchiveItem(
                id=raw_archive_id,
                platform="gemini_web",
                source_type="google_takeout",
                imported_at=datetime.now(UTC),
                checksum=checksum,
                payload=parse_result.raw_payload,
                metadata_={
                    "source_filename": parse_result.source_filename,
                    **_account_metadata(account_label),
                },
            )
        )
        session.flush()

        conversations_created = 0
        conversations_skipped = 0
        messages_created = 0
        messages_skipped = 0

        for parsed_conversation in parse_result.conversations:
            conversation_id = str(uuid4())
            conversation_insert = (
                insert(Conversation)
                .values(
                    id=conversation_id,
                    platform="gemini_web",
                    source_conversation_id=parsed_conversation.source_conversation_id,
                    title=parsed_conversation.title,
                    started_at=parsed_conversation.started_at,
                    updated_at=parsed_conversation.updated_at,
                    raw_archive_id=raw_archive_id,
                    metadata_=parsed_conversation.metadata,
                )
                .on_conflict_do_nothing(
                    index_elements=["platform", "source_conversation_id"],
                )
                .returning(Conversation.id)
            )
            inserted_conversation_id = session.scalar(conversation_insert)
            if inserted_conversation_id is None:
                conversations_skipped += 1
                messages_skipped += len(parsed_conversation.messages)
                continue

            conversations_created += 1
            for parsed_message in parsed_conversation.messages:
                message_insert = (
                    insert(MessageRecord)
                    .values(
                        id=str(uuid4()),
                        conversation_id=inserted_conversation_id,
                        source_message_id=parsed_message.source_message_id,
                        timestamp=parsed_message.timestamp,
                        role=parsed_message.role,
                        content=parsed_message.content,
                        topic_ids=[],
                        importance=None,
                        metadata_=parsed_message.metadata,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["conversation_id", "source_message_id"],
                        index_where=MessageRecord.source_message_id.isnot(None),
                    )
                    .returning(MessageRecord.id)
                )
                inserted_message_id = session.scalar(message_insert)
                if inserted_message_id is None:
                    messages_skipped += 1
                else:
                    messages_created += 1

        session.commit()
    except Exception:
        session.rollback()
        raise

    return ImportSummary(
        checksum=summary.checksum,
        raw_archive_status=summary.raw_archive_status,
        conversations_created=conversations_created,
        conversations_skipped=conversations_skipped,
        messages_created=messages_created,
        messages_skipped=messages_skipped,
    )


def _source_checksum(path: Path) -> str:
    if path.is_dir():
        return _directory_checksum(path)
    return _file_checksum(path)


def _directory_checksum(path: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(file for file in path.rglob("*") if file.is_file())
    for file in files:
        relative = file.relative_to(path).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        with file.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def _file_checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _account_metadata(account_label: str | None) -> dict[str, str]:
    if account_label is None:
        return {}
    return {"account_label": account_label}


def _print_summary(path: Path, summary: ImportSummary) -> None:
    print(f"Importing: {path}")
    if summary.raw_archive_status == "already_imported":
        print(f"RawArchiveItem: already imported (checksum: {summary.checksum[:8]}), skipping.")
        return
    if summary.dry_run:
        print(f"RawArchiveItem: dry run (checksum: {summary.checksum[:8]})")
    else:
        print(f"RawArchiveItem: created (checksum: {summary.checksum[:8]})")
    print(
        "Conversations: "
        f"{summary.conversations_created} created, {summary.conversations_skipped} skipped"
    )
    print(f"Messages: {summary.messages_created:,} created, {summary.messages_skipped:,} skipped")
    print("Done.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import Gemini Web Google Takeout data.")
    parser.add_argument(
        "--file",
        required=True,
        type=Path,
        help="Gemini Web export path (ZIP, JSON, HTML, or extracted Takeout directory)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Parse and report counts without writing")
    parser.add_argument("--db-url", help="Override DATABASE_URL")
    parser.add_argument(
        "--account-label",
        help="Optional stable account label used for metadata and source ID namespacing",
    )
    args = parser.parse_args(argv)

    try:
        summary = import_gemini_web_file(
            args.file,
            db_url=args.db_url,
            dry_run=args.dry_run,
            account_label=args.account_label,
        )
    except ParseError as exc:
        print(f"Importing: {args.file}")
        print(f"ParseError: {exc}. Aborting.")
        return 1

    _print_summary(args.file, summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
