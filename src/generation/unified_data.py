"""Export the numbered source facts consumed by the patent section generator."""
import json
from pathlib import Path

from ingestion import IngestionResult
from ingestion.identifiers import normalize_code
from src.markush import NumberedCompound

# Match the assay names present in the pilot workbook.
PILOT_ASSAYS = {
    "usp1 ic₅₀, нм": ("USP1/UAF1 enzymatic assay", "nM"),
    "mda-mb-436 ic₅₀, нм": ("MDA-MB-436 cell viability assay", "nM"),
}


def write_unified_data(
    compounds: list[NumberedCompound],
    data: IngestionResult,
    assay_columns: dict[str, tuple[str, str]],
    output: str | Path,
    *,
    core_description: str | None = None,
    therapeutic_indication: str | None = None,
) -> None:
    aliases: dict[str, set[str]] = {}
    for compound in compounds:
        for code in compound.record.internal_codes:
            aliases.setdefault(normalize_code(code), set()).add(compound.patent_number)
    observations: dict[str, list[dict]] = {item.patent_number: [] for item in compounds}
    for row in data.table_records:
        if row in data.unmatched_tables:
            continue
        candidates = set().union(*(aliases.get(normalize_code(code), set())
                                   for code in row.internal_codes))
        if len(candidates) != 1:
            raise ValueError("A matched measurement must identify exactly one numbered compound.")
        values = observations[next(iter(candidates))]
        for column, value in row.numeric_results.items():
            if column in assay_columns:
                assay, unit = assay_columns[column]
                values.append({
                    "assay": assay, "unit": unit, "value": value,
                    "operator": row.operators.get(column, "="),
                })
    payload = {
        "compounds": [{
            "patent_number": item.patent_number,
            "internal_codes": item.record.internal_codes,
            "smiles": item.record.smiles,
            "mol_weight": item.record.mol_weight,
            "activities": observations[item.patent_number],
        } for item in compounds],
        "assays": [{"name": name, "unit": unit} for name, unit in dict.fromkeys(assay_columns.values())],
    }
    if core_description:
        payload["core_description"] = core_description
    if therapeutic_indication:
        payload["therapeutic_indication"] = therapeutic_indication
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
