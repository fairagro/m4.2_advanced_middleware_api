# Tasks

## 1. Registry config

- [ ] 1.1 Add optional nested `default_subject` (`uri`, `label`, optional `vocabulary_uri`) on `RdiRegistryEntry` with
      validation (http(s) URIs; forbid empty uri/label when object present) and verify model/unit tests pass
- [ ] 1.2 Document the field in Helm/dev `known_rdis` comments or example values (unset by default) and verify config
      still loads

## 2. Ingest fallback

- [ ] 2.1 Implement Investigation `subject [<uri>]` Comment upsert (add only when name absent; preserve others; optional
      OSR from `vocabulary_uri`) and verify unit tests for missing / already-present / other-subjects scenarios
- [ ] 2.2 Call enrichment from `ArcManager.create_or_update_arc` after RDI Comments and verify existing RDI comment
      tests still pass plus a smoke ingest test with registry default

## 3. Catalog materialize

- [ ] 3.1 Map `subject [<http(s) IRI>]` Comments to root Dataset `about` as `DefinedTerm` (multi-value; consume
      Comments; `inDefinedTermSet` via existing crate vocabulary rules) and verify unit tests mirror keyword coverage
      for subject

## 4. Integration check

- [ ] 4.1 Run focused `uv run pytest` on touched api unit tests and `uv run ruff check/format --config ruff.toml` on
      touched paths; verify clean

## Workflow follow-up

- Draft PR after implement commits (`Fixes #769`; link harvester #772 and sql-to-arc #419).
- Archive the change after review requirements are satisfied.
