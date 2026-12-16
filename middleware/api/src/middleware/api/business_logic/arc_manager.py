"""ARC management operations for creating, updating, and syncing ARCs."""

import json
import logging
from datetime import UTC, datetime

from arctrl import ARC
from opentelemetry import trace

from middleware.api.arc_store import (
    ArcStore,
    ArcStoreTransientError,
    CatalogFinalizeResult,
    ConsolidatedArcStore,
)
from middleware.api.business_logic.exceptions import (
    ArcIdentityMismatchError,
    BusinessLogicError,
    DuplicateArcInHarvestError,
    InvalidJsonSemanticError,
    TransientError,
)
from middleware.api.business_logic.ports import TaskDispatcher
from middleware.api.business_logic.rdi_comments import enrich_investigation_rdi_comments
from middleware.api.business_logic.subject_comments import enrich_investigation_default_subject
from middleware.api.business_logic.task_payloads import ArcSyncTask
from middleware.api.document_store import (
    ArcIdentityConflictError,
    DocumentStore,
    DocumentStoreUnavailableError,
    DuplicateArcError,
)
from middleware.api.document_store.arc_document import ArcEvent, ArcEventType
from middleware.api.document_store.harvest_document import CatalogPushEventType, HarvestCatalogEvent
from middleware.api.rdi_registry import RdiRegistryEntry, lookup_rdi_entry
from middleware.api.rocrate import RocrateParseError, parse_rocrate
from middleware.shared.api_models.common.models import ArcOperationResult, ArcResponse, ArcStatus
from middleware.shared.api_models.common.rocrate import RoCratePayload
from middleware.shared.identity import calculate_arc_id
from middleware.shared.json_types import RoCrateContent
from middleware.shared.security.url_redact import redact_url_userinfo

logger = logging.getLogger(__name__)

# Cap skipped arc_ids embedded in CATALOG_PUSH_* messages (CouchDB size).
_CATALOG_SKIP_IDS_IN_MESSAGE = 20


def _catalog_push_event_message(rdi: str, outcome: CatalogFinalizeResult) -> str:
    """Build operator-facing SUCCESS/SKIPPED text, including a bounded skip summary when needed."""
    base = f"Published catalog for RDI {rdi}" if outcome.pushed else f"Catalog for RDI {rdi} unchanged on remote"
    if not outcome.skipped:
        return base
    dataset_label = "dataset" if outcome.dataset_count == 1 else "datasets"
    skipped_ids = [arc_id for arc_id, _reason in outcome.skipped]
    shown = skipped_ids[:_CATALOG_SKIP_IDS_IN_MESSAGE]
    remainder = len(skipped_ids) - len(shown)
    id_part = ", ".join(shown)
    if remainder > 0:
        id_part = f"{id_part}, +{remainder} more"
    return f"{base} ({outcome.dataset_count} {dataset_label}, {len(skipped_ids)} skipped: {id_part})"


