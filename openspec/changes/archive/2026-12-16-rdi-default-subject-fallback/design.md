# Design

## Context

See proposal.md — Why. Ingest already enriches Investigation RDI Comments via `enrich_investigation_rdi_comments` before
persist (`arc-manager`). Catalog finalize materializes keyword Comments to `DefinedTerm` `keywords` (`arc-store`).
Hybrid ownership: mappers emit `subject [<URI>]` Comments when they can (harvester #772, sql-to-arc #419); API registry
`default_subject` is fallback only.

ARCtrl `Comment` is name+value strings only — no OntologyAnnotation reference — so the URI-in-name convention matches
keywords.

## Goals / Non-Goals

**Goals:**

- Per-RDI optional `default_subject` on `RdiRegistryEntry`.
- Ingest injects at most one Comment for that term URI; preserve other subjects.
- Catalog maps all `subject […]` URI Comments to root `about[]` as `DefinedTerm`.
- Optional vocabulary IRI on the registry entry → ensure Investigation `OntologySourceReference` so materialize can set
  `inDefinedTermSet` without inventing IRIs at finalize.

**Non-Goals:**

- Global (non-RDI) default subject.
- Mapper implementation in this repo.
- Changing Search Hub jq (follow-up after rollout).
- Plain-label `subject [label]` without an http(s) IRI (out of MVP; keywords keep that path separately).
- Overwriting harvester Comment text when the default URI Comment already exists.

## Decisions

1. **Persistence via Investigation Comment, not root `about` in the Git ARC.** Reason: ISA/ARCtrl round-trip; Study
   `about` already means LabProcess. Catalog owns schema.org `about`. Alternative: write `about` only at materialize
   without ARC Comments — rejected for hybrid (mappers need a durable ARC shape; API fallback must land in the same
   shape).

2. **Config shape on `RdiRegistryEntry`:**
   `default_subject: { uri: str, label: str, vocabulary_uri?: str } | null/omitted`. Reason: matches issue per-RDI
   default; nested object keeps `extra=forbid` tidy. Alternative: flat `subject_uri` / `subject_label` — rejected as
   noisier on the entry.

3. **Dedupe key = Comment name `subject [<uri>]` (case-insensitive `subject`, URI as configured).** Reason: ARCtrl
   forbids duplicate Comment names on one holder; name carries identity. Alternative: “any subject present ⇒ skip
   default” — rejected; hybrid wants union with exactly-once default URI.

4. **Enrichment module beside RDI comments** (e.g. `subject_comments.py`), called from `ArcManager` after RDI
   enrichment. Reason: same lifecycle; keep RDI module focused. Alternative: fold into `rdi_comments.py` — rejected to
   avoid mixing provenance Comments with PMS subject.

5. **Materialize mirrors keyword parsing** (`subject` word + bracket IRI → DefinedTerm on `about`). Reason: one
   convention for harvesters; reuse vocabulary lookup. Root catalog record `about` is independent of Study `about` walks
   for bounding boxes.

6. **`vocabulary_uri` at ingest:** when set, upsert an `OntologySourceReference` (name e.g. derived from URI host or
   fixed `AGROVOC` when URI is under aims.fao.org/aos/agrovoc) so keyword-style `inDefinedTermSet` rules apply. When
   unset, omit OSR; materialize may still attach `inDefinedTermSet` if the crate already has a matching source.

## Risks / Trade-offs

- **[Risk] Content-hash churn** when enabling `default_subject` for ARCs that lacked the Comment → Mitigation: same as
  RDI Comments; document in rollout; identical re-submit after enrichment stays idempotent.
- **[Risk] Comment name collision** if harvester uses a different subject encoding → Mitigation: document convention in
  linked mapper issues; API only recognizes `subject [<http(s) IRI>]`.
- **[Trade-off] Catalog-only readers** still need finalize; primary Git ARC carries Comments not schema.org `about`.

## Migration Plan

1. Deploy API with optional `default_subject` unset (no behaviour change).
2. Set per-RDI defaults in Helm/values where Search Hub today hard-codes subject.
3. Roll mapper emission (harvester #772, sql-to-arc #419).
4. Drop jq per-RDI `subject` once catalog `about` is verified.

## Open Questions

- None for this MVP (vocabulary display name for OSR can be a small implementation choice under decision 6).
