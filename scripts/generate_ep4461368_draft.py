"""Build the C-MDM2 demonstration draft from its three reviewed source files."""
import argparse
import base64
import csv
import json
import re
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from rdkit import Chem

from src.export.docx_generator import export_docx
from scripts.ep4461368_content import (ASSAYS, BACKGROUND, CLINICAL_CONTEXT, DEFINITIONS,
                                      INTERMEDIATES, PROCESS_DESCRIPTION, SCOPE, _BONDS,
                                      _RING_VARIABLES, claims)

_TITLE = "PYRROLODIPYRIDINE DERIVATIVES AND THEIR USE IN CHROMATIN-BOUND MDM2-ASSOCIATED CANCER"
_NOTEBOOK_SHA256 = "a626656d5429ea16966ee26bf5aa2ff5a68ec4f7a4a5db04e97062e65262ec95"
_LAB_NUMBERS = {"A1": 1, "B2": 2, "C3": 3, "D4": 14}
_FREE_BASE_FORMULAS = {
    1: "C21H15N3O", 2: "C19H13N5O", 3: "C18H12N6O",
    **dict.fromkeys(range(5, 9), "C20H14N4O"),
    9: "C21H19N3O", 14: "C21H19N3O", 15: "C21H14FN3O",
}
_SHORT_NAMES = (
    "1-Naphthyl", "1,5-Naphthyridin-4-yl", "Pyridopyrazin-8-yl", "1-Naphthyl HCl",
    "Quinolin-8-yl", "Quinolin-4-yl", "Isoquinolin-1-yl", "Quinolin-5-yl",
    "1-Naphthyl, tetrahydro core", "1-Naphthyl fumarate", "1-Naphthyl citrate",
    "1-Naphthyl phosphate", "1-Naphthyl sulfate", "Tetrahydronaphthyl", "4-Fluoro-1-naphthyl",
    "Tetrahydronaphthyl HCl", "4-Fluoro-1-naphthyl HCl",
)
_PUBLISHED_DEGRADATION = {
    1: "+++", 3: "+", 4: "+++", 6: "+", 10: "+++", 11: "+++",
    12: "++", 13: "++", 14: "+++", 15: "++", 16: "+++", 17: "+",
}
_PUBLISHED_SRB = {1, 4, *range(10, 17)}
# Reviewed English translations of the procedures in the attached synthesis notebook.
_SYNTHESIS = {
    "A1": (
        "Step 1. Molecular sieves were added to a solution of "
        "2-(5-methoxy-1H-pyrrolo[3,2-b]pyridin-3-yl)ethanamine (363 mg, 1.9 mmol) "
        "and 1-naphthaldehyde (284 µL, 1.1 equivalents) in dry dichloromethane (12 mL). "
        "The mixture was stirred at room temperature for 16 hours.",
        "Step 2. Aluminium chloride (127 mg, recorded as 0.5 equivalent) was added under argon "
        "to the resulting imine in dry tetrahydrofuran (20 mL). The mixture was heated at 68 °C for 16 hours.",
        "Step 3. Oxidation was carried out with potassium permanganate (2.9 g, 10 equivalents) "
        "in acetone at room temperature for 48 hours. Purification by column chromatography "
        "(ethyl acetate/petroleum ether, 80:20) afforded 50 mg of product as a colourless oil.",
    ),
    "B2": (
        "2-(5-Methoxy-1H-pyrrolo[3,2-b]pyridin-3-yl)ethanamine (150 mg) was reacted with "
        "1,5-naphthyridine-4-carbaldehyde (124 mg) in the presence of ytterbium triflate (194 mg) "
        "and trimethylsilyl chloride (0.1 mL) in dry dichloromethane. The mixture was heated under "
        "microwave irradiation at 150 °C for 40 minutes. Silica gel chromatography "
        "(dichloromethane/methanol, 95:5) afforded 45 mg of product.",
    ),
    "C3": (
        "Condensation with pyrido[2,3-b]pyrazine-8-carbaldehyde was carried out in tetrahydrofuran "
        "with trifluoroacetic acid at 0 °C. The resulting material was treated with 10% Pd/C in "
        "xylene at reflux for 16 hours, a step described in the notebook as hydrogenation. "
        "The atmosphere and gas pressure were not specified. The reported isolated mass was 30 mg.",
    ),
    "D4": (
        "The notebook reports a procedure analogous to that of Example 1, with "
        "5,6,7,8-tetrahydronaphthalene-1-carbaldehyde in place of 1-naphthaldehyde. "
        "The reported isolated mass was 60 mg. The structure assignment remains provisional.",
    ),
}


