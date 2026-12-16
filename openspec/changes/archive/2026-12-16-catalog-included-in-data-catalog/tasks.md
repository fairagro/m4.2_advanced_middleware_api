# Tasks

## 1. Materialize RDI Comments → includedInDataCatalog

- [x] 1.1 In `catalog_materialize.py`, buffer Comments `rdi` / `rdi description` / `rdi url` (casefold); when trimmed
      `RDI` is non-empty, set Dataset `includedInDataCatalog` to a `DataCatalog` with `name`, `description` (`""` if
      unset), and `url` as `{"@id": …}` only when URL text is non-empty; always consume all three Comment names; verify
      with a focused unit test that materialize sets the object and drops the Comments
- [x] 1.2 Add unit tests for: empty URL omits `url`; missing/blank `RDI` → no invented `includedInDataCatalog` but
      Description/URL Comments still consumed; compact survival (`url` term under `includedInDataCatalog`, not
      `schema:url`); verify
      `uv run pytest middleware/api/tests/unit/ -k "included_in_data_catalog or rdi_catalog" -v --no-cov` passes (adjust
      `-k` to the new test module name)

## 2. Quality

- [x] 2.1 `uv run ruff format --config ruff.toml` / `uv run ruff check --config ruff.toml` on touched paths — clean
- [x] 2.2
      `uv run pytest middleware/api/tests/unit/test_catalog_materialize.py middleware/api/tests/unit/test_catalog_materialize_landing_page.py middleware/api/tests/unit/test_catalog_jsonld.py -q --no-cov`
      plus the new RDI catalog tests — pass

## Workflow follow-up

- After apply + commits/push: draft PR with `Fixes #768`.
- Archive after review (`/opsx-archive` / issue-fixer last `go`).
