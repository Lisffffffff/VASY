"""Render English patent sections from numbered source facts and Markush options."""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, PositiveFloat


class Assay(BaseModel):
    name: str = Field(min_length=1)
    unit: str = Field(min_length=1)


class Activity(BaseModel):
    assay: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    value: float = Field(ge=0, allow_inf_nan=False)
    operator: Literal["=", "<", "<=", "≤", ">", ">=", "≥"] = "="


class Compound(BaseModel):
    patent_number: str = Field(pattern=r"^Compound [1-9][0-9]*$")
    smiles: str | None = None
    mol_weight: PositiveFloat | None = Field(default=None, allow_inf_nan=False)
    activities: list[Activity] = Field(default_factory=list)


class UnifiedData(BaseModel):
    compounds: list[Compound] = Field(min_length=1)
    assays: list[Assay] = Field(default_factory=list)
    core_description: str | None = None
    therapeutic_indication: str | None = None


def _number(value: float) -> str:
    text = str(value)
    return text[:-2] if text.endswith(".0") else text


def _activity_values(compounds: list[Compound], *, assay_name: str | None = None) -> list[str]:
    measurements = defaultdict(list)
    for compound in compounds:
        for item in compound.activities:
            if item.operator == "=" and (assay_name is None or item.assay == assay_name):
                measurements[item.assay, item.unit].append(item.value)
    lines = []
    for (assay, unit), values in measurements.items():
        lower, upper = min(values), max(values)
        if lower != upper:
            assay_label = assay if assay.lower().endswith(" assay") else f"{assay} assay"
            lines.append(
                f"In the {assay_label}, compounds exhibited IC50 values ranging from "
                f"{_number(lower)} to {_number(upper)} {unit}."
            )
    return lines


def _markdown_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _examples(compounds: list[Compound], assays: list[Assay]) -> str:
    labels = {
        "USP1/UAF1 enzymatic assay": "USP1/UAF1",
        "MDA-MB-436 cell viability assay": "MDA-MB-436",
    }
    rows = [
        "## EXAMPLES", "",
        "Table 1. Compound structures, molecular weights, and measured IC50 values.",
    ]
    assay_names = list(dict.fromkeys(assay.name for assay in assays))
    if set(labels) <= set(assay_names):
        rows.append("USP1/UAF1 denotes the enzymatic assay. MDA-MB-436 denotes the cell viability assay.")
    rows.extend([
        "",
        "| Patent Number | Internal Code | SMILES | Mol. Weight | Biological Activity (IC50) |",
        "| --- | --- | --- | --- | --- |",
    ])
    for compound in compounds:
        observations = defaultdict(list)
        for item in compound.activities:
            operator = "" if item.operator == "=" else item.operator
            observations[item.assay].append(f"{operator}{_number(item.value)} {item.unit}")
        activity = [
            f"{labels.get(assay, assay)}: {'; '.join(observations[assay]) or 'N/A'}"
            for assay in dict.fromkeys([*assay_names, *observations])
        ]
        # Preserve the requested table layout without disclosing laboratory aliases.
        weight = f"{compound.mol_weight:.2f}" if compound.mol_weight is not None else "N/A"
        cells = [compound.patent_number, "N/A", compound.smiles or "N/A", weight,
                 "; ".join(activity) or "N/A"]
        rows.append("| " + " | ".join(map(_markdown_cell, cells)) + " |")
    return "\n".join(rows)


def _groups(variant: dict) -> dict[str, list[str]]:
    groups = {}
    for position, info in variant["r_groups"].items():
        if not position.startswith("R") or not position[1:].isascii() or not position[1:].isdigit():
            raise ValueError(f"Invalid R-group label: {position!r}")
        options = []
        for option in info["options"]:
            if option["kind"] != "exact":
                raise ValueError("Narrow and Medium must define exact fragment options.")
            fragments = option["fragments"]
            options.append("hydrogen" if not fragments else " together with ".join(fragments))
        groups[position] = list(dict.fromkeys(options))
        if not groups[position]:
            raise ValueError(f"Missing substituent options for {position}.")
    return groups


