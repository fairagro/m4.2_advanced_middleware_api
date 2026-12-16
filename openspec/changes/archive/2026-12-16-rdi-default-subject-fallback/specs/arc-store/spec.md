# Spec Delta

## ADDED Requirements

### Requirement: Materialize a per-term subject Comment with a URI as DefinedTerm about

On catalog materialize, each Comment named `subject [<IRI>]` (`subject` case-insensitive; `<IRI>` http(s)) SHALL add one
`DefinedTerm` to root Dataset `about` (`name` = Comment text, `identifier` = IRI). Multiple Comments SHALL yield
multiple `about` values. Those Comments SHALL be consumed. Materialize MUST NOT invent a subject without such a Comment.

#### Scenario: Term URI becomes DefinedTerm about

- **GIVEN** a root Dataset comment referencing a Comment named `subject [http://aims.fao.org/aos/agrovoc/c_49876]` with
  text `agricultural sciences`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published root `about` includes a `DefinedTerm` with `name` `agricultural sciences` and `identifier`
  `http://aims.fao.org/aos/agrovoc/c_49876`
- **AND** that Comment is not an opaque Dataset `comment`

#### Scenario: Multiple subject Comments become multiple about values

- **GIVEN** Comments `subject [http://aims.fao.org/aos/agrovoc/c_49876]` and
  `subject [http://aims.fao.org/aos/agrovoc/c_7198]` on the root Dataset
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published root `about` includes two `DefinedTerm` values with those identifiers
- **AND** neither Comment remains an opaque Dataset `comment`

#### Scenario: No subject Comment leaves about unset by this rule

- **GIVEN** a root Dataset with no `subject […]` Comment
- **WHEN** worker finalize materializes the catalog entry
- **THEN** materialize does not add a `DefinedTerm` to `about` from this subject rule

### Requirement: Subject DefinedTerm inDefinedTermSet follows crate vocabulary rules

A subject `DefinedTerm` produced from a `subject […]` Comment SHALL attach `inDefinedTermSet` under the same rules as
per-term keyword `DefinedTerm`s: only when an ontology-source node in the crate supplies an `http` or `https` vocabulary
IRI for that term; otherwise omit it. Materialize MUST NOT invent a vocabulary IRI for subjects.

#### Scenario: Matching source supplies the term set for subject

- **GIVEN** a Comment `subject [http://aims.fao.org/aos/agrovoc/c_49876]` and an `@graph` ontology-source node whose
  `url` or `file` is a prefix of that identifier
- **WHEN** worker finalize materializes the catalog entry
- **THEN** the subject `DefinedTerm` `inDefinedTermSet` is `{"@id": "<that vocabulary IRI>"}`

#### Scenario: Missing source omits the term set for subject

- **GIVEN** a Comment `subject [http://aims.fao.org/aos/agrovoc/c_49876]` and no matching ontology-source node
- **WHEN** worker finalize materializes the catalog entry
- **THEN** the subject `DefinedTerm` has that `identifier` and no `inDefinedTermSet`
