"""Explicit expansion rules for singly attached substituents."""
from rdkit import Chem

_HALOGENS = (9, 17, 35, 53)
_CLASS_NAMES = {"alkyl": "C1-C6 alkyl", "halogen": "halogen", "aryl": "aryl"}


def _attachment(smiles: str):
    if smiles.startswith("bond:"):
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    dummies = [atom for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0]
    if len(dummies) != 1 or dummies[0].GetDegree() != 1:
        return None
    dummy = dummies[0]
    root = dummy.GetNeighbors()[0]
    if mol.GetBondBetweenAtoms(dummy.GetIdx(), root.GetIdx()).GetBondType() != Chem.BondType.SINGLE:
        return None
    return mol, root


def classify(smiles: str) -> str | None:
    attachment = _attachment(smiles)
    if attachment is None:
        return None
    mol, root = attachment
    atoms = [atom for atom in mol.GetAtoms() if atom.GetAtomicNum()]
    if any(atom.GetFormalCharge() or atom.GetIsotope() or atom.GetNumRadicalElectrons() for atom in atoms):
        return None
    if len(atoms) == 1 and root.GetAtomicNum() in _HALOGENS:
        return "halogen"
    if all(atom.GetAtomicNum() == 6 for atom in atoms):
        if len(atoms) <= 6 and all(atom.GetHybridization() == Chem.HybridizationType.SP3
                                   and not atom.IsInRing() for atom in atoms):
            return "alkyl"
        if root.GetIsAromatic() and all(atom.GetIsAromatic() for atom in atoms):
            return "aryl"
    return None


def _terminal_expansions(smiles: str, *, broad: bool) -> tuple[set[str], set[str]]:
    attachment = _attachment(smiles)
    if attachment is None:
        return set(), set()
    mol, _ = attachment
    alkyl, halogens = set(), set()
    for atom in mol.GetAtoms():
        if atom.GetDegree() != 1 or atom.GetFormalCharge() or atom.GetIsotope():
            continue
        index = atom.GetIdx()
        atomic_number = atom.GetAtomicNum()
        if atomic_number in _HALOGENS:
            position = _HALOGENS.index(atomic_number)
            candidates = _HALOGENS if broad else _HALOGENS[max(0, position - 1):position + 2]
            for replacement in candidates:
                if replacement != atomic_number:
                    copy = Chem.RWMol(mol)
                    copy.GetAtomWithIdx(index).SetAtomicNum(replacement)
                    halogens.add(Chem.MolToSmiles(copy, isomericSmiles=True))
        elif atomic_number == 6 and atom.GetTotalNumHs() == 3 and not atom.IsInRing():
            copy = Chem.RWMol(mol)
            previous = index
            # Extend a terminal methyl along a single linear chain.
            for _ in range(5 if broad else 1):
                new_atom = copy.AddAtom(Chem.Atom(6))
                copy.AddBond(previous, new_atom, Chem.BondType.SINGLE)
                Chem.SanitizeMol(copy)
                alkyl.add(Chem.MolToSmiles(copy, isomericSmiles=True))
                previous = new_atom
    return alkyl, halogens


def scope_options(observed: set[tuple[str, ...]], level: str) -> list[dict]:
    exact = set(observed)
    classes = set()
    terminal_classes = {"terminal_alkyl": set(), "terminal_halogen": set()}
    for option in observed:
        # Preserve links and multi-substituent occupancy as observed.
        if len(option) != 1:
            continue
        if level in {"Medium", "Broad"}:
            alkyl, halogens = _terminal_expansions(option[0], broad=False)
            exact.update((analog,) for analog in alkyl | halogens)
        if level == "Broad":
            category = classify(option[0])
            if category is not None:
                classes.add(category)
            elif category is None:
                alkyl, halogens = _terminal_expansions(option[0], broad=True)
                terminal_classes["terminal_alkyl"].update(alkyl)
                terminal_classes["terminal_halogen"].update(halogens)
    return (
        [{"kind": "exact", "fragments": list(option)} for option in sorted(exact)]
        + [{"kind": "class", "class_id": category, "label": _CLASS_NAMES[category]}
           for category in sorted(classes)]
        + [{"kind": "class", "class_id": category, "label": label, "members": sorted(members)}
           for (category, members), label in zip(terminal_classes.items(),
               ("C1-C6 linear alkyl at an observed terminal methyl site",
                "Halogen at an observed terminal halogen site"))
           if members]
    )


def option_matches(option: tuple[str, ...], rules: list[dict]) -> bool:
    for rule in rules:
        if rule["kind"] == "exact" and tuple(rule["fragments"]) == option:
            return True
        if rule["kind"] == "class" and len(option) == 1:
            members = rule.get("members")
            if members is not None:
                if option[0] in members:
                    return True
            elif classify(option[0]) == rule["class_id"]:
                return True
    return False
