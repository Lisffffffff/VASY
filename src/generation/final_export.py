"""Build the English USP1 pilot sections and lay them out as an editable DOCX."""
import argparse
import csv
import json
from pathlib import Path
from string import ascii_lowercase

from src.export.docx_generator import export_docx
from .patent_generator import Compound, UnifiedData, _activity_values, _number
from .reviewed_structures import r_label, render_figures, reviewed_fragments

TECHNICAL_FIELD = (
    "The present disclosure relates to small-molecule inhibitors of the USP1/UAF1 complex. "
    "In particular, it relates to methoxypyrimidine derivatives bearing a cyclopropyl group."
)
BACKGROUND = (
    "USP1 forms a complex with UAF1 and participates in the regulation of DNA damage responses. "
    "WO 2023/083285 A1 describes small-molecule USP1 inhibitors, including cyclopropylmethoxypyrimidine "
    "derivatives. The present description records structures and in vitro measurements for a documented "
    "series, including activity against the USP1/UAF1 complex and effects on viability in MDA-MB-436 cells."
)
ABSTRACT = (
    "The disclosure relates to compounds of formula (I), which comprise a methoxypyrimidine scaffold "
    "bearing a cyclopropyl group and a variable substituent R1, and pharmaceutically acceptable salts "
    "thereof. The disclosed series includes compounds evaluated in a USP1/UAF1 enzymatic assay and "
    "in an MDA-MB-436 cell viability assay. Representative structures and measured activities are provided."
)
DEFINITIONS = (
    'Unless otherwise specified, the following definitions apply to the description and claims. '
    'A defined term is interpreted in the context of the structural formula and any express '
    'restriction on substituents, attachment points or permitted combinations.',
    '“Pharmaceutically acceptable salt” means an acid-addition or base-addition salt of a compound '
    'that is suitable for use in a pharmaceutical composition. Acid-addition salts may be formed '
    'at basic sites, and base-addition salts may be formed at acidic sites. The choice of counterion '
    'depends on the ionizable groups present and on the properties required for the intended formulation.',
    '“Alkyl” means a monovalent, saturated, acyclic hydrocarbon group that may be straight-chain '
    'or branched. “C1–C6 alkyl” denotes such a group containing one to six carbon atoms in total, '
    'including the carbon atom at the point of attachment. Examples include methyl, ethyl, '
    'n-propyl, isopropyl, and tert-butyl. A specified carbon count applies to the complete alkyl '
    'group, including its branches.',
    '“Heteroalkyl” means a saturated, acyclic group containing at least one heteroatom selected '
    'from oxygen, nitrogen and sulfur in its chain. Each heteroatom has a valence consistent '
    'with its chemical environment. Where a carbon count is specified, it applies to the '
    'carbon atoms in the group. The named group or structural depiction specifies the point '
    'of attachment and any restrictions on the identity or position of a heteroatom.',
    '“Cycloalkyl” means a monovalent group derived from a saturated carbocyclic ring by removal '
    'of a hydrogen atom from a ring carbon. Examples include cyclopropyl, cyclobutyl, cyclopentyl '
    'and cyclohexyl. If a ring-size range is specified, it identifies the permitted numbers of '
    'ring carbon atoms.',
    '“Halo” or “halogen” means fluoro, chloro, bromo or iodo when used to identify a substituent. '
    'An express list of permitted halogen substituents controls the selection at the corresponding '
    'position.',
    '“Therapeutically effective amount” means an amount of an active compound sufficient to '
    'produce a specified therapeutic effect in a subject under the conditions of administration. '
    'The amount may depend on the compound, formulation, route of administration, and the '
    'condition and characteristics of the subject. A concentration measured in an in vitro assay '
    'does not establish such an amount.',
)
COMPOSITIONS = (
    "In certain embodiments, a pharmaceutical composition may comprise a compound of formula (I), "
    "or a pharmaceutically acceptable salt thereof, together with one or more pharmaceutically "
    "acceptable excipients. Suitable excipients may be selected according to the dosage form and "
    "may include a diluent, binder, disintegrant, lubricant, buffering agent, or dispersing agent. "
    "Illustrative oral dosage forms include tablets, capsules, solutions and suspensions.",
    "A composition may also be formulated for parenteral administration, for example as a sterile "
    "solution or suspension in a pharmaceutically acceptable vehicle. The excipients and route of "
    "administration may be selected in view of the compound's physicochemical properties, including "
    "its solubility and stability, and the requirements of the dosage form.",
)
_FORMULA = "![Formula (I). Common scaffold and R1 attachment.](formula-i.png)"
_REVIEWED_GROUPS = "![R1 substituents. An asterisk indicates the bond to the scaffold.](reviewed-r1.png)"
_REFERENCE_GROUPS = "![Additional reference structures, shown as substituents of Formula (I).](reference-r1.png)"
_DRAFT_COMPOUNDS = frozenset(f"Compound {number}" for number in range(1, 13))
_ENZYMATIC_ASSAY = "USP1/UAF1 enzymatic assay"
_CELL_ASSAY = "MDA-MB-436 cell viability assay"
_COMPOUND_10_NOTE = (
    "[Note: Synthesis of Compound 10 is omitted from this draft due to structural discrepancy "
    "with prior art WO 2023/083285 A1, as flagged in the novelty report.]"
)



