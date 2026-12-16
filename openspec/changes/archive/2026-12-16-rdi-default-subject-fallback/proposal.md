# Proposal

## Why

The FAIRagro Publication Metadata Set makes Subject mandatory (AGROVOC, 1–n). Mappers do not always emit it; Search Hub
still hard-codes `subject` per RDI in jq. Ownership is hybrid: mappers emit real subjects when they can; the API applies
a per-RDI registry default only as a fallback so every catalog Dataset still carries the agreed term exactly once when
configured (#769; harvester #772; sql-to-arc #419).

## What Changes

- Extend `RdiRegistryEntry` with an optional `default_subject` (term URI, label, optional vocabulary URI).
- On ARC ingest (after structural validation, alongside RDI Investigation Comments), if the authorized RDI has
  `default_subject` and no Investigation Comment already encodes that term URI under the `subject […]` convention,
  append exactly one such Comment.
- On catalog materialize, map Investigation `subject [<term-URI>]` Comments to root Dataset `about` as `DefinedTerm`
  values (multi-valued), including `inDefinedTermSet` when a vocabulary IRI is available (registry field and/or
  OntologySourceReference in the crate, same spirit as keyword materialize).
- Existing subject Comments from harvesters are preserved; the default URI never appears twice.
- No HTTP API shape change. **Not BREAKING** for clients; deployment configs MAY add `default_subject` per RDI.

## Capabilities

### New Capabilities

- (none)

### Modified Capabilities

- `arc-manager`: Per-RDI default subject Comment enrichment on ingest (fallback, dedupe by term URI).
- `arc-store`: Catalog materialize of `subject […]` Comments to root Dataset `about` (`DefinedTerm`).

## Impact

- Code: `rdi_registry.py`, API/worker config `known_rdis`, ingest enrichment (new helper beside `rdi_comments`),
  `catalog_materialize.py`, unit tests, Helm/dev `known_rdis` examples.
- Specs: `openspec/specs/arc-manager/`, `openspec/specs/arc-store/`.
- Downstream: harvester/sql-to-arc mapper emission tracked in linked issues; jq `subject` hard-coding removable after
  API + mapper rollout.
- Content-hash: first ingest after enabling a registry default changes stored ARC bodies that lacked that subject
  Comment (same class of churn as RDI Comment enrichment).
