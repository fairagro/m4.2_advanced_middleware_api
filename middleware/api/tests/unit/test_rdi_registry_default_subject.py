"""Unit tests for per-RDI default_subject on RdiRegistryEntry."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from middleware.api.rdi_registry import RdiDefaultSubject, RdiRegistryEntry


def test_default_subject_optional() -> None:
    """Entries without default_subject remain valid."""
    entry = RdiRegistryEntry(id="edal", description="e!DAL", url="https://edal.example")
    assert entry.default_subject is None


def test_default_subject_accepts_uri_label_and_vocabulary() -> None:
    """Nested default_subject validates http(s) URIs and non-empty label."""
    entry = RdiRegistryEntry(
        id="edal",
        default_subject=RdiDefaultSubject(
            uri="http://aims.fao.org/aos/agrovoc/c_49876",
            label="agricultural sciences",
            vocabulary_uri="http://aims.fao.org/aos/agrovoc/",
        ),
    )
    assert entry.default_subject is not None
    assert entry.default_subject.uri == "http://aims.fao.org/aos/agrovoc/c_49876"
    assert entry.default_subject.label == "agricultural sciences"
    assert entry.default_subject.vocabulary_uri == "http://aims.fao.org/aos/agrovoc/"


def test_default_subject_rejects_blank_label() -> None:
    """Blank label is rejected."""
    with pytest.raises(ValidationError, match="label"):
        RdiDefaultSubject(uri="http://aims.fao.org/aos/agrovoc/c_49876", label="  ")


def test_default_subject_rejects_non_http_uri() -> None:
    """Non-http term URIs are rejected."""
    with pytest.raises(ValidationError, match="http"):
        RdiDefaultSubject(uri="urn:agrovoc:c_49876", label="agricultural sciences")
