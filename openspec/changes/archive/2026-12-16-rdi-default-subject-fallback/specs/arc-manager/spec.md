# Spec Delta

## ADDED Requirements

### Requirement: Optional per-RDI default subject on the deployment registry

Each deployment RDI registry entry MAY include an optional `default_subject` with a non-empty term URI (`http` or
`https`), a human-readable label, and an optional vocabulary IRI. When `default_subject` is omitted, ingest MUST NOT
inject a subject Comment for that RDI from the registry.

#### Scenario: Registry entry without default subject

- **GIVEN** an authorized ingest RDI whose registry entry has no `default_subject`
- **WHEN** a valid ARC is ingested
- **THEN** the pipeline does not add any Investigation Comment whose name starts with `subject [` from the registry

#### Scenario: Registry entry with default subject fields

- **GIVEN** an authorized ingest RDI whose registry entry sets `default_subject` with term URI
  `http://aims.fao.org/aos/agrovoc/c_49876` and label `agricultural sciences`
- **WHEN** a valid ARC without that subject Comment is ingested
- **THEN** the stored ARC body includes an Investigation Comment named
  `subject [http://aims.fao.org/aos/agrovoc/c_49876]` whose text is `agricultural sciences`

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
