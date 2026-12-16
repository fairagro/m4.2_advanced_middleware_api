"""Unit tests for the unified BusinessLogic class."""

import json
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from rocrate_fixtures import minimal_rocrate_dict

from middleware.api.arc_store import ArcStoreError, ArcStoreTransientError
from middleware.api.business_logic import (
    ArcIdentityMismatchError,
    BusinessLogic,
    BusinessLogicError,
    BusinessLogicFactory,
    BusinessLogicPorts,
    InvalidJsonSemanticError,
    SetupError,
    TransientError,
)
from middleware.api.business_logic.rdi_comments import enrich_investigation_rdi_comments
from middleware.api.business_logic.task_payloads import ArcSyncTask
from middleware.api.document_store import (
    ArcIdentityConflictError,
    ArcStoreResult,
    DocumentStoreUnavailableError,
)
from middleware.api.document_store.arc_document import ArcEventType
from middleware.api.document_store.harvest_document import HarvestDocument, HarvestStatistics
from middleware.api.rdi_registry import RdiRegistryEntry
from middleware.shared.api_models.common.models import ArcOperationResult, ArcStatus, HarvestStatus
from middleware.shared.json_types import RoCrateContent


@pytest.mark.asyncio
async def test_api_mode_always_schedules_per_arc_sync(
    api_logic_with_catalog: BusinessLogic,
    mock_doc_store: MagicMock,
    mock_task_dispatcher: MagicMock,
    mock_consolidated_store: MagicMock,
) -> None:
    """With consol. configured, ingest still schedules per-ARC sync (not catalog)."""
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)

    await api_logic_with_catalog.create_or_update_arc("test-rdi", minimal_rocrate_dict("ABC"), "client")

    mock_task_dispatcher.dispatch_sync_arc.assert_called_once()
    mock_consolidated_store.create_or_update.assert_not_called()


@pytest.mark.asyncio
async def test_transition_harvest_enqueues_finalize_when_consolidated_configured(
    api_logic_with_catalog: BusinessLogic,
    mock_task_dispatcher: MagicMock,
) -> None:
    """Completing a harvest enqueues catalog finalize when consolidated_store is set."""
    harvest = HarvestDocument(
        doc_id="harvest-1",
        rdi="edal",
        client_id="client",
        started_at=datetime.now(UTC),
        status=HarvestStatus.RUNNING,
        statistics=HarvestStatistics(arcs_new=1),
    )
    completed = harvest.model_copy(
        update={"status": HarvestStatus.COMPLETED, "statistics": HarvestStatistics(arcs_new=1, arcs_submitted=1)},
    )
    with patch.object(
        api_logic_with_catalog._harvest_manager,  # noqa: SLF001
        "transition_harvest",
        AsyncMock(return_value=completed),
    ):
        result = await api_logic_with_catalog.transition_harvest(harvest, HarvestStatus.COMPLETED, "client")

    assert result.status == HarvestStatus.COMPLETED
    mock_task_dispatcher.dispatch_finalize_catalog.assert_called_once()


@pytest.mark.asyncio
async def test_transition_harvest_skips_finalize_without_consolidated_store(
    api_logic: BusinessLogic,
    mock_task_dispatcher: MagicMock,
) -> None:
    """Without consolidated_store, harvest COMPLETED does not enqueue finalize."""
    harvest = HarvestDocument(
        doc_id="harvest-1",
        rdi="edal",
        client_id="client",
        started_at=datetime.now(UTC),
        status=HarvestStatus.RUNNING,
        statistics=HarvestStatistics(),
    )
    completed = harvest.model_copy(update={"status": HarvestStatus.COMPLETED})
    with patch.object(
        api_logic._harvest_manager,  # noqa: SLF001
        "transition_harvest",
        AsyncMock(return_value=completed),
    ):
        await api_logic.transition_harvest(harvest, HarvestStatus.COMPLETED, "client")

    mock_task_dispatcher.dispatch_finalize_catalog.assert_not_called()


