"""Validate and draw the reviewed single-site USP1 structural formula."""
from pathlib import Path

from rdkit import Chem
from rdkit.Chem.Draw import rdMolDraw2D

_CORE = "COc1ncnc(C2CC2)c1[*:1]"


def reviewed_fragments(unified: dict, markush: dict, review: dict) -> dict[str, Chem.Mol]:
    compounds = unified["compounds"]
    expected = {compound["patent_number"]: compound["smiles"] for compound in compounds}
    if {name: item["smiles"] for name, item in review["compounds"].items()} != expected:
        raise ValueError("The reviewed evidence must match the exact numbered input structures.")
    narrow = next(variant for variant in markush["variants"] if variant["scope_level"] == "Narrow")
    if set(narrow["r_groups"]) != {"R1"} or narrow["r_groups"]["R1"]["attachments"] != [1]:
        raise ValueError("The reviewed USP1 formula requires one mapped attachment, R1.")
    core = Chem.MolFromSmiles(_CORE)
    fragments = {}
    for name, smiles in expected.items():
        options = narrow["observed_combinations"][name]
        if set(options) != {"R1"} or len(options["R1"]) != 1:
            raise ValueError(f"{name} requires exactly one recorded R1 fragment.")
        fragment = Chem.MolFromSmiles(options["R1"][0])
        if fragment is None:
            raise ValueError(f"Cannot read the observed R1 fragment for {name}.")
        dummies = [atom for atom in fragment.GetAtoms() if atom.GetAtomicNum() == 0]
        if len(dummies) != 1 or dummies[0].GetAtomMapNum() != 1:
            raise ValueError(f"Invalid R1 attachment for {name}.")
        rebuilt = Chem.molzip(core, fragment)
        original = Chem.MolFromSmiles(smiles)
        if original is None or Chem.MolToSmiles(rebuilt) != Chem.MolToSmiles(original):
            raise ValueError(f"Formula (I) and the R1 fragment do not reconstruct {name}.")
        fragments[name] = fragment
    return fragments


def r_label(name: str) -> str:
    return f"R1-{int(name.split()[1]):02d}"


def _draw(molecules: list[Chem.Mol], labels: list[str], path: Path, columns: int,
          cell_width: int, cell_height: int, attachment_label: str) -> None:
    rows = (len(molecules) + columns - 1) // columns
    drawer = rdMolDraw2D.MolDraw2DCairo(columns * cell_width, rows * cell_height,
                                      cell_width, cell_height)
    options = drawer.drawOptions()
    options.useBWAtomPalette()
    options.bondLineWidth = 2.4
    options.legendFontSize = 26
    options.minFontSize = 18
    options.maxFontSize = 30
    options.padding = 0.08
    drawings = [Chem.Mol(molecule) for molecule in molecules]
    for molecule in drawings:
        for atom in molecule.GetAtoms():
            if atom.GetAtomicNum() == 0:
                atom.SetAtomMapNum(0)
                atom.SetProp("atomLabel", attachment_label)
    drawer.DrawMolecules(drawings, legends=labels)
    drawer.FinishDrawing()
    path.write_bytes(drawer.GetDrawingText())


def render_figures(fragments: dict[str, Chem.Mol], claimed: list[str], reference: list[str],
                   directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    figures = {
        "formula-i.png": directory / "formula-i.png",
        "reviewed-r1.png": directory / "reviewed-r1.png",
    }
    _draw([Chem.MolFromSmiles(_CORE)], [""], figures["formula-i.png"], 1, 560, 350, "R1")
    _draw([fragments[name] for name in claimed], [r_label(name) for name in claimed],
          figures["reviewed-r1.png"], 3, 460, 225, "*")
    if reference:
        figures["reference-r1.png"] = directory / "reference-r1.png"
        _draw([fragments[name] for name in reference], [r_label(name) for name in reference],
              figures["reference-r1.png"], len(reference), 460, 245, "*")
    return figures
