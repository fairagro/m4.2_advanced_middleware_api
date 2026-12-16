"""Unit tests for per-term subject Comment materialization to Dataset about."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from middleware.api.arc_store.consolidated_git.catalog_materialize import materialize_catalog_dataset
from middleware.api.arc_store.consolidated_git.catalog_serialize import extract_catalog_dataset
from middleware.shared.json_types import RoCrateContent


def _subject_arc(
    comments: list[tuple[str, str, str]],
    extra_nodes: Sequence[Mapping[str, object]] | None = None,
) -> RoCrateContent:
    nodes: list[dict[str, object]] = [
        {"@id": comment_id, "@type": "Comment", "name": name, "text": text} for comment_id, name, text in comments
    ]
    if extra_nodes is not None:
        nodes.extend({key: value for key, value in node.items()} for node in extra_nodes)
    nodes.append({
        "@id": "./",
        "@type": "Dataset",
        "identifier": "DS-SUBJ",
        "name": "Subject fixture",
        "comment": [{"@id": comment_id} for comment_id, _, _ in comments],
    })
    return cast(
        RoCrateContent,
        {"@context": "https://w3id.org/ro/crate/1.1/context", "@graph": nodes},
    )


def test_materialize_subject_uri_becomes_about_defined_term() -> None:
    """A subject Comment with an http(s) IRI becomes root about DefinedTerm."""
    arc = _subject_arc([
        (
            "#subj",
            "subject [http://aims.fao.org/aos/agrovoc/c_49876]",
            "agricultural sciences",
        ),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == {
        "@type": "DefinedTerm",
        "name": "agricultural sciences",
        "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
    }
    assert "comment" not in record


def test_materialize_multiple_subjects_become_about_list() -> None:
    """Multiple subject Comments yield multiple about DefinedTerms."""
    arc = _subject_arc([
        ("#s1", "subject [http://aims.fao.org/aos/agrovoc/c_49876]", "agricultural sciences"),
        ("#s2", "subject [http://aims.fao.org/aos/agrovoc/c_7198]", "soil science"),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == [
        {
            "@type": "DefinedTerm",
            "name": "agricultural sciences",
            "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
        },
        {
            "@type": "DefinedTerm",
            "name": "soil science",
            "identifier": "http://aims.fao.org/aos/agrovoc/c_7198",
        },
    ]


def test_materialize_subject_in_defined_term_set_from_ontology_source() -> None:
    """Matching OntologySourceReference sets inDefinedTermSet on subject DefinedTerm."""
    source = {
        "@id": "#OSR_AGROVOC",
        "@type": "OntologySourceReference",
        "name": "AGROVOC",
        "file": "http://aims.fao.org/aos/agrovoc/",
    }
    arc = _subject_arc(
        [
            (
                "#subj",
                "subject [http://aims.fao.org/aos/agrovoc/c_49876]",
                "agricultural sciences",
            ),
        ],
        extra_nodes=[cast(dict[str, object], source)],
    )
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == {
        "@type": "DefinedTerm",
        "name": "agricultural sciences",
        "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
        "inDefinedTermSet": {"@id": "http://aims.fao.org/aos/agrovoc/"},
    }


def test_materialize_without_subject_comment_leaves_about_unset() -> None:
    """No subject Comment means this rule does not invent about."""
    arc = _subject_arc([("#note", "Notes", "keep")])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert "about" not in record


def test_materialize_subject_blank_text_uses_iri_segment_as_name() -> None:
    """Blank Comment text still yields a DefinedTerm (path segment as name)."""
    arc = _subject_arc([
        ("#subj", "subject [http://aims.fao.org/aos/agrovoc/c_49876]", ""),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == {
        "@type": "DefinedTerm",
        "name": "c_49876",
        "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
    }
    assert "comment" not in record


def test_materialize_dedupes_about_by_normalized_identifier() -> None:
    """Same concept with different scheme case becomes one about DefinedTerm."""
    arc = _subject_arc([
        ("#s1", "subject [http://aims.fao.org/aos/agrovoc/c_49876]", "agricultural sciences"),
        ("#s2", "subject [HTTP://AIMS.FAO.ORG/aos/agrovoc/c_49876]", "dup"),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == {
        "@type": "DefinedTerm",
        "name": "agricultural sciences",
        "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
    }
    assert "comment" not in record


def test_materialize_uppercase_http_scheme_subject_becomes_about() -> None:
    """Uppercase http(s) scheme (accepted at ingest) still materializes to about."""
    source = {
        "@id": "#OSR_AGROVOC",
        "@type": "OntologySourceReference",
        "name": "AGROVOC",
        "file": "HTTP://AIMS.FAO.ORG/aos/agrovoc/",
    }
    arc = _subject_arc(
        [
            (
                "#subj",
                "subject [HTTP://AIMS.FAO.ORG/aos/agrovoc/c_49876]",
                "agricultural sciences",
            ),
        ],
        extra_nodes=[cast(dict[str, object], source)],
    )
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("about") == {
        "@type": "DefinedTerm",
        "name": "agricultural sciences",
        "identifier": "http://aims.fao.org/aos/agrovoc/c_49876",
        "inDefinedTermSet": {"@id": "http://aims.fao.org/aos/agrovoc/"},
    }
    assert "comment" not in record
