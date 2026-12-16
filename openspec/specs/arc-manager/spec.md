# ARC Ingestion Pipeline

## Purpose

The shared ARC ingestion pipeline accepts a structurally validated RO-Crate, persists it quickly in the document store,
and schedules asynchronous Git sync. It serves both standalone and harvest-scoped callers and is independent of HTTP;
Git persistence is specified in `arc-store/`.

## Requirements

### Requirement: Validate the RO-Crate wire payload

The system SHALL accept only a `RoCratePayload`, or a raw dictionary validated to that model. Validation MUST require
`@context`, `@graph`, a root data entity with `@id: "./"`, and a non-empty trimmed `identifier`; it is structural
validation only and MUST NOT parse with arctrl on the ingest path. `identifier`, `name`, and `description` MAY be JSON
strings, one-element string arrays, or JSON-LD value objects; optional `name` and `description` SHALL remain unchanged
in `@graph` while being exposed read-only.

#### Scenario: Reject an invalid wire payload

- **GIVEN** an ARC without a valid RO-Crate structure
- **WHEN** an HTTP caller submits it
- **THEN** the caller receives `422 Unprocessable Entity`

#### Scenario: Defer arctrl semantic parsing

- **GIVEN** a payload that passes `RoCratePayload` but arctrl cannot parse
- **WHEN** it is ingested
- **THEN** it is stored and the later worker sync fails permanently rather than returning HTTP `422`

### Requirement: Persist and classify ARC ingestion

The system SHALL persist each validated ARC through `DocumentStore.store_arc` and return its identifier, `CREATED` or
`UPDATED` status, timestamp, originating `rdi`, and caller `client_id`. It MUST report `CREATED` for a new record,
`UPDATED` for changed content, and idempotent `UPDATED` for identical content. An identical standalone re-submit MUST
refresh `last_seen` as applicable and MUST NOT write the ARC body. It MUST still schedule background Git sync; the
worker decides whether to skip write/push.

#### Scenario: Update changed standalone content

- **GIVEN** an existing `(identifier, rdi)` record
- **WHEN** standalone ingestion submits different content
- **THEN** the record is updated and reports `UPDATED`

#### Scenario: Prevent duplicate identity documents

- **GIVEN** any success or conflict path for an `(identifier, rdi)` key
- **WHEN** ingestion completes
- **THEN** at most one ARC document exists for that key

### Requirement: Dispatch background sync after every successful persist

The system SHALL schedule background Git sync after every successful document persist for an ingested ARC (whether new
or unchanged). The ingest path MUST NOT skip enqueue solely because document storage reports no content change. During a
full sync it MUST delegate Git persistence to `arc-store/`, which derives human-readable Git metadata from the parsed
arctrl ARC. ARC payloads sent to Celery MUST be JSON strings containing RO-Crate JSON text, not arctrl `ARC` objects and
not Python dictionaries; the worker MUST revalidate the queued JSON (via `parse_rocrate` on the parsed object graph as
required today) and parse it with `ARC.from_rocrate_json_string` using that same string (no intermediate `json.dumps` of
a dict payload) before syncing. The worker MUST decide whether to perform a full Git sync or skip write/push using
content-change information and DataHub project existence (see added worker requirement).

#### Scenario: Avoid redundant sync

- **GIVEN** an identical ARC re-submission
- **WHEN** document storage reports no content change
- **THEN** a background sync task is still scheduled
- **AND** the ingest path does not call GitLab to check project existence
- **AND** the worker MAY skip scaffold write and git push when DataHub already has the project (see worker requirement)

#### Scenario: Celery payload is a JSON string

- **GIVEN** an ARC that schedules background sync
- **WHEN** the sync task is enqueued
- **THEN** the ARC field on the task payload is a JSON string suitable for `ARC.from_rocrate_json_string`

#### Scenario: New or changed content schedules sync

- **GIVEN** a new or changed ARC
- **WHEN** document storage completes successfully
- **THEN** a background sync task is scheduled

### Requirement: Worker skips full Git sync when unchanged and present on DataHub

When the worker handles per-ARC Git sync for content that is not new and not changed, it MUST probe whether the DataHub
GitLab project for that `arc_id` already exists using the GitLab HTTP API (not git CLI). If the project exists and is
usable (not pending deletion), the worker MUST NOT write an ARC scaffold or run git commit/push for that attempt. If the
project is missing or not usable, the worker MUST perform a full Git sync via the per-ARC store. When content is new or
changed, the worker MUST perform a full Git sync (the exists probe MUST NOT be used to skip that work).

#### Scenario: Unchanged and project exists