@pytest.mark.asyncio
async def test_transition_harvest_enqueues_finalize_for_unchanged_catalog_harvest(
    api_logic_with_catalog: BusinessLogic,
    mock_task_dispatcher: MagicMock,
) -> None:
    """Unchanged consolidating harvests still enqueue finalize (bootstrap/retry)."""
    harvest = HarvestDocument(
        doc_id="harvest-1",
        rdi="edal",
        client_id="client",
        started_at=datetime.now(UTC),
        status=HarvestStatus.RUNNING,
        statistics=HarvestStatistics(arcs_submitted=3, arcs_unchanged=3),
    )
    completed = harvest.model_copy(update={"status": HarvestStatus.COMPLETED})
    with patch.object(
        api_logic_with_catalog._harvest_manager,  # noqa: SLF001
        "transition_harvest",
        AsyncMock(return_value=completed),
    ):
        await api_logic_with_catalog.transition_harvest(harvest, HarvestStatus.COMPLETED, "client")

    mock_task_dispatcher.dispatch_finalize_catalog.assert_called_once()


@pytest.mark.asyncio
async def test_transition_already_completed_reenqueues_finalize(
    api_logic_with_catalog: BusinessLogic,
    mock_task_dispatcher: MagicMock,
    mock_doc_store: MagicMock,
) -> None:
    """Re-completing an already COMPLETED harvest re-enqueues catalog finalize."""
    harvest = HarvestDocument(
        doc_id="harvest-1",
        rdi="edal",
        client_id="client",
        started_at=datetime.now(UTC),
        status=HarvestStatus.COMPLETED,
        statistics=HarvestStatistics(arcs_submitted=1, arcs_unchanged=1),
    )

    result = await api_logic_with_catalog.transition_harvest(harvest, HarvestStatus.COMPLETED, "client")

    assert result.status == HarvestStatus.COMPLETED
    mock_doc_store.update_harvest.assert_not_called()
    mock_task_dispatcher.dispatch_finalize_catalog.assert_called_once()
    task = mock_task_dispatcher.dispatch_finalize_catalog.call_args.args[0]
    assert task.rdi == "edal"
    assert task.harvest_id == "harvest-1"


@pytest.mark.asyncio
async def test_shutdown_closes_both_stores(
    mock_config: MagicMock,
    mock_store: MagicMock,
    mock_consolidated_store: MagicMock,
    mock_doc_store: MagicMock,
) -> None:
    """Shutdown releases both ArcStore slots when consolidated_store is present."""
    mock_doc_store.close = AsyncMock()
    logic = BusinessLogic(
        config=mock_config,
        store=mock_store,
        doc_store=mock_doc_store,
        consolidated_store=mock_consolidated_store,
    )
    await logic.shutdown()
    mock_store.shutdown.assert_awaited_once()
    mock_consolidated_store.shutdown.assert_awaited_once()
    mock_doc_store.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_api_mode_create_or_update_success(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_task_dispatcher: MagicMock
) -> None:
    """Test create_or_update_arc in API mode."""
    rdi = "test-rdi"
    arc_data = minimal_rocrate_dict("ABC")
    client_id = "test-client"

    # Mock doc_store result
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)

    # Mock ARC
    with patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class:
        mock_arc_instance = MagicMock()
        mock_arc_instance.Identifier = "ABC"
        mock_arc_class.from_rocrate_json_string.return_value = mock_arc_instance

        with patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"):
            result = await api_logic.create_or_update_arc(rdi, arc_data, client_id)

    assert isinstance(result, ArcOperationResult)
    assert result.arc.id == "arc_id"
    assert result.arc.status == ArcStatus.CREATED

    # Verify calls — stored/queued body includes Investigation RDI Comments
    mock_doc_store.store_arc.assert_called_once()
    stored_rdi, stored_arc, stored_identifier = mock_doc_store.store_arc.call_args.args[:3]
    assert stored_rdi == rdi
    assert stored_identifier == "ABC"
    comment_names = {
        node.get("name") for node in stored_arc["@graph"] if isinstance(node, dict) and node.get("@type") == "Comment"
    }
    assert {"RDI", "RDI Description", "RDI URL"} <= comment_names
    mock_task_dispatcher.dispatch_sync_arc.assert_called_once_with(
        ArcSyncTask(
            rdi=rdi,
            arc=json.dumps(stored_arc),
            client_id=client_id,
            is_new=True,
            has_changes=True,
        )
    )


