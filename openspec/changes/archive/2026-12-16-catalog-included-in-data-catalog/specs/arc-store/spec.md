## ADDED Requirements

### Requirement: Materialize RDI Comments as Dataset includedInDataCatalog

When worker finalize materializes a catalog Dataset, Comments named `RDI`, `RDI Description`, and `RDI URL`
(case-insensitive) SHALL become Dataset `includedInDataCatalog` as a schema.org `DataCatalog` when `Comment[RDI]` text
is non-empty after trim. Mapped Comments MUST be consumed from opaque `comment` entries. ARC bodies stay unchanged.

#### Scenario: RDI Comments become includedInDataCatalog

- **GIVEN** a root Dataset whose `comment` references Comments `RDI`=`edal`, `RDI Description`=`e!DAL description`, and
  `RDI URL`=`https://edal.example`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** the published Dataset has `includedInDataCatalog` with `@type` `DataCatalog`, `name` `edal`, `description`
  `e!DAL description`, and `url` `{"@id": "https://edal.example"}`
- **AND** none of the three RDI Comments remain as opaque Dataset `comment` entries

#### Scenario: Empty RDI URL omits url

- **GIVEN** Comments `RDI`=`edal` and `RDI Description`=`desc` and no non-empty `RDI URL`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `includedInDataCatalog` has `name` and `description` and no `url` property

#### Scenario: Missing description uses empty string

- **GIVEN** Comment `RDI`=`edal` and no `RDI Description` Comment
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `includedInDataCatalog.description` is `""`

#### Scenario: Missing RDI Comment leaves includedInDataCatalog unset

- **GIVEN** a root Dataset without a non-empty `RDI` Comment (even if Description or URL Comments exist)
- **WHEN** worker finalize materializes the catalog entry
- **THEN** materialize does not invent `includedInDataCatalog`
- **AND** any matching `RDI Description` / `RDI URL` Comments are still consumed (not opaque)

#### Scenario: RDI includedInDataCatalog url survives compact

- **GIVEN** a Dataset that materializes `includedInDataCatalog.url` as `{"@id": "https://edal.example"}`
- **WHEN** worker finalize JSON-LD-compacts the Dataset
- **THEN** the compacted record keeps a short `url` term under `includedInDataCatalog` (not `schema:url`)
