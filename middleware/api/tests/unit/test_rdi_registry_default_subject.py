"""Unit tests for per-RDI default_subject on RdiRegistryEntry."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from middleware.api.rdi_registry import (
    DEFAULT_SUBJECT_LABEL,
    DEFAULT_SUBJECT_URI,
    DEFAULT_SUBJECT_VOCABULARY_URI,
    RdiDefaultSubject,
    RdiRegistryEntry,
)


def test_default_subject_defaults_to_agrovoc_c_49876() -> None:
    """Omitted default_subject is AGROVOC agricultural sciences."""
    entry = RdiRegistryEntry(id="edal", description="e!DAL", url="https://edal.example")
    assert entry.default_subject is not None
    assert entry.default_subject.uri == DEFAULT_SUBJECT_URI
    assert entry.default_subject.label == DEFAULT_SUBJECT_LABEL
    assert entry.default_subject.vocabulary_uri == DEFAULT_SUBJECT_VOCABULARY_URI


def test_default_subject_empty_object_uses_agrovoc_defaults() -> None:
    """``default_subject: {}`` fills uri/label/vocabulary from AGROVOC defaults."""
    entry = RdiRegistryEntry.model_validate({"id": "edal", "default_subject": {}})
    assert entry.default_subject is not None
    assert entry.default_subject.uri == DEFAULT_SUBJECT_URI
    assert entry.default_subject.label == DEFAULT_SUBJECT_LABEL
    assert entry.default_subject.vocabulary_uri == DEFAULT_SUBJECT_VOCABULARY_URI


def test_default_subject_null_disables() -> None:
    """Explicit null disables the fallback for that RDI."""
    entry = RdiRegistryEntry.model_validate({"id": "edal", "default_subject": None})
    assert entry.default_subject is None


def test_default_subject_accepts_uri_label_and_vocabulary_override() -> None:
    """Nested default_subject validates http(s) URIs and non-empty label."""
    entry = RdiRegistryEntry(
        id="edal",
        default_subject=RdiDefaultSubject(
            uri="http://aims.fao.org/aos/agrovoc/c_7198",
            label="soil science",
            vocabulary_uri="http://aims.fao.org/aos/agrovoc/",
        ),
    )
    assert entry.default_subject is not None
    assert entry.default_subject.uri == "http://aims.fao.org/aos/agrovoc/c_7198"
    assert entry.default_subject.label == "soil science"
    assert entry.default_subject.vocabulary_uri == "http://aims.fao.org/aos/agrovoc/"


def test_default_subject_rejects_blank_label() -> None:
    """Blank label is rejected."""
    with pytest.raises(ValidationError, match="label"):
        RdiDefaultSubject(uri="http://aims.fao.org/aos/agrovoc/c_49876", label="  ")


def test_default_subject_rejects_non_http_uri() -> None:
    """Non-http term URIs are rejected."""
    with pytest.raises(ValidationError, match="http"):
        RdiDefaultSubject(uri="urn:agrovoc:c_49876", label="agricultural sciences")