@pytest.mark.asyncio
async def test_create_or_update_arc_injects_registry_default_subject(
    mock_store: MagicMock,
    mock_doc_store: MagicMock,
    api_ports: BusinessLogicPorts,
) -> None:
    """Ingest with omitted default_subject adds AGROVOC c_49876 Comment when missing."""
    rdi = "edal"
    config = MagicMock()
    config.known_rdis = [RdiRegistryEntry(id=rdi)]
    logic = BusinessLogic(config=config, store=mock_store, doc_store=mock_doc_store, ports=api_ports)
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)
    arc_data = minimal_rocrate_dict("ABC")

    await logic.create_or_update_arc(rdi, arc_data, "client")

    stored_arc = mock_doc_store.store_arc.call_args.args[1]
    subject_names = [
        node.get("name") for node in stored_arc["@graph"] if isinstance(node, dict) and node.get("@type") == "Comment"
    ]
    assert "subject [http://aims.fao.org/aos/agrovoc/c_49876]" in subject_names


@pytest.mark.asyncio
async def test_create_or_update_arc_skips_subject_when_default_null(
    mock_store: MagicMock,
    mock_doc_store: MagicMock,
    api_ports: BusinessLogicPorts,
) -> None:
    """Registry ``default_subject: null`` must not inject a subject Comment."""
    rdi = "edal"
    config = MagicMock()
    config.known_rdis = [RdiRegistryEntry(id=rdi, default_subject=None)]
    logic = BusinessLogic(config=config, store=mock_store, doc_store=mock_doc_store, ports=api_ports)
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)

    await logic.create_or_update_arc(rdi, minimal_rocrate_dict("ABC"), "client")

    stored_arc = mock_doc_store.store_arc.call_args.args[1]
    subject_names = [
        node.get("name")
        for node in stored_arc["@graph"]
        if isinstance(node, dict) and node.get("@type") == "Comment" and isinstance(node.get("name"), str)
    ]
    assert not any(name.casefold().startswith("subject [") for name in subject_names if isinstance(name, str))


@pytest.mark.asyncio
async def test_api_mode_rejects_conflicting_rdi_comment(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_task_dispatcher: MagicMock
) -> None:
    """Comment[RDI] mismatch fails before store/sync with InvalidJsonSemanticError."""
    arc_data = minimal_rocrate_dict("ABC")
    enrich_investigation_rdi_comments(arc_data, rdi="edaphobase", description="", url="")

    with pytest.raises(InvalidJsonSemanticError, match="conflicts with authorized RDI"):
        await api_logic.create_or_update_arc("edal", arc_data, "client")

    mock_doc_store.store_arc.assert_not_called()
    mock_task_dispatcher.dispatch_sync_arc.assert_not_called()


@pytest.mark.asyncio
async def test_api_mode_standalone_always_accepted(
    api_logic_with_catalog: BusinessLogic,
    mock_doc_store: MagicMock,
    mock_task_dispatcher: MagicMock,
) -> None:
    """Standalone create_or_update_arc succeeds even when consolidated_store is configured."""
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)
    arc_data = minimal_rocrate_dict("ABC")

    result = await api_logic_with_catalog.create_or_update_arc("test-rdi", arc_data, "client")

    assert result.arc.id == "arc_id"
    mock_doc_store.store_arc.assert_called_once()
    mock_task_dispatcher.dispatch_sync_arc.assert_called_once()
    mock_task_dispatcher.dispatch_finalize_catalog.assert_not_called()


@pytest.mark.asyncio
async def test_api_mode_harvest_scoped_with_consolidated_still_syncs(
    api_logic_with_catalog: BusinessLogic, mock_doc_store: MagicMock, mock_task_dispatcher: MagicMock
) -> None:
    """Harvest-scoped upload schedules per-ARC sync when consolidated_store is set."""
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=True, has_changes=True)
    mock_doc_store.get_harvest = AsyncMock(return_value=MagicMock(client_id="client"))
    arc_data = minimal_rocrate_dict("ABC")

    result = await api_logic_with_catalog.create_or_update_arc("test-rdi", arc_data, "client", harvest_id="harvest-1")

    assert result.arc.id == "arc_id"
    mock_doc_store.store_arc.assert_called_once()
    mock_task_dispatcher.dispatch_sync_arc.assert_called_once()


