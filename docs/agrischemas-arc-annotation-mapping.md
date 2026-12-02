# AgriSchemas core entities to ARC annotation tables

Proposal for writing
[Agrischemas 1.1.0](https://knowledgebase.fairagro.net/en/tech-guides/core_metadata_specification/#3-agrischemas)
(published 2026-11-04) into an ARC. This is a mapping, not an implemented harvester.

The Publication Metadata Set (section 2 of the same specification) stays on the ARC investigation and study: title,
authors, license, identifiers, and the other generic Dataset fields. It is not repeated here. Plot geometry below is the
AgriSchemas plot, not Dataset `spatialCoverage`.

## Why annotation tables

Agrischemas types each core entity with a Schema.org or Bioschemas class, narrows it with `additionalType`, and attaches
it to the Dataset with `about`. Findability fields are `additionalProperty` values of type `PropertyValue` (`name`,
`propertyID`, `value`, `unitText`, `unitCode`, and optionally `valueReference`).

An ARC has no `about` graph for those entities. The ISA place for repeating, ontology-backed attributes is an annotation
table: one row per entity instance, one column group per property. ARCtrl writes that table with `ArcTable` columns
(`CompositeHeader.characteristic`, `CompositeHeader.parameter`, `CompositeHeader.input` / `output`).

## Where each entity sits

Material and place belong to the study. Measurement devices and field operations belong to an assay registered on that
study.

| AgriSchemas entity   | `@type`      | `additionalType`                                                                             | ARC node | Table name     | One row is                 |
| -------------------- | ------------ | -------------------------------------------------------------------------------------------- | -------- | -------------- | -------------------------- |
| Crop                 | `BioSample`  | `http://purl.obolibrary.org/obo/AGRO_00000325`                                               | Study    | `agri-crop`    | one crop sample            |
| Soil                 | `Sample`     | `http://aims.fao.org/aos/agrovoc/c_7156`                                                     | Study    | `agri-soil`    | one soil sample            |
| Plot                 | `Place`      | `https://agroportal.eu/ontologies/OESO-SIXTINE-V/ExperimentalPlot`                           | Study    | `agri-plot`    | one plot                   |
| Sensor               | `Product`    | `Sensor` (the specification gives this word, not an IRI)                                     | Assay    | `agri-sensor`  | one sensor                 |
| Agricultural process | `LabProcess` | `Agricultural process` (wording in the specification; the concrete process is `intendedUse`) | Assay    | `agri-process` | one execution of a process |

Cross-links use ISA names, not `about`:

- `agri-plot` `Source Name` is the plot id.
- `agri-crop` and `agri-soil` repeat that id in `Source Name` and carry their own `Sample Name`.
- `agri-process` `Input [Sample Name]` references a crop or soil `Sample Name` when the operation applies to that
  sample.
- `agri-sensor` `Parameter [is hosted by]` holds the platform name. When the platform is a plot, use the plot
  `Source Name`.

```text
Study
  agri-plot     Source Name = plot id
  agri-crop     Source Name = plot id, Sample Name = crop id
  agri-soil     Source Name = plot id, Sample Name = soil id
Assay
  agri-sensor   sensor id, hosted-by → plot id or other platform
  agri-process  Protocol REF + Input [Sample Name]
```

## Column rules

Every table starts with the same two marker columns so a reader can recover `@type` and `additionalType` without parsing
the table name:

| Column                            | Cell      | Holds                                                                     |
| --------------------------------- | --------- | ------------------------------------------------------------------------- |
| `Comment [schema type]`           | free text | `BioSample`, `Sample`, `Place`, `Product`, or `LabProcess`                |
| `Characteristic [additionalType]` | term      | label in the term name; the `additionalType` IRI in Term Accession Number |

Term Source REF is the short vocabulary name (`AGROVOC`, `AGRO`, `ENVO`, `CO`, `UO`, `SOSA`, `CCO`, `OESO`). Register
that name once on the investigation. Term Accession Number is the full IRI from the specification (`propertyID`,
`additionalType`, `unitCode`, or a controlled-vocabulary concept).

Constructed properties then follow. The header `OntologyAnnotation` carries the property: name is the AgriSchemas
`name`, Term Accession Number is `propertyID`. The cell carries the instance:

| AgriSchemas value                                                                       | ARC cell                                                                                                                                            |
| --------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Controlled term with an IRI                                                             | term: name is the label, Term Accession Number is the concept IRI                                                                                   |
| Controlled term that the specification lists only as a word (`clay`, `Active`, `Radar`) | term: name is that word, Term Accession Number empty                                                                                                |
| Number with `unitText` / `unitCode`                                                     | unitized: the number is the value, the unit annotation's name is `unitText`, its Term Accession Number is `unitCode`                                |
| Date (`unitCode` `https://schema.org/Date`)                                             | free text, ISO 8601, in its own parameter column. Do not use the table-level `Date` column: a row can have both a sowing date and a harvesting date |
| `valueReference`                                                                        | term columns `<property> value reference` (DefinedTerm `name` plus `url` as Term Accession Number)                                                  |
| `description`                                                                           | not a cell. Readers recover it from `propertyID`                                                                                                    |

`minValue` and `maxValue` in the specification are constraints of the property (soil pH is 0–14), not instance data.
Emit `<property> minimum` and `<property> maximum` only when a record actually has those values.

Characteristic versus parameter:

- A quality of the entity (species, variety, texture, sensor type) is a characteristic.
- A quantity or date of an execution (sowing date, sampling depth, yield, plot size) is a parameter.
- Use a factor only when the source data marks the value as an experimental design factor (for example variety as a
  treatment). The default for variety is still a characteristic.

`SO_007` (`available water content`) is deprecated in Agrischemas 1.1.0. Do not emit it. The sensor table uses the id
`SE_004` twice; keep both properties and distinguish them by name (`band category`, `spectral band`).

## Crop (`agri-crop`)

Identity: `Source Name` (plot), `Sample Name` (crop sample), plus the two marker columns. `additionalType` is
`AGRO_00000325`.

| ID     | Header                        | Cell                                                                  |
| ------ | ----------------------------- | --------------------------------------------------------------------- |
| CR_001 | `Characteristic [species]`    | term. Vocabulary: AGROVOC concepts whose taxonomic rank is species    |
| CR_002 | `Characteristic [variety]`    | term, or free text when no IRI is known                               |
| CR_003 | `Parameter [sowing date]`     | ISO 8601 date. `propertyID` `http://aims.fao.org/aos/agrovoc/c_16208` |
| CR_004 | `Parameter [harvesting date]` | ISO 8601 date. `propertyID` `http://aims.fao.org/aos/agrovoc/c_29464` |

Crop Ontology traits are an open set, so they do not become fixed columns of `agri-crop`. Put them in a second study
table `agri-crop-trait`, one row per trait observation:

| Column                    | Holds                                                                                                       |
| ------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `Sample Name`             | the crop sample                                                                                             |
| `Characteristic [trait]`  | term: Crop Ontology label and IRI (`propertyID`, for example `https://cropontology.org/rdf/CO_321:0000020`) |
| `Parameter [trait value]` | unitized number (`value`, `unitText`, `unitCode`)                                                           |

The specification's phenotype example types that block with `additionalType` `http://aims.fao.org/aos/agrovoc/c_5993`.
Keep `AGRO_00000325` on `agri-crop`. On `agri-crop-trait`, set `Characteristic [additionalType]` to `c_5993`.

## Soil (`agri-soil`)

Identity: `Source Name` (plot), `Sample Name` (soil sample). `additionalType` is AGROVOC `c_7156`.

| ID     | Header                               | Cell                                                                                                                                                                       |
| ------ | ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SO_001 | `Characteristic [soil texture type]` | term. USDA class name when no IRI is given: clay, silty clay, sandy clay, clay loam, silty clay loam, sandy clay loam, loam, silt loam, silt, sandy loam, loamy sand, sand |
| SO_002 | `Characteristic [reference group]`   | term from a subclass of AGROVOC “World Reference Base soil types”                                                                                                          |
| SO_003 | `Characteristic [soil pH]`           | unitized. `unitCode` `http://purl.obolibrary.org/obo/UO_0000196`                                                                                                           |
| SO_004 | `Parameter [bulk density]`           | unitized, `g/cm3`, `UO_0000084`                                                                                                                                            |
| SO_005 | `Parameter [sampling top depth]`     | unitized, centimeter, `UO_0000015`. `propertyID` `ENVO_06105225`                                                                                                           |
| SO_006 | `Parameter [sampling bottom depth]`  | unitized, centimeter, `UO_0000015`. `propertyID` `ENVO:06105226`                                                                                                           |
| SO_008 | `Parameter [organic carbon]`         | unitized, `gC/Kg`                                                                                                                                                          |
| SO_009 | `Parameter [total carbon]`           | unitized, `g x kg⁻¹`                                                                                                                                                       |
| SO_010 | `Parameter [total nitrogen]`         | unitized, `mg/kg`                                                                                                                                                          |

Further soil properties, beyond this list, follow the crop-trait pattern: a study table `agri-soil-property` with
`Sample Name`, `Characteristic [soil property]` (AGROVOC subclass of soil properties), and
`Parameter [soil property value]`.

## Plot (`agri-plot`)

Identity: `Source Name` is the plot id. `name` is a characteristic, not a replacement for `Source Name`, because several
plots can share a display name.

| Property | Header                                 | Cell                                                                                                                        |
| -------- | -------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `name`   | `Characteristic [name]`                | free text                                                                                                                   |
| `geo`    | `Parameter [bounding box]`             | free text, Schema.org `box` order: lower corner, space, upper corner. Header Term Accession Number `https://schema.org/box` |
| PL_001   | `Parameter [crop yield]`               | unitized, `dt/ha`                                                                                                           |
| PL_002   | `Parameter [elevation]`                | unitized, meter, `UO_0000008`                                                                                               |
| PL_003   | `Parameter [plot size]`                | unitized, square meter, `UO_0000080`                                                                                        |
| PL_004   | `Parameter [spatial reference system]` | term or free text. Prefer an EPSG code such as `EPSG:4326`. `propertyID` `https://www.commoncoreontologies.org/ont00000275` |

`geo` may occur more than once. Use one bounding-box column and extra rows only when each row is still one plot;
otherwise add `Parameter [bounding box 2]`, `Parameter [bounding box 3]`, in encounter order.

## Sensor (`agri-sensor`)

Identity: `Source Name` is the sensor id (ISA has no Product Name input). `Comment [schema type]` is `Product`.
`Characteristic [additionalType]` is the term `Sensor`.

| ID     | Header                           | Cell                                                                                                                                  |
| ------ | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| SE_001 | `Parameter [is hosted by]`       | free text or term. Platform name; plot id when the platform is a plot. `propertyID` `https://www.w3.org/TR/vocab-ssn/#SOSAisHostedBy` |
| SE_002 | `Characteristic [activity type]` | term: `Active` or `Passive`. No `propertyID` in the specification                                                                     |
| SE_003 | `Characteristic [sensor type]`   | term: `Radar`, `LiDAR`, `Optical sensor`, `Thermal Infrared Sensor`, `Atmospheric sounder`                                            |
| SE_004 | `Characteristic [band category]` | term: `single-band`, `multi-band`, `hyper-spectral`, `broadband`                                                                      |
| SE_004 | `Characteristic [spectral band]` | free text or term, one column; repeat the sensor row only when each row is one band of that sensor                                    |

## Agricultural process (`agri-process`)

A process execution is an assay row, not a sample. The protocol is the AgriSchemas `LabProtocol`.

| AgriSchemas piece                  | ARC                                                                                  |
| ---------------------------------- | ------------------------------------------------------------------------------------ |
| `LabProcess` attached with `about` | one row of `agri-process`                                                            |
| `executesLabProtocol`              | `Protocol REF`                                                                       |
| `LabProtocol.intendedUse`          | protocol type on that protocol: term name plus the AGRO IRI as Term Accession Number |
| inputs                             | `Input [Sample Name]` when the process is applied to a crop or soil sample           |

Recommended `intendedUse` values:

| Process                | Term Accession Number                                         |
| ---------------------- | ------------------------------------------------------------- |
| Irrigation             | `http://purl.obolibrary.org/obo/AGRO_00000006`, or a subclass |
| Tillage                | `http://purl.obolibrary.org/obo/AGRO_01000015`, or a subclass |
| Pest control           | `http://purl.obolibrary.org/obo/AGRO_00000023`, or a subclass |
| Fertilizer application | `http://purl.obolibrary.org/obo/AGRO_01000000`                |

Parameters of that execution, if the source provides any, are further `Parameter [<name>]` columns on the same row,
using the same cell rules as crop and soil.

## Reading the tables back

1. Select tables whose name starts with `agri-`.
2. Read `Comment [schema type]` and `Characteristic [additionalType]` to rebuild `@type` and `additionalType`.
3. Read each remaining characteristic or parameter column as one `PropertyValue`: header name becomes `name`, header
   Term Accession Number becomes `propertyID`, a unitized cell fills `value`, `unitText`, and `unitCode`, a term cell
   fills `value` and, when the term has an IRI, `valueReference`.
4. Group rows into the Dataset `about` array. Study tables and assay tables of the same ARC belong to the same dataset.

`ToROCrateJsonString()` does not emit these columns as Schema.org `additionalProperty`. The annotation tables are the
stored form. An AgriSchemas JSON-LD export is a later reader of this contract.