- **GIVEN** a sync task for unchanged content and a usable GitLab project for the ARC id
- **WHEN** the worker runs
- **THEN** no ARC scaffold write and no git push are performed for that attempt
- **AND** the outcome is logged as skipped because DataHub already has the project

#### Scenario: Unchanged and project missing

- **GIVEN** a sync task for unchanged content and no usable GitLab project for the ARC id
- **WHEN** the worker runs
- **THEN** a full per-ARC Git sync runs

#### Scenario: Changed content always full sync

- **GIVEN** a sync task for new or changed content
- **WHEN** the worker runs
- **THEN** a full per-ARC Git sync runs

### Requirement: Record harvest context

When provided a harvest context, the system SHALL record `last_harvest_id` on the ARC document and SHALL set
`first_harvest_id` and `last_changed_harvest_id` when applicable. It MUST NOT increment harvest counters per ingest;
`harvest-manager/` derives counters at finalization with `get_harvest_statistics`.

#### Scenario: Ingest with harvest context

- **GIVEN** a valid ARC and `harvest_id`
- **WHEN** it is stored
- **THEN** the ARC document carries the applicable harvest metadata

### Requirement: Enforce harvest-scoped immutable identity

Within a harvest, an identical re-submit for an already recorded identifier and content hash SHALL return idempotent
`UPDATED` without a second document, and MUST still schedule background Git sync. A re-submit of that identifier with a
different hash MUST raise `DuplicateArcError`, leave the stored document unchanged, and be mapped by harvest callers to
`DuplicateArcInHarvestError` and HTTP `409`.

#### Scenario: Retry an identical harvest submission

- **GIVEN** an identifier already recorded in a harvest with identical content
- **WHEN** the client re-submits it after a lost response
- **THEN** it succeeds with `UPDATED` and HTTP `200`

#### Scenario: Reject conflicting harvest content

- **GIVEN** an identifier already recorded in a harvest
- **WHEN** the client submits different content
- **THEN** `DuplicateArcError` is raised and the document body and hash remain unchanged

#### Scenario: Submit concurrently with identical content

- **GIVEN** two concurrent identical submissions for one identifier and harvest
- **WHEN** both ingestion operations finish
- **THEN** both observe `CREATED` or `UPDATED`, no `DuplicateArcError` occurs, and at most one document exists

### Requirement: Refuse arc_id identity collisions

When document storage reports that an existing `arc_{arc_id}` document's stored identity does not match the incoming
`(identifier, rdi)` under strip-only rules, the ingestion pipeline MUST NOT treat the operation as a successful update
or schedule Git sync. It MUST raise a conflict error distinct from harvest-scoped content duplicates, leaving the stored
document unchanged. A true cryptographic collision MUST be handled the same as an identity mismatch.

#### Scenario: Pipeline stops on identity mismatch

- **GIVEN** document storage refuses an update due to identity mismatch at `arc_{arc_id}`
- **WHEN** `create_or_update_arc` runs
- **THEN** a conflict error is raised to the caller
- **AND** no Git sync is scheduled for that attempt

### Requirement: Embed authorized source RDI as Investigation Comments

After structural RO-Crate validation and before document persist and content-hash comparison, the ingestion pipeline
SHALL ensure the ARC Investigation carries these ISA Comment names with values derived from the authorized ingest RDI
and the deployment RDI registry:

| Comment name      | Value source                                                        |
| ----------------- | ------------------------------------------------------------------- |
| `RDI`             | Authorized ingest RDI identifier (request body or harvest document) |
| `RDI Description` | Registry description for that RDI (empty string when unset)         |
| `RDI URL`         | Registry canonical URL for that RDI (empty string when unset)       |

The pipeline MUST create missing Comments and MUST overwrite `RDI Description` and `RDI URL` from the registry on every
successful enrichment. The enriched RO-Crate body MUST be the body stored in the document store and, when sync is
scheduled, the body queued for Git sync, so Git `arc.Write()` materializes the Comments in `isa.investigation.xlsx`.

#### Scenario: Inject Comments when absent

- **GIVEN** a valid ARC without Investigation Comments named `RDI`, `RDI Description`, or `RDI URL`
- **AND** an authorized ingest RDI present in the deployment registry
- **WHEN** the ARC is ingested
- **THEN** the stored ARC body includes those three Comments with the authorized identifier and registry description/URL
- **AND** a scheduled Git sync uses that same enriched body

#### Scenario: Overwrite Description and URL from registry

- **GIVEN** a valid ARC whose Investigation already has `RDI Description` or `RDI URL` values that differ from the
  registry
- **AND** `Comment[RDI]` is absent or matches the authorized ingest RDI
- **WHEN** the ARC is ingested
- **THEN** the stored Comments use the registry description and URL for that RDI

