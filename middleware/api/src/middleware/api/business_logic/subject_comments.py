"""Inject per-RDI default Subject as Investigation ``subject [<URI>]`` Comments.

Hybrid ownership (#769): harvesters may already emit subject Comments; the API only
adds the registry ``default_subject`` when that term URI is absent (exactly once).
ARCtrl forbids duplicate Comment names on one holder, so identity lives in the name.
"""

from __future__ import annotations

import hashlib
import re
from typing import Final
from urllib.parse import urlsplit, urlunsplit

from middleware.api.business_logic.exceptions import InvalidJsonSemanticError
from middleware.api.rdi_registry import RdiDefaultSubject
from middleware.shared.json_types import JsonObject, JsonValue, RoCrateContent, RoCrateGraphNode

_SUBJECT_WORD: Final = "subject"
_SUBJECT_NAME_RE: Final = re.compile(
    rf"^{re.escape(_SUBJECT_WORD)}\s*\[(.+)\]\s*$",
    re.IGNORECASE,
)


def subject_comment_name(term_uri: str) -> str:
    """Return the Investigation Comment name for a subject term URI."""
    return f"{_SUBJECT_WORD} [{term_uri}]"


def enrich_investigation_default_subject(
    arc_content: RoCrateContent,
    *,
    default_subject: RdiDefaultSubject | None,
) -> RoCrateContent:
    """Append the RDI default subject Comment when missing; mutate and return ``arc_content``."""
    if default_subject is None:
        return arc_content

    graph = arc_content.get("@graph")
    if not isinstance(graph, list):
        msg = "RO-Crate @graph must be a list"
        raise InvalidJsonSemanticError(msg)

    comment_name = subject_comment_name(default_subject.uri)
    if _investigation_has_subject_uri(graph, default_subject.uri):
        _ensure_vocabulary_source(graph, default_subject.vocabulary_uri)
        return arc_content

    comment_id = _stable_subject_comment_id(default_subject.uri)
    root = _root_dataset(graph)
    graph.append({
        "@id": comment_id,
        "@type": "Comment",
        "name": comment_name,
        "text": default_subject.label,
    })
    existing_refs = root.get("comment")
    new_ref: JsonObject = {"@id": comment_id}
    if existing_refs is None:
        root["comment"] = [new_ref]
    elif isinstance(existing_refs, list):
        root["comment"] = [*existing_refs, new_ref]
    elif isinstance(existing_refs, dict):
        root["comment"] = [existing_refs, new_ref]
    else:
        root["comment"] = [new_ref]

    _ensure_vocabulary_source(graph, default_subject.vocabulary_uri)
    return arc_content


def _stable_subject_comment_id(term_uri: str) -> str:
    digest = hashlib.sha256(term_uri.encode()).hexdigest()[:16]
    return f"#Comment_subject_{digest}"


def _normalize_http_iri(iri: str) -> str:
    """Lowercase scheme and host; keep path/query/fragment unchanged."""
    parts = urlsplit(iri.strip())
    if not parts.scheme:
        return iri.strip()
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, parts.fragment))


def _parse_subject_term_uri(name: str) -> str | None:
    match = _SUBJECT_NAME_RE.match(name.strip())
    if match is None:
        return None
    payload = match.group(1).strip()
    lowered = payload.lower()
    if not lowered.startswith(("http://", "https://")) or " " in payload:
        return None
    return payload


def _investigation_has_subject_uri(graph: list[JsonValue], term_uri: str) -> bool:
    target = _normalize_http_iri(term_uri)
    root = _root_dataset(graph)
    by_id = _nodes_by_id(graph)
    for ref in _iter_comment_refs(root.get("comment")):
        ref_id = _ref_id(ref)
        if ref_id is None:
            continue
        node = by_id.get(ref_id)
        if node is None or not _is_comment_node(node):
            continue
        name = node.get("name")
        if not isinstance(name, str):
            continue
        parsed = _parse_subject_term_uri(name)
        if parsed is not None and _normalize_http_iri(parsed) == target:
            return True
    return False


def _ensure_vocabulary_source(graph: list[JsonValue], vocabulary_uri: str | None) -> None:
    if vocabulary_uri is None:
        return
    for item in graph:
        if not isinstance(item, dict):
            continue
        if not _node_has_type(item, "OntologySourceReference"):
            continue
        for key in ("url", "file"):
            value = item.get(key)
            if isinstance(value, str) and (
                value == vocabulary_uri or vocabulary_uri.startswith(value) or value.startswith(vocabulary_uri)
            ):
                return
    source_name = _vocabulary_source_name(vocabulary_uri)
    source_id = f"#OSR_{source_name}"
    if any(isinstance(item, dict) and item.get("@id") == source_id for item in graph):
        return
    graph.append({
        "@id": source_id,
        "@type": "OntologySourceReference",
        "name": source_name,
        "file": vocabulary_uri,
    })


def _vocabulary_source_name(vocabulary_uri: str) -> str:
    lowered = vocabulary_uri.casefold()
    if "agrovoc" in lowered:
        return "AGROVOC"
    host = re.sub(r"^https?://", "", vocabulary_uri, flags=re.IGNORECASE)
    host = host.split("/")[0]
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", host).strip("_") or "Vocabulary"
    return slug[:64]


def _node_types(node: RoCrateGraphNode) -> set[str]:
    raw = node.get("@type")
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, list):
        return {item for item in raw if isinstance(item, str)}
    return set()


def _node_has_type(node: RoCrateGraphNode, type_name: str) -> bool:
    return type_name in _node_types(node)


def _is_comment_node(node: RoCrateGraphNode) -> bool:
    return "Comment" in _node_types(node)


def _root_dataset(graph: list[JsonValue]) -> RoCrateGraphNode:
    for item in graph:
        if isinstance(item, dict) and item.get("@id") == "./":
            return item
    msg = "RO-Crate @graph must contain a root data entity with @id './'"
    raise InvalidJsonSemanticError(msg)


def _nodes_by_id(graph: list[JsonValue]) -> dict[str, RoCrateGraphNode]:
    by_id: dict[str, RoCrateGraphNode] = {}
    for item in graph:
        if not isinstance(item, dict):
            continue
        node_id = item.get("@id")
        if isinstance(node_id, str):
            by_id[node_id] = item
    return by_id


def _ref_id(ref: JsonValue) -> str | None:
    if isinstance(ref, dict):
        ref_id = ref.get("@id")
        return ref_id if isinstance(ref_id, str) else None
    return None


def _iter_comment_refs(existing_refs: JsonValue | None) -> list[JsonValue]:
    if isinstance(existing_refs, list):
        return list(existing_refs)
    if isinstance(existing_refs, dict):
        return [existing_refs]
    return []