def evidence_groups(unified: dict, review: dict) -> tuple[list[str], list[str]]:
    prepared = []
    reference = []
    for compound in sorted(unified["compounds"], key=lambda item: int(item["patent_number"].split()[1])):
        name = compound["patent_number"]
        if name not in _DRAFT_COMPOUNDS:
            continue
        entry = review["compounds"][name]
        status = entry["visual_structure_review"]
        if status == "mismatch":
            continue
        if status != "corresponds":
            raise ValueError(f"Unknown identity status for {name}: {status}")
        if compound.get("synthesis_example") or entry.get("synthesis_paragraphs"):
            prepared.append(name)
        else:
            reference.append(name)
    if prepared[:2] != ["Compound 1", "Compound 2"]:
        raise ValueError("The dependent claims require reviewed synthesis for Compound 1 and Compound 2.")
    return prepared, reference


def _activity_columns(compound, assay_names: list[str]) -> list[str]:
    return [
        ", ".join(
            ("" if result.operator == "=" else result.operator) + _number(result.value)
            for result in compound.activities if result.assay == assay
        ) or "N/A"
        for assay in assay_names
    ]


def _enzymatic_summary(compounds: list[Compound]) -> list[str]:
    potent = []
    other_values = []
    for compound in compounds:
        values = [item.value for item in compound.activities
                  if item.assay == _ENZYMATIC_ASSAY and item.operator == "="]
        if not values:
            continue
        if max(values) < 100:
            potent.append(compound.patent_number.split()[1])
        else:
            other_values.extend(values)
    sentences = []
    if potent:
        if len(potent) == 1:
            subject = f"Compound {potent[0]}"
        elif len(potent) == 2:
            subject = "Compounds " + " and ".join(potent)
        else:
            subject = "Compounds " + ", ".join(potent[:-1]) + f", and {potent[-1]}"
        sentences.append(f"In the {_ENZYMATIC_ASSAY}, {subject} exhibited potent inhibition (IC50 < 100 nM)")
    if other_values:
        lower, upper = map(_number, (min(other_values), max(other_values)))
        values_text = (f"an IC50 of {lower} nM" if lower == upper
                       else f"IC50 values ranging from {lower} to {upper} nM")
        if sentences:
            sentences[0] += f", while the other tested members showed moderate to weak activity, with {values_text}"
        else:
            sentences.append(f"In the {_ENZYMATIC_ASSAY}, the tested members exhibited {values_text}")
    return [sentence + "." for sentence in sentences]