#### Scenario: Idempotent re-submit after enrichment

- **GIVEN** a prior successful ingest that stored an enriched ARC for `(identifier, rdi)`
- **WHEN** the client re-submits the same logical ARC (with or without the three Comments already present, matching the
  registry after enrichment)
- **THEN** document storage reports no content change
- **AND** a background Git sync is still scheduled

### Requirement: Reject conflicting Comment[RDI]

When the ARC Investigation already contains a Comment named `RDI` whose value (after trim) is non-empty and differs from
the authorized ingest RDI, the pipeline MUST reject the ingest without persisting a new body or scheduling Git sync. The
failure MUST be mapped for HTTP callers as `422 Unprocessable Entity` under the shared outcome mapping (same class of
outcome as semantic JSON / RO-Crate validation failures).

#### Scenario: Conflict with authorized RDI

- **GIVEN** an authorized ingest RDI `edal`
- **AND** an ARC Investigation Comment `RDI` with value `edaphobase`
- **WHEN** the ARC is ingested
- **THEN** the pipeline rejects the operation
- **AND** the stored document (if any) is unchanged
- **AND** no Git sync is scheduled for that attempt

#### Scenario: Matching Comment[RDI] accepted

- **GIVEN** an authorized ingest RDI `edal`
- **AND** an ARC Investigation Comment `RDI` with value `edal`
- **WHEN** the ARC is ingested
- **THEN** enrichment proceeds and `Comment[RDI]` remains `edal`

### Requirement: Map pipeline outcomes for HTTP callers

`arc-upload/` and `harvest-arc-upload/` SHALL map success, including identical harvest retries, to `200 OK`; structural
`RoCratePayload` or `InvalidJsonSemanticError` failures to `422`; conflicting Investigation `Comment[RDI]` versus the
authorized ingest RDI to `422`; harvest duplicate-content conflicts to `409`; `arc_id` identity-mismatch conflicts
(strip-only stored vs incoming identifier/`rdi`) to `409`; and unexpected `BusinessLogicError` failures or a missing
post-store metadata record to `500 Internal Server Error`.

#### Scenario: Handle a pipeline failure

- **GIVEN** an unexpected pipeline error
- **WHEN** an HTTP endpoint invokes the pipeline
- **THEN** the error is wrapped and mapped to HTTP `500`

#### Scenario: Map identity mismatch to HTTP 409

- **GIVEN** document storage raises an identity conflict for an existing `arc_{arc_id}`
- **WHEN** a standalone or harvest-scoped HTTP endpoint invokes the pipeline
- **THEN** the caller receives HTTP `409 Conflict` and the stored document is unchanged

#### Scenario: Map Comment[RDI] conflict to HTTP 422

- **GIVEN** the pipeline rejects an ARC because Investigation `Comment[RDI]` disagrees with the authorized ingest RDI
- **WHEN** a standalone or harvest-scoped HTTP endpoint invokes the pipeline
- **THEN** the caller receives HTTP `422 Unprocessable Entity`
- **AND** the stored document is unchanged

### Requirement: ArcManager dual store references

`ArcManager` MUST hold a required per-ARC store reference and an optional consolidated catalog store reference.
Standalone and harvest-scoped ingestion MUST schedule per-ARC Git sync against the per-ARC store. Catalog finalize and
harvest `CATALOG_PUSH_*` recording MUST use the consolidated store only when it is configured. The manager MUST NOT
reject standalone ingestion based on a standalone-support flag on the store.

#### Scenario: Standalone ingestion always reaches sync scheduling

- **GIVEN** API mode with required `arc_store` configured
- **WHEN** standalone `create_or_update_arc` runs without a harvest id
- **THEN** content is staged in the document store when otherwise valid
- **AND** per-ARC Git sync is scheduled against `arc_store`
- **AND** no `InvalidRequestError` is raised for unsupported standalone upload

#### Scenario: Catalog events only with consolidated_store

- **GIVEN** `consolidated_store` is absent
- **WHEN** harvest completion would previously have recorded catalog push events
- **THEN** no `CATALOG_PUSH_*` events are appended for catalog finalize

### Requirement: Record push failures after Celery transient retry exhaustion

Worker-mode `sync_to_gitlab` and `finalize_catalog` MUST NOT append `GIT_PUSH_FAILED` / `CATALOG_PUSH_FAILED` on
intermediate `ArcStoreTransientError` attempts (Celery will autoretry). On the final Celery attempt
(`request.retries >= max_retries`), a still-transient failure MUST append the corresponding `*_FAILED` event once
(redacted message) before re-raising `TransientError`, so operators see durable outcome when the task ends in `FAILURE`.
Permanent (non-transient) failures continue to record `*_FAILED` immediately. Append-only logs MUST retain a prior
exhaustion failure if a later success is recorded.

