"""Unit tests for RDI Comments → Dataset includedInDataCatalog materialization."""

from __future__ import annotations

from typing import cast

from middleware.api.arc_store.consolidated_git.catalog_jsonld import (
    build_catalog_compact_context,
    build_catalog_emitted_context,
    compact_catalog_dataset,
)
from middleware.api.arc_store.consolidated_git.catalog_materialize import materialize_catalog_dataset
from middleware.api.arc_store.consolidated_git.catalog_serialize import extract_catalog_dataset
from middleware.api.arc_store.consolidated_git.schema_org_context import load_schema_org_context
from middleware.shared.json_types import JsonObject, JsonValue, RoCrateContent


def _arc_with_rdi_comments(
    *,
    rdi: str | None = "edal",
    description: str | None = "e!DAL description",
    url: str | None = "https://edal.example",
    extra_comments: list[JsonObject] | None = None,
) -> RoCrateContent:
    graph: list[JsonObject] = []
    comment_refs: list[JsonValue] = []
    if rdi is not None:
        graph.append({
            "@id": "#LDComment_RDI",
            "@type": "Comment",
            "name": "RDI",
            "text": rdi,
        })
        comment_refs.append({"@id": "#LDComment_RDI"})
    if description is not None:
        graph.append({
            "@id": "#LDComment_RDI_Description",
            "@type": "Comment",
            "name": "RDI Description",
            "text": description,
        })
        comment_refs.append({"@id": "#LDComment_RDI_Description"})
    if url is not None:
        graph.append({
            "@id": "#LDComment_RDI_URL",
            "@type": "Comment",
            "name": "RDI URL",
            "text": url,
        })
        comment_refs.append({"@id": "#LDComment_RDI_URL"})
    if extra_comments:
        for index, node in enumerate(extra_comments):
            node_id = cast(str, node.get("@id", f"#LDComment_Extra_{index}"))
            graph.append(node)
            comment_refs.append({"@id": node_id})
    dataset: JsonObject = {
        "@id": "./",
        "@type": "Dataset",
        "identifier": "DS-RDI-CATALOG",
        "name": "RDI catalog dataset",
    }
    if comment_refs:
        dataset["comment"] = cast(JsonValue, comment_refs if len(comment_refs) > 1 else comment_refs[0])
    graph.append(dataset)
    return cast(
        RoCrateContent,
        {
            "@context": "https://w3id.org/ro/crate/1.1/context",
            "@graph": graph,
        },
    )


def test_materialize_rdi_comments_set_included_in_data_catalog() -> None:
    """RDI / Description / URL Comments become DataCatalog and are consumed."""
    arc = _arc_with_rdi_comments(
        rdi="  edal\n",
        description="  e!DAL description\n",
        url="  https://edal.example\n",
    )
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("includedInDataCatalog") == {
        "@type": "DataCatalog",
        "name": "edal",
        "description": "e!DAL description",
        "url": {"@id": "https://edal.example"},
    }
    assert "comment" not in record


def test_materialize_rdi_empty_url_omits_url() -> None:
    """Empty RDI URL omits url on DataCatalog; Comments still consumed."""
    arc = _arc_with_rdi_comments(rdi="edal", description="desc", url="  \n")
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert record.get("includedInDataCatalog") == {
        "@type": "DataCatalog",
        "name": "edal",
        "description": "desc",
    }
    assert "comment" not in record


def test_materialize_rdi_missing_description_uses_empty_string() -> None:
    """Absent RDI Description Comment → description is empty string."""
    arc = _arc_with_rdi_comments(rdi="edal", description=None, url="https://edal.example")
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    catalog = cast(JsonObject, record.get("includedInDataCatalog"))
    assert catalog.get("description") == ""
    assert catalog.get("name") == "edal"
    assert catalog.get("url") == {"@id": "https://edal.example"}
    assert "comment" not in record


def test_materialize_blank_rdi_leaves_included_in_data_catalog_unset() -> None:
    """Blank RDI Comment → no invented includedInDataCatalog; Description/URL consumed."""
    arc = _arc_with_rdi_comments(rdi="  \n", description="desc", url="https://edal.example")
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert "includedInDataCatalog" not in record
    assert "comment" not in record


def test_materialize_without_rdi_comment_consumes_description_and_url() -> None:
    """Description/URL without RDI → no DataCatalog; those Comments still consumed."""
    arc = _arc_with_rdi_comments(rdi=None, description="desc", url="https://edal.example")
    record = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    assert "includedInDataCatalog" not in record
    assert "comment" not in record


def test_materialize_rdi_included_in_data_catalog_url_survives_compact() -> None:
    """DataCatalog url @id shape compactifies to the url term (not schema:url)."""
    arc = _arc_with_rdi_comments()
    materialized = materialize_catalog_dataset(extract_catalog_dataset(arc), arc)
    compacted = compact_catalog_dataset(
        materialized,
        build_catalog_compact_context(load_schema_org_context()),
        emitted_context=build_catalog_emitted_context(),
    )
    catalog = cast(JsonObject, compacted.get("includedInDataCatalog"))
    assert catalog.get("url") == "https://edal.example"
    assert "schema:url" not in catalog
    assert "schema:url" not in compacted