class ArcManager:
    """Handles ARC creation, update, and GitLab synchronization.

    Owns the two main domain operations:
    - ``create_or_update_arc``: fast CouchDB storage + enqueue GitLab sync (API mode)
    - ``sync_to_gitlab``: perform the slow GitLab sync (worker mode)

    Dual-slot wiring: ``store`` is the required per-ARC :class:`ArcStore`;
    ``consolidated_store`` is the optional :class:`ConsolidatedArcStore` used only for
    finalize / ``CATALOG_PUSH_*``.
    """

    def __init__(
        self,
        store: ArcStore,
        doc_store: DocumentStore,
        task_dispatcher: TaskDispatcher | None = None,
        consolidated_store: ConsolidatedArcStore | None = None,
        rdi_registry: list[RdiRegistryEntry] | None = None,
    ) -> None:
        """Initialize the ArcManager.

        Args:
            store: Per-ARC ArcStore for Git persistence.
            doc_store: DocumentStore for CouchDB persistence.
            task_dispatcher: Optional dispatcher for enqueueing GitLab sync jobs (API mode only).
            consolidated_store: Optional ConsolidatedArcStore for catalog finalize.
            rdi_registry: Deployment RDI registry for Investigation Comment enrichment.
        """
        self._store = store
        self._consolidated_store = consolidated_store
        self._doc_store = doc_store
        self._dispatcher = task_dispatcher
        self._rdi_registry = list(rdi_registry) if rdi_registry is not None else []
        self._tracer = trace.get_tracer(__name__)

    @property
    def store(self) -> ArcStore:
        """Underlying per-ARC ArcStore (used by health checks and shutdown delegation)."""
        return self._store

    @property
    def consolidated_store(self) -> ConsolidatedArcStore | None:
        """Optional ConsolidatedArcStore, or ``None`` when unset."""
        return self._consolidated_store

    async def shutdown(self) -> None:
        """Release resources held by both store slots when present."""
        await self._store.shutdown()
        if self._consolidated_store is not None:
            await self._consolidated_store.shutdown()

    async def create_or_update_arc(
        self,
        rdi: str,
        arc: RoCratePayload | RoCrateContent,
        client_id: str | None,
        harvest_id: str | None = None,
    ) -> ArcOperationResult:
        """Create or update an ARC with fast CouchDB storage and async GitLab sync.

        This method performs fast CouchDB storage and enqueues GitLab sync.
        It must only be called by the API (requires configured task_dispatcher).

        Args:
            rdi: Research Data Infrastructure identifier.
            arc: Validated or raw RO-Crate payload.
            client_id: The client identifier.
            harvest_id: Optional harvest run identifier.

        Returns:
            ArcOperationResult: Response containing details of the processed ARC.

        Raises:
            InvalidJsonSemanticError: If the JSON is semantically incorrect.
            DuplicateArcInHarvestError: If the ARC conflicts with a prior harvest submit.
            ArcIdentityMismatchError: If an existing ``arc_{arc_id}`` has a different
                strip-normalized identity (HTTP 409; distinct from harvest content 409;
                NFC is #537).
            DocumentStoreUnavailableError: If the document store cannot serve the write
                (missing database or failed re-init). The API maps this to HTTP 503.
            BusinessLogicError: If an error occurs during the operation or if not in API mode.
        """
        if not self._dispatcher:
            raise BusinessLogicError("create_or_update_arc can only be called in API mode")

        with self._tracer.start_as_current_span(
            "api.ArcManager.create_or_update_arc",
            attributes={"rdi": rdi, "client_id": client_id if client_id is not None else ""},
        ) as span:
            logger.info("[%s] Starting ARC creation/update: rdi=%s", client_id, rdi)
            try:
                try:
                    rocrate = parse_rocrate(arc)
                except RocrateParseError as exc:
                    raise InvalidJsonSemanticError(str(exc)) from exc
                arc_content = rocrate.model_dump(by_alias=True)
                entry = lookup_rdi_entry(self._rdi_registry, rdi)
                enrich_investigation_rdi_comments(
                    arc_content,
                    rdi=rdi,
                    description=entry.description,
                    url=entry.url,
                )
                enrich_investigation_default_subject(
                    arc_content,
                    default_subject=entry.default_subject,
                )
                doc_result = await self._doc_store.store_arc(
                    rdi,
                    arc_content,
                    rocrate.identifier,
                    harvest_id=harvest_id,
                )
                arc_id = doc_result.arc_id
                span.set_attribute("arc_id", arc_id)

                is_new = doc_result.is_new
                has_changes = doc_result.has_changes

                logger.info(
                    "[%s] Stored ARC %s in CouchDB (is_new=%s, has_changes=%s); enqueueing Git sync",
                    client_id,
                    arc_id,
                    is_new,
                    has_changes,
                )
                self._dispatcher.dispatch_sync_arc(
                    ArcSyncTask(
                        rdi=rdi,
                        arc=json.dumps(arc_content),
                        client_id=client_id,
                        is_new=is_new,
                        has_changes=has_changes,
                    )
                )

                status = ArcStatus.CREATED if is_new else ArcStatus.UPDATED
                result = ArcResponse(
                    id=arc_id,
                    status=status,
                    timestamp=datetime.now(UTC).isoformat() + "Z",
                )

                span.set_attribute("success", True)

                return ArcOperationResult(
                    client_id=client_id,
                    rdi=rdi,
                    message="Stored in CouchDB successfully",
                    arc=result,
                )

            except Exception as e:
                logger.error("[%s] Unexpected error while processing ARC: %s", client_id, e, exc_info=True)
                span.record_exception(e)
                if isinstance(e, InvalidJsonSemanticError):
                    raise
                if isinstance(e, BusinessLogicError):
                    raise
                if isinstance(e, DocumentStoreUnavailableError):
                    raise
                if isinstance(e, ArcIdentityConflictError):
                    raise ArcIdentityMismatchError(str(e)) from e
                if isinstance(e, DuplicateArcError):
                    raise DuplicateArcInHarvestError(str(e)) from e
                raise BusinessLogicError(f"unexpected error encountered: {str(e)}") from e

    async def finalize_catalog(
        self,
        rdi: str,
        *,
        harvest_id: str | None = None,
        record_transient_as_failed: bool = False,
    ) -> bool:
        """Rebuild and publish the RDI catalog file (worker mode only).

        When ``record_transient_as_failed`` is True (Celery retries exhausted), a
        still-transient error appends ``CATALOG_PUSH_FAILED`` once before re-raise.
        Mid-retry attempts keep the event log quiet so a later success is not
        preceded by false failures.
        """
        if self._dispatcher:
            raise BusinessLogicError("finalize_catalog must not be called in API mode")
        if self._consolidated_store is None:
            raise BusinessLogicError("finalize_catalog requires consolidated_store to be configured")

        with self._tracer.start_as_current_span(
            "api.ArcManager.finalize_catalog",
            attributes={"rdi": rdi, "harvest_id": harvest_id or ""},
        ) as span:
            try:
                outcome = await self._consolidated_store.finalize(rdi=rdi)
                span.set_attribute("pushed", outcome.pushed)
                span.set_attribute("dataset_count", outcome.dataset_count)
                span.set_attribute("skipped_count", len(outcome.skipped))
                if harvest_id is not None:
                    event_type = (
                        CatalogPushEventType.CATALOG_PUSH_SUCCESS
                        if outcome.pushed
                        else CatalogPushEventType.CATALOG_PUSH_SKIPPED
                    )
                    await self._append_harvest_catalog_event(
                        harvest_id,
                        event_type,
                        _catalog_push_event_message(rdi, outcome),
                    )
                return outcome.pushed
            except ArcStoreTransientError as exc:
                logger.info(
                    "Transient error during catalog finalize for RDI %s (harvest %s): %s",
                    rdi,
                    harvest_id or "none",
                    exc,
                )
                span.record_exception(exc)
                if record_transient_as_failed:
                    await self._try_record_catalog_failure(harvest_id, str(exc))
                raise TransientError(str(exc)) from exc
            except Exception as exc:
                await self._try_record_catalog_failure(harvest_id, str(exc))
                span.record_exception(exc)
                if isinstance(exc, BusinessLogicError):
                    raise
                raise BusinessLogicError(f"catalog finalize failed: {exc}") from exc

    async def _try_record_catalog_failure(self, harvest_id: str | None, message: str) -> None:
        """Best-effort CATALOG_PUSH_FAILED append; never raises."""
        if harvest_id is None:
            return
        try:
            await self._append_harvest_catalog_event(
                harvest_id,
                CatalogPushEventType.CATALOG_PUSH_FAILED,
                redact_url_userinfo(message),
            )
        except Exception as log_error:  # noqa: BLE001
            logger.warning(
                "Could not record catalog failure on harvest %s: %s",
                harvest_id,
                log_error,
            )

    async def _append_harvest_catalog_event(
        self,
        harvest_id: str,
        event_type: CatalogPushEventType,
        message: str,
    ) -> None:
        if self._consolidated_store is None:
            return
        event = HarvestCatalogEvent(
            timestamp=datetime.now(UTC),
            type=event_type,
            message=redact_url_userinfo(message),
        )
        await self._doc_store.update_harvest(
            harvest_id,
            {"append_catalog_event": event.model_dump(mode="json")},
        )

    async def _try_record_git_push_failure(self, arc_id: str | None, error: BaseException) -> None:
        """Best-effort GIT_PUSH_FAILED append; never raises."""
        if arc_id is None:
            return
        try:
            await self._doc_store.add_event(
                arc_id,
                ArcEvent(
                    timestamp=datetime.now(UTC),
                    type=ArcEventType.GIT_PUSH_FAILED,
                    message=redact_url_userinfo(f"GitLab sync failed: {error!s}"),
                ),
            )
        except Exception as log_error:  # noqa: BLE001
            logger.warning("Could not log sync failure to CouchDB: %s", log_error)

    @staticmethod
    def _arc_id_from_sync_payload(arc: str, rdi: str) -> str:
        """Parse Celery RO-Crate JSON and return the document/store arc_id."""
        try:
            arc_content = json.loads(arc)
            rocrate = parse_rocrate(arc_content)
        except json.JSONDecodeError as exc:
            raise InvalidJsonSemanticError(f"Invalid RO-Crate JSON: {exc}") from exc
        except RocrateParseError as exc:
            raise InvalidJsonSemanticError(str(exc)) from exc
        return calculate_arc_id(rocrate.identifier, rdi)

    async def _skip_if_present_unchanged(self, arc_id: str, span: trace.Span) -> bool:
        """Return True after recording skip when store already has the ARC."""
        already_present = await self._store.exists(arc_id)
        span.set_attribute("arc_store.exists", already_present)
        if not already_present:
            logger.info(
                "Git sync for ARC %s: project missing on DataHub (reason=missing_on_datahub); running full sync",
                arc_id,
            )
            span.set_attribute("git.sync_reason", "missing_on_datahub")
            return False

        await self._doc_store.add_event(
            arc_id,
            ArcEvent(
                timestamp=datetime.now(UTC),
                type=ArcEventType.GIT_PUSH_SKIPPED,
                message=("Git sync skipped: DataHub already has project, content unchanged (reason=present_unchanged)"),
            ),
        )
        logger.info("Git sync for ARC %s skipped (reason=present_unchanged)", arc_id)
        span.set_attribute("git.pushed", False)
        span.set_attribute("git.sync_reason", "present_unchanged")
        span.set_attribute("success", True)
        return True

    async def _record_git_sync_outcome(self, arc_id: str, *, pushed: bool, skip_reason: str) -> None:
        """Append success or no-commit skip event after create_or_update.

        ``skip_reason`` is the sync-branch reason (``changed`` / ``missing_on_datahub``) so
        no-push outcomes stay greppable when recreate ran but git had nothing to commit.
        """
        if pushed:
            await self._doc_store.add_event(
                arc_id,
                ArcEvent(
                    timestamp=datetime.now(UTC),
                    type=ArcEventType.GIT_PUSH_SUCCESS,
                    message="Successfully synchronized to GitLab",
                ),
            )
            logger.info("Successfully synced ARC %s to GitLab", arc_id)
            return

        await self._doc_store.add_event(
            arc_id,
            ArcEvent(
                timestamp=datetime.now(UTC),
                type=ArcEventType.GIT_PUSH_SKIPPED,
                message=f"Git sync completed with no commit/push (reason={skip_reason})",
            ),
        )
        logger.info("Git sync for ARC %s completed with no commit/push (reason=%s)", arc_id, skip_reason)

    async def sync_to_gitlab(
        self,
        rdi: str,
        arc: str,
        *,
        is_new: bool = True,
        has_changes: bool = True,
        record_transient_as_failed: bool = False,
    ) -> None:
        """Synchronize ARC to GitLab storage.

        This method performs the slow GitLab sync operation. It must only be
        called by background workers (requires NO task_dispatcher).

        When ``record_transient_as_failed`` is True (Celery retries exhausted), a
        still-transient error appends ``GIT_PUSH_FAILED`` once before re-raise.

        For unchanged content, probes DataHub project existence first: skip write/push
        when the project is already present; recreate when missing.

        Args:
            rdi: Research Data Infrastructure identifier.
            arc: RO-Crate JSON string (Celery hard-cut payload; no dict round-trip).
            is_new: Whether document storage created a new ARC document.
            has_changes: Whether document storage detected content changes.
            record_transient_as_failed: Persist GIT_PUSH_FAILED on exhausted transient retries.

        Raises:
            InvalidJsonSemanticError: If the JSON is semantically incorrect.
            BusinessLogicError: If an error occurs during the operation or if in API mode.
        """
        if self._dispatcher:
            raise BusinessLogicError("sync_to_gitlab must not be called in API mode")

        with self._tracer.start_as_current_span(
            "api.ArcManager.sync_to_gitlab",
            attributes={"rdi": rdi, "is_new": is_new, "has_changes": has_changes},
        ) as span:
            logger.info("Starting GitLab sync for RDI: %s", rdi)
            arc_id: str | None = None
            try:
                arc_id = self._arc_id_from_sync_payload(arc, rdi)
                span.set_attribute("arc_id", arc_id)

                sync_reason = "changed"
                if is_new or has_changes:
                    logger.info(
                        "Git sync for ARC %s: full sync (reason=changed, is_new=%s, has_changes=%s)",
                        arc_id,
                        is_new,
                        has_changes,
                    )
                    span.set_attribute("git.sync_reason", "changed")
                elif await self._skip_if_present_unchanged(arc_id, span):
                    return
                else:
                    # Unchanged content but DataHub missing → recreate; keep reason for no-push events.
                    sync_reason = "missing_on_datahub"

                arc_obj = ARC.from_rocrate_json_string(arc)
                logger.info("Triggering Git storage for ARC %s", arc_id)
                pushed = await self._store.create_or_update(arc_id, arc_obj, rdi=rdi)
                await self._record_git_sync_outcome(arc_id, pushed=pushed, skip_reason=sync_reason)
                span.set_attribute("git.pushed", pushed)
                span.set_attribute("success", True)

            except ArcStoreTransientError as e:
                logger.info("Transient error during GitLab sync for ARC %s: %s", arc_id or "unknown", e)
                span.record_exception(e)
                if record_transient_as_failed:
                    await self._try_record_git_push_failure(arc_id, e)
                raise TransientError(str(e)) from e

            except Exception as e:
                logger.error("Unexpected error while syncing ARC to GitLab: %s", e, exc_info=True)
                span.record_exception(e)
                await self._try_record_git_push_failure(arc_id, e)
                if isinstance(e, InvalidJsonSemanticError):
                    raise
                if isinstance(e, BusinessLogicError):
                    raise
                raise BusinessLogicError(f"unexpected error encountered: {e!s}") from e