#### Scenario: Mid-retry transient sync stays quiet

- **GIVEN** `sync_to_gitlab` raises `ArcStoreTransientError` and Celery will still retry
- **WHEN** the worker re-raises `TransientError`
- **THEN** no `GIT_PUSH_FAILED` event is appended

#### Scenario: Exhausted transient sync records GIT_PUSH_FAILED

- **GIVEN** `sync_to_gitlab` raises `ArcStoreTransientError` on the final Celery attempt
- **WHEN** the worker re-raises `TransientError`
- **THEN** exactly one `GIT_PUSH_FAILED` event is appended (redacted message)

#### Scenario: Exhausted transient catalog finalize records CATALOG_PUSH_FAILED

- **GIVEN** `finalize_catalog` raises `ArcStoreTransientError` on the final Celery attempt with a harvest id and
  consolidated store
- **WHEN** the worker re-raises `TransientError`
- **THEN** exactly one `CATALOG_PUSH_FAILED` event is appended on the harvest

### Requirement: Per-RDI default subject on the deployment registry

Each deployment RDI registry entry SHALL expose `default_subject` with a non-empty term URI (`http` or `https`), a
human-readable label, and an optional vocabulary IRI. When the field is omitted in config, the system MUST use AGROVOC
`c_49876` (`http://aims.fao.org/aos/agrovoc/c_49876`, label `agricultural sciences`, vocabulary
`http://aims.fao.org/aos/agrovoc/`). Operators MAY override those values per RDI or set `default_subject` to null to
disable injection for that RDI.

#### Scenario: Omitted default_subject uses AGROVOC c_49876

- **GIVEN** an authorized ingest RDI whose registry entry omits `default_subject`
- **AND** a valid ARC without Comment `subject [http://aims.fao.org/aos/agrovoc/c_49876]`
- **WHEN** the ARC is ingested
- **THEN** the stored ARC body includes that Comment with text `agricultural sciences`

#### Scenario: Null default_subject disables injection

- **GIVEN** an authorized ingest RDI whose registry entry sets `default_subject` to null
- **WHEN** a valid ARC is ingested
- **THEN** the pipeline does not add any Investigation Comment whose name starts with `subject [` from the registry

#### Scenario: Registry entry overrides default subject fields

- **GIVEN** an authorized ingest RDI whose registry entry sets `default_subject` with term URI
  `http://aims.fao.org/aos/agrovoc/c_7198` and label `soil science`
- **WHEN** a valid ARC without that subject Comment is ingested
- **THEN** the stored ARC body includes an Investigation Comment named
  `subject [http://aims.fao.org/aos/agrovoc/c_7198]` whose text is `soil science`

### Requirement: Inject per-RDI default subject Comment at most once on ingest

After structural validation and before persist/content-hash, when the RDI registry has `default_subject`, ingest SHALL
ensure exactly one Investigation Comment named `subject [<term-URI>]` for that URI. If present, leave it and other
subject Comments unchanged; if absent, append it with the configured label. The enriched body MUST be stored and queued
for Git sync.

#### Scenario: Fallback adds missing default subject

- **GIVEN** an authorized RDI with `default_subject` term URI `http://aims.fao.org/aos/agrovoc/c_49876`
- **AND** a valid ARC with no Investigation Comment named `subject [http://aims.fao.org/aos/agrovoc/c_49876]`
- **WHEN** the ARC is ingested
- **THEN** the stored ARC includes that Comment exactly once
- **AND** a scheduled Git sync uses that enriched body

#### Scenario: Harvester subject for the same URI is left alone

- **GIVEN** an authorized RDI with the same `default_subject` term URI
- **AND** the ARC already has Investigation Comment `subject [http://aims.fao.org/aos/agrovoc/c_49876]` with any text
- **WHEN** the ARC is ingested
- **THEN** the stored ARC still has exactly one Comment with that name
- **AND** no second Comment with that name is added

#### Scenario: Other subject Comments are preserved

- **GIVEN** an authorized RDI with `default_subject` term URI `http://aims.fao.org/aos/agrovoc/c_49876`
- **AND** the ARC already has Comment `subject [http://aims.fao.org/aos/agrovoc/c_7198]` with text `soil science`
- **AND** it lacks the default URI Comment
- **WHEN** the ARC is ingested
- **THEN** the stored ARC retains the `c_7198` Comment
- **AND** adds the default URI Comment exactly once
