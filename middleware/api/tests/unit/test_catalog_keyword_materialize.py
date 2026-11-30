"""Unit tests for per-term keyword Comment materialization."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from middleware.api.arc_store.consolidated_git.catalog_materialize import materialize_catalog_dataset
from middleware.api.arc_store.consolidated_git.catalog_serialize import extract_catalog_dataset
from middleware.shared.json_types import RoCrateContent


def _keyword_arc(
    comments: list[tuple[str, str, str]],
    extra_nodes: Sequence[Mapping[str, object]] | None = None,
) -> RoCrateContent:
    """Root Dataset whose comments are ``(id, name, text)`` plus optional graph nodes."""
    nodes: list[dict[str, object]] = [
        {"@id": comment_id, "@type": "Comment", "name": name, "text": text} for comment_id, name, text in comments
    ]
    if extra_nodes is not None:
        nodes.extend({key: value for key, value in node.items()} for node in extra_nodes)
    nodes.append({
        "@id": "./",
        "@type": "Dataset",
        "identifier": "DS-KW",
        "name": "Keyword fixture",
        "comment": [{"@id": comment_id} for comment_id, _, _ in comments],
    })
    return cast(
        RoCrateContent,
        {"@context": "https://w3id.org/ro/crate/1.1/context", "@graph": nodes},
    )


def test_materialize_per_term_keyword_uri_and_ddc_and_comma_label() -> None:
    """URI and DDC comments become DefinedTerm values; a comma stays inside the name."""
    arc = _keyword_arc([
        ("#kw-uri", "keyword [https://agrovoc.example/c_123]", "Boden"),
        ("#kw-ddc", "keyword [DDC:http://dewey.info/class/630/]", "Landwirtschaft"),
        (
            "#kw-comma",
            "keyword [http://dewey.info/class/333.7/]",
            "Natural resources, energy & environment",
        ),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("keywords") == [
        {
            "@type": "DefinedTerm",
            "name": "Boden",
            "identifier": "https://agrovoc.example/c_123",
        },
        {
            "@type": "DefinedTerm",
            "name": "Landwirtschaft",
            "identifier": "http://dewey.info/class/630/",
        },
        {
            "@type": "DefinedTerm",
            "name": "Natural resources, energy & environment",
            "identifier": "http://dewey.info/class/333.7/",
        },
    ]
    assert "comment" not in record
    keywords = record["keywords"]
    assert isinstance(keywords, list)
    assert all(isinstance(term, dict) and "inDefinedTermSet" not in term for term in keywords)


def test_materialize_per_term_keyword_plain_label_keeps_commas() -> None:
    """A per-term comment without a URI is one string, including commas in the label."""
    arc = _keyword_arc([
        ("#kw-plain", "keyword [Bodenkunde]", "Bodenkunde"),
        (
            "#kw-plain-comma",
            "keyword [Natural resources, energy & environment]",
            "Natural resources, energy & environment",
        ),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("keywords") == ["Bodenkunde", "Natural resources, energy & environment"]
    assert "comment" not in record


def test_materialize_per_term_keywords_supersede_aggregate() -> None:
    """Per-term comments are the only keywords source when both shapes exist."""
    arc = _keyword_arc([
        ("#kw-term", "keyword [Boden]", "Boden"),
        ("#kw-agg", "Keywords", "Boden, Feld"),
        ("#kw-note", "Notes", "keep me"),
    ])
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("keywords") == ["Boden"]
    comments = record.get("comment")
    assert isinstance(comments, list) and len(comments) == 1
    note = comments[0]
    assert isinstance(note, dict)
    assert note.get("name") == "Notes"


def test_materialize_defined_term_set_from_ontology_source() -> None:
    """A matching OntologySourceReference sets inDefinedTermSet; otherwise the property is omitted."""
    ddc_source = {
        "@id": "#OSR_DDC",
        "@type": "OntologySourceReference",
        "name": "DDC",
        "url": "http://dewey.info/",
    }
    agrovoc_source = {
        "@id": "#OSR_AGROVOC",
        "@type": "OntologySourceReference",
        "name": "AGROVOC",
        "file": "https://agrovoc.example/",
    }
    with_sources = _keyword_arc(
        [
            ("#kw-ddc", "keyword [DDC:http://dewey.info/class/630/]", "Landwirtschaft"),
            ("#kw-uri", "keyword [https://agrovoc.example/c_123]", "Boden"),
        ],
        extra_nodes=[cast(dict[str, object], ddc_source), cast(dict[str, object], agrovoc_source)],
    )
    record = materialize_catalog_dataset(extract_catalog_dataset(with_sources), with_sources)
    assert record.get("keywords") == [
        {
            "@type": "DefinedTerm",
            "name": "Landwirtschaft",
            "identifier": "http://dewey.info/class/630/",
            "inDefinedTermSet": {"@id": "http://dewey.info/"},
        },
        {
            "@type": "DefinedTerm",
            "name": "Boden",
            "identifier": "https://agrovoc.example/c_123",
            "inDefinedTermSet": {"@id": "https://agrovoc.example/"},
        },
    ]
