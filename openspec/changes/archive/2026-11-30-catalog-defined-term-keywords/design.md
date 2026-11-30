# Design

## Context

See proposal.md — Why. `catalog_materialize.py` maps a Comment named `Keywords` by comma-splitting `text` into string
`keywords` and consumes the Comment. Names `keyword [...]` do not match that map, so they stay opaque `comment` entries.
Comment-name collapse (`ensure_unique_comment_names`) keys on the full name, so distinct `keyword [...]` names already
stay distinct. `arc-content-hash` canonicalizes only the aggregate name `Keywords`.

ARCtrl `ToROCrateJsonString()` emits the keyword Comments (`name` + `text`) and does not emit `OntologySourceReference`
nodes. A probe with `OntologySourceReference(name="DDC", file="http://dewey.info/")` produced no such `@graph` node.

## Goals / Non-Goals

**Goals:**

- Parse per-term keyword Comment names in the materializer and append `keywords` in encounter order.
- Keep aggregate `Keywords` comma-splitting only when no per-term keyword Comment is present.
- Fill `inDefinedTermSet` only from a vocabulary IRI that is already in the crate.

**Non-Goals:**

- Teaching ARCtrl or the harvester to serialize `OntologySourceReference`.
- A hardcoded Dewey or Agrovoc term-set IRI.
- Content-hash or unique-name changes.

## Decisions

1. **Recognize per-term names in the materializer, before the exact-name map.** Casefold the leading word `keyword`,
   require a single `[...]` payload. `DDC:` plus an `http`/`https` IRI, or a bare `http`/`https` IRI, is a term URI. Any
   other payload is a plain label. The published string or `DefinedTerm.name` is Comment `text` (stripped), never the
   bracket payload, so a label that contains a comma stays one value. **Alternative:** comma-split `text` as well.
   Rejected: that recreates the bug #578 describes.

2. **Two-pass comment walk.** First pass records whether any per-term keyword Comment exists. Second pass emits
   keywords. Per-term values win and the aggregate `Keywords` Comment is consumed without splitting. No per-term Comment
   keeps today's `_append_keywords` split. **Alternative:** always append both. Rejected: labels would appear twice,
   once typed and once split.

3. **`DefinedTerm` shape.** `{"@type": "DefinedTerm", "name": "<text>", "identifier": "<IRI>"}`. No fragment `@id` on
   the term. `inDefinedTermSet` is `{"@id": "<vocabulary IRI>"}` when an `@graph` node typed `OntologySourceReference`
   matches: `name` equals the prefix `DDC` (case-insensitive), or `url` or `file` is an `http`/`https` prefix of the
   term identifier. Use `url` when both exist. No match, or a match without an `http`/`https` IRI, omits the property.
   **Alternative:** always set `inDefinedTermSet` to `http://dewey.info/` for `DDC:`. Rejected: that IRI is not in the
   crate today, and Search Hub's stated filter is the term `identifier`, which this change does emit.

4. **Empty text emits nothing** for that Comment, and the Comment is still consumed. A per-term Comment with empty text
   still counts as present, so it suppresses the aggregate fallback.

## Risks / Trade-offs

- **[Risk] Production crates omit `inDefinedTermSet`** because ARCtrl does not serialize ontology sources. → Term
  `identifier` still carries the DDC or Agrovoc IRI. A later harvester change can add the source node without another
  materialize contract change.
- **[Risk] A hand-written crate uses a different ontology-source shape.** → Only `OntologySourceReference` with `url` or
  `file` matches. Other shapes omit the term set rather than guessing.
- **[Trade-off] Aggregate and per-term together drop the aggregate strings** even if a label exists only there. → The
  harvester contract writes every subject term as its own Comment before this API change; removal of the aggregate is
  harvester #604.

## Migration Plan

Catalog rebuild on the next worker finalize. No CouchDB migration. Rollback is reverting the materializer; already
published `{rdi}.json` catalogs keep the previous keyword shape until the next finalize.
