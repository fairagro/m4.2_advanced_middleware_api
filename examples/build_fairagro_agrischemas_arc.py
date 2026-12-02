"""Build an ARC scaffold from the FAIRagro Agrischemas example dataset.

Source: https://github.com/fairagro/core-metadata-specification/blob/main/exampleData/FAIRagro_Agrischemas_example.json
Mapping: docs/agrischemas-arc-annotation-mapping.md

The example has no sample or plot identifiers. Scaffold ids are plot-1, crop-1, soil-1, and sensor-1.
"""

from __future__ import annotations

from pathlib import Path

from arctrl import (
    ARC,
    ArcAssay,
    ArcInvestigation,
    ArcStudy,
    ArcTable,
    CompositeCell,
    CompositeHeader,
    IOType,
    OntologyAnnotation,
)
from arctrl.py.Core.ontology_source_reference import OntologySourceReference

OUT = Path(__file__).resolve().parent / "fairagro-agrischemas-example"

PLOT_ID = "plot-1"
CROP_ID = "crop-1"
SOIL_ID = "soil-1"
SENSOR_ID = "sensor-1"
PROTOCOL_REF = "AGRO_00020004"


def _tsr(iri: str) -> str:
    if "agrovoc" in iri or "aims.fao.org" in iri:
        return "AGROVOC"
    if "/AGRO_" in iri or iri.endswith("/agro") or "obo/agro" in iri:
        return "AGRO"
    if "UO_" in iri or "/uo" in iri:
        return "UO"
    if "ENVO" in iri:
        return "ENVO"
    if "cropontology.org" in iri:
        return "CO"
    if "sosa" in iri or "vocab-ssn" in iri:
        return "SOSA"
    if "commoncoreontologies.org" in iri:
        return "CCO"
    if "schema.org" in iri:
        return "SCHEMA"
    return ""


def _oa(name: str, tan: str = "") -> OntologyAnnotation:
    return OntologyAnnotation(name=name, tan=tan, tsr=_tsr(tan) if tan else "")


def _header(kind: str, name: str, property_id: str = "") -> CompositeHeader:
    annotation = _oa(name, property_id)
    if kind == "characteristic":
        return CompositeHeader.characteristic(annotation)
    if kind == "parameter":
        return CompositeHeader.parameter(annotation)
    raise ValueError(kind)


def _term(label: str, tan: str = "") -> CompositeCell:
    return CompositeCell.term(_oa(label, tan))


def _text(value: str) -> CompositeCell:
    return CompositeCell.free_text(value)


def _unitized(value: str, unit_text: str, unit_code: str = "") -> CompositeCell:
    return CompositeCell.unitized(value, _oa(unit_text, unit_code))


def _add(table: ArcTable, header: CompositeHeader, cells: list[CompositeCell]) -> None:
    table.AddColumn(header, cells)


def _markers(table: ArcTable, schema_type: str, additional_type: str, label: str, rows: int) -> None:
    _add(table, CompositeHeader.comment("schema type"), [_text(schema_type)] * rows)
    _add(
        table,
        _header("characteristic", "additionalType"),
        [_term(label, additional_type)] * rows,
    )


def _input(name: str) -> CompositeHeader:
    return CompositeHeader.input(IOType.of_string(name))


