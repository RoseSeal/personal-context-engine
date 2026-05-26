# ADR (Architectural Decision Records)

## 2026-05-21: v0.2 Schema Reshape & Breaking API Changes

### Context
v0.1 was conversation-centric, which failed to accurately represent granular activities (like Gemini My Activity) and couldn't support multi-source events (reading, tasks, etc.).

### Decision
- Reshape schema to `RawEvidence` / `SourceEvent` / `MemoryItem`.
- Explicitly allow breaking `v0.1` console-api-contract to shift towards a memory-centric API.
- Re-import v0.1 data into the new schema instead of complex data migration.

### Rationale
Unified skeleton is essential for cross-platform timeline and search. Breaking the API early is better than carrying legacy baggage into later versions.

---

## 2026-05-21: Merging RawArchiveItem into RawEvidence

### Context
v0.1 had `RawArchiveItem`. v0.2 introduced `RawEvidence`.

### Decision
Deprecate `RawArchiveItem` and merge its semantics into `RawEvidence`.

### Rationale
Having two raw layers is redundant. `RawEvidence` with `source_system` and `source_id` covers all use cases of `RawArchiveItem`.

---

## 2026-05-21: Granular Activity Modeling for Gemini Web

### Context
Gemini Web Takeout HTML provides activities, not full conversations with IDs. v0.1 tried to group them into "pseudo-conversations".

### Decision
Model Gemini Web Takeout as `gemini_activity` SourceEvents. One activity = one MemoryItem.

### Rationale
Avoids fake titles and incorrect grouping. Provides a more honest representation of the source data.

---

## 2026-05-21: Relaxing RawEvidence.checksum Uniqueness

### Context
Multiple exports of the same activity might result in identical HTML fragments but different export cutoff dates.

### Decision
Relax `checksum` uniqueness and use `(source_system, source_id, evidence_cutoff_date)` as the uniqueness constraint.

### Rationale
Allows keeping snapshots of the same evidence across different export dates. Checksum remains an index for content lookup.