def _sample_key(code: str) -> str:
    match = re.search(r"(?i)(?:^|[-_\s])([a-z]\d+)\s*$", code)
    if match is None:
        raise ValueError(f"Unrecognized sample identifier: {code!r}")
    return match[1].upper()


def _english_nmr(raw: str) -> str:
    text = raw.replace("1H ЯМР", "¹H NMR").replace("МГц", "MHz").replace("Гц", "Hz")
    for source, target in {"уш.с": "br s", "дд": "dd", "д": "d", "с": "s", "м": "m", "т": "t"}.items():
        text = re.sub(rf"(?<=[( ]){re.escape(source)}(?=,)", target, text)
    return text.rstrip(".") + "."


def _chemistry(path: Path) -> dict:
    source = path.read_bytes()
    if sha256(source).hexdigest() != _NOTEBOOK_SHA256:
        raise ValueError("The reviewed synthesis translations must be checked against the supplied notebook.")
    samples = {}
    for block in re.split(r"(?m)^\[Запись SYN-\d+\]\s*\n", source.decode("utf-8"))[1:]:
        key = _sample_key(re.search(r"(?m)^Внутренний код: (.+)$", block)[1])
        if key in samples:
            raise ValueError(f"Duplicate chemistry record for {key}.")
        samples[key] = {
            "reported_mass": re.search(r"Точная масса: (\d+\.\d+)", block)[1],
            "mz": re.search(r"m/z (\d+\.\d+) \[M\+H\]\+", block)[1],
            "nmr": (
                _english_nmr(nmr[0]) if (nmr := re.search(r"(?m)^1H ЯМР.*$", block))
                else "Analytical data: see original laboratory records"
            ),
        }
    if samples.keys() != _LAB_NUMBERS.keys():
        raise ValueError("The chemistry records do not cover the four reviewed substituents.")
    return samples


def _biology(path: Path, samples: dict) -> dict:
    biology = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = _sample_key(row["Internal_Lab_Code"])
            assay = (row["Assay_Type"], row["Cell_Line_or_Target"])
            if key not in samples or assay in biology[key]:
                raise ValueError(f"Unmatched or duplicate assay for {key}: {assay}.")
            biology[key][assay] = row
    if biology.keys() != samples.keys():
        raise ValueError("A chemistry record has no joined biological data.")
    return biology


def _style_phrase(style: str, pattern: str, **fields: str) -> str:
    match = re.search(pattern, style)
    if match is None:
        raise ValueError(f"The required drafting template is absent: {pattern}.")
    result = match[1]
    for field, value in fields.items():
        result = result.replace(f"[{field.replace('_', '-')}]", value)
    if re.search(r"\[[a-z][a-z -]+\]", result):
        raise ValueError(f"The drafting template has unresolved fields: {result}.")
    return result


def _neutral_mass(formula: str) -> float:
    table = Chem.GetPeriodicTable()
    return sum(table.GetMostCommonIsotopeMass(element) * int(count or 1)
               for element, count in re.findall(r"([A-Z][a-z]?)(\d*)", formula))


def _published_route(number: int) -> str:
    if number in range(5, 9):
        return ("The corresponding quinoline- or isoquinoline-carbaldehyde is the aldehyde "
                "partner in the general aromatic route of Scheme 2. The publication lists "
                "alternative acid/Pd-C and microwave procedures for this family.")
    if number == 9:
        return ("Scheme 1 yields the tetrahydro-core, naphthyl-substituted intermediate by "
                "imine formation and cyclisation. Example 1, stage 2, describes this "
                "intermediate as material carried forward before oxidative aromatisation.")
    if number in {10, 11, 12, 13}:
        counterion = {10: "fumarate", 11: "citrate", 12: "phosphate", 13: "sulfate"}[number]
        return (f"The disclosed structure pairs the base of Compound 1 with a {counterion} "
                "counterion. Acid addition to the free base is the applicable route class.")
    if number in {14, 15}:
        aldehyde = ("5,6,7,8-tetrahydronaphthalene-1-carbaldehyde" if number == 14
                    else "4-fluoronaphthalene-1-carbaldehyde")
        return (f"The corresponding aldehyde partner is {aldehyde}. The general route is "
                "formation and aromatisation of the central heterocycle by Schemes 1–2.")
    parent = {16: 14, 17: 15}[number]
    return f"The hydrochloride is the acid-addition form of the free base of Compound {parent}."