def _build_study_tables() -> list[ArcTable]:
    plot = ArcTable.init("agri-plot")
    _add(plot, _input("Source Name"), [_text(PLOT_ID)])
    _markers(plot, "Place", "http://aims.fao.org/aos/agrovoc/c_2894", "c_2894", 1)
    _add(plot, _header("characteristic", "name"), [_term("Example plot 1")])
    _add(
        plot,
        _header("parameter", "bounding box", "https://schema.org/box"),
        [_term("14.074745, 52.466191 14.194221, 52.524686")],
    )
    _add(
        plot,
        _header("parameter", "crop yield", "http://aims.fao.org/aos/agrovoc/c_10176"),
        [_unitized("20", "dt/ha")],
    )
    _add(
        plot,
        _header("parameter", "elevation", "http://aims.fao.org/aos/agrovoc/c_316"),
        [_unitized("65", "meter", "http://purl.obolibrary.org/obo/UO_0000008")],
    )
    _add(
        plot,
        _header("parameter", "plot size", "http://aims.fao.org/aos/agrovoc/c_2893"),
        [_unitized("600", "square meter", "http://purl.obolibrary.org/obo/UO_0000080")],
    )
    _add(
        plot,
        _header("parameter", "spatial reference system", "https://www.commoncoreontologies.org/ont00000275"),
        [_term("EPSG:4326")],
    )

    crop = ArcTable.init("agri-crop")
    _add(crop, _input("Source Name"), [_text(PLOT_ID)])
    _add(crop, CompositeHeader.output(IOType.of_string("Sample Name")), [_text(CROP_ID)])
    _markers(crop, "BioSample", "http://purl.obolibrary.org/obo/AGRO_00000325", "crop", 1)
    _add(
        crop,
        _header("characteristic", "Species", "http://aims.fao.org/aos/agrovoc/c_331243"),
        [_term("Triticum aestivum", "http://aims.fao.org/aos/agrovoc/c_7951")],
    )
    _add(
        crop,
        _header("characteristic", "Variety", "http://aims.fao.org/aos/agrovoc/c_1423211760123"),
        [_term("Absolut")],
    )
    _add(
        crop,
        _header("parameter", "Sowing date", "http://aims.fao.org/aos/agrovoc/c_16208"),
        [_unitized("2024-11-19", "Date", "https://schema.org/Date")],
    )
    _add(
        crop,
        _header("parameter", "Harvesting date", "http://aims.fao.org/aos/agrovoc/c_29464"),
        [_unitized("2025-11-19", "Date", "https://schema.org/Date")],
    )

    trait = ArcTable.init("agri-crop-trait")
    _add(trait, _input("Sample Name"), [_text(CROP_ID)])
    _markers(trait, "BioSample", "http://aims.fao.org/aos/agrovoc/c_5993", "c_5993", 1)
    _add(
        trait,
        _header("characteristic", "trait", "https://cropontology.org/rdf/CO_321:0000020"),
        [_term("Plant height", "https://cropontology.org/rdf/CO_321:0000020")],
    )
    _add(
        trait,
        _header("parameter", "trait value"),
        [_unitized("110", "centimeter", "http://purl.obolibrary.org/obo/UO_0000015")],
    )

    soil = ArcTable.init("agri-soil")
    _add(soil, _input("Source Name"), [_text(PLOT_ID)])
    _add(soil, CompositeHeader.output(IOType.of_string("Sample Name")), [_text(SOIL_ID)])
    _markers(soil, "Sample", "http://aims.fao.org/aos/agrovoc/c_7156", "soil", 1)
    _add(
        soil,
        _header("characteristic", "Soil texture", "http://aims.fao.org/aos/agrovoc/c_7199"),
        [_term("clay", "http://aims.fao.org/aos/agrovoc/c_15619")],
    )
    _add(
        soil,
        _header("characteristic", "Reference group", "http://aims.fao.org/aos/agrovoc/c_89f35c33"),
        [_term("Lixisols", "http://aims.fao.org/aos/agrovoc/c_7283bd0a")],
    )
    _add(
        soil,
        _header("characteristic", "soil pH", "http://aims.fao.org/aos/agrovoc/c_34901"),
        [_unitized("4.5", "pH", "http://purl.obolibrary.org/obo/UO_0000196")],
    )
    _add(
        soil,
        _header("parameter", "bulk density", "http://aims.fao.org/aos/agrovoc/c_7167"),
        [_unitized("1.5", "g/cm3", "http://purl.obolibrary.org/obo/UO_0000084")],
    )
    _add(
        soil,
        _header("parameter", "sampling depth", "http://purl.obolibrary.org/obo/AGRO_00000701"),
        [_unitized("30", "centimeter", "http://purl.obolibrary.org/obo/UO_0000015")],
    )
    # Present in the example. Agrischemas 1.1.0 marks this property deprecated.
    _add(
        soil,
        _header("parameter", "available water content", "http://opendata.inrae.fr/thesaurusINRAE/c_6446"),
        [_unitized("14", "milimeter", "http://purl.obolibrary.org/obo/UO_0000016")],
    )
    _add(
        soil,
        _header("parameter", "organic carbon", "http://aims.fao.org/aos/agrovoc/c_389fe908"),
        [_unitized("13", "gC/Kg")],
    )
    _add(
        soil,
        _header("parameter", "total carbon", "http://aims.fao.org/aos/agrovoc/c_24fb4269"),
        [_unitized("1.5", "percent", "http://purl.obolibrary.org/obo/UO_0000187")],
    )
    _add(
        soil,
        _header("parameter", "total nitrogen", "http://aims.fao.org/aos/agrovoc/c_bdc779f4"),
        [_unitized("50", "mg/kg")],
    )
    return [plot, crop, trait, soil]