@pytest.mark.asyncio
async def test_api_mode_sync_to_gitlab_forbidden(api_logic: BusinessLogic) -> None:
    """Test calling sync_to_gitlab in API mode raises error."""
    with pytest.raises(BusinessLogicError, match="sync_to_gitlab must not be called in API mode"):
        await api_logic.sync_to_gitlab("rdi", "{}")


@pytest.mark.asyncio
async def test_health_check(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_broker_health_checker: MagicMock
) -> None:
    """Test health_check includes only real dependencies."""
    mock_doc_store.health_check.return_value = True

    mock_broker_health_checker.is_healthy.return_value = True
    result = await api_logic.health_check()

    assert result == {
        "couchdb_reachable": True,
        "rabbitmq": True,
    }


@pytest.mark.asyncio
async def test_health_check_failures(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_broker_health_checker: MagicMock
) -> None:
    """Test aggregated health check with failures."""
    mock_doc_store.health_check.return_value = False

    mock_broker_health_checker.is_healthy.return_value = False

    status = await api_logic.health_check()
    assert status["couchdb_reachable"] is False
    assert status["rabbitmq"] is False


@pytest.mark.asyncio
async def test_lifecycle_methods(api_logic: BusinessLogic, mock_doc_store: MagicMock) -> None:
    """Test lifecycle methods through the business logic."""
    async with api_logic as ctx:
        assert ctx == api_logic
        mock_doc_store.ensure_initialized.assert_called_once()

    mock_doc_store.close.assert_called_once()


@pytest.mark.asyncio
async def test_setup_failure(api_logic: BusinessLogic, mock_doc_store: MagicMock) -> None:
    """Test setup failure."""
    mock_doc_store.ensure_initialized.side_effect = Exception("DB Fail")
    with pytest.raises(SetupError, match="Failed to setup business logic"):
        await api_logic.startup()


@pytest.mark.asyncio
async def test_worker_mode_sync_to_gitlab_success(
    worker_logic: BusinessLogic, mock_store: MagicMock, mock_doc_store: MagicMock
) -> None:
    """Test sync_to_gitlab logs GIT_PUSH_SUCCESS when the store pushes."""
    rdi = "test-rdi"
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class:
        mock_arc_instance = MagicMock()
        mock_arc_instance.Identifier = "ABC"
        mock_arc_class.from_rocrate_json_string.return_value = mock_arc_instance

        with patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"):
            await worker_logic.sync_to_gitlab(rdi, arc_json)

        mock_arc_class.from_rocrate_json_string.assert_called_once_with(arc_json)

    # Verify store called
    mock_store.create_or_update.assert_called_once()
    args, kwargs = mock_store.create_or_update.call_args
    assert args[0] == "arc_id"
    assert kwargs["rdi"] == rdi
    mock_doc_store.add_event.assert_called_once()
    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type is ArcEventType.GIT_PUSH_SUCCESS


@pytest.mark.asyncio
async def test_sync_to_gitlab_logs_skipped_when_no_push(
    worker_logic: BusinessLogic, mock_store: MagicMock, mock_doc_store: MagicMock
) -> None:
    """Test sync_to_gitlab logs GIT_PUSH_SKIPPED when create_or_update did not push."""
    mock_store.create_or_update = AsyncMock(return_value=False)
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        await worker_logic.sync_to_gitlab("test-rdi", arc_json, is_new=True, has_changes=True)

    mock_doc_store.add_event.assert_called_once()
    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type is ArcEventType.GIT_PUSH_SKIPPED
    assert "no commit/push" in event.message
    assert "reason=changed" in event.message


@pytest.mark.asyncio
async def test_sync_to_gitlab_no_push_after_missing_recreate_keeps_missing_reason(
    worker_logic: BusinessLogic, mock_store: MagicMock, mock_doc_store: MagicMock
) -> None:
    """Unchanged+missing recreate with no commit must not mislabel reason as changed."""
    mock_store.exists = AsyncMock(return_value=False)
    mock_store.create_or_update = AsyncMock(return_value=False)
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        await worker_logic.sync_to_gitlab(
            "test-rdi",
            arc_json,
            is_new=False,
            has_changes=False,
        )

    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type is ArcEventType.GIT_PUSH_SKIPPED
    assert "reason=missing_on_datahub" in event.message
    assert "reason=changed" not in event.message


