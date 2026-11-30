"""Bounded parallel ARC submission helpers for :class:`ApiClient`."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from middleware.shared.api_models.v3.models import SubmitHarvestArcRequest

from .models import HarvestError, HarvestErrorType

if TYPE_CHECKING:
    from arctrl import ARC

    from .config import Config

logger = logging.getLogger(__name__)


class HarvestParallelMixin:
    """Mixin: submit harvest ARCs with bounded concurrency and stream-raise drain (#655)."""

    _config: Config

    @classmethod
    async def _cancel_pending_arc_tasks(cls, pending_tasks: set[asyncio.Task[None]]) -> None:
        """Cancel and await remaining ARC submission tasks."""
        for pending_task in pending_tasks:
            pending_task.cancel()
        await asyncio.gather(*pending_tasks, return_exceptions=True)

    @staticmethod
    def _attach_harvest_metadata(
        exc: BaseException,
        *,
        harvest_id: str | None = None,
        harvest_errors: list[HarvestError] | None = None,
    ) -> None:
        """Attach harvest context for callers (e.g. harvester ``harvest_id_from_exception``)."""
        target = cast(Any, exc)
        try:
            if harvest_id is not None:
                target.harvest_id = harvest_id
            if harvest_errors is not None:
                target.harvest_errors = list(harvest_errors)
        except (AttributeError, TypeError):
            # Some built-in exception types reject arbitrary attributes.
            logger.debug("Could not attach harvest metadata to %s", type(exc).__name__, exc_info=True)

    @staticmethod
    def _record_duplicate_arc_error(
        harvest_id: str,
        identifier: str,
        errors: list[HarvestError],
    ) -> None:
        """Append a client-side duplicate-identifier error and log it."""
        logger.error(
            "Duplicate ARC identifier '%s' in harvest %s — "
            "several ARCs share the same identifier (client-side data error).",
            identifier,
            harvest_id,
        )
        errors.append(
            HarvestError(
                arc_id=identifier,
                error_type=HarvestErrorType.DUPLICATE,
                message=f"Duplicate ARC identifier '{identifier}' — two ARCs share the same identifier",
                timestamp=datetime.now(UTC).isoformat(),
            )
        )

    def _process_completed_arc_tasks(
        self,
        harvest_id: str,
        done_tasks: set[asyncio.Task[None]],
        task_identifiers: dict[asyncio.Task[None], str | None],
    ) -> tuple[list[HarvestError], Exception | None]:
        """Return (errors, catastrophic_error) for completed submission tasks."""
        errors: list[HarvestError] = []
        catastrophic_error: Exception | None = None

        client = cast(Any, self)
        for done_task in done_tasks:
            arc_id = task_identifiers.pop(done_task, None)
            try:
                done_task.result()
            except Exception as e:  # noqa: BLE001
                if client._is_catastrophic_harvest_error(e):  # noqa: SLF001
                    if catastrophic_error is None:
                        catastrophic_error = e
                else:
                    errors.append(
                        HarvestError(
                            arc_id=arc_id,
                            error_type=HarvestErrorType.SUBMISSION_FAILED,
                            message=str(e),
                            timestamp=datetime.now(UTC).isoformat(),
                        )
                    )
                    logger.warning("Skipping failed ARC submission in harvest %s: %s", harvest_id, e)

        return errors, catastrophic_error

    async def _drain_pending_arc_submissions(
        self,
        harvest_id: str,
        pending_tasks: set[asyncio.Task[None]],
        task_identifiers: dict[asyncio.Task[None], str | None],
        errors: list[HarvestError],
    ) -> Exception | None:
        """Await in-flight submits and fold their outcomes into ``errors``."""
        if not pending_tasks:
            return None
        done, _ = await asyncio.wait(pending_tasks)
        pending_tasks.clear()
        new_errors, catastrophic_error = self._process_completed_arc_tasks(harvest_id, done, task_identifiers)
        errors.extend(new_errors)
        return catastrophic_error

    async def _wait_for_arc_concurrency_slot(
        self,
        harvest_id: str,
        pending_tasks: set[asyncio.Task[None]],
        task_identifiers: dict[asyncio.Task[None], str | None],
        errors: list[HarvestError],
    ) -> None:
        """Block until under max_concurrency; abort on catastrophic task failure."""
        if len(pending_tasks) < self._config.max_concurrency:
            return
        done, pending = await asyncio.wait(pending_tasks, return_when=asyncio.FIRST_COMPLETED)
        pending_tasks.clear()
        pending_tasks.update(pending)
        new_errors, catastrophic_error = self._process_completed_arc_tasks(harvest_id, done, task_identifiers)
        errors.extend(new_errors)
        if catastrophic_error is not None:
            await self._cancel_pending_arc_tasks(pending_tasks)
            pending_tasks.clear()
            self._attach_harvest_metadata(catastrophic_error, harvest_errors=errors)
            raise catastrophic_error

    async def _submit_one_harvest_arc(self, harvest_id: str, arc_item: dict[str, Any]) -> None:
        """POST a single validated RO-Crate into an open harvest."""
        client = cast(Any, self)
        request = SubmitHarvestArcRequest(arc=client._validate_rocrate(arc_item))  # noqa: SLF001
        await client._post(f"v3/harvests/{harvest_id}/arcs", request)  # noqa: SLF001

    async def _submit_arcs_parallel(
        self,
        harvest_id: str,
        arcs: AsyncGenerator[ARC | dict[str, Any] | str, None] | AsyncIterator[ARC | dict[str, Any] | str],
    ) -> list[HarvestError]:
        """Submit all ARCs in bounded parallelism and return per-item errors.

        Intra-batch duplicate-identifier skip and item-level submission failures are
        recorded client-side (durable policy); skipped duplicates never reach the server.
        """
        pending_tasks: set[asyncio.Task[None]] = set()
        task_identifiers: dict[asyncio.Task[None], str | None] = {}
        errors: list[HarvestError] = []
        seen_identifiers: set[str] = set()
        client = cast(Any, self)

        try:
            async for arc in arcs:
                serialized = client._serialize_arc(arc)  # noqa: SLF001
                identifier = client._extract_identifier_from_rocrate(serialized)  # noqa: SLF001
                if identifier is not None:
                    if identifier in seen_identifiers:
                        self._record_duplicate_arc_error(harvest_id, identifier, errors)
                        continue
                    seen_identifiers.add(identifier)

                task = asyncio.create_task(self._submit_one_harvest_arc(harvest_id, serialized))
                task_identifiers[task] = identifier
                pending_tasks.add(task)
                await self._wait_for_arc_concurrency_slot(harvest_id, pending_tasks, task_identifiers, errors)
        except Exception as stream_error:
            # Stream raised (e.g. harvester plugin failure): drain in-flight POSTs
            # before propagating so fail_harvest does not race trailing submits (#655).
            # Catastrophic HTTP aborts clear pending_tasks before re-raising, so this
            # drain is a no-op on that path. A fatal result from the drain itself must
            # still propagate: the harvest-client contract re-raises those errors.
            catastrophic_error = await self._drain_pending_arc_submissions(
                harvest_id, pending_tasks, task_identifiers, errors
            )
            if catastrophic_error is not None:
                self._attach_harvest_metadata(catastrophic_error, harvest_errors=errors)
                raise catastrophic_error from stream_error
            self._attach_harvest_metadata(stream_error, harvest_errors=errors)
            raise

        catastrophic_error = await self._drain_pending_arc_submissions(
            harvest_id, pending_tasks, task_identifiers, errors
        )
        if catastrophic_error is not None:
            self._attach_harvest_metadata(catastrophic_error, harvest_errors=errors)
            raise catastrophic_error

        return errors
