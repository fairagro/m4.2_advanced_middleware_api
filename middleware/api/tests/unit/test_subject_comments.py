"""Unit tests for per-RDI default subject Comment enrichment."""

from __future__ import annotations

from typing import cast

from middleware.api.business_logic.subject_comments import (
    enrich_investigation_default_subject,
    subject_comment_name,
)
from middleware.api.rdi_registry import RdiDefaultSubject
from middleware.shared.json_types import RoCrateContent

_DEFAULT = RdiDefaultSubject(
    uri="http://aims.fao.org/aos/agrovoc/c_49876",
    label="agricultural sciences",
    vocabulary_uri="http://aims.fao.org/aos/agrovoc/",
)


def _minimal_arc(*, comments: list[tuple[str, str, str]] | None = None) -> RoCrateContent:
    nodes: list[dict[str, object]] = []
    comment_refs: list[dict[str, str]] = []
    if comments:
        for comment_id, name, text in comments:
            nodes.append({"@id": comment_id, "@type": "Comment", "name": name, "text": text})
            comment_refs.append({"@id": comment_id})
    root: dict[str, object] = {
        "@id": "./",
        "@type": ["Dataset", "Investigation"],
        "identifier": "inv-subject",
        "name": "Subject fixture",
    }
    if comment_refs:
        root["comment"] = comment_refs
    nodes.append(root)
    return cast(
        RoCrateContent,
        {"@context": "https://w3id.org/ro/crate/1.1/context", "@graph": nodes},
    )


def _subject_comments(arc: RoCrateContent) -> list[tuple[str, str]]:
    graph = arc["@graph"]
    assert isinstance(graph, list)
    by_id = {n["@id"]: n for n in graph if isinstance(n, dict) and isinstance(n.get("@id"), str)}
    root = by_id["./"]
    refs = root.get("comment")
    if refs is None:
        return []
    items = refs if isinstance(refs, list) else [refs]
    found: list[tuple[str, str]] = []
    for ref in items:
        assert isinstance(ref, dict)
        node = by_id[cast(str, ref["@id"])]
        name = node.get("name")
        text = node.get("text")
        if isinstance(name, str) and isinstance(text, str) and name.casefold().startswith("subject"):
            found.append((name, text))
    return found


def test_enrich_adds_default_subject_when_missing() -> None:
    """Fallback appends subject Comment and OntologySourceReference once."""
    arc = _minimal_arc()
    enrich_investigation_default_subject(arc, default_subject=_DEFAULT)
    subjects = _subject_comments(arc)
    assert subjects == [(subject_comment_name(_DEFAULT.uri), "agricultural sciences")]
    graph = arc["@graph"]
    assert isinstance(graph, list)
    osrs = [n for n in graph if isinstance(n, dict) and n.get("@type") == "OntologySourceReference"]
    assert len(osrs) == 1
    assert osrs[0].get("file") == "http://aims.fao.org/aos/agrovoc/"


def test_enrich_skips_when_same_uri_already_present() -> None:
    """Existing Comment for the default URI is not duplicated."""
    name = subject_comment_name(_DEFAULT.uri)
    arc = _minimal_arc(comments=[("#subj-existing", name, "from harvester")])
    enrich_investigation_default_subject(arc, default_subject=_DEFAULT)
    subjects = _subject_comments(arc)
    assert subjects == [(name, "from harvester")]


def test_enrich_skips_when_same_uri_differs_only_by_scheme_case() -> None:
    """HTTP scheme/host case does not cause a duplicate default Comment."""
    name = "subject [HTTP://AIMS.FAO.ORG/aos/agrovoc/c_49876]"
    arc = _minimal_arc(comments=[("#subj-case", name, "from harvester")])
    enrich_investigation_default_subject(arc, default_subject=_DEFAULT)
    subjects = _subject_comments(arc)
    assert subjects == [(name, "from harvester")]


def test_enrich_preserves_other_subjects_and_adds_default() -> None:
    """Other subject URIs stay; missing default is appended."""
    other = "subject [http://aims.fao.org/aos/agrovoc/c_7198]"
    arc = _minimal_arc(comments=[("#subj-other", other, "soil science")])
    enrich_investigation_default_subject(arc, default_subject=_DEFAULT)
    subjects = _subject_comments(arc)
    assert (other, "soil science") in subjects
    assert (subject_comment_name(_DEFAULT.uri), "agricultural sciences") in subjects
    assert len(subjects) == 2


def test_enrich_noop_without_default_subject() -> None:
    """None default_subject leaves the crate unchanged."""
    arc = _minimal_arc()
    before = str(arc)
    enrich_investigation_default_subject(arc, default_subject=None)
    assert str(arc) == before
