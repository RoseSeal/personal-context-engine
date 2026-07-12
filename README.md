# Personal Context Engine

Personal Context Engine is a local-first conversation memory system for AI work. It imports AI conversation archives, preserves the raw source data, normalizes messages into a stable schema, and builds the foundation for search, topic browsing, and context-aware reuse.

The project is deliberately scoped as a conversation-memory core, not a broad personal operating system. Its first goal is to turn scattered AI conversations into a durable, queryable personal knowledge substrate.

## Why This Exists

AI conversations often contain decisions, project context, technical reasoning, and personal learning history. Most of that value stays trapped inside platform-specific sessions. Personal Context Engine addresses that problem by separating three concerns:

- Raw archive preservation: source exports are stored intact for auditability and future reprocessing.
- Normalized memory records: conversations and messages are converted into a platform-neutral schema.
- Retrieval-ready structure: the normalized layer can support search, topic pages, summaries, and later context compilation.

The project is built around a simple constraint: the lower layers must be stable enough that future AI features can be rebuilt without losing the original conversation history.

## Current Status

`v0.1` is complete (data foundation, archived under `docs/archived/v0.1/`). The repository is now implementing `v0.2`.

`v0.1` shipped:

- FastAPI backend with PostgreSQL via Alembic migrations.
- Core tables: `RawArchiveItem`, `Conversation`, `MessageRecord`, `Topic`.
- Read-only HTTP API: conversation list, conversation detail, keyword search, topic list, topic conversations.
- Console-facing contract archived at `docs/archived/console-api-contract.md` (superseded by `docs/memory-api-contract.md`).

`v0.2` status (In Progress):

- **Data Model Layer (Done)**: `RawEvidence` / `SourceEvent` / `MemoryItem` schema is implemented and active for new ingestion paths.
- **Ingest Layer (Partial)**: Gemini Web Takeout importer is updated to the `v0.2` activity-granularity model (`pce-import`). ChatGPT and Claude importers are planned for `v0.2` step-3.
- **Retrieval Layer (Done, step-4)**: Read-only memory API (`GET /memory/timeline`, `/memory/search`, `/memory/items/{id}`) serves the `v0.2` schema under the frozen `docs/memory-api-contract.md`. Legacy `v0.1` endpoints remain read-only and deprecated.
- **Migration**: `v0.1` data is preserved in legacy tables; `v0.2` requires re-importing raw data into the new schema.

Out of scope until later versions: Mobile Bridge, Lazy Pet, diary, derived profiles, vector retrieval, direct chat, insight generation, agent_tool platforms (Claude Code / Codex / Gemini CLI). See `overview.md` and `docs/v0.2/OVERVIEW.md` for the full boundary.

## Architecture

```text
Import Layer
  Gemini Web Google Takeout parser
  Future platform parsers: ChatGPT, Claude, CLI, manual input

Archive Layer
  RawArchiveItem
  Immutable source payload, checksum, import metadata

Normalized Data Layer
  Conversation
  MessageRecord
  Stable platform-neutral schema for browsing and retrieval

Retrieval and Product Layer
  Keyword search
  Topic pages
  Future semantic retrieval and context compilation
```

The current implementation focuses on the archive and normalized data layers. Higher-level intelligence is intentionally deferred until real data import is reliable.

## Data Model

`RawArchiveItem` stores the original export payload with platform, source type, checksum, import time, and metadata. The payload is treated as immutable source material.

`Conversation` stores one normalized conversation with platform, source conversation ID, title, timestamps, raw archive reference, and metadata.

`MessageRecord` stores normalized user and assistant messages with role, content, timestamp, source message ID, topic placeholders, optional importance, and metadata.

This split keeps raw data recoverable while giving the application a clean contract for UI, search, and future analysis.

## Tech Stack

- Backend: FastAPI
- Database: PostgreSQL
- ORM and migrations: SQLAlchemy 2.x and Alembic
- Configuration: Pydantic Settings
- Tests: pytest and httpx
- Import interface: Python CLI via `pce-import`

The project currently avoids graph databases, agent frameworks, and vector infrastructure. Those are deferred until the first deterministic data path is proven.

## Local Development

Create the backend environment:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Start PostgreSQL from the repository root:

```bash
docker compose up -d
```

Run migrations:

```bash
cd backend
alembic upgrade head
```

Start the API server:

```bash
cd backend
uvicorn app.main:app --reload
```

Run tests:

```bash
cd backend
pytest
```

## Importing Gemini Web Data

Gemini Web import uses Google Takeout data from the Gemini Apps activity export. The CLI accepts a ZIP file, JSON file, HTML file, or extracted Takeout directory.

Dry run:

```bash
cd backend
pce-import --file /path/to/takeout --dry-run
```

Write to the configured database:

```bash
cd backend
pce-import --file /path/to/takeout --account-label personal
```

`--account-label` is optional. It is useful when the same person imports exports from multiple accounts and wants stable metadata for source separation.

## Roadmap

`v0.1` (done): Gemini Web data foundation — import, normalized storage, list / detail / search / topics read-only API. See `docs/archived/v0.1/`.

`v0.2` (active draft): Multi-source memory core — schema reshape to `RawEvidence` / `SourceEvent` / `MemoryItem`; Gemini / ChatGPT / Claude importers; DID + Console Tasks write contract; memory-centric API replacing the v0.1 console contract. See `docs/v0.2/OVERVIEW.md`.

Beyond `v0.2`:

- `v0.3`: diary intake and Lazy Pet episode / memory file integration; activate `privacy_class` usage controls.
- `v0.4`: Mobile Bridge personal records (diary quick capture, expense, authorized payload).
- `v0.5+`: derived user / project profiles, interest trends, context pack API.
- `v1.0+`: insight and cognitive analysis (decision chains, learning curves, blind-spot detection).

Always-out-of-scope: SaaS commercialization; sending raw conversations to third-party APIs; full entity-level GraphRAG.

## Privacy Boundary

Personal Context Engine is designed as local-first software. Raw conversation archives stay in the user's local database. Future LLM calls should use summaries or metadata rather than raw conversation content unless the user explicitly chooses a different local-model or trusted-processing mode.

## Documentation

- [overview.md](overview.md): project positioning, architecture, scope, non-goals, and roadmap.
- [docs/v0.2/OVERVIEW.md](docs/v0.2/OVERVIEW.md): active version — multi-source memory core, schema reshape, and Gemini/ChatGPT/Claude import.
- [docs/archived/v0.1/OVERVIEW.md](docs/archived/v0.1/OVERVIEW.md): completed `v0.1` boundary and step breakdown (data foundation).
- [docs/archived/v0.1/step-1.md](docs/archived/v0.1/step-1.md): backend and schema foundation as shipped in `v0.1`.
- [docs/archived/v0.1/step-2.md](docs/archived/v0.1/step-2.md): Gemini Web import as shipped in `v0.1`.
