"""Attachment-aware representation of the parts outside a core embedding."""
from collections import defaultdict
from dataclasses import dataclass

from rdkit import Chem

Anchors = tuple[int, ...]
Groups = dict[Anchors, tuple[str, ...]]
MAX_EMBEDDINGS = 4096


@dataclass
class Decomposition:
    match: tuple[int, ...]
    groups: Groups
    core_state: tuple[str, ...]

    def signature(self, keys: list[Anchors]) -> tuple[tuple[str, ...], ...]:
        return tuple(self.groups.get(key, ()) for key in keys)


def decompose(mol: Chem.Mol, core: Chem.Mol) -> list[Decomposition]:
    matches = mol.GetSubstructMatches(core, uniquify=False, maxMatches=MAX_EMBEDDINGS + 1)
    if len(matches) > MAX_EMBEDDINGS:
        raise ValueError("Too many core embeddings to resolve attachment positions reliably.")
    return [_decompose_match(mol, core, match) for match in matches]


def _decompose_match(mol: Chem.Mol, core: Chem.Mol, match: tuple[int, ...]) -> Decomposition:
    positions = {index: position for position, index in enumerate(match, 1)}
    core_bonds = {
        frozenset((bond.GetBeginAtomIdx() + 1, bond.GetEndAtomIdx() + 1)) for bond in core.GetBonds()
    }
    groups: dict[Anchors, list[str]] = defaultdict(list)
    cuts = []
    labels = []
    for bond in mol.GetBonds():
        first = positions.get(bond.GetBeginAtomIdx())
        second = positions.get(bond.GetEndAtomIdx())
        if (first is None) != (second is None):
            cuts.append(bond.GetIdx())
            labels.append((first or 0, second or 0))
        elif first is not None and second is not None and frozenset((first, second)) not in core_bonds:
            groups[tuple(sorted((first, second)))].append(f"bond:{bond.GetBondType()}")

    atom_mapping: list[tuple[int, ...]] = []
    fragmented = Chem.FragmentOnBonds(mol, cuts, dummyLabels=labels) if cuts else mol
    for fragment, indices in zip(
        Chem.GetMolFrags(fragmented, asMols=True, sanitizeFrags=False, fragsMolAtomMapping=atom_mapping),
        atom_mapping,
    ):
        if any(index in positions for index in indices):
            continue
        anchors = []
        for atom in fragment.GetAtoms():
            if atom.GetAtomicNum() == 0 and atom.GetIdx() < len(indices):
                if indices[atom.GetIdx()] >= mol.GetNumAtoms():
                    anchor = atom.GetIsotope()
                    anchors.append(anchor)
                    atom.SetIsotope(0)
                    atom.SetAtomMapNum(anchor)
        # Disconnected components have no attachment atom. Keep them as exact options.
        groups[tuple(sorted(anchors))].append(Chem.MolToSmiles(fragment, isomericSmiles=True))

    atom_state = []
    for index in match:
        atom = mol.GetAtomWithIdx(index)
        cip = atom.GetProp("_CIPCode") if atom.HasProp("_CIPCode") else ""
        chiral = str(atom.GetChiralTag()) if not cip else cip
        atom_state.append(f"{atom.GetFormalCharge()}:{atom.GetIsotope()}:{chiral}")
    bond_state = []
    for bond in core.GetBonds():
        target = mol.GetBondBetweenAtoms(match[bond.GetBeginAtomIdx()], match[bond.GetEndAtomIdx()])
        bond_state.append(f"{target.GetBondType()}:{target.GetStereo()}")
    return Decomposition(match, {key: tuple(sorted(values)) for key, values in groups.items()},
                         tuple(atom_state + bond_state))