@pytest.mark.asyncio
async def test_sync_to_gitlab_skips_when_unchanged_and_store_exists(
    worker_logic: BusinessLogic, mock_store: MagicMock, mock_doc_store: MagicMock
) -> None:
    """Unchanged + already in store → no create_or_update; GIT_PUSH_SKIPPED present_unchanged."""
    mock_store.exists = AsyncMock(return_value=True)
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"):
        await worker_logic.sync_to_gitlab(
            "test-rdi",
            arc_json,
            is_new=False,
            has_changes=False,
        )

    mock_store.exists.assert_awaited_once_with("arc_id")
    mock_store.create_or_update.assert_not_called()
    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type is ArcEventType.GIT_PUSH_SKIPPED
    assert "present_unchanged" in event.message


@pytest.mark.asyncio
async def test_sync_to_gitlab_full_sync_when_unchanged_and_store_missing(
    worker_logic: BusinessLogic, mock_store: MagicMock, mock_doc_store: MagicMock
) -> None:
    """Unchanged + missing in store → full create_or_update."""
    mock_store.exists = AsyncMock(return_value=False)
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        await worker_logic.sync_to_gitlab(
            "test-rdi",
            arc_json,
            is_new=False,
            has_changes=False,
        )

    mock_store.exists.assert_awaited_once_with("arc_id")
    mock_store.create_or_update.assert_called_once()
    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type is ArcEventType.GIT_PUSH_SUCCESS


@pytest.mark.asyncio
async def test_sync_to_gitlab_changed_skips_exists_probe(worker_logic: BusinessLogic, mock_store: MagicMock) -> None:
    """New/changed content always full-syncs without calling exists."""
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        await worker_logic.sync_to_gitlab(
            "test-rdi",
            arc_json,
            is_new=False,
            has_changes=True,
        )

    mock_store.exists.assert_not_called()
    mock_store.create_or_update.assert_called_once()


@pytest.mark.asyncio
async def test_sync_to_gitlab_transient_error_skips_failure_event(
    worker_logic: BusinessLogic,
    mock_store: MagicMock,
    mock_doc_store: MagicMock,
) -> None:
    """Mid-retry transient sync must not append GIT_PUSH_FAILED."""
    mock_store.create_or_update = AsyncMock(side_effect=ArcStoreTransientError("git unreachable"))
    mock_doc_store.add_event = AsyncMock()
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        with pytest.raises(TransientError, match="git unreachable"):
            await worker_logic.sync_to_gitlab("test-rdi", arc_json)

    mock_doc_store.add_event.assert_not_called()


@pytest.mark.asyncio
async def test_sync_to_gitlab_exhausted_transient_records_failure_event(
    worker_logic: BusinessLogic,
    mock_store: MagicMock,
    mock_doc_store: MagicMock,
) -> None:
    """Final Celery attempt records GIT_PUSH_FAILED before re-raising TransientError."""
    mock_store.create_or_update = AsyncMock(side_effect=ArcStoreTransientError("git unreachable"))
    mock_doc_store.add_event = AsyncMock()
    arc_json = json.dumps(minimal_rocrate_dict("ABC"))

    with (
        patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class,
        patch("middleware.api.business_logic.arc_manager.calculate_arc_id", return_value="arc_id"),
    ):
        mock_arc_class.from_rocrate_json_string.return_value = MagicMock(Identifier="ABC")
        with pytest.raises(TransientError, match="git unreachable"):
            await worker_logic.sync_to_gitlab(
                "test-rdi",
                arc_json,
                record_transient_as_failed=True,
            )

    mock_doc_store.add_event.assert_called_once()
    event = mock_doc_store.add_event.call_args.args[1]
    assert event.type.value == "GIT_PUSH_FAILED"
    assert "git unreachable" in event.message


@pytest.mark.asyncio
async def test_worker_mode_create_or_update_forbidden(worker_logic: BusinessLogic) -> None:
    """Test calling create_or_update_arc in Worker mode raises error."""
    with pytest.raises(BusinessLogicError, match="create_or_update_arc can only be called in API mode"):
        await worker_logic.create_or_update_arc("rdi", {}, "client")


