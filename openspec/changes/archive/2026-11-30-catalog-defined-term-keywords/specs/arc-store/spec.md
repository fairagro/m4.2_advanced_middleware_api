## ADDED Requirements

### Requirement: Materialize a per-term keyword Comment with a URI as DefinedTerm

When worker finalize materializes a catalog Dataset, a Comment whose name is `keyword [<IRI>]` or `keyword [DDC:<IRI>]`
(the word `keyword` compared case-insensitively, `<IRI>` an `http` or `https` IRI) SHALL add one `DefinedTerm` to
Dataset `keywords`. `name` SHALL be the Comment text, not comma-split. `identifier` SHALL be that IRI. The Comment SHALL
be consumed and MUST NOT remain an opaque Dataset `comment`.

#### Scenario: Term URI becomes DefinedTerm

- **GIVEN** a root Dataset comment referencing a Comment named `keyword [https://agrovoc.example/c_123]` with text
  `Boden`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` includes a `DefinedTerm` with `name` `Boden` and `identifier`
  `https://agrovoc.example/c_123`
- **AND** that Comment is not an opaque Dataset `comment`

#### Scenario: DDC prefix supplies the term identifier

- **GIVEN** a Comment named `keyword [DDC:http://dewey.info/class/630/]` with text `Landwirtschaft`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` includes a `DefinedTerm` with `name` `Landwirtschaft` and `identifier`
  `http://dewey.info/class/630/`

#### Scenario: Label containing a comma stays one term

- **GIVEN** a Comment named `keyword [http://dewey.info/class/333.7/]` with text
  `Natural resources, energy & environment`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` includes one `DefinedTerm` whose `name` is that full text

### Requirement: Materialize a per-term keyword Comment without a URI as text

When worker finalize materializes a catalog Dataset, a Comment whose name is `keyword [<label>]` (same `keyword` prefix,
bracket text not an `http` or `https` IRI and not `DDC:` plus such an IRI) SHALL add the Comment text as one plain
string in Dataset `keywords`. The text MUST NOT be comma-split. The Comment SHALL be consumed.

#### Scenario: Plain label stays one string

- **GIVEN** a Comment named `keyword [Bodenkunde]` with text `Bodenkunde`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` includes the string `Bodenkunde`
- **AND** that Comment is not an opaque Dataset `comment`

#### Scenario: Comma inside a plain label is kept

- **GIVEN** a Comment named `keyword [Natural resources, energy & environment]` with text
  `Natural resources, energy & environment`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` includes that full string as one element

### Requirement: Per-term keyword Comments supersede aggregate Keywords

When a Dataset has at least one per-term keyword Comment (`keyword [...]` as defined above), those Comments SHALL be the
only source of Dataset `keywords`, in comment encounter order. An aggregate Comment named `Keywords` SHALL be consumed
and MUST NOT be comma-split into `keywords`. When no per-term keyword Comment exists, the aggregate `Keywords` Comment
SHALL remain the comma-split string fallback.

#### Scenario: Per-term comments replace the aggregate

- **GIVEN** a per-term Comment `keyword [Boden]` with text `Boden` and an aggregate Comment `Keywords` with text
  `Boden, Feld`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` is the per-term value only
- **AND** neither Comment remains an opaque Dataset `comment`

#### Scenario: Aggregate Keywords remains the fallback

- **GIVEN** a Dataset whose only keyword Comment is `Keywords` with text `soil, field`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** published `keywords` is the comma-split list `soil` and `field`
- **AND** the aggregate Comment is not an opaque Dataset `comment`

### Requirement: Attach inDefinedTermSet only from a vocabulary IRI in the crate

A per-term `DefinedTerm` SHALL include `inDefinedTermSet` as `{"@id": "<vocabulary IRI>"}` when the same RO-Crate
`@graph` contains an ontology-source node that supplies an `http` or `https` vocabulary IRI for that term. The node
matches when its `name` equals the vocabulary prefix (`DDC`) or its `url` or `file` is a prefix of the term
`identifier`. When no such IRI is present, `inDefinedTermSet` MUST be omitted. Materialize MUST NOT invent a vocabulary
IRI.

#### Scenario: Matching source supplies the term set

- **GIVEN** a Comment `keyword [DDC:http://dewey.info/class/630/]` and an `@graph` ontology-source node named `DDC` with
  `url` `http://dewey.info/`
- **WHEN** worker finalize materializes the catalog entry
- **THEN** the `DefinedTerm` `inDefinedTermSet` is `{"@id": "http://dewey.info/"}`

#### Scenario: Missing source omits the term set

- **GIVEN** a Comment `keyword [https://agrovoc.example/c_123]` and no ontology-source node for that IRI
- **WHEN** worker finalize materializes the catalog entry
- **THEN** the `DefinedTerm` has `identifier` `https://agrovoc.example/c_123` and no `inDefinedTermSet`
