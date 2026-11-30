"""Create deterministic parser fixtures; the measurements and target labels are synthetic."""
import argparse
import csv
from decimal import Decimal
from pathlib import Path

from rdkit import Chem

COLUMNS = (
    "patent_id", "target_class", "core_scaffold", "mock_internal_code_1",
    "mock_internal_code_2", "mock_smiles", "mock_ic50_value",
)

# The target labels are test metadata; the structures are generic decorated scaffolds.
SCAFFOLDS = (
    ("Kinase Inhibitor", "aminopyrimidine", "Nc1ncc([*:1])cn1"),
    ("Kinase Inhibitor", "quinazoline", "c1ccc2nc([*:1])ncc2c1"),
    ("Protease Inhibitor", "pyrrolidine", "O=C(N)C1CC([*:1])CN1"),
    ("GPCR Ligand", "imidazo[1,2-a]pyridine", "c1ccc2ncc([*:1])n2c1"),
    ("Bromodomain Inhibitor", "benzotriazole", "c1cc([*:1])c2[nH]nnc2c1"),
    ("Transporter Inhibitor", "morpholine", "O1CC([*:1])NCC1"),
    ("Ion Channel Modulator", "pyridazinone", "O=c1[nH]ncc([*:1])c1"),
    ("USP1 Inhibitor", "methoxypyrimidine", "COc1ncc([*:1])cn1"),
    ("Phosphodiesterase Inhibitor", "pyrazole", "Cc1n[nH]c([*:1])c1"),
    ("Nuclear Receptor Ligand", "benzothiophene", "c1cc([*:1])c2sccc2c1"),
    ("Kinase Inhibitor", "azaindole", "c1nc([*:1])cc2[nH]ccc12"),
    ("Epigenetic Enzyme Inhibitor", "isoindolinone", "O=C1NCc2cc([*:1])ccc21"),
    ("Protein Interaction Inhibitor", "oxindole", "O=C1Nc2ccc([*:1])cc2C1"),
    ("Metabolic Enzyme Inhibitor", "benzoxazole", "c1cc([*:1])c2ocnc2c1"),
    ("GPCR Ligand", "piperidine", "CN1CCC([*:1])CC1"),
)
SUBSTITUENTS = (
    "[*:1]C", "[*:1]CC", "[*:1]F", "[*:1]Cl", "[*:1]C1CC1",
    "[*:1]OC", "[*:1]C#N", "[*:1]C(F)(F)F", "[*:1]N1CCOCC1", "[*:1]CO",
)


def make_structure(core: Chem.Mol, substituent: Chem.Mol) -> str:
    compound = Chem.molzip(core, substituent)
    Chem.SanitizeMol(compound)
    if any(atom.GetAtomicNum() == 0 for atom in compound.GetAtoms()):
        raise ValueError("A fixture has an unresolved attachment point.")
    return Chem.MolToSmiles(compound, canonical=True, isomericSmiles=True)


def code_pair(index: int, series_index: int) -> tuple[str, str]:
    prefix = chr(ord("A") + series_index)
    number = index + 12
    patterns = (
        (f"{prefix}-{number}", f"{prefix}{number}"),
        (f"sample {number}", f"Batch_{number}"),
        (f"{prefix} {number:04d}", f"{prefix}-{number}"),
        (f"{prefix.lower()}-{number}", f" {prefix}{number} "),
        (f"Batch_{number}", f"BATCH-{number}"),
        (f"{prefix}/{number}", f"{prefix}-{number}"),
        (f"{prefix}–{number}", f"{prefix}-{number}"),
        # Reused labels exercise ambiguous matches across unrelated records.
        ("sample 12", f"{prefix}-QC-{number}"),
        (f"Compound {number}", f"CMPD_{number}"),
        (f"S-{number:04d}", f"sample {number}"),
    )
    return patterns[index % len(patterns)]


def format_ic50(value_nm: Decimal, index: int) -> str:
    value_um = value_nm / 1000
    patterns = (
        f"{value_nm:f}",
        f"{value_nm:f} nM",
        f"{value_um:f} µM",
        f"{value_nm:f}".replace(".", ",") + " nM",
        f"{value_nm:.2E} nM",
        f"<{value_nm:f} nM",
        f">={value_um:f} μM",
        f"{value_um:f}".replace(".", ",") + " uM",
        f"≤{value_nm:f}",
        f" {value_nm:f} ",
    )
    return patterns[index % len(patterns)]


def build_rows() -> list[tuple[str, ...]]:
    cores = [Chem.MolFromSmiles(item[2]) for item in SCAFFOLDS]
    fragments = [Chem.MolFromSmiles(smiles) for smiles in SUBSTITUENTS]
    if any(molecule is None for molecule in [*cores, *fragments]):
        raise ValueError("An input scaffold or substituent is invalid.")
    rows = []
    total = len(cores) * len(fragments)
    for variant, fragment in enumerate(fragments):
        for series_index, (series, core) in enumerate(zip(SCAFFOLDS, cores)):
            index = variant * len(cores) + series_index
            target, label, _ = series
            first, second = code_pair(index, series_index)
            # Cover the full requested range with deterministic intermediate values.
            value = Decimal(1) if index == 0 else (
                Decimal(10000) if index == total - 1 else Decimal(10 + (7919 * index) % 99990) / 10
            )
            rows.append((
                f"SYNTH-STRESS-{index + 1:04d}", target, label, first, second,
                make_structure(core, fragment), format_ic50(value, index),
            ))
    if len(rows) != 150 or len({row[5] for row in rows}) != len(rows):
        raise ValueError("Expected 150 distinct, valid molecular structures.")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output/stress_test_dataset_1"))
    args = parser.parse_args()
    rows = build_rows()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    print(f"{len(rows)} synthetic parser fixtures written to {args.output}")


if __name__ == "__main__":
    main()