@pytest.mark.asyncio
async def test_api_mode_enqueues_sync_if_no_changes(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_task_dispatcher: MagicMock
) -> None:
    """Unchanged content still enqueues Git sync; worker decides skip vs recreate."""
    mock_doc_store.store_arc.return_value = ArcStoreResult(arc_id="arc_id", is_new=False, has_changes=False)

    rdi = "test-rdi"
    arc_data = minimal_rocrate_dict("ABC")

    await api_logic.create_or_update_arc(rdi, arc_data, "client")

    mock_doc_store.store_arc.assert_called_once()
    mock_task_dispatcher.dispatch_sync_arc.assert_called_once()
    task = mock_task_dispatcher.dispatch_sync_arc.call_args.args[0]
    assert task.is_new is False
    assert task.has_changes is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        (True, True),
        (False, True),
        (False, False),
    ],
)
async def test_api_mode_always_dispatches_sync_arc(
    api_logic: BusinessLogic,
    mock_doc_store: MagicMock,
    mock_task_dispatcher: MagicMock,
    case: tuple[bool, bool],
) -> None:
    """Every successful harvest ARC persist enqueues Git sync with change flags."""
    is_new, has_changes = case
    mock_doc_store.store_arc.return_value = ArcStoreResult(
        arc_id="arc_id",
        is_new=is_new,
        has_changes=has_changes,
    )
    mock_doc_store.get_harvest = AsyncMock(return_value=MagicMock(client_id="client"))

    rdi = "test-rdi"
    harvest_id = "harvest-1"
    arc_data = minimal_rocrate_dict("ABC")

    await api_logic.create_or_update_arc(rdi, arc_data, "client", harvest_id=harvest_id)

    mock_task_dispatcher.dispatch_sync_arc.assert_called_once()
    task = mock_task_dispatcher.dispatch_sync_arc.call_args.args[0]
    assert task.is_new is is_new
    assert task.has_changes is has_changes


def test_factory_create_api_mode() -> None:
    """Test factory creates API mode BusinessLogic."""
    config = MagicMock()
    config.couchdb = MagicMock()
    config.known_rdis = []

    with (
        patch("middleware.api.business_logic.business_logic_factory.CouchDB"),
        patch("middleware.api.business_logic.business_logic_factory.create_arc_stores") as mock_create,
    ):
        mock_create.return_value = (MagicMock(), None)
        bl = BusinessLogicFactory.create(
            config,
            mode="api",
            task_dispatcher=MagicMock(),
            broker_health_checker=MagicMock(),
        )

    assert isinstance(bl, BusinessLogic)


@pytest.mark.asyncio
async def test_create_or_update_arc_parse_failure(api_logic: BusinessLogic) -> None:
    """Test create_or_update_arc with missing identifier."""
    # Since we now use fast validation, an empty dict fails the identifier check
    with pytest.raises(InvalidJsonSemanticError):
        await api_logic.create_or_update_arc("test_rdi", {}, "client_1")


@pytest.mark.asyncio
async def test_create_or_update_missing_identifier(api_logic: BusinessLogic) -> None:
    """Test create_or_update_arc with missing Identifier in RO-Crate graph."""
    # Data has @graph but no "@id": "./" element with identifier
    arc_data = {"@context": "https://w3id.org/ro/crate/1.1/context", "@graph": [{"@id": "not-root"}]}

    with pytest.raises(InvalidJsonSemanticError):
        await api_logic.create_or_update_arc("test_rdi", cast(RoCrateContent, arc_data), "client_1")


@pytest.mark.asyncio
async def test_create_or_update_generic_exception(api_logic: BusinessLogic, mock_doc_store: MagicMock) -> None:
    """Test create_or_update_arc with unexpected exception."""
    mock_doc_store.store_arc.side_effect = Exception("Unexpected failure")
    # Valid data to pass the fast identifier check
    arc_data = minimal_rocrate_dict("test")

    with pytest.raises(BusinessLogicError, match="unexpected error encountered"):
        await api_logic.create_or_update_arc("test_rdi", cast(RoCrateContent, arc_data), "client_1")


