# Proposal

## Why

Search Hub needs Schema.org keywords that can carry a term URI and vocabulary (`DefinedTerm`), including a DDC class IRI
such as `http://dewey.info/class/630/`. Harvesters already write one Investigation Comment per keyword
(`keyword [<URI>]`, `keyword [DDC:<URI>]`, or `keyword [<label>]`). Catalog materialize still ignores those Comments and
comma-splits only the aggregate `Keywords` string, so URIs are dropped and labels that contain commas are split (#663,
lock-in #578).

## What Changes

- During worker catalog materialize, read per-term keyword Comments and emit Dataset `keywords`.
- When the Comment name carries a term URI, emit a `DefinedTerm` (`name` from Comment text, `identifier` from the URI,
  `inDefinedTermSet` when a vocabulary reference is available).
- When the Comment has no term URI, emit the Comment text as a plain keyword string. Do not drop it and do not
  comma-split it.
- When any per-term keyword Comment is present, those Comments are the only `keywords` source. The aggregate `Keywords`
  Comment remains a comma-split fallback only when no per-term keyword Comment exists.
- Consume mapped keyword Comments (per-term and the aggregate fallback). Do not retain them as opaque Dataset `comment`
  entries.
- Update the OpenSpec `arc-store` materialize contract and add unit tests for URI, DDC prefix, a label containing a
  comma, plain-string terms, and aggregate-only fallback.

**Non-goals:** a dedicated ARC / DataPLANT Investigation keyword field; authoring `DefinedTerm` nodes in the harvester;
removing the aggregate `Keywords` Comment (harvester #604); changing CouchDB or per-ARC Git bodies; changing
`arc-content-hash` (catalog-only output; Comment names in the crate stay as written).

## Capabilities

### New Capabilities

_None — extends existing catalog materialize under `arc-store`._

### Modified Capabilities

- `arc-store`: Materialize per-term keyword Comments to Schema.org `keywords` (`DefinedTerm` when a URI is present,
  plain text otherwise), and keep aggregate `Keywords` comma-splitting only as fallback.

## Impact

- Code: `middleware/api/src/middleware/api/arc_store/consolidated_git/catalog_materialize.py`; unit tests in
  `middleware/api/tests/unit/test_catalog_materialize.py`.
- Specs: `openspec/specs/arc-store/`.
- Issue: #663. Representation lock-in: #578. Harvester contract: harvester #603. Aggregate removal stays harvester #604.