def _build_assay_tables() -> list[ArcTable]:
    sensor = ArcTable.init("agri-sensor")
    _add(sensor, _input("Source Name"), [_text(SENSOR_ID), _text(SENSOR_ID)])
    _markers(sensor, "Product", "http://www.w3.org/ns/sosa/Sensor", "Sensor", 2)
    _add(
        sensor,
        _header("parameter", "is hosted by", "https://www.w3.org/TR/vocab-ssn/#SOSAisHostedBy"),
        [_term("UAV"), _term("UAV")],
    )
    _add(sensor, _header("characteristic", "activity type"), [_term("Active"), _term("Active")])
    _add(
        sensor,
        _header("characteristic", "sensor type"),
        [
            _term("Optical sensor", "http://aims.fao.org/aos/agrovoc/c_08dded27"),
            _term("Optical sensor", "http://aims.fao.org/aos/agrovoc/c_08dded27"),
        ],
    )
    _add(
        sensor,
        _header("characteristic", "band category"),
        [_term("multi-band"), _term("multi-band")],
    )
    _add(sensor, _header("characteristic", "spectral band"), [_term("NIR"), _term("UV")])

    process = ArcTable.init("agri-process")
    _add(process, CompositeHeader.protocol_ref(), [_text(PROTOCOL_REF)])
    _add(
        process,
        CompositeHeader.protocol_type(),
        [_term("AGRO_00020004", "http://purl.obolibrary.org/obo/AGRO_00020004")],
    )
    _markers(process, "LabProcess", "http://purl.obolibrary.org/obo/AGRO_00002071", "AGRO_00002071", 1)
    return [sensor, process]


def _investigation() -> ArcInvestigation:
    investigation = ArcInvestigation.create(
        identifier="fairagro-agrischemas-example",
        title="The main title of the dataset",
        description="ARC scaffold of the FAIRagro Agrischemas example dataset.",
    )
    sources = [
        ("AGROVOC", "http://aims.fao.org/aos/agrovoc", "AGROVOC"),
        ("AGRO", "http://purl.obolibrary.org/obo/agro.owl", "Agronomy Ontology"),
        ("UO", "http://purl.obolibrary.org/obo/uo.owl", "Units of measurement ontology"),
        ("CO", "https://cropontology.org", "Crop Ontology"),
        ("SOSA", "https://www.w3.org/ns/sosa/", "Sensor, Observation, Sample, and Actuator"),
        ("CCO", "https://www.commoncoreontologies.org/", "Common Core Ontologies"),
        ("SCHEMA", "https://schema.org/", "Schema.org"),
    ]
    for name, file, description in sources:
        investigation.OntologySourceReferences.append(
            OntologySourceReference(name=name, file=file, version="", description=description)
        )
    return investigation


def build() -> ARC:
    investigation = _investigation()
    study = ArcStudy.create(identifier="study", title="The main title of the dataset")
    for table in _build_study_tables():
        study.AddTable(table)
    assay = ArcAssay.create(identifier="assay", title="Agrischemas assay")
    for table in _build_assay_tables():
        assay.AddTable(table)
    study.RegisterAssay(assay.Identifier)
    investigation.AddRegisteredStudy(study)
    investigation.AddAssay(assay)
    return ARC.from_arc_investigation(investigation)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    build().Write(str(OUT))


if __name__ == "__main__":
    main()