@pytest.mark.asyncio
async def test_create_or_update_store_unavailable_is_not_wrapped(
    api_logic: BusinessLogic, mock_doc_store: MagicMock
) -> None:
    """Store unavailability stays typed so ARC writes can return HTTP 503."""
    mock_doc_store.store_arc.side_effect = DocumentStoreUnavailableError("re-initialization failed")
    arc_data = minimal_rocrate_dict("test")

    with pytest.raises(DocumentStoreUnavailableError, match="re-initialization failed"):
        await api_logic.create_or_update_arc("test_rdi", cast(RoCrateContent, arc_data), "client_1")


@pytest.mark.asyncio
async def test_create_or_update_identity_mismatch_raises_and_skips_sync(
    api_logic: BusinessLogic, mock_doc_store: MagicMock, mock_task_dispatcher: MagicMock
) -> None:
    """Identity conflict from document store maps to ArcIdentityMismatchError without Git sync."""
    mock_doc_store.store_arc.side_effect = ArcIdentityConflictError(
        "Identity conflict for arc_id 'abc': stored identifier/rdi do not match"
    )
    arc_data = minimal_rocrate_dict("colliding")

    with pytest.raises(ArcIdentityMismatchError, match="Identity conflict"):
        await api_logic.create_or_update_arc("test_rdi", cast(RoCrateContent, arc_data), "client_1")

    mock_task_dispatcher.dispatch_sync_arc.assert_not_called()


@pytest.mark.asyncio
async def test_sync_to_gitlab_missing_identifier(worker_logic: BusinessLogic) -> None:
    """Test sync_to_gitlab with missing Identifier."""
    arc_json = json.dumps({"@context": "https://w3id.org/ro/crate/1.1/context", "@graph": [{"@id": "arc"}]})

    with pytest.raises(InvalidJsonSemanticError):
        await worker_logic.sync_to_gitlab("test_rdi", arc_json)


@pytest.mark.asyncio
async def test_sync_to_gitlab_generic_exception(worker_logic: BusinessLogic, mock_store: MagicMock) -> None:
    """Test sync_to_gitlab with unexpected exception."""
    mock_store.create_or_update.side_effect = Exception("Git failure")
    arc_json = json.dumps(minimal_rocrate_dict("test"))

    with patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class:
        mock_arc_obj = MagicMock()
        mock_arc_obj.Identifier = "test"
        mock_arc_class.from_rocrate_json_string.return_value = mock_arc_obj

        with pytest.raises(BusinessLogicError, match="unexpected error encountered"):
            await worker_logic.sync_to_gitlab("test_rdi", arc_json)


@pytest.mark.asyncio
async def test_sync_to_gitlab_redacts_oauth_token_in_failure_event(
    worker_logic: BusinessLogic,
    mock_store: MagicMock,
    mock_doc_store: MagicMock,
) -> None:
    """GIT_PUSH_FAILED event messages redact oauth2 credentials via ArcStoreError.__str__."""
    mock_store.create_or_update.side_effect = ArcStoreError(
        "failed to push to 'https://oauth2:secret-token@gitlab.example.com/group/arc.git'"
    )
    arc_json = json.dumps(minimal_rocrate_dict("test"))

    with patch("middleware.api.business_logic.arc_manager.ARC") as mock_arc_class:
        mock_arc_obj = MagicMock()
        mock_arc_obj.Identifier = "test"
        mock_arc_class.from_rocrate_json_string.return_value = mock_arc_obj

        with pytest.raises(BusinessLogicError, match="https://\\*\\*\\*@gitlab.example.com"):
            await worker_logic.sync_to_gitlab("test_rdi", arc_json)

    mock_doc_store.add_event.assert_awaited()
    event = mock_doc_store.add_event.await_args.args[1]
    assert "secret-token" not in event.message
    assert "https://***@gitlab.example.com" in event.message


@pytest.mark.asyncio
async def test_sync_to_gitlab_business_logic_error(api_logic: BusinessLogic) -> None:
    """Test sync_to_gitlab in API mode (should fail)."""
    with pytest.raises(BusinessLogicError, match="must not be called in API mode"):
        await api_logic.sync_to_gitlab("test_rdi", "{}")
