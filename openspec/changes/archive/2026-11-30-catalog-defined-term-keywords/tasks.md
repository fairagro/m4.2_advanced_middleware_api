# Tasks

## 1. Per-term keyword materialize

- [x] 1.1 In `catalog_materialize.py`, parse `keyword [...]` names (case-insensitive `keyword`, `DDC:` plus an http(s)
      IRI, or a bare http(s) IRI, otherwise a plain label). Emit `DefinedTerm` or one unsplit text keyword from Comment
      `text`, consume the Comment, and verify with unit tests for a term URI, a DDC prefix, and a comma inside a label
- [x] 1.2 When any per-term keyword Comment is present, use only those values in encounter order and consume aggregate
      `Keywords` without comma-splitting. When none are present, keep the existing comma-split fallback. Verify both
      with unit tests, including a plain-string-only term
- [x] 1.3 Set `inDefinedTermSet` to `{"@id": "<vocabulary IRI>"}` only when an `OntologySourceReference` node matches by
      `name` `DDC` or by `url`/`file` prefix of the term identifier, and omit it otherwise. Verify both with unit tests

## 2. Quality

- [x] 2.1 `uv run ruff format --config ruff.toml` and `uv run ruff check --config ruff.toml` on touched paths — clean
- [x] 2.2
      `uv run pytest middleware/api/tests/unit/test_catalog_materialize.py middleware/api/tests/unit/test_catalog_keyword_materialize.py -q --no-cov`
      — pass, including the existing aggregate `Keywords` test

## Workflow follow-up

- After apply and a real commit ahead of `main`: draft PR with `Fixes #663`.
- Archive after review (`/opsx-archive` / issue-fixer last `go`).