def _define_groups(groups: dict[str, list[str]]) -> str:
    return ";\n".join(f"{position} is selected from {'; '.join(options)}"
                      for position, options in groups.items())


def generate_sections(unified: dict, markush: dict) -> dict[str, str]:
    data = UnifiedData.model_validate(unified)
    by_number = {item.patent_number: item for item in data.compounds}
    expected = [f"Compound {index}" for index in range(1, len(data.compounds) + 1)]
    if set(by_number) != set(expected) or len(by_number) != len(data.compounds):
        raise ValueError("Compound numbering must be unique and consecutive, starting with Compound 1.")
    compounds = [by_number[number] for number in expected]
    markush_compounds = {item["patent_number"]: item.get("smiles") for item in markush["compounds"]}
    if markush_compounds != {item.patent_number: item.smiles for item in compounds}:
        raise ValueError("The unified data and Markush report must describe the same numbered structures.")
    variants = {item["scope_level"]: item for item in markush["variants"]}
    narrow = _groups(variants["Narrow"])
    medium = _groups(variants["Medium"])
    if not medium or set(narrow) != set(medium):
        raise ValueError("The Narrow and Medium variants must define the same R-group positions.")
    for label in medium:
        if not set(narrow[label]) <= set(medium[label]):
            raise ValueError(f"Narrow options for {label} must be a subset of Medium.")
    if "Compound 1" not in variants["Medium"]["covered_compounds"]:
        raise ValueError("Claim 3 requires Compound 1 to be covered by the Medium formula.")
    if not compounds[0].smiles:
        raise ValueError("Claim 3 requires a recorded structure for Compound 1.")

    scaffold = data.core_description or "the common chemical scaffold depicted in Formula (I)"
    if scaffold.endswith("."):
        scaffold = scaffold[:-1]
    figure = Path(markush["core_svg_path"]).name
    summary = "\n".join([
        "## SUMMARY", "",
        "The present disclosure relates to compounds of formula (I).",
        f"The compounds share {scaffold}.",
        *_activity_values(compounds),
    ])
    description = "\n".join([
        "## DETAILED DESCRIPTION", "",
        f"Formula (I) comprises {scaffold}.",
        f"![Formula (I). Common scaffold and variable positions.]({figure})",
        "The numbered wildcard atom in each fragment SMILES denotes its point of attachment to the scaffold.",
        _define_groups(medium) + ".",
        "In certain embodiments, the substituents correspond to those of the compounds listed in Table 1.",
    ])
    first = compounds[0]
    claims = [
        "## CLAIMS", "",
        "1. A compound of formula (I), or a pharmaceutically acceptable salt thereof, wherein",
        _define_groups(medium) + ".",
        "",
        "2. The compound of claim 1, wherein",
        _define_groups(narrow) + ".",
        "",
        f"3. The compound of claim 1, which is Compound 1, having the structure represented by the SMILES {first.smiles}.",
    ]
    # An assay or disease model does not itself specify a therapeutic indication.
    indication = (data.therapeutic_indication or "").strip().rstrip(".")
    if indication:
        if "\n" in indication or "\r" in indication:
            raise ValueError("The therapeutic indication must be a single line.")
        claims.extend(["", "4. Use of a compound of formula (I), or a pharmaceutically acceptable salt "
                           "thereof, for the manufacture of a medicament "
                           f"for the treatment of {indication}."])
    return {
        "summary": summary, "detailed_description": description,
        "examples": _examples(compounds, data.assays), "claims": "\n".join(claims),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unified", type=Path, default=Path("output/unified_data.json"))
    parser.add_argument("--markush", type=Path, default=Path("output/markush_variants.json"))
    parser.add_argument("--output", type=Path, default=Path("output/draft_sections.json"))
    args = parser.parse_args()
    unified = json.loads(args.unified.read_text(encoding="utf-8"))
    markush = json.loads(args.markush.read_text(encoding="utf-8"))
    sections = generate_sections(unified, markush)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(sections, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not (unified.get("therapeutic_indication") or "").strip():
        print("Claim 4 omitted: therapeutic_indication is absent from unified data.", file=sys.stderr)
    print(args.output)


if __name__ == "__main__":
    main()
