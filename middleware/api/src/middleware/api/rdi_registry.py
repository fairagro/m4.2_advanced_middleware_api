"""Deployment RDI registry entries (identifier + optional description/URL/subject)."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

logger = logging.getLogger(__name__)

_RDI_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]+$")
_HTTP_IRI_PREFIXES = ("http://", "https://")

# PMS default Subject (AGROVOC agricultural sciences) when registry omits overrides.
DEFAULT_SUBJECT_URI = "http://aims.fao.org/aos/agrovoc/c_49876"
DEFAULT_SUBJECT_LABEL = "agricultural sciences"
DEFAULT_SUBJECT_VOCABULARY_URI = "http://aims.fao.org/aos/agrovoc/"

_BARE_STRING_KNOWN_RDIS_REJECTED = (
    "Bare string entries in known_rdis are no longer accepted; use objects with 'id' and "
    "optional 'description'/'url' (e.g. {id: edal, description: …, url: …})."
)


def _require_http_iri(value: str, *, field_name: str) -> str:
    """Return stripped IRI or raise when not an absolute http(s) URI without spaces."""
    stripped = value.strip()
    if not stripped or " " in stripped or not stripped.lower().startswith(_HTTP_IRI_PREFIXES):
        msg = f"{field_name} must be a non-empty http(s) IRI without spaces; got {value!r}."
        raise ValueError(msg)
    return stripped


class RdiDefaultSubject(BaseModel):
    """PMS Subject fallback for one RDI (defaults to AGROVOC c_49876)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    uri: Annotated[
        str,
        Field(description="Term URI (http/https), e.g. AGROVOC concept"),
    ] = DEFAULT_SUBJECT_URI
    label: Annotated[str, Field(description="Human-readable term label")] = DEFAULT_SUBJECT_LABEL
    vocabulary_uri: Annotated[
        str | None,
        Field(description="Optional vocabulary / DefinedTermSet IRI for OntologySourceReference"),
    ] = DEFAULT_SUBJECT_VOCABULARY_URI

    @field_validator("uri")
    @classmethod
    def validate_uri(cls, uri: str) -> str:
        """Reject non-http(s) term URIs."""
        del cls
        return _require_http_iri(uri, field_name="default_subject.uri")

    @field_validator("label")
    @classmethod
    def validate_label(cls, label: str) -> str:
        """Reject blank labels."""
        del cls
        stripped = label.strip()
        if not stripped:
            msg = "default_subject.label must be a non-empty string."
            raise ValueError(msg)
        return stripped

    @field_validator("vocabulary_uri")
    @classmethod
    def validate_vocabulary_uri(cls, vocabulary_uri: str | None) -> str | None:
        """Allow omit/null; otherwise require http(s) IRI."""
        del cls
        if vocabulary_uri is None:
            return None
        stripped = vocabulary_uri.strip()
        if not stripped:
            return None
        return _require_http_iri(stripped, field_name="default_subject.vocabulary_uri")


def _default_rdi_subject() -> RdiDefaultSubject:
    """Return a fresh AGROVOC default_subject instance."""
    return RdiDefaultSubject()


class RdiRegistryEntry(BaseModel):
    """One known RDI with optional portable metadata for Investigation Comments."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    id: Annotated[str, Field(description="RDI identifier (auth allowlist key)")]
    description: Annotated[str, Field(description="Human-readable infrastructure summary")] = ""
    url: Annotated[str, Field(description="Canonical infrastructure URL")] = ""
    default_subject: Annotated[
        RdiDefaultSubject | None,
        Field(
            description=(
                "Subject fallback when the ARC lacks that term URI; defaults to AGROVOC "
                "c_49876 (agricultural sciences). Set null to disable for this RDI."
            ),
        ),
    ] = Field(default_factory=_default_rdi_subject)

    @model_validator(mode="before")
    @classmethod
    def reject_string_id(cls, data: Any) -> Any:
        """Reject bare YAML strings; require ``{id: …}`` object form."""
        if isinstance(data, str):
            msg = f"{_BARE_STRING_KNOWN_RDIS_REJECTED} Got {data!r}."
            raise ValueError(msg)
        return data

    @field_validator("id")
    @classmethod
    def validate_id_charset(cls, rdi_id: str) -> str:
        """Reject RDI identifiers outside the deployment charset."""
        if not _RDI_ID_PATTERN.match(rdi_id):
            msg = (
                f"Invalid RDI identifier '{rdi_id}'. Only alphanumeric characters, hyphens, "
                "underscores, and dots are allowed."
            )
            logger.error(msg)
            raise ValueError(msg)
        return rdi_id


def known_rdi_ids(entries: Sequence[RdiRegistryEntry]) -> list[str]:
    """Return RDI identifiers in registry order."""
    return [entry.id for entry in entries]


def lookup_rdi_entry(entries: Sequence[RdiRegistryEntry], rdi: str) -> RdiRegistryEntry:
    """Return the registry entry for ``rdi``, or an empty-metadata entry with that id."""
    for entry in entries:
        if entry.id == rdi:
            return entry
    return RdiRegistryEntry(id=rdi)


def validate_unique_rdi_ids(entries: Sequence[RdiRegistryEntry]) -> list[RdiRegistryEntry]:
    """Ensure registry identifiers are unique; return the same list."""
    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            msg = f"Duplicate RDI identifier in known_rdis: '{entry.id}'"
            logger.error(msg)
            raise ValueError(msg)
        seen.add(entry.id)
    return list(entries)
