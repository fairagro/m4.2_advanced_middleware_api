# Design

## Context

See `proposal.md` — Why. Explore lock-in for #768: **A1 + B2** — derive `includedInDataCatalog` from Investigation
Comments already on the ARC body during catalog materialize; **consume** the three RDI Comments so they do not remain
opaque in the catalog dump. Finalize pipeline remains `extract → materialize → JSON-LD normalize`. Ingest enrichment
(`rdi_comments.py`) and 422 conflict on mismatched `Comment[RDI]` stay as today.

## Goals / Non-Goals

**Goals:**

- Publish Dataset `includedInDataCatalog` (`DataCatalog`) from Comments `RDI` / `RDI Description` / `RDI URL`.
- Keep compact-friendly IRI shape for catalog `url` via `{"@id": …}`.
- Align Comment handling with Landing Page / Creator Organization (consume mapped Comments).

**Non-Goals:**

- Passing `RdiRegistryEntry` into consolidated finalize / materialize (A2).
- Removing Investigation Comments from ARC bodies (B2 applies to **catalog** opaque comments only).
- Harvester docs or Search Hub jq.

## Decisions

### 1. Materialize from Comments (A1), not registry

Collect the three Comment texts while `_materialize_dataset_comments` walks nodes (buffer like `_CreatorOrgBuffers`),
then attach one `DataCatalog` object when `RDI` text is non-empty after trim. Extend `_consume_mapped_comment` (or
adjacent) with casefold keys `rdi`, `rdi description`, `rdi url`.

**Alternative:** thread registry into `finalize` / `materialize_catalog_dataset` — rejected (A1).

### 2. Consume all three Comments (B2)

Whenever the Comment name matches one of the three RDI keys, return consumed (`True`) so the Comment is omitted from
Dataset `comment` — including when `RDI` is blank (no `includedInDataCatalog` invented) or Description/URL arrive
without a usable name.

**Alternative:** keep opaque RDI Comments alongside DataCatalog — rejected (B2).

### 3. DataCatalog field rules

| Field         | Rule                                                          |
| ------------- | ------------------------------------------------------------- |
| `@type`       | Always `DataCatalog` when the object is set                   |
| `name`        | Trimmed `RDI` text (required to publish the object)           |
| `description` | Trimmed `RDI Description`, or `""` if absent/blank            |
| `url`         | Set only when trimmed `RDI URL` non-empty, as `{"@id": text}` |

Omit fragment `@id` on the DataCatalog object itself. If multiple Comments share a name, last encounter wins (enrichment
normally writes one of each).

**Alternative:** omit empty `description` — rejected; registry enrichment already uses empty string as the explicit
“unset” value on Comments, and Search Hub can treat `""` as absent.

### 4. Overwrite vs preserve existing `includedInDataCatalog`

When `RDI` is non-empty, **set** `includedInDataCatalog` from Comments (overwrite if somehow already present). ARC has
no first-class field for this; Comments are the API-authored source for the catalog dump.

**Alternative:** preserve existing Dataset property (Landing Page `url` pattern) — rejected; unlikely on ARC and
Comments are authoritative for RDI identity in this dump.

## Risks / Trade-offs

- **[Risk]** Older ARC bodies without Investigation RDI Comments never get `includedInDataCatalog` → Mitigation: ingest
  enrichment already writes them for authorized RDIs; re-harvest / re-ingest refreshes CouchDB before finalize.
- **[Trade-off]** Empty registry Description/URL become empty Comment text → catalog may publish `description: ""` and
  omit `url`; acceptable and matches enrichment contract.
- **[Risk]** Compact still expands nested `url` oddly → Mitigation: unit test compact survival (same `@id` shape as
  Landing Page).

## Migration Plan

- Pure catalog-shape change on next finalize; re-finalize RDIs to refresh dumps.
- Rollback: revert PR.

## Open Questions

_None — A1+B2 locked._
