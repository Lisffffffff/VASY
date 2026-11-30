"""Generate computational Markush candidates from numbered ingestion records."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from rdkit import Chem
from rdkit.Chem import Draw, rdFMCS

from ingestion import CompoundRecord

from .fragments import Anchors, Decomposition, decompose
from .scopes import option_matches, scope_options

__all__ = ["NumberedCompound", "number_compounds", "MarkushBuilder"]

_DESCRIPTIONS = {
    "Narrow": "Observed combinations of substituents and attachment modes.",
    "Medium": "Observed substituents and neighboring alkyl homologues or halogens.",
    "Broad": "Medium options and explicitly recognized classes of substituents.",
}


@dataclass(frozen=True)
class NumberedCompound:
    patent_number: str
    record: CompoundRecord


def number_compounds(records: Iterable[CompoundRecord]) -> list[NumberedCompound]:
    return [NumberedCompound(f"Compound {index}", record)
            for index, record in enumerate(records, 1)]


def _alignment_key(candidate: Decomposition, known: set[Anchors]) -> tuple:
    return (
        len(set(candidate.groups) - known),
        len(candidate.groups),
        tuple(sorted(candidate.groups.items())),
        candidate.core_state,
    )


def _draw_core(
    reference: Chem.Mol, core: Chem.Mol, match: tuple[int, ...], sites: list[Anchors], path: Path
) -> None:
    core_size = len(match)
    extras = sorted(set(range(reference.GetNumAtoms())) - set(match))
    ordered = Chem.RenumberAtoms(reference, [*match, *extras])
    drawing = Chem.RWMol(ordered)
    for index in range(ordered.GetNumAtoms() - 1, core_size - 1, -1):
        drawing.RemoveAtom(index)
    for bond in list(drawing.GetBonds()):
        first, second = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if core.GetBondBetweenAtoms(first, second) is None:
            drawing.RemoveBond(first, second)
    labels = {}
    for index, anchors in enumerate(sites, 1):
        if not anchors:
            continue
        # A bridge gets the same R label on each endpoint.
        for anchor in sorted(set(anchors)):
            dummy = drawing.AddAtom(Chem.Atom(0))
            drawing.AddBond(anchor - 1, dummy, Chem.BondType.SINGLE)
            labels[dummy] = f"R{index}"
    drawing.UpdatePropertyCache(strict=False)
    Chem.GetSymmSSSR(drawing)
    drawing.RemoveAllConformers()
    drawer_type = Draw.MolDraw2DCairo if path.suffix == ".png" else Draw.MolDraw2DSVG
    drawer = drawer_type(760, 560)
    drawer.drawOptions().useBWAtomPalette()
    for atom_index, label in labels.items():
        drawer.drawOptions().atomLabels[atom_index] = label
    prepared = Draw.rdMolDraw2D.PrepareMolForDrawing(drawing, kekulize=False, addChiralHs=False)
    drawer.DrawMolecule(prepared)
    drawer.FinishDrawing()
    if path.suffix == ".png":
        path.write_bytes(drawer.GetDrawingText())
    else:
        path.write_text(drawer.GetDrawingText(), encoding="utf-8")


class MarkushBuilder:
    def build(
        self,
        compounds: Iterable[NumberedCompound],
        *,
        active_numbers: Iterable[str] | None = None,
        output_dir: str | Path = "output",
        render_png: bool = False,
    ) -> dict:
        compounds = list(compounds)
        names = [compound.patent_number for compound in compounds]
        expected = {f"Compound {index}" for index in range(1, len(compounds) + 1)}
        if not compounds or set(names) != expected or len(set(names)) != len(names):
            raise ValueError("Provide unique consecutive patent numbers from Compound 1 through Compound N.")
        compounds.sort(key=lambda compound: int(compound.patent_number.split()[1]))
        selected = set(names) if active_numbers is None else set(active_numbers)
        if not selected or not selected <= expected:
            raise ValueError("Select at least one active compound by its patent number.")
        molecules = {item.patent_number: item.record.mol_object for item in compounds}
        active = [molecule for name, molecule in molecules.items() if name in selected]
        # RDKit requires at least two inputs. A replicated singleton has itself as its core.
        if len(active) == 1:
            active = active * 2
        parameters = rdFMCS.MCSParameters()
        parameters.AtomTyper = rdFMCS.AtomCompare.CompareElements
        parameters.BondTyper = rdFMCS.BondCompare.CompareOrder
        parameters.Timeout = 30
        parameters.AtomCompareParameters.CompleteRingsOnly = True
        parameters.BondCompareParameters.CompleteRingsOnly = True
        result = rdFMCS.FindMCS(active, parameters)
        if result.canceled:
            raise TimeoutError("MCS search reached the 30 second limit.")
        if not result.numAtoms:
            raise ValueError("The active compounds have no common core.")
        core = result.queryMol

        decompositions = {name: decompose(molecule, core) for name, molecule in molecules.items()}
        missing = [name for name, options in decompositions.items() if not options]
        if missing:
            raise ValueError("The active core cannot cover the full family: " + ", ".join(missing))

        aligned = {}
        known: set[Anchors] = set()
        for name, options in decompositions.items():
            chosen = min(options, key=lambda option: _alignment_key(option, known))
            aligned[name] = chosen
            known.update(chosen.groups)

        sites = sorted(known)
        observed = {name: item.signature(sites) for name, item in aligned.items()}
        observed_states = {item.core_state for item in aligned.values()}
        observed_pairs = {(item.core_state, observed[name]) for name, item in aligned.items()}
        variants = []
        for level, description in _DESCRIPTIONS.items():
            rules = [scope_options({combo[index] for combo in observed.values()}, level)
                     for index in range(len(sites))]
            covered = []
            for name, options in decompositions.items():
                for option in options:
                    signature = option.signature(sites)
                    if set(option.groups) - known or option.core_state not in observed_states:
                        continue
                    if level == "Narrow":
                        accepted = (option.core_state, signature) in observed_pairs
                    else:
                        accepted = all(option_matches(value, permitted)
                                       for value, permitted in zip(signature, rules))
                    if accepted:
                        covered.append(name)
                        break
            variant = {
                "scope_level": level, "description": description,
                "r_groups": {
                    f"R{index}": {"attachments": list(site), "options": permitted}
                    for index, (site, permitted) in enumerate(zip(sites, rules), 1)
                },
                "coverage": 100.0 * len(covered) / len(compounds),
                "covered_compounds": covered,
            }
            if level == "Narrow":
                variant["observed_combinations"] = {
                    name: {f"R{index}": list(value) for index, value in enumerate(combo, 1)}
                    for name, combo in observed.items()
                }
                variant["observed_core_states"] = {
                    name: list(option.core_state) for name, option in aligned.items()
                }
            variants.append(variant)
        if variants[0]["coverage"] != 100.0:
            raise RuntimeError("Narrow must cover all original compounds.")

        folder = Path(output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        svg = folder / "markush_core.svg"
        reference_name = next(iter(aligned))
        _draw_core(molecules[reference_name], core, aligned[reference_name].match, sites, svg)
        report = {
            "core_smarts": result.smartsString,
            "core_atom_count": result.numAtoms,
            "core_bond_count": result.numBonds,
            "core_requires_complete_rings": True,
            "allowed_core_states": [list(state) for state in sorted(observed_states)],
            "core_svg_path": svg.as_posix(),
            "core_compounds": [name for name in molecules if name in selected],
            "compounds": [{"patent_number": name, "smiles": Chem.MolToSmiles(molecule)}
                          for name, molecule in molecules.items()],
            "variants": variants,
        }
        if render_png:
            png = folder / "markush_core.png"
            _draw_core(molecules[reference_name], core, aligned[reference_name].match, sites, png)
            report["core_png_path"] = png.as_posix()
        (folder / "markush_variants.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return report
