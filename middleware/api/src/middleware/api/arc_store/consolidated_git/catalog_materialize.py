"""Resolve RO-Crate @graph references into inline catalog Dataset fields."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit, urlunsplit

from middleware.shared.json_types import CatalogDatasetRecord, JsonObject, JsonValue, RoCrateContent

logger = logging.getLogger(__name__)

_PERSON_PROPERTIES = ("creator", "author", "contributor")
_PERSON_FIELDS = ("givenName", "familyName", "name", "email", "sameAs", "identifier", "affiliation")
# ARCtrl stores Person.ORCID only as the RO-Crate Person ``@id`` (not ``identifier``).
_ORCID_ID_PREFIXES = ("https://orcid.org/", "http://orcid.org/")
# ARCtrl puts every Investigation contact under Dataset.creator and encodes the ARC role
# as Person.jobTitle → DefinedTerm.name. Author-like roles stay on creator; any other
# role (including contributor) goes to contributor. Dual roles → both lists (#594).
# Comparison is alphanumeric-casefold so "Principal Investigator" matches.
_AUTHOR_ROLE_NAMES = frozenset({
    "author",
    "creator",
    "principalinvestigator",
    "investigator",
    "coauthor",
})
_DATASET_PART_FIELDS = (
    "additionalType",
    "identifier",
    "name",
    "description",
    "datePublished",
    "dateModified",
)
_CITATION_FIELDS = ("headline", "name", "identifier", "url", "sameAs", "datePublished")
_CITATION_TYPES = ("ScholarlyArticle", "CreativeWork")
_CITATION_IRI_FIELDS = frozenset({"url", "sameAs"})
_ID_KEYS = frozenset({"@id", "id"})
_MAX_HAS_PART_DEPTH = 2
_LDComment_NAME_MAP = {
    "keywords": "keywords",
    "language": "inLanguage",
}
_CREATOR_ORGANIZATION_COMMENT = "creator organization"
_CREATOR_ORGANIZATION_URL_COMMENT = "creator organization url"
_LANDING_PAGE_COMMENT = "landing page"
_RDI_COMMENT = "rdi"
_RDI_DESCRIPTION_COMMENT = "rdi description"
_RDI_URL_COMMENT = "rdi url"
_KEYWORD_COMMENT_WORD = "keyword"
_SUBJECT_COMMENT_WORD = "subject"
_DDC_VOCAB_PREFIX = "DDC"
_BOUNDING_BOX_PARAM = "bounding box"
_BOX_COORD_COUNT = 4
_LAT_MIN = -90.0
_LAT_MAX = 90.0
_LON_MIN = -180.0
_LON_MAX = 180.0


@dataclass(frozen=True)
class _BoundingBox:
    """Axis-aligned box in schema.org order: south, west, north, east."""

    south: float
    west: float
    north: float
    east: float


@dataclass
class _CreatorOrgBuffers:
    names: list[str]
    urls: list[str]


@dataclass
class _RdiCatalogBuffers:
    """Investigation RDI Comments collected for ``includedInDataCatalog``."""

    name: str | None = None
    description: str | None = None
    url: str | None = None


@dataclass
class _CommentMaterializeBuffers:
    """Buffers filled while consuming first-class Dataset Comments."""

    creator_orgs: _CreatorOrgBuffers
    rdi_catalog: _RdiCatalogBuffers


@dataclass(frozen=True)
class _PerTermKeyword:
    """One ``keyword [...]`` Comment: URI term or a single plain label."""

    text: str
    identifier: str | None
    vocab_prefix: str | None


def build_graph_index(arc_content: RoCrateContent) -> dict[str, JsonObject]:
    """Index ``@graph`` nodes by ``@id`` for reference lookup."""
    graph = arc_content.get("@graph")
    if not isinstance(graph, list):
        return {}
    index: dict[str, JsonObject] = {}
    for node in graph:
        if not isinstance(node, dict):
            continue
        node_id = node.get("@id")
        if isinstance(node_id, str):
            index[node_id] = node
    return index


def materialize_catalog_dataset(
    record: CatalogDatasetRecord,
    arc_content: RoCrateContent,
    *,
    arc_id: str | None = None,
) -> CatalogDatasetRecord:
    """Inline selected RO-Crate references from ``@graph`` into a catalog Dataset."""
    graph_index = build_graph_index(arc_content)
    result: dict[str, JsonValue] = dict(record)
    arc_label = f" for ARC {arc_id}" if arc_id else ""

    def warn(message: str) -> None:
        logger.warning("Catalog materialize%s: %s", arc_label, message)

    _materialize_person_properties_by_role(result, graph_index, warn)
    _replace_or_delete(result, ("license",), graph_index, warn, _materialize_license)
    if "comment" in result:
        _materialize_dataset_comments(result, graph_index, warn)
    _replace_or_delete(result, ("citation",), graph_index, warn, _materialize_citation)
    # Derive root spatialCoverage from Study Bounding Box params before hasPart loses `about`.
    _derive_spatial_coverage_from_bounding_boxes(result, graph_index, warn)
    _replace_or_delete(
        result,
        ("hasPart",),
        graph_index,
        warn,
        lambda value, index, warn_fn: _materialize_has_part(value, index, depth=1, warn=warn_fn),
    )
    return cast(CatalogDatasetRecord, result)


def _replace_or_delete(
    record: dict[str, JsonValue],
    keys: tuple[str, ...],
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
    materializer: Callable[[JsonValue, dict[str, JsonObject], Callable[[str], None]], JsonValue | None],
) -> None:
    for key in keys:
        if key not in record:
            continue
        materialized = materializer(record[key], graph_index, warn)
        if materialized is None:
            del record[key]
        else:
            record[key] = materialized


def _extract_ref_id(value: JsonValue | None) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        node_id = value.get("@id")
        if isinstance(node_id, str):
            return node_id
        alt_id = value.get("id")
        if isinstance(alt_id, str):
            return alt_id
    return None


def _node_has_type(node: JsonObject, type_name: str) -> bool:
    node_type = node.get("@type")
    if isinstance(node_type, str):
        return node_type == type_name or node_type.endswith(f"/{type_name}")
    if isinstance(node_type, list):
        return any(
            isinstance(item, str) and (item == type_name or item.endswith(f"/{type_name}")) for item in node_type
        )
    return False


def _is_fragment_id(node_id: str) -> bool:
    return node_id.startswith("#")


def _strip_fragment_ids(node: JsonObject) -> None:
    node_id = node.get("@id")
    if isinstance(node_id, str) and _is_fragment_id(node_id):
        del node["@id"]
    alt_id = node.get("id")
    if isinstance(alt_id, str) and _is_fragment_id(alt_id):
        del node["id"]


def _materialize_same_as(value: JsonValue, graph_index: dict[str, JsonObject]) -> JsonValue:
    r"""Preserve ``{"@id": "https://…"}`` shape so compact keeps the ``sameAs`` term."""
    if isinstance(value, str) and (value.startswith("http://") or value.startswith("https://")):
        return {"@id": value}
    if isinstance(value, dict):
        ref_id = _extract_ref_id(value)
        if isinstance(ref_id, str) and (ref_id.startswith("http://") or ref_id.startswith("https://")):
            return {"@id": ref_id}
    return _materialize_iri_value(value, graph_index)


def _materialize_person_identifier(value: JsonValue) -> JsonValue:
    """Pass through Person ``identifier``; flatten HTTP ``@id`` refs to plain URL strings."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        ref_id = _extract_ref_id(value)
        if isinstance(ref_id, str) and (ref_id.startswith("http://") or ref_id.startswith("https://")):
            return ref_id
        return value
    return value


