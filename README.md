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

The repository is in the `v0.1` data-foundation phase.

Implemented:

- FastAPI backend project structure.
- PostgreSQL data model with Alembic migrations.
- Core tables for `RawArchiveItem`, `Conversation`, and `MessageRecord`.
- Health check endpoint at `GET /healthz`.
- Gemini Web Google Takeout import pipeline.
- CLI entry point registered as `pce-import`.
- Idempotent import behavior using checksums and database constraints.
- Parser support for JSON, HTML, ZIP, and extracted Takeout directories.
- Backend tests for health checks and import behavior.

In progress:

- Hardening Gemini Web import behavior against real export edge cases.
- Preparing the API layer for conversation list, detail, and keyword search.

Not implemented yet:

- Conversation browsing API.
- Frontend UI.
- Topic tagging and topic pages.
- Vector search, summaries, timeline, direct chat, or insight generation.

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

`v0.1` definition of done:

- Import at least one real Gemini Web export without dropping conversations or messages.
- Preserve the raw archive payload without mutation.
- Provide conversation list and detail APIs.
- Provide keyword search over conversation titles and message content.
- Provide basic rule-based topic tagging and topic pages.
- Keep the system usable without multi-platform import, vector search, direct chat, or insight generation.

`v0.2+` candidates:

- Semantic retrieval and context compilation.
- Conversation summaries and timeline views.
- Topic-aware retrieval.
- Direct chat that can inject relevant historical context.
- Pattern and decision insights derived from summaries and metadata.

## Privacy Boundary

Personal Context Engine is designed as local-first software. Raw conversation archives stay in the user's local database. Future LLM calls should use summaries or metadata rather than raw conversation content unless the user explicitly chooses a different local-model or trusted-processing mode.

## Documentation

- [overview.md](overview.md): project positioning, architecture, scope, non-goals, and roadmap.
- [docs/v0.1/OVERVIEW.md](docs/v0.1/OVERVIEW.md): executable `v0.1` boundary and step breakdown.
- [docs/v0.1/step-1.md](docs/v0.1/step-1.md): completed backend and schema foundation.
- [docs/v0.1/step-2.md](docs/v0.1/step-2.md): Gemini Web import design and implementation boundary.