def _observed_example(number: int, sample: dict | None, key: str | None, record: dict) -> list[str]:
    if key is None:
        procedure = [
            _published_route(number),
            ("The publication reports the intermediate as crude material and does not give a "
             "separate isolated yield." if number == 9 else
             "EP 4461368 A1 gives no compound-specific experimental preparation or yield for this entry."),
        ]
    else:
        procedure = [
            "Laboratory notebook procedure.",
            *_SYNTHESIS[key],
            f"Laboratory LC–MS (ESI): m/z {sample['mz']} [M+H]⁺, as reported. {sample['nmr']}",
        ]
        if number == 14:
            procedure.append("The association with Compound 14 follows the target name and NMR pattern. "
                             "The recorded mass discrepancy is addressed below.")
    published = record["nmr"]
    ion = record["mh"]
    published = f"Published Table II. {published} "
    published += f"Reported [M+H]⁺ m/z {ion}." if ion else "No [M+H]⁺ value is listed."
    return [
        f"### Example {number}. Compound {number} — " +
        ("preparation and characterisation" if sample else "published route and characterisation"),
        record["name"] + ".", *procedure, published,
    ]


def build(chemist: Path, biologist: Path, context_path: Path, style_path: Path,
          reference: dict) -> dict[str, str]:
    samples = _chemistry(chemist)
    biology = _biology(biologist, samples)
    context = context_path.read_text(encoding="utf-8")
    if not all(term in context for term in ("C-MDM2", "p53", "липосаркома", "меланома")):
        raise ValueError("The supplied project context does not match the reviewed C-MDM2 case.")
    records = {int(number): record for number, record in reference["structures_and_analytical_data"].items()}
    if set(records) != set(range(1, 18)) or records[4]["mh"] != "326.1289" or records[14]["mh"] != "344.1195":
        raise ValueError("The reference must use the reviewed 1–17 numbering of EP 4461368 A1.")
    names = {number: records[number]["name"] for number in sorted(records)}
    style = style_path.read_text(encoding="utf-8")
    opening = _style_phrase(style, r"`(The present disclosure relates to compounds of formula \(I\)\.)`")
    threshold = _style_phrase(
        style, r"`(Compounds \[patent-number set\] exhibited IC₅₀ values below \[threshold\] \[unit\] in the \[assay\] assay\.)`",
        **{"patent-number set": "1, 2 and 3", "threshold": "500", "unit": "nM",
           "assay": "IB111 sulforhodamine B cell viability"},
    )
    by_number = {number: key for key, number in _LAB_NUMBERS.items()}
    examples = ["## EXAMPLES", "### Published preparation of the common intermediate", *INTERMEDIATES]
    table = [
        "| Compound No. | Form or substituent | Exact Mass (Da) | LC-MS [M+H]⁺ | MDM2 Degradation (IB111) | Cell Viability IC50 (IB111) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for number, name in names.items():
        record = records[number]
        key = by_number.get(number)
        sample = samples[key] if key else None
        degradation = [f"{_PUBLISHED_DEGRADATION[number]} P"] if number in _PUBLISHED_DEGRADATION else []
        viability = ["<500 nM P"] if number in _PUBLISHED_SRB else []
        ms = [f"{record['mh']} P"] if record["mh"] else []
        if key:
            assay = biology[key]["MDM2 Degradation", "IB111 (C-MDM2+)"]
            cell = biology[key]["Cell Viability (SRB)", "IB111"]
            if (cell["Result_Value"], cell["Result_Unit"]) != ("<500", "nM"):
                raise ValueError("Update the threshold summary from the supplied assay data.")
            mark = "†" if number == 14 else ""
            degradation.append(f"{assay['Result_Value']} L{mark}")
            viability.append(f"<500 nM L{mark}")
            ms.append(f"{sample['mz']} L{mark}")
        if number == 4:
            examples.extend([
                "### Example 4. Published preparation of Compound 1 hydrochloride",
                name + ".",
                "In EP 4461368 A1, Example 4, the free base (180 mg, reported as 0.6 mmol) was "
                "dissolved in dry dichloromethane and treated with 0.6 mL of 1 M hydrochloric "
                "acid in diethyl ether. The mixture was stirred for 30 minutes at room temperature "
                "and concentrated to furnish the hydrochloride.",
                f"Published Table II. {record['nmr']} Reported [M+H]⁺ m/z {record['mh']}.",
            ])
        else:
            examples.extend(_observed_example(number, sample, key, record))
        formula = _FREE_BASE_FORMULAS.get(number)
        mass = f"{_neutral_mass(formula):.4f}" if formula else "NR"
        cells = [f"Compound {number}", _SHORT_NAMES[number - 1], mass,
                 *(" / ".join(items) or "NR" for items in (ms, degradation, viability))]
        table.append("| " + " | ".join(cells) + " |")
    control = biology["A1"]["MDM2 Degradation", "Hpac/ZR75.1 (C-MDM2-)"]
    animal = biology["D4"]["In Vivo Efficacy", "IB111 Xenograft (Nude mice)"]
    if (control["Result_Value"], animal["Result_Value"], animal["Result_Unit"], animal["Notes"]) != (
        "-", ">75", "Percent tumor reduction", "Dose: 20 mg/kg i.p. for 3 weeks"
    ):
        raise ValueError("Update the control and xenograft interpretation from the supplied assay data.")
    masses = ", ".join(samples[key]["reported_mass"] for key in _LAB_NUMBERS)
    examples.extend([
        *ASSAYS,
        "### Laboratory evidence and analytical reconciliation",
        "The laboratory extract scores both Compound 1 and the D4 sample as +++ in IB111. "
        "It scores Compounds 2 and 3 as + and reports a negative Hpac/ZR75.1 comparator for "
        "Compound 1. It does not give the Western blot or immunofluorescence settings. The "
        "methods above are attributed to the publication.",
        f"The notebook gives {masses} g/mol for the records mapped to Compounds 1, 2, 3 and "
        "14, respectively. Table 1 gives a calculated neutral monoisotopic mass for each "
        "free base and omits a calculated mass for the salt entries. Reported ions may "
        "correspond to a protonated free base, including the observed ion for Compound 4.",
        "The notebook records C20H15N3O for Compound 1. Its named structure corresponds "
        "to C21H15N3O and to a calculated [M+H]⁺ at 326.1288, consistent at the stated "
        "precision with the notebook and the published mass.",
        "For the names in paragraph [0057], Compound 14 gives a calculated [M+H]⁺ of "
        "330.1601 and Compound 15 gives 344.1194. Table II lists 344.1195 for Compound 14 "
        "and 330.16028 for Compound 15. The reported values and numbering are retained "
        "as published. The cause of the mismatch requires the original spectra or a "
        "verified correction. The laboratory D4 record also reports m/z 344.1. Its assay "
        "results remain linked to that sample rather than a verified structure.",
        "P indicates the publication and L indicates the laboratory extract. NR means no "
        "value is reported in these sources for the stated column or a salt mass was not "
        "calculated. The dagger marks the provisional association of the D4 biological "
        "results and LC–MS record with the named Compound 14.",
        "Table 1: Analytical and Biological Data",
        *table,
    ])
    return {
        "technical_field": "## TECHNICAL FIELD\n" + opening + " The series includes pyrrolodipyridines "
                           "and corresponding hydrogenated ring systems, pharmaceutical compositions, treatment "
                           "embodiments related to C-MDM2 and processes for preparing the compounds.",
        "background": "\n".join(["## BACKGROUND", *BACKGROUND]),
        "summary": "\n".join([
            "## SUMMARY", "Formula (I) defines a series of pyrrolodipyridine derivatives with "
            "variation at R₁, in the aldehyde-derived ring system and in the degree of "
            "unsaturation. The disclosure includes named free bases and acid-addition salts "
            "and describes preparation by cyclisation and, where applicable, aromatisation.",
            threshold, "The sample mapped provisionally to Compound 14 also had a reported "
            "IC₅₀ below 500 nM in the same laboratory extract. The publication reports "
            "MDM2 degradation and cell-viability observations, together with a separate "
            "preclinical xenograft observation for an unnamed member of formula (I).",
        ]),
        "detailed_description": "\n".join([
            "## DETAILED DESCRIPTION", "### DEFINITIONS", *DEFINITIONS, "### FORMULA (I)",
            "The atom labels and bond designations in Formula (I) apply throughout this "
            "description and the claims.",
            "![Formula (I). The labelled positions and bonds follow EP 4461368 A1.](formula-i.png)",
            f"In formula (I), {SCOPE}.",
            f"In the aldehyde-derived ring system, {_RING_VARIABLES}.",
            f"For the bond assignments, {_BONDS}.",
            "The published Claim 1 repeats the double-bond condition for the two mutually "
            "exclusive R₂ states. This draft follows the valence of the depicted nitrogen "
            "and the paired alternatives in published Claim 4 and paragraph [0050]. "
            "Accordingly, R₂ is absent with double bond b and is hydrogen with single bond b.",
            "In certain embodiments, R₁ is a C₁–C₄ alkoxy group, including methoxy. R₃ can be "
            "hydrogen or fluorine. Formula (Ia) has a reduced central ring, while formula (Ib) "
            "has an aromatic central ring. An outer tetrahydronaphthyl substituent does not "
            "require reduction of the central ring.",
            "### NAMED COMPOUNDS",
            "The compound identifiers follow paragraph [0057] and Table I of EP 4461368 A1. "
            "The laboratory code ending D4 maps to the named Compound 14. Compound 4 in the "
            "numbered list is the hydrochloride of Compound 1.",
            *(f"Compound {number}. {name}." for number, name in names.items()),
            "### PREPARATION ROUTES",
            *PROCESS_DESCRIPTION[:1],
            "![Scheme 1. Published precursor preparation, cyclisation and aromatisation.](scheme-1.png)",
            *PROCESS_DESCRIPTION[1:4],
            "![Scheme 2. Published alternative routes to the aromatic compounds.](scheme-2.png)",
            *PROCESS_DESCRIPTION[4:],
            "### COMPOSITIONS AND THERAPEUTIC EMBODIMENTS", *CLINICAL_CONTEXT,
        ]),
        "examples": "\n".join(examples),
        "claims": "## CLAIMS\n\n" + "\n\n".join(claims(names)),
        "abstract": "## ABSTRACT\nA class of pyrrolodipyridine derivatives, reduced analogues and "
                    "pharmaceutically acceptable salts is described. Structural variation includes "
                    "the R₁ substituent, atom identities in the fused ring system and designated "
                    "bond orders. Preparation routes comprise Pictet–Spengler cyclisation or "
                    "alternative aromatic assembly. Representative compounds, analytical data, "
                    "cell-based MDM2 assays and an IB111 xenograft observation are presented. "
                    "Pharmaceutical compositions and proposed uses in cancers exhibiting "
                    "chromatin recruitment of MDM2 are described.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chemist", type=Path, required=True)
    parser.add_argument("--biologist", type=Path, required=True)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=Path("input/ep4461368_reference.json"))
    parser.add_argument("--style", type=Path, default=Path("output/style_guide.md"))
    parser.add_argument("--output", type=Path, default=Path("output/ep4461368_draft.docx"))
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    sections = build(args.chemist, args.biologist, args.context, args.style, reference)
    with TemporaryDirectory() as directory:
        figures = {}
        for name, encoded in reference["figures"].items():
            path = Path(directory) / Path(name).name
            path.write_bytes(base64.b64decode(encoded, validate=True))
            figures[name] = path
        export_docx(sections, None, args.output, title=_TITLE,
                    number_prose_only=True, figures=figures, review_label="DRAFT FOR REVIEW",
                    font_name="Times New Roman", paragraph_gap=3, line_height_pt=18,
                    table_on_new_page=True)
    print(args.output)


if __name__ == "__main__":
    main()
