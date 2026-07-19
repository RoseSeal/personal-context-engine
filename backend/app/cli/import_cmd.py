"""pce-import — 多平台导出导入命令（v0.2）。

子命令：gemini-web / chatgpt / claude；无子命令时按 --file 内容推断平台。
写入 raw_evidence / source_event / memory_item 三层表（经 v02_writer 共享写入器）。
v0.1 表（raw_archive_items / conversations / message_records）在 LegacyTableWriteError
保护下无法写入；本命令不引用这三张表。
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.legacy_guard import install_legacy_guard
from app.ingest.base import ParseError
from app.ingest.gemini_web import GeminiWebParser, GeminiWebParseResult
from app.ingest.v02_writer import (
    MemoryItemSpec,
    RawEvidenceSpec,
    SourceEventSpec,
    WriteCounters,
    build_summary,
    write_three_layers,
)

# 仓库根目录的默认导入目录（按平台分子目录）
_IMPORTS_ROOT = Path(__file__).resolve().parents[3] / "data" / "imports"
_DEFAULT_IMPORT_DIR = _IMPORTS_ROOT / "gemini_web"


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
    turns_total: int = 0             # gemini-web 恒为 0；chatgpt/claude 计主链 turn 总数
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


def import_chatgpt(
    path: Path,
    *,
    db_url: str | None = None,
    dry_run: bool = False,
    account_label: str | None = None,
    export_date: date | None = None,
    batch_size: int = 100,
) -> ImportSummaryV2:
    """将单个 ChatGPT data export（zip / 目录 / conversations.json）导入 v0.2 schema。"""
    from app.ingest.chatgpt import ChatgptParser

    parse_result = ChatgptParser(account_label=account_label).parse(
        path, export_date_override=export_date
    )
    return _import_conversations(
        parse_result,
        source_system="chatgpt",
        db_url=db_url,
        dry_run=dry_run,
        account_label=account_label,
        batch_size=batch_size,
    )


def import_claude(
    path: Path,
    *,
    db_url: str | None = None,
    dry_run: bool = False,
    account_label: str | None = None,
    export_date: date | None = None,
    batch_size: int = 100,
) -> ImportSummaryV2:
    """将单个 Claude data export（zip / 目录 / conversations.json）导入 v0.2 schema。"""
    from app.ingest.claude import ClaudeParser

    parse_result = ClaudeParser(account_label=account_label).parse(
        path, export_date_override=export_date
    )
    return _import_conversations(
        parse_result,
        source_system="claude",
        db_url=db_url,
        dry_run=dry_run,
        account_label=account_label,
        batch_size=batch_size,
    )


def _import_conversations(
    parse_result,
    *,
    source_system: str,
    db_url: str | None,
    dry_run: bool,
    account_label: str | None,
    batch_size: int,
) -> ImportSummaryV2:
    """ChatGPT / Claude 共用：把 ParsedConversationV2 列表经共享 writer 落三层表。"""
    if batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")

    conversations = parse_result.conversations
    turns_total = sum(len(conv.turns) for conv in conversations)

    if dry_run:
        return ImportSummaryV2(
            source_filename=parse_result.source_filename,
            cutoff_source=parse_result.cutoff_source,
            evidence_cutoff_date=parse_result.export_cutoff,
            activities_total=len(conversations),
            raw_evidence_created=0,
            raw_evidence_skipped_same_cutoff=0,
            source_events_upserted=0,
            memory_items_upserted=0,
            turns_total=turns_total,
            dry_run=True,
        )

    engine = create_engine(db_url or settings.database_url, pool_pre_ping=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(session_factory, engine)

    results = []
    with session_factory() as session:
        for batch_start in range(0, len(conversations), batch_size):
            batch = conversations[batch_start: batch_start + batch_size]
            try:
                for conv in batch:
                    results.append(
                        _write_conversation(
                            session, conv, parse_result, source_system, account_label
                        )
                    )
                session.commit()
            except Exception:
                session.rollback()
                raise

    counters = WriteCounters.aggregate(results)
    return ImportSummaryV2(
        source_filename=parse_result.source_filename,
        cutoff_source=parse_result.cutoff_source,
        evidence_cutoff_date=parse_result.export_cutoff,
        activities_total=len(conversations),
        raw_evidence_created=counters.re_created,
        raw_evidence_skipped_same_cutoff=counters.re_skipped_same_cutoff,
        source_events_upserted=counters.se_created + counters.se_updated,
        memory_items_upserted=counters.mi_created + counters.mi_updated,
        turns_total=turns_total,
        dry_run=False,
    )


def _write_conversation(
    session,
    conv,
    parse_result,
    source_system: str,
    account_label: str | None,
):
    """step-3 §4.4 三层落库映射：一条 ParsedConversationV2 → RE + N×SE + MI。"""
    skipped_count = conv.metadata.get(
        "skipped_role_count", conv.metadata.get("skipped_sender_count", 0)
    )
    re_meta: dict = {
        "export_format": f"{source_system}_data_export",
        "cutoff_source": parse_result.cutoff_source,
        "turn_count": len(conv.turns),
        "skipped_role_count": skipped_count,
    }
    if account_label:
        re_meta["account_label"] = account_label
    if parse_result.export_cutoff is None:
        re_meta["cutoff_date_missing_reason"] = (
            "no_filename_pattern_no_manifest_no_zip_mtime"
        )

    events = []
    for index, turn in enumerate(conv.turns):
        refs = [
            {"type": "attachment", "href": _attachment_href(item)}
            for item in turn.metadata.get("attachments", [])
        ]
        se_meta: dict = {"role": turn.role, "turn_index": index}
        for key in ("non_text_content_type", "non_text_content_type_unknown"):
            if key in turn.metadata:
                se_meta[key] = turn.metadata[key]
        if account_label:
            se_meta["account_label"] = account_label
        events.append(
            SourceEventSpec(
                source_id=turn.source_id,
                kind="conversation_turn",
                occurred_at=turn.occurred_at,
                actor=turn.role,
                project=None,
                summary=turn.content[:200],
                entities=[],
                refs=refs,
                metadata=se_meta,
            )
        )

    first_user = next((t for t in conv.turns if t.role == "user"), None)
    first_assistant = next((t for t in conv.turns if t.role == "assistant"), None)
    summary = (
        build_summary(first_user.content, first_assistant.content if first_assistant else None)
        if first_user is not None
        else None
    )
    content = (
        "\n\n".join(f"### {turn.role}\n{turn.content}" for turn in conv.turns)
        if conv.turns
        else None
    )
    mi_meta: dict = {
        "turn_count": len(conv.turns),
    }
    if conv.turns:
        mi_meta["first_role"] = conv.turns[0].role
        mi_meta["last_role"] = conv.turns[-1].role
    for key in ("platform_export_create_time", "platform_export_update_time", "branch_count"):
        if key in conv.metadata:
            mi_meta[key] = conv.metadata[key]
    if account_label:
        mi_meta["account_label"] = account_label

    return write_three_layers(
        session,
        raw=RawEvidenceSpec(
            source_type="ai_conversation",
            source_system=source_system,
            source_id=conv.source_id,
            conversation_kind="chat_product",
            occurred_at=conv.started_at,
            evidence_cutoff_date=parse_result.export_cutoff,
            payload=conv.raw_payload,
            raw_format=conv.raw_format,
            extension="json",
            privacy_class="personal",
            consent_scope=None,
            metadata=re_meta,
        ),
        events=events,
        memory=MemoryItemSpec(
            source_id=conv.source_id,
            memory_type="conversation",
            title=conv.title or None,   # §4.4 空字符串不伪造为标题
            content=content,
            summary=summary,
            importance=None,
            privacy_class="personal",
            occurred_at=conv.started_at,
            evidence_cutoff_date=parse_result.export_cutoff,
            metadata=mi_meta,
        ),
    )


def _attachment_href(item) -> str:
    if isinstance(item, dict):
        return str(
            item.get("file_name")
            or item.get("href")
            or item.get("url")
            or item
        )
    return str(item)


def _write_activity_batch(
    session,
    activities,
    parse_result: GeminiWebParseResult,
    account_label: str | None,
) -> tuple[int, int, int, int]:
    """将一批 ParsedActivity 经共享 writer 写入三层表，单次 commit。返回 (re_created, re_skipped, se_upserted, mi_upserted)。"""
    results = []
    try:
        for activity in activities:
            summary = build_summary(activity.user_content, activity.assistant_content)
            refs = [{"type": "attachment", "href": h} for h in activity.attachments]
            se_meta: dict = {
                "generated_image_count": activity.generated_image_count,
                "attached_file_count": activity.attached_file_count,
            }
            mi_meta: dict = {
                "generated_image_count": activity.generated_image_count,
                "attachments": activity.attachments,
            }
            if account_label:
                se_meta["account_label"] = account_label
                mi_meta["account_label"] = account_label

            result = write_three_layers(
                session,
                raw=RawEvidenceSpec(
                    source_type="ai_conversation",
                    source_system="gemini_web",
                    source_id=activity.source_id,
                    conversation_kind="chat_product",
                    occurred_at=activity.occurred_at,
                    evidence_cutoff_date=parse_result.export_cutoff,
                    payload=activity.raw_html_fragment,
                    raw_format="html",
                    extension="html",
                    privacy_class="personal",
                    consent_scope=None,
                    metadata=_build_re_metadata(parse_result, account_label),
                ),
                events=[
                    SourceEventSpec(
                        source_id=activity.source_id,
                        kind="gemini_activity",
                        occurred_at=activity.occurred_at,
                        actor=account_label,
                        project=None,
                        summary=summary,
                        entities=[],
                        refs=refs,
                        metadata=se_meta,
                    )
                ],
                memory=MemoryItemSpec(
                    source_id=activity.source_id,
                    memory_type="conversation",
                    title=_extract_title(activity.user_content),
                    content=(
                        f"### user\n{activity.user_content}\n\n"
                        f"### assistant\n{activity.assistant_content or ''}"
                    ),
                    summary=summary,
                    importance=None,
                    privacy_class="personal",
                    occurred_at=activity.occurred_at,
                    evidence_cutoff_date=parse_result.export_cutoff,
                    metadata=mi_meta,
                ),
            )
            results.append(result)

        session.commit()
    except Exception:
        session.rollback()
        raise

    counters = WriteCounters.aggregate(results)
    return (
        counters.re_created,
        counters.re_skipped_same_cutoff,
        counters.se_created + counters.se_updated,
        counters.mi_created + counters.mi_updated,
    )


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

_PLATFORM_IMPORTERS = {
    "gemini-web": import_gemini_web,
    "chatgpt": import_chatgpt,
    "claude": import_claude,
}
_PLATFORM_IMPORT_DIRS = {
    "gemini-web": _IMPORTS_ROOT / "gemini_web",
    "chatgpt": _IMPORTS_ROOT / "chatgpt",
    "claude": _IMPORTS_ROOT / "claude",
}


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Export zip / directory / json file. "
             f"Defaults to scanning {_IMPORTS_ROOT}/<platform>/.",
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
        help="Override evidence_cutoff_date (CLI priority per §4.5)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Records per DB commit (default 100)",
    )


def _infer_platform(path: Path) -> str:
    """无子命令时按 --file 内容推断平台；歧义或无法识别抛 ParseError。"""
    from app.ingest.zip_utils import list_export_members

    if path.is_file() and path.suffix.lower() == ".html":
        return "gemini-web"

    if path.is_file() and path.suffix.lower() == ".zip":
        names = list_export_members(path, "")
    elif path.is_dir():
        names = [
            str(p.relative_to(path)) for p in path.rglob("*") if p.is_file()
        ]
    else:
        raise ParseError(
            f"cannot infer platform from {path}; "
            "specify an explicit subcommand (gemini-web / chatgpt / claude)"
        )

    basenames = {Path(name).name for name in names}
    if "conversations.json" in basenames:
        has_user = "user.json" in basenames
        has_users = "users.json" in basenames
        if has_user and not has_users:
            return "chatgpt"
        if has_users and not has_user:
            return "claude"
        raise ParseError(
            f"ambiguous export at {path} (conversations.json without a unique "
            "user.json/users.json marker); specify an explicit subcommand"
        )
    if any("Gemini Apps/" in name or name.startswith("Takeout/") for name in names):
        return "gemini-web"
    raise ParseError(
        f"cannot infer platform from contents of {path}; "
        "specify an explicit subcommand (gemini-web / chatgpt / claude)"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pce-import",
        description="Import platform data exports into the v0.2 schema.",
    )
    _add_common_args(parser)
    subparsers = parser.add_subparsers(dest="platform")
    for name in _PLATFORM_IMPORTERS:
        sub = subparsers.add_parser(name, help=f"Import a {name} export")
        _add_common_args(sub)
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
    elif args.platform is not None:
        scan_dir = _PLATFORM_IMPORT_DIRS[args.platform]
        if not scan_dir.exists():
            print(f"Default import directory not found: {scan_dir}")
            print("Use --file to specify an explicit path.")
            return 1
        paths = [
            p for p in scan_dir.iterdir()
            if p.suffix.lower() in {".zip", ".json"} or p.is_dir()
        ]
        if not paths:
            print(f"No importable files found in {scan_dir}")
            return 0
    else:
        print("Nothing to import: specify a subcommand "
              "(gemini-web / chatgpt / claude) or --file.")
        return 1

    exit_code = 0
    for path in paths:
        try:
            platform = args.platform or _infer_platform(path)
            summary = _PLATFORM_IMPORTERS[platform](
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
        if summary.turns_total:
            print(f"  turns      : {summary.turns_total}")
        print(f"  cutoff_source: {summary.cutoff_source}  "
              f"cutoff: {summary.evidence_cutoff_date}")
        return
    print(f"  activities : {summary.activities_total}")
    if summary.turns_total:
        print(f"  turns      : {summary.turns_total}")
    print(f"  raw_evidence: {summary.raw_evidence_created} created, "
          f"{summary.raw_evidence_skipped_same_cutoff} skipped (same cutoff)")
    print(f"  source_event: {summary.source_events_upserted} upserted")
    print(f"  memory_item : {summary.memory_items_upserted} upserted")
    print(f"  cutoff_source: {summary.cutoff_source}  "
          f"cutoff: {summary.evidence_cutoff_date}")
    print("Done.")


if __name__ == "__main__":
    sys.exit(main())