def final_sections(unified: dict, review: dict, prepared: list[str], reference: list[str]) -> dict[str, str]:
    data = UnifiedData.model_validate(unified)
    by_number = {compound.patent_number: compound for compound in data.compounds}
    raw_by_number = {item["patent_number"]: item for item in unified["compounds"]}
    expected = [f"Compound {index}" for index in range(1, len(data.compounds) + 1)]
    if set(by_number) != set(expected) or len(by_number) != len(data.compounds):
        raise ValueError("Compound numbering must be unique and consecutive.")
    expected = [name for name in expected if name in _DRAFT_COMPOUNDS]
    assay_names = [_ENZYMATIC_ASSAY, _CELL_ASSAY]
    if {(assay.name, assay.unit) for assay in data.assays} != {(name, "nM") for name in assay_names}:
        raise ValueError("The reviewed USP1 draft requires both named assays with results in nM.")
    if any(activity.assay not in assay_names or activity.unit != "nM"
           for compound in data.compounds for activity in compound.activities):
        raise ValueError("Unrecognized assay or unit in the reviewed USP1 results.")
    tested = [by_number[name] for name in expected if name in prepared or name in reference]
    summary = [
        "## SUMMARY",
        "Formula (I) defines a methoxypyrimidine scaffold bearing a cyclopropyl group and a variable "
        "substituent R1. The identities and measured activities of tested members of the series are set out below.",
        *_enzymatic_summary(tested),
        *_activity_values(tested, assay_name=_CELL_ASSAY),
    ]
    description = [
        "## DETAILED DESCRIPTION", "### DEFINITIONS", *DEFINITIONS, "### COMPOUNDS",
        "Formula (I) depicts the 4-cyclopropyl-6-methoxypyrimidin-5-yl portion of the compounds.",
        _FORMULA,
        "R1 is selected from the structurally defined substituents depicted below. In each depiction, "
        "the bond terminating at the asterisk is the bond to the pyrimidine at the R1 position.",
        _REVIEWED_GROUPS,
        "In certain embodiments, R1 is R1-01 or R1-02. In a particular embodiment, R1 is R1-01, "
        "and the resulting compound is designated Compound 1.",
    ]
    if reference:
        description.extend([
            "Additional structures are provided for reference. Their substituents are depicted separately.",
            _REFERENCE_GROUPS,
        ])
    description.extend(["### PHARMACEUTICAL COMPOSITIONS", *COMPOSITIONS])

    examples = ["## EXAMPLES"]
    compound_10 = review["compounds"].get("Compound 10", {})
    if compound_10.get("visual_structure_review") == "mismatch":
        examples.append(_COMPOUND_10_NOTE)
    for index, name in enumerate(prepared, 1):
        original = raw_by_number[name].get("synthesis_example")
        paragraphs = original["paragraphs"] if original else review["compounds"][name]["synthesis_paragraphs"]
        if not paragraphs or any(not part.strip() or "\n" in part for part in paragraphs):
            raise ValueError(f"Synthesis paragraphs must be nonempty single lines for {name}.")
        examples.extend([f"### Example {index}: Synthesis of {name}", *paragraphs])
    for index, assay in enumerate(assay_names, len(prepared) + 1):
        protocol = review["assay_protocols"][assay]
        if not protocol:
            raise ValueError(f"Missing protocol for {assay}.")
        examples.extend([f"### Example {index}: {assay}", *protocol])
    examples.extend([
        "### MEASURED BIOLOGICAL ACTIVITY",
        "N/A indicates that no numerical result was available. On hold indicates a record pending structural verification.",
        "Table 1. Exact molecular masses and measured IC50 values.",
        "| Compound | R1 | Exact mass (Da) | USP1/UAF1 IC50 (nM) | MDA-MB-436 IC50 (nM) |",
        "| --- | --- | --- | --- | --- |",
    ])
    for name in expected:
        compound = by_number[name]
        if name not in prepared and name not in reference:
            cells = [name, "On hold", "On hold", "On hold", "On hold"]
        else:
            mass = f"{compound.mol_weight:.2f}" if compound.mol_weight is not None else "N/A"
            cells = [name, r_label(name), mass, *_activity_columns(compound, assay_names)]
        examples.append("| " + " | ".join(cells) + " |")
    alternatives = []
    for option, name in zip(ascii_lowercase, prepared):
        group = review["compounds"][name].get("r1_name", "").strip()
        if not group or "\n" in group or "\r" in group:
            raise ValueError(f"A reviewed textual R1 name is required for {name}.")
        alternatives.append(f"({option}) {group}")
    claim_list = ", ".join(alternatives[:-1]) + ", and " + alternatives[-1]
    claims = [
        "## CLAIMS", "",
        "1. A compound of formula (I), or a pharmaceutically acceptable salt thereof, wherein R1 is "
        f"selected from the group consisting of {claim_list}.",
        _FORMULA, "",
        "2. The compound of claim 1, wherein R1 is group (a) or group (b).", "",
        "3. The compound of claim 2, wherein R1 is group (a) and the compound in its free form is Compound 1.",
    ]
    return {
        "technical_field": "## TECHNICAL FIELD\n" + TECHNICAL_FIELD,
        "background": "## BACKGROUND\n" + BACKGROUND,
        "summary": "\n".join(summary),
        "detailed_description": "\n".join(description),
        "examples": "\n".join(examples),
        "claims": "\n".join(claims),
        "abstract": "## ABSTRACT\n" + ABSTRACT,
    }