def _orcid_iri_from_person_id(person_id: str) -> str | None:
    """Return ``person_id`` when it is an ``http(s)://orcid.org/…`` IRI (scheme case-insensitive)."""
    candidate = person_id.strip()
    if not candidate or " " in candidate:
        return None
    lowered = candidate.casefold()
    if any(lowered.startswith(prefix) and len(candidate) > len(prefix) for prefix in _ORCID_ID_PREFIXES):
        return candidate
    return None


def _materialize_iri_value(value: JsonValue, graph_index: dict[str, JsonObject]) -> JsonValue:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return value
    ref_id = _extract_ref_id(value)
    if ref_id is None:
        return value
    if ref_id.startswith("http://") or ref_id.startswith("https://"):
        return ref_id
    referenced = graph_index.get(ref_id)
    if referenced is None:
        return value
    name = referenced.get("name")
    return name if isinstance(name, str) else value


def _materialize_person_value(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonValue | None:
    items = value if isinstance(value, list) else [value]
    people = [person for item in items if (person := _materialize_single_person(item, graph_index, warn)) is not None]
    if not people:
        return None
    return cast(JsonValue, people)


def _person_list_value(people: list[JsonObject]) -> JsonValue | None:
    """Return person slots as a JSON array so single-author records stay iterable."""
    if not people:
        return None
    return cast(JsonValue, people)


def _job_title_role_names(source: JsonObject, graph_index: dict[str, JsonObject]) -> list[str]:
    """Resolve Person.jobTitle (string, DefinedTerm ref, or list) to role name strings."""
    job_title = source.get("jobTitle")
    if job_title is None:
        return []
    items = job_title if isinstance(job_title, list) else [job_title]
    names: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
            continue
        if not isinstance(item, dict):
            continue
        inline_name = item.get("name")
        if isinstance(inline_name, str) and inline_name.strip():
            names.append(inline_name.strip())
            continue
        ref_id = _extract_ref_id(item)
        if ref_id is None:
            continue
        node = graph_index.get(ref_id)
        if node is None:
            continue
        term_name = node.get("name")
        if isinstance(term_name, str) and term_name.strip():
            names.append(term_name.strip())
    return names


def _normalize_role_key(role_name: str) -> str:
    return "".join(character for character in role_name.casefold() if character.isalnum())


def _role_flags(role_names: list[str], *, source_property: str) -> tuple[bool, bool]:
    """Return ``(author_like, contributor_like)`` for catalog slot assignment."""
    role_keys = {_normalize_role_key(name) for name in role_names if _normalize_role_key(name)}
    if role_keys:
        author_like = bool(role_keys & _AUTHOR_ROLE_NAMES)
        contributor_like = bool(role_keys - _AUTHOR_ROLE_NAMES)
        return author_like, contributor_like
    # No jobTitle: honour the RO-Crate property the Person was listed under.
    if source_property == "contributor":
        return False, True
    if source_property == "author":
        return True, False
    return True, False


def _set_person_slot(record: dict[str, JsonValue], key: str, people: list[JsonObject]) -> None:
    value = _person_list_value(people)
    if value is not None:
        record[key] = value


def _materialize_person_properties_by_role(
    record: dict[str, JsonValue],
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> None:
    """Materialize creator/author/contributor and split ARCtrl jobTitle roles (#594)."""
    collected: list[tuple[JsonValue, str]] = []
    for key in _PERSON_PROPERTIES:
        if key not in record:
            continue
        value = record.pop(key)
        items = value if isinstance(value, list) else [value]
        collected.extend((item, key) for item in items)

    creators: list[JsonObject] = []
    authors: list[JsonObject] = []
    contributors: list[JsonObject] = []
    for item, source_property in collected:
        source = _resolve_person_source(item, graph_index, warn)
        if source is None:
            continue
        person = _materialize_single_person(item, graph_index, warn)
        if person is None:
            continue
        author_like, contributor_like = _role_flags(
            _job_title_role_names(source, graph_index),
            source_property=source_property,
        )
        if author_like:
            if source_property == "author":
                authors.append(person)
            else:
                creators.append(person)
        if contributor_like:
            # Shallow copy when also author-like so the two slots do not share one dict.
            contributors.append(dict(person) if author_like else person)

    _set_person_slot(record, "creator", creators)
    _set_person_slot(record, "author", authors)
    _set_person_slot(record, "contributor", contributors)


def _resolve_person_source(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonObject | None:
    ref_id = _extract_ref_id(value)
    if ref_id is not None:
        node = graph_index.get(ref_id)
        if node is None:
            warn(f"missing Person reference {ref_id}")
            return None
        if not _node_has_type(node, "Person"):
            warn(f"reference {ref_id} is not a Person node")
            return None
        source = dict(node)
        if isinstance(value, dict):
            for key, item in value.items():
                if key not in _ID_KEYS:
                    source[key] = item
        return source
    if isinstance(value, dict) and _node_has_type(value, "Person"):
        return dict(value)
    return None


def _materialize_single_person(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonObject | None:
    source = _resolve_person_source(value, graph_index, warn)
    if source is None:
        return None
    person: JsonObject = {"@type": "Person"}
    for field in _PERSON_FIELDS:
        if field not in source:
            continue
        field_value = source[field]
        if field == "affiliation":
            person[field] = _materialize_iri_value(field_value, graph_index)
        elif field == "sameAs":
            person[field] = _materialize_same_as(field_value, graph_index)
        elif field == "identifier":
            # schema.org identifier is not @type:@id; emit plain HTTP strings so compact
            # keeps a URL string (not {"id": …}). PropertyValue objects pass through (#551).
            person[field] = _materialize_person_identifier(field_value)
        else:
            person[field] = field_value
    # ARCtrl writes ORCID only as Person ``@id``; promote to ``identifier`` when unset (#765).
    if "identifier" not in person:
        person_id = source.get("@id")
        if isinstance(person_id, str):
            orcid = _orcid_iri_from_person_id(person_id)
            if orcid is not None:
                person["identifier"] = orcid
    _strip_fragment_ids(person)
    return person


def _is_http_iri(value: str) -> bool:
    """Return whether ``value`` is an absolute http(s) IRI (scheme case-insensitive)."""
    lowered = value.casefold()
    return lowered.startswith("http://") or lowered.startswith("https://")


def _license_from_node(license_node: JsonObject) -> JsonObject | None:
    url_value = license_node.get("url")
    if isinstance(url_value, str):
        return {"@type": "CreativeWork", "url": url_value}
    if isinstance(url_value, dict):
        url_ref = _extract_ref_id(url_value)
        if isinstance(url_ref, str) and _is_http_iri(url_ref):
            return {"@type": "CreativeWork", "url": url_ref}
    text_value = license_node.get("text")
    if isinstance(text_value, str):
        # ARCtrl often stores the licence IRI in ``text`` (harvester ≥ 3.2.0).
        if _is_http_iri(text_value):
            return {"@type": "CreativeWork", "url": text_value}
        return {"@type": "CreativeWork", "text": text_value}
    return None


def _materialize_license(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonValue | None:
    if isinstance(value, str):
        return value
    ref_id = _extract_ref_id(value)
    if ref_id is None:
        return value
    license_node = graph_index.get(ref_id)
    if license_node is None:
        # Direct schema.org license IRIs may have no CreativeWork node in @graph.
        if _is_http_iri(ref_id):
            return {"@type": "CreativeWork", "url": ref_id}
        warn(f"missing license reference {ref_id}")
        return None
    resolved = _license_from_node(license_node)
    if resolved is None:
        warn(f"license node {ref_id} has no url or text")
    return resolved


def _append_keywords(record: dict[str, JsonValue], text: str) -> None:
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts:
        return
    _extend_keywords(record, parts)


def _extend_keywords(record: dict[str, JsonValue], values: Sequence[JsonValue]) -> None:
    if not values:
        return
    keyword_values = list(values)
    existing = record.get("keywords")
    if existing is None:
        record["keywords"] = keyword_values
        return
    if isinstance(existing, list):
        record["keywords"] = [*existing, *keyword_values]
        return
    record["keywords"] = [existing, *keyword_values]


def _normalize_http_iri(iri: str) -> str:
    """Lowercase scheme and host; keep path/query/fragment unchanged."""
    parts = urlsplit(iri.strip())
    if not parts.scheme:
        return iri.strip()
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, parts.fragment))


def _about_term_identifier(value: JsonValue) -> str | None:
    if isinstance(value, dict):
        identifier = value.get("identifier")
        return identifier if isinstance(identifier, str) else None
    return None


def _subject_display_name(text: str, iri: str) -> str:
    """Prefer Comment text; fall back to the IRI path segment when text is blank."""
    stripped = text.strip()
    if stripped:
        return stripped
    path = urlsplit(iri).path.rstrip("/")
    segment = path.rsplit("/", 1)[-1] if path else ""
    return segment or iri


def _extend_about(record: dict[str, JsonValue], values: Sequence[JsonValue]) -> None:
    if not values:
        return
    existing = record.get("about")
    existing_list: list[JsonValue] = []
    if isinstance(existing, list):
        existing_list = list(existing)
    elif existing is not None:
        existing_list = [existing]
    seen = {
        _normalize_http_iri(identifier)
        for identifier in (_about_term_identifier(item) for item in existing_list)
        if isinstance(identifier, str)
    }
    about_values: list[JsonValue] = []
    for value in values:
        identifier = _about_term_identifier(value)
        if isinstance(identifier, str):
            key = _normalize_http_iri(identifier)
            if key in seen:
                continue
            seen.add(key)
        about_values.append(value)
    if not about_values:
        return
    merged = [*existing_list, *about_values]
    record["about"] = merged[0] if len(merged) == 1 else merged


def _node_is_per_term_keyword(node: JsonObject | None) -> bool:
    if node is None:
        return False
    name = node.get("name")
    return isinstance(name, str) and _per_term_payload(name) is not None


def _bracket_payload(name: str, word: str) -> str | None:
    """Return the bracket payload of a ``{word} [...]`` name, or None."""
    rest = name.strip()
    word_len = len(word)
    if len(rest) < word_len or rest[:word_len].casefold() != word:
        return None
    bracket = rest[word_len:].strip()
    if not bracket.startswith("[") or not bracket.endswith("]"):
        return None
    return bracket[1:-1].strip()


def _per_term_payload(name: str) -> str | None:
    """Return the bracket payload of a ``keyword [...]`` name, or None."""
    return _bracket_payload(name, _KEYWORD_COMMENT_WORD)


def _subject_term_iri(name: str) -> str | None:
    """Return the http(s) IRI from a ``subject [<IRI>]`` name, or None."""
    payload = _bracket_payload(name, _SUBJECT_COMMENT_WORD)
    if payload is None:
        return None
    return _http_term_iri(payload)


def _http_term_iri(value: str) -> str | None:
    candidate = value.strip()
    if _is_http_iri(candidate) and " " not in candidate:
        # Canonicalize scheme/host so uppercase schemes accepted at ingest still materialize.
        return _normalize_http_iri(candidate)
    return None


def _parse_per_term_keyword(name: str, text: str) -> _PerTermKeyword | None:
    payload = _per_term_payload(name)
    if payload is None:
        return None
    folded = payload.casefold()
    prefix = f"{_DDC_VOCAB_PREFIX.casefold()}:"
    if folded.startswith(prefix):
        identifier = _http_term_iri(payload[len(prefix) :])
        if identifier is not None:
            return _PerTermKeyword(text=text.strip(), identifier=identifier, vocab_prefix=_DDC_VOCAB_PREFIX)
    identifier = _http_term_iri(payload)
    return _PerTermKeyword(text=text.strip(), identifier=identifier, vocab_prefix=None)


def _ontology_source_iri(node: JsonObject) -> str | None:
    """Prefer ``url``, then ``file``, when the value is an http(s) IRI."""
    for key in ("url", "file"):
        value = node.get(key)
        if isinstance(value, str):
            iri = _http_term_iri(value)
        elif isinstance(value, dict):
            ref_id = _extract_ref_id(value)
            iri = _http_term_iri(ref_id) if isinstance(ref_id, str) else None
        else:
            iri = None
        if iri is not None:
            return iri
    return None


def _vocabulary_iri_for_term(
    graph_index: dict[str, JsonObject],
    identifier: str,
    vocab_prefix: str | None,
) -> str | None:
    for node in graph_index.values():
        if not _node_has_type(node, "OntologySourceReference"):
            continue
        source_iri = _ontology_source_iri(node)
        if source_iri is None:
            continue
        name = node.get("name")
        name_match = vocab_prefix is not None and isinstance(name, str) and name.casefold() == vocab_prefix.casefold()
        if name_match or identifier.startswith(source_iri):
            return source_iri
    return None


def _defined_term(
    text: str,
    identifier: str,
    graph_index: dict[str, JsonObject],
    vocab_prefix: str | None,
) -> JsonObject:
    term: JsonObject = {"@type": "DefinedTerm", "name": text, "identifier": identifier}
    vocabulary = _vocabulary_iri_for_term(graph_index, identifier, vocab_prefix)
    if vocabulary is not None:
        term["inDefinedTermSet"] = {"@id": vocabulary}
    return term


def _append_per_term_keyword(
    record: dict[str, JsonValue],
    keyword: _PerTermKeyword,
    graph_index: dict[str, JsonObject],
) -> None:
    if not keyword.text:
        return
    if keyword.identifier is None:
        _extend_keywords(record, [keyword.text])
        return
    _extend_keywords(
        record,
        [_defined_term(keyword.text, keyword.identifier, graph_index, keyword.vocab_prefix)],
    )


def _split_semicolon_list(text: str) -> list[str]:
    return [part.strip() for part in text.split(";") if part.strip()]


def _build_creator_organizations(names: list[str], urls: list[str]) -> list[JsonObject]:
    organizations: list[JsonObject] = []
    for index, name in enumerate(names):
        organization: JsonObject = {"@type": "Organization", "name": name}
        if index < len(urls):
            # IRI as ``{"@id": …}`` so catalog compact keeps the ``url`` term (not ``schema:url``).
            organization["url"] = {"@id": urls[index]}
        organizations.append(organization)
    return organizations


def _append_organization_creators(record: dict[str, JsonValue], organizations: list[JsonObject]) -> None:
    if not organizations:
        return
    existing = record.get("creator")
    if existing is None:
        record["creator"] = cast(JsonValue, organizations)
        return
    if isinstance(existing, list):
        record["creator"] = cast(JsonValue, [*existing, *organizations])
        return
    record["creator"] = cast(JsonValue, [existing, *organizations])


def _resolve_comment_node(
    item: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonObject | None:
    ref_id = _extract_ref_id(item)
    if ref_id is None:
        return None
    node = graph_index.get(ref_id)
    if node is None:
        warn(f"missing Comment reference {ref_id}")
        return None
    if not _node_has_type(node, "Comment"):
        warn(f"reference {ref_id} is not a Comment node")
        return None
    return node


def _buffer_creator_org_comment(
    name_key: str,
    text_str: str,
    creator_orgs: _CreatorOrgBuffers,
) -> bool:
    """Buffer Creator Organization / URL Comment text; return True when consumed."""
    if name_key == _CREATOR_ORGANIZATION_COMMENT:
        creator_orgs.names.extend(_split_semicolon_list(text_str))
        return True
    if name_key == _CREATOR_ORGANIZATION_URL_COMMENT:
        creator_orgs.urls.extend(_split_semicolon_list(text_str))
        return True
    return False


def _buffer_rdi_comment(
    name_key: str,
    text_str: str,
    rdi_catalog: _RdiCatalogBuffers,
) -> bool:
    """Buffer RDI / Description / URL Comment text; return True when consumed."""
    if name_key == _RDI_COMMENT:
        rdi_catalog.name = text_str
        return True
    if name_key == _RDI_DESCRIPTION_COMMENT:
        rdi_catalog.description = text_str
        return True
    if name_key == _RDI_URL_COMMENT:
        rdi_catalog.url = text_str
        return True
    return False


def _apply_landing_page_comment(text_str: str, record: dict[str, JsonValue]) -> None:
    """Set Dataset ``url`` from Landing Page Comment text when unset."""
    # IRI as ``{"@id": …}`` so catalog compact keeps the ``url`` term (not ``schema:url``).
    landing_url = text_str.strip()
    if "url" not in record and landing_url:
        record["url"] = {"@id": landing_url}


def _consume_mapped_comment(
    name_key: str,
    text_str: str,
    record: dict[str, JsonValue],
    buffers: _CommentMaterializeBuffers,
    *,
    split_aggregate_keywords: bool,
) -> bool:
    """Apply first-class Comment mappings; return True when the Comment is consumed."""
    if _buffer_creator_org_comment(name_key, text_str, buffers.creator_orgs):
        return True
    if name_key == _LANDING_PAGE_COMMENT:
        _apply_landing_page_comment(text_str, record)
        return True
    if _buffer_rdi_comment(name_key, text_str, buffers.rdi_catalog):
        return True
    mapped = _LDComment_NAME_MAP.get(name_key)
    if mapped == "keywords":
        if split_aggregate_keywords:
            _append_keywords(record, text_str)
        return True
    if mapped == "inLanguage":
        record["inLanguage"] = text_str
        return True
    return False


def _apply_included_in_data_catalog(
    record: dict[str, JsonValue],
    rdi_catalog: _RdiCatalogBuffers,
) -> None:
    """Set ``includedInDataCatalog`` from buffered RDI Comments when name is non-empty."""
    name = (rdi_catalog.name or "").strip()
    if not name:
        return
    catalog: JsonObject = {
        "@type": "DataCatalog",
        "name": name,
        "description": (rdi_catalog.description or "").strip(),
    }
    catalog_url = (rdi_catalog.url or "").strip()
    if catalog_url:
        # IRI as ``{"@id": …}`` so catalog compact keeps the ``url`` term (not ``schema:url``).
        catalog["url"] = {"@id": catalog_url}
    record["includedInDataCatalog"] = cast(JsonValue, catalog)


def _materialize_single_comment(
    node: JsonObject | None,
    record: dict[str, JsonValue],
    graph_index: dict[str, JsonObject],
    buffers: _CommentMaterializeBuffers,
    *,
    split_aggregate_keywords: bool,
) -> JsonObject | None:
    if node is None:
        return None
    name = node.get("name")
    text = node.get("text")
    name_str = name if isinstance(name, str) else ""
    text_str = text if isinstance(text, str) else ""
    subject_iri = _subject_term_iri(name_str)
    if subject_iri is not None:
        _extend_about(
            record,
            [
                _defined_term(
                    _subject_display_name(text_str, subject_iri),
                    subject_iri,
                    graph_index,
                    None,
                )
            ],
        )
        return None
    per_term = _parse_per_term_keyword(name_str, text_str)
    if per_term is not None:
        _append_per_term_keyword(record, per_term, graph_index)
        return None
    if _consume_mapped_comment(
        name_str.casefold(),
        text_str,
        record,
        buffers,
        split_aggregate_keywords=split_aggregate_keywords,
    ):
        return None
    comment: JsonObject = {"@type": "Comment"}
    if name_str:
        comment["name"] = name
    if text_str:
        comment["text"] = text
    _strip_fragment_ids(comment)
    return comment


def _materialize_dataset_comments(
    record: dict[str, JsonValue],
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> None:
    comment_value = record.pop("comment", None)
    if comment_value is None:
        return
    items = comment_value if isinstance(comment_value, list) else [comment_value]
    nodes = [_resolve_comment_node(item, graph_index, warn) for item in items]
    split_aggregate_keywords = not any(_node_is_per_term_keyword(node) for node in nodes)
    buffers = _CommentMaterializeBuffers(
        creator_orgs=_CreatorOrgBuffers(names=[], urls=[]),
        rdi_catalog=_RdiCatalogBuffers(),
    )
    inline_comments = [
        comment
        for node in nodes
        if (
            comment := _materialize_single_comment(
                node,
                record,
                graph_index,
                buffers,
                split_aggregate_keywords=split_aggregate_keywords,
            )
        )
        is not None
    ]
    if inline_comments:
        record["comment"] = cast(JsonValue, inline_comments)
    _append_organization_creators(
        record,
        _build_creator_organizations(buffers.creator_orgs.names, buffers.creator_orgs.urls),
    )
    _apply_included_in_data_catalog(record, buffers.rdi_catalog)


def _materialize_citation(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonValue | None:
    items = value if isinstance(value, list) else [value]
    citations = [
        citation for item in items if (citation := _materialize_single_citation(item, graph_index, warn)) is not None
    ]
    if not citations:
        return None
    return cast(JsonValue, citations)


def _materialize_single_citation(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> JsonObject | None:
    ref_id = _extract_ref_id(value)
    if ref_id is None:
        return None
    node = graph_index.get(ref_id)
    if node is None:
        warn(f"missing citation reference {ref_id}")
        return None
    if not any(_node_has_type(node, type_name) for type_name in _CITATION_TYPES):
        warn(f"reference {ref_id} is not a ScholarlyArticle or CreativeWork node")
        return None
    citation: JsonObject = {}
    node_type = node.get("@type")
    if isinstance(node_type, str | list):
        citation["@type"] = node_type
    for field in _CITATION_FIELDS:
        if field not in node:
            continue
        field_value = node[field]
        citation[field] = (
            _materialize_iri_value(field_value, graph_index) if field in _CITATION_IRI_FIELDS else field_value
        )
    _strip_fragment_ids(citation)
    return citation if citation else None


def _materialize_has_part(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    *,
    depth: int,
    warn: Callable[[str], None],
) -> JsonValue | None:
    if depth > _MAX_HAS_PART_DEPTH:
        return None
    items: list[JsonValue]
    if isinstance(value, list):
        items = value
    elif isinstance(value, str | dict):
        items = [value]
    else:
        return None
    parts = [
        part
        for item in items
        if (part := _materialize_has_part_item(item, graph_index, depth=depth, warn=warn)) is not None
    ]
    if not parts:
        return None
    return cast(JsonValue, parts)


def _copy_dataset_part_fields(part: JsonObject, node: JsonObject) -> None:
    for field in _DATASET_PART_FIELDS:
        if field in node:
            part[field] = node[field]


def _materialize_has_part_item(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
    *,
    depth: int,
    warn: Callable[[str], None],
) -> JsonObject | None:
    ref_id = _extract_ref_id(value)
    if ref_id is None:
        return None
    node = graph_index.get(ref_id)
    if node is None:
        warn(f"missing hasPart reference {ref_id}")
        return None
    if not _node_has_type(node, "Dataset"):
        warn(f"reference {ref_id} is not a Dataset node")
        return None

    part: JsonObject = {"@id": ref_id, "@type": "Dataset"}
    _copy_dataset_part_fields(part, node)
    for prop in _PERSON_PROPERTIES:
        if prop in node:
            part[prop] = node[prop]
    _materialize_person_properties_by_role(part, graph_index, warn)

    nested_has_part = node.get("hasPart")
    if depth < _MAX_HAS_PART_DEPTH and node.get("additionalType") == "Study" and nested_has_part is not None:
        materialized_nested = _materialize_has_part(
            nested_has_part,
            graph_index,
            depth=depth + 1,
            warn=warn,
        )
        if materialized_nested is not None:
            part["hasPart"] = materialized_nested
    return part


def _iter_ref_values(value: JsonValue | None) -> list[JsonValue]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _additional_type_is(node: JsonObject, type_name: str) -> bool:
    target = type_name.casefold()
    additional = node.get("additionalType")
    if isinstance(additional, str):
        return additional.casefold() == target
    if isinstance(additional, list):
        return any(isinstance(item, str) and item.casefold() == target for item in additional)
    return False


def _is_valid_lat(value: float) -> bool:
    return _LAT_MIN <= value <= _LAT_MAX


def _is_valid_lon(value: float) -> bool:
    return _LON_MIN <= value <= _LON_MAX


def _schema_org_box(south: float, west: float, north: float, east: float) -> _BoundingBox | None:
    """Validate schema.org GeoShape.box order (south west north east)."""
    coords_ok = _is_valid_lat(south) and _is_valid_lon(west) and _is_valid_lat(north) and _is_valid_lon(east)
    if coords_ok and south <= north and west <= east:
        return _BoundingBox(south=south, west=west, north=north, east=east)
    return None


def _bounding_box_coord_parts(raw: JsonValue) -> list[str] | None:
    """Normalize ParameterValue ``value`` to four coordinate tokens (schema.org box order)."""
    parts: list[str] | None = None
    if isinstance(raw, list):
        if len(raw) == _BOX_COORD_COUNT and all(
            not isinstance(item, bool) and isinstance(item, int | float | str) for item in raw
        ):
            parts = [str(item).strip() for item in raw]
    elif isinstance(raw, str):
        text = raw.strip()
        if text:
            parts = [piece for piece in text.replace(",", " ").split() if piece]
    if parts is None or len(parts) != _BOX_COORD_COUNT:
        return None
    return parts


def _parse_bounding_box_value(raw: JsonValue) -> _BoundingBox | None:
    """Parse ParameterValue ``value`` as schema.org box (south west north east)."""
    parts = _bounding_box_coord_parts(raw)
    if parts is None:
        return None
    try:
        south, west, north, east = (float(part) for part in parts)
    except ValueError:
        return None
    return _schema_org_box(south, west, north, east)


def _union_bounding_boxes(boxes: list[_BoundingBox]) -> _BoundingBox | None:
    if not boxes:
        return None
    return _BoundingBox(
        south=min(box.south for box in boxes),
        west=min(box.west for box in boxes),
        north=max(box.north for box in boxes),
        east=max(box.east for box in boxes),
    )


def _resolve_graph_node(
    value: JsonValue,
    graph_index: dict[str, JsonObject],
) -> JsonObject | None:
    if isinstance(value, dict) and any(key not in _ID_KEYS for key in value):
        # Inline object (may still carry @id).
        return value
    ref_id = _extract_ref_id(value)
    if ref_id is None:
        return None
    return graph_index.get(ref_id)


def _collect_bounding_boxes_from_study(
    study: JsonObject,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> list[_BoundingBox]:
    boxes: list[_BoundingBox] = []
    for about_item in _iter_ref_values(study.get("about")):
        process = _resolve_graph_node(about_item, graph_index)
        if process is None or not _node_has_type(process, "LabProcess"):
            continue
        for param_item in _iter_ref_values(process.get("parameterValue")):
            param = _resolve_graph_node(param_item, graph_index)
            if param is None:
                continue
            name = param.get("name")
            if not isinstance(name, str) or name.casefold() != _BOUNDING_BOX_PARAM:
                continue
            raw_value = param.get("value")
            parsed = _parse_bounding_box_value(raw_value)
            if parsed is None:
                warn(f"unparseable Bounding Box ParameterValue {raw_value!r}")
                continue
            boxes.append(parsed)
    return boxes


def _collect_study_bounding_boxes(
    has_part: JsonValue | None,
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> list[_BoundingBox]:
    boxes: list[_BoundingBox] = []
    for item in _iter_ref_values(has_part):
        node = _resolve_graph_node(item, graph_index)
        if node is None or not _node_has_type(node, "Dataset"):
            continue
        if not _additional_type_is(node, "Study"):
            continue
        boxes.extend(_collect_bounding_boxes_from_study(node, graph_index, warn))
    return boxes


def _format_box_coord(value: float) -> str:
    return str(int(value)) if value.is_integer() else str(value)


def _derive_spatial_coverage_from_bounding_boxes(
    record: dict[str, JsonValue],
    graph_index: dict[str, JsonObject],
    warn: Callable[[str], None],
) -> None:
    """Set root ``spatialCoverage`` from Study Bounding Box ParameterValues (ARC unchanged)."""
    if "spatialCoverage" in record:
        return
    boxes = _collect_study_bounding_boxes(record.get("hasPart"), graph_index, warn)
    union = _union_bounding_boxes(boxes)
    if union is None:
        return
    box_text = " ".join(_format_box_coord(coord) for coord in (union.south, union.west, union.north, union.east))
    record["spatialCoverage"] = {
        "@type": "Place",
        "geo": {
            "@type": "GeoShape",
            "box": box_text,
        },
    }
