"""pce-import — Gemini Web Takeout HTML 导入命令（v0.2）。

写入 raw_evidence / source_event / memory_item 三层表。
v0.1 表（raw_archive_items / conversations / message_records）在 LegacyTableWriteError
保护下无法写入；本命令不引用这三张表。
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.legacy_guard import install_legacy_guard
from app.ingest.base import ParseError
from app.ingest.gemini_web import GeminiWebParser, GeminiWebParseResult
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent
from app.storage.raw_ref import write_raw

# 仓库根目录的默认 Gemini Web 导入目录
_DEFAULT_IMPORT_DIR = Path(__file__).resolve().parents[3] / "data" / "imports" / "gemini_web"


@dataclass(frozen=True)
class ImportSummaryV2:
    source_filename: str
    cutoff_source: str               # cli_override | filename | manifest | zip_mtime | unknown
    evidence_cutoff_date: datetime | None
    activities_total: int
    raw_evidence_created: int
    raw_evidence_skipped_same_cutoff: int
    source_events_upserted: int
    memory_items_upserted: int
    dry_run: bool = False


def import_gemini_web(
    path: Path,
    *,
    db_url: str | None = None,
    dry_run: bool = False,
    account_label: str | None = None,
    export_date: date | None = None,
    batch_size: int = 100,
) -> ImportSummaryV2:
    """将单个 Gemini Web Takeout 文件（zip 或目录）导入 v0.2 schema。"""
    if batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")

    parse_result = GeminiWebParser(account_label=account_label).parse(
        path, export_date_override=export_date
    )

    if dry_run:
        return ImportSummaryV2(
            source_filename=parse_result.source_filename,
            cutoff_source=parse_result.cutoff_source,
            evidence_cutoff_date=parse_result.export_cutoff,
            activities_total=len(parse_result.activities),
            raw_evidence_created=0,
            raw_evidence_skipped_same_cutoff=0,
            source_events_upserted=0,
            memory_items_upserted=0,
            dry_run=True,
        )

    engine = create_engine(db_url or settings.database_url, pool_pre_ping=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(session_factory, engine)

    re_created = 0
    re_skipped = 0
    se_upserted = 0
    mi_upserted = 0

    activities = parse_result.activities
    with session_factory() as session:
        for batch_start in range(0, len(activities), batch_size):
            batch = activities[batch_start: batch_start + batch_size]
            rc, rs, su, mu = _write_activity_batch(
                session, batch, parse_result, account_label
            )
            re_created += rc
            re_skipped += rs
            se_upserted += su
            mi_upserted += mu

    return ImportSummaryV2(
        source_filename=parse_result.source_filename,
        cutoff_source=parse_result.cutoff_source,
        evidence_cutoff_date=parse_result.export_cutoff,
        activities_total=len(activities),
        raw_evidence_created=re_created,
        raw_evidence_skipped_same_cutoff=re_skipped,
        source_events_upserted=se_upserted,
        memory_items_upserted=mi_upserted,
        dry_run=False,
    )


def _write_activity_batch(
    session,
    activities,
    parse_result: GeminiWebParseResult,
    account_label: str | None,
) -> tuple[int, int, int, int]:
    """将一批 ParsedActivity 写入三层表，单次 commit 。返回 (re_created, re_skipped, se_upserted, mi_upserted)。"""
    re_created = 0
    re_skipped = 0
    se_upserted = 0
    mi_upserted = 0

    try:
        for activity in activities:
            blob = write_raw(
                source_system="gemini_web",
                payload=activity.raw_html_fragment,
                raw_format="html",
                extension="html",
                root=None,
            )

            # 1. 检查 RawEvidence 是否已存在（同 cutoff 窗口）
            existing_re_id = _find_existing_raw_evidence(
                session,
                source_id=activity.source_id,
                export_cutoff=parse_result.export_cutoff,
            )

            if existing_re_id is not None:
                re_id = existing_re_id
                re_skipped += 1
            else:
                re_id = str(uuid4())
                re_meta = _build_re_metadata(parse_result, account_label)
                session.execute(
                    pg_insert(RawEvidence).values(
                        id=re_id,
                        source_type="ai_conversation",
                        source_system="gemini_web",
                        source_id=activity.source_id,
                        conversation_kind="chat_product",
                        occurred_at=activity.occurred_at,
                        evidence_cutoff_date=parse_result.export_cutoff,
                        raw_format=blob.raw_format,
                        is_reference_only=blob.is_reference_only,
                        raw_body=blob.raw_body,
                        raw_ref=blob.raw_ref,
                        size_bytes=blob.size_bytes,
                        checksum=blob.checksum,
                        schema_version="v0.2",
                        privacy_class="personal",
                        consent_scope=None,
                        metadata_=re_meta,
                    )
                )
                re_created += 1

            # 2. SourceEvent upsert（RETURNING id 得到实际行 id）
            se_new_id = str(uuid4())
            summary = _build_summary(activity.user_content, activity.assistant_content)
            refs = [{"type": "attachment", "href": h} for h in activity.attachments]
            se_meta: dict = {
                "generated_image_count": activity.generated_image_count,
                "attached_file_count": activity.attached_file_count,
            }
            if account_label:
                se_meta["account_label"] = account_label

            actual_se_id = session.execute(
                pg_insert(SourceEvent)
                .values(
                    id=se_new_id,
                    raw_evidence_ids=[re_id],
                    kind="gemini_activity",
                    source_system="gemini_web",
                    source_id=activity.source_id,
                    actor=account_label,
                    project=None,
                    topic_ids=[],
                    occurred_at=activity.occurred_at,
                    summary=summary,
                    entities=[],
                    refs=refs,
                    metadata_=se_meta,
                )
                .on_conflict_do_update(
                    index_elements=["source_system", "source_id"],
                    set_={
                        "raw_evidence_ids": sa.text(
                            "array(SELECT DISTINCT unnest("
                            "source_event.raw_evidence_ids || EXCLUDED.raw_evidence_ids))"
                        ),
                        "occurred_at": activity.occurred_at,
                        "captured_at": sa.text("now()"),
                        "summary": summary,
                        "refs": refs,
                        "metadata": se_meta,   # DB column name, not Python attr
                        "actor": account_label,
                    },
                )
                .returning(SourceEvent.id)
            ).scalar_one()
            se_upserted += 1

            # 3. MemoryItem upsert
            title = _extract_title(activity.user_content)
            content = (
                f"### user\n{activity.user_content}\n\n"
                f"### assistant\n{activity.assistant_content or ''}"
            )
            mi_meta: dict = {
                "generated_image_count": activity.generated_image_count,
                "attachments": activity.attachments,
            }
            if account_label:
                mi_meta["account_label"] = account_label

            session.execute(
                pg_insert(MemoryItem)
                .values(
                    id=str(uuid4()),
                    raw_evidence_ids=[re_id],
                    source_event_ids=[actual_se_id],
                    memory_type="conversation",
                    source_system="gemini_web",
                    source_id=activity.source_id,
                    title=title,
                    content=content,
                    summary=summary,
                    topic_ids=[],
                    project_ids=[],
                    importance=None,
                    privacy_class="personal",
                    evidence_cutoff_date=parse_result.export_cutoff,
                    occurred_at=activity.occurred_at,
                    metadata_=mi_meta,
                )
                .on_conflict_do_update(
                    index_elements=["source_system", "source_id"],
                    set_={
                        "raw_evidence_ids": sa.text(
                            "array(SELECT DISTINCT unnest("
                            "memory_item.raw_evidence_ids || EXCLUDED.raw_evidence_ids))"
                        ),
                        "source_event_ids": sa.text(
                            "array(SELECT DISTINCT unnest("
                            "memory_item.source_event_ids || EXCLUDED.source_event_ids))"
                        ),
                        "evidence_cutoff_date": sa.text(
                            "GREATEST(memory_item.evidence_cutoff_date, "
                            "EXCLUDED.evidence_cutoff_date)"
                        ),
                        "updated_at": sa.text("now()"),
                        "title": title,
                        "content": content,
                        "summary": summary,
                        "occurred_at": activity.occurred_at,
                        "metadata": mi_meta,   # DB column name, not Python attr
                    },
                )
            )
            mi_upserted += 1

        session.commit()
    except Exception:
        session.rollback()
        raise

    return re_created, re_skipped, se_upserted, mi_upserted


def _find_existing_raw_evidence(
    session,
    *,
    source_id: str,
    export_cutoff: datetime | None,
) -> str | None:
    """按 (gemini_web, source_id, cutoff) 查 RawEvidence；返回已有行 id 或 None。"""
    if export_cutoff is None:
        condition = (
            (RawEvidence.source_system == "gemini_web")
            & (RawEvidence.source_id == source_id)
            & RawEvidence.evidence_cutoff_date.is_(None)
        )
    else:
        condition = (
            (RawEvidence.source_system == "gemini_web")
            & (RawEvidence.source_id == source_id)
            & (RawEvidence.evidence_cutoff_date == export_cutoff)
        )
    return session.scalar(select(RawEvidence.id).where(condition))


def _build_re_metadata(
    parse_result: GeminiWebParseResult,
    account_label: str | None,
) -> dict:
    meta: dict = {
        "export_format": "google_takeout_html",
        "cutoff_source": parse_result.cutoff_source,
    }
    if account_label:
        meta["account_label"] = account_label
    if parse_result.export_cutoff is None:
        meta["cutoff_date_missing_reason"] = (
            "no_filename_match_no_manifest_no_zip_mtime"
        )
    if parse_result.cutoff_meta:
        meta.update(parse_result.cutoff_meta)
    return meta


def _build_summary(user_content: str, assistant_content: str | None) -> str:
    """§4.6 summary 截断逻辑。"""
    user_head = user_content[:200]
    assistant_head = (assistant_content or "")[:200]
    if not assistant_head:
        return user_head
    return f"{user_head}\n→\n{assistant_head}"


def _extract_title(user_content: str) -> str | None:
    """§4.6 title 提取：首行 strip 后截至 80 codepoint；空则 None。"""
    lines = user_content.splitlines()
    first = lines[0].strip() if lines else ""
    if not first:
        first = user_content.strip()
    if not first:
        return None
    return first[:80] if len(first) > 80 else first


# ---------------------------------------------------------------------------
# argparse CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import Gemini Web Takeout HTML into v0.2 schema."
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Takeout zip or extracted directory. "
             f"Defaults to scanning {_DEFAULT_IMPORT_DIR}.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Parse without writing")
    parser.add_argument("--db-url", help="Override DATABASE_URL")
    parser.add_argument(
        "--account-label",
        help="Stable label for source_id scoping and metadata",
    )
    parser.add_argument(
        "--export-date",
        metavar="YYYY-MM-DD",
        help="Override evidence_cutoff_date (CLI priority per §4.4)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Activities per DB commit (default 100)",
    )
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        print(f"Invalid --batch-size: {args.batch_size!r}. Expected a positive integer.")
        return 1

    export_date: date | None = None
    if args.export_date:
        try:
            export_date = date.fromisoformat(args.export_date)
        except ValueError:
            print(f"Invalid --export-date format: {args.export_date!r}. "
                  "Expected YYYY-MM-DD.")
            return 1

    paths: list[Path]
    if args.file is not None:
        paths = [args.file]
    else:
        scan_dir = _DEFAULT_IMPORT_DIR
        if not scan_dir.exists():
            print(f"Default import directory not found: {scan_dir}")
            print("Use --file to specify an explicit path.")
            return 1
        paths = [
            p for p in scan_dir.iterdir()
            if p.suffix.lower() == ".zip" or p.is_dir()
        ]
        if not paths:
            print(f"No zip files or directories found in {scan_dir}")
            return 0

    exit_code = 0
    for path in paths:
        try:
            summary = import_gemini_web(
                path,
                db_url=args.db_url,
                dry_run=args.dry_run,
                account_label=args.account_label,
                export_date=export_date,
                batch_size=args.batch_size,
            )
        except ParseError as exc:
            print(f"Importing: {path}")
            print(f"ParseError: {exc}. Aborting this file.")
            exit_code = 1
            continue
        _print_summary(path, summary)

    return exit_code


def _print_summary(path: Path, summary: ImportSummaryV2) -> None:
    print(f"Importing: {path}")
    if summary.dry_run:
        print(f"  DRY RUN  |  {summary.activities_total} activities parsed")
        print(f"  cutoff_source: {summary.cutoff_source}  "
              f"cutoff: {summary.evidence_cutoff_date}")
        return
    print(f"  activities : {summary.activities_total}")
    print(f"  raw_evidence: {summary.raw_evidence_created} created, "
          f"{summary.raw_evidence_skipped_same_cutoff} skipped (same cutoff)")
    print(f"  source_event: {summary.source_events_upserted} upserted")
    print(f"  memory_item : {summary.memory_items_upserted} upserted")
    print(f"  cutoff_source: {summary.cutoff_source}  "
          f"cutoff: {summary.evidence_cutoff_date}")
    print("Done.")


if __name__ == "__main__":
    sys.exit(main())