def write_comparison(unified: dict, review: dict, prepared: list[str], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    assay_names = [_ENZYMATIC_ASSAY, _CELL_ASSAY]
    compounds = sorted(UnifiedData.model_validate(unified).compounds,
                       key=lambda item: int(item.patent_number.split()[1]))
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "compound", "publication", "publication_url", "published_table_1_printed_page",
            "published_example", "visual_structure_review", "published_lcms_mz_m_plus_h",
            "published_usp1_band", "published_cell_band", "source_usp1_ic50_nm",
            "source_cell_ic50_nm", "draft_status", "synthesis_source", "source_paragraphs", "review_note",
        ])
        for compound in compounds:
            name = compound.patent_number
            row = review["compounds"][name]
            mismatch = row["visual_structure_review"] == "mismatch"
            note = row.get("review_note", "")
            if row["visual_structure_review"] == "corresponds":
                note = "Visual correspondence to the published structure. " + note
            status = ("outside draft scope" if name not in _DRAFT_COMPOUNDS else
                      "identity pending" if mismatch else
                      "draft claim example" if name in prepared else "reference structure")
            writer.writerow([
                name, review["publication"], review["publication_url"], row["public_table_1_page"],
                row["public_example"], row["visual_structure_review"], row.get("public_lcms_mz"),
                *row["public_table_2_bands"], *_activity_columns(compound, assay_names), status,
                review["synthesis_source"] if row.get("source_paragraphs") else "",
                row.get("source_paragraphs"), note.strip(),
            ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unified", type=Path, default=Path("output/unified_data.json"))
    parser.add_argument("--markush", type=Path, default=Path("output/markush_variants.json"))
    parser.add_argument("--review", type=Path, default=Path("input/usp1_review.json"))
    parser.add_argument("--sections", type=Path, default=Path("output/final_draft_sections.json"))
    parser.add_argument("--output", type=Path, default=Path("output/final_patent_draft.docx"))
    parser.add_argument("--comparison", type=Path, default=Path("output/usp1_prior_art_comparison.csv"))
    args = parser.parse_args()
    unified = json.loads(args.unified.read_text(encoding="utf-8"))
    markush = json.loads(args.markush.read_text(encoding="utf-8"))
    review = json.loads(args.review.read_text(encoding="utf-8"))
    fragments = reviewed_fragments(unified, markush, review)
    prepared, reference = evidence_groups(unified, review)
    sections = final_sections(unified, review, prepared, reference)
    figures = render_figures(fragments, prepared, reference, args.output.parent / "patent_figures")
    export_docx(sections, None, args.output, figures=figures, review_draft=True)
    args.sections.parent.mkdir(parents=True, exist_ok=True)
    args.sections.write_text(json.dumps(sections, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_comparison(unified, review, prepared, args.comparison)
    print(args.sections, args.output, args.comparison, sep="\n")


if __name__ == "__main__":
    main()
