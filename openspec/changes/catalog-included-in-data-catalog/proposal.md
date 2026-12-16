# Proposal

## Why

The FAIRagro Publication Metadata Set makes the source RDI mandatory as schema.org `Dataset.includedInDataCatalog`.
Today the API only embeds RDI as Investigation Comments (`RDI` / `RDI Description` / `RDI URL`), and Search Hub still
hard-codes `sourceRDI` in jq. Catalog materialize leaves those Comments as opaque `comment` entries, so dumps never
expose a first-class DataCatalog (#768).

## What Changes

- During worker catalog materialize, map Investigation Comments `RDI`, `RDI Description`, and `RDI URL`
  (case-insensitive names) into Dataset `includedInDataCatalog` as a schema.org `DataCatalog` (`name` / `description` /
  `url`).
- Source is the already-enriched Comments on the ARC body (A1) — no RDI registry threading into the consolidated store.
- **Consume** all three RDI Comments (B2): they MUST NOT remain as opaque Dataset `comment` entries once mapped.
- Set `url` as `{"@id": "<text>"}` when `RDI URL` text is non-empty (Landing Page compact shape).
- Do not invent `includedInDataCatalog` when `Comment[RDI]` is missing or blank after trim.
- Investigation Comments on CouchDB / per-ARC Git bodies stay unchanged (ingest, 422 conflict).
- Update OpenSpec `arc-store` materialize contract; unit tests on the materialize (+ compact) path.

**Non-goals:** changing `rdi_comments` enrichment or conflict rules; harvester mapper docs
(`m4.2_middleware_harvester#751`); jq changes in dataverse_metadata_ingest; Subject / `about` (#769); Registry-threaded
finalize (A2 rejected).

## Capabilities

### New Capabilities

_None — extends existing catalog materialize under `arc-store`._

### Modified Capabilities

- `arc-store`: Require RDI / RDI Description / RDI URL Comments → Dataset `includedInDataCatalog` (`DataCatalog`) on
  materialize; consume those Comments from opaque `comment` entries.

## Impact

- Code: `middleware/api/src/middleware/api/arc_store/consolidated_git/catalog_materialize.py`; unit tests (new focused
  module and/or `test_catalog_materialize*.py`).
- Specs: `openspec/specs/arc-store/`.
- Issue: #768. Downstream Search Hub / dataverse_metadata_ingest can later read `includedInDataCatalog` instead of
  hard-coded `sourceRDI` (out of repo).
