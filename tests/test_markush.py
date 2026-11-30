import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from ingestion import CompoundRecord
from src.markush import MarkushBuilder, NumberedCompound, number_compounds
from src.markush.scopes import option_matches


def records(*smiles):
    result = []
    for value in smiles:
        molecule = Chem.MolFromSmiles(value)
        result.append(CompoundRecord(
            internal_codes=[], smiles=value, mol_object=molecule,
            mol_weight=rdMolDescriptors.CalcExactMolWt(molecule),
        ))
    return result


class MarkushTests(unittest.TestCase):
    def test_benzene_family_and_scope_expansion(self):
        compounds = number_compounds(records("Cc1ccccc1", "Fc1ccccc1", "Oc1ccccc1"))
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            result = MarkushBuilder().build(reversed(compounds), output_dir=folder)
            self.assertEqual(json.loads((folder / "markush_variants.json").read_text()), result)
            self.assertTrue(ElementTree.parse(result["core_svg_path"]).getroot().tag.endswith("svg"))
        self.assertEqual(result["core_atom_count"], 6)
        self.assertEqual(result["core_bond_count"], 6)
        self.assertEqual([item["patent_number"] for item in result["compounds"]],
                         ["Compound 1", "Compound 2", "Compound 3"])
        narrow, medium, broad = result["variants"]
        self.assertEqual([variant["coverage"] for variant in result["variants"]], [100.0] * 3)
        self.assertEqual([variant["scope_level"] for variant in result["variants"]],
                         ["Narrow", "Medium", "Broad"])
        site = narrow["r_groups"]["R1"]["attachments"][0]
        for analog in (f"CC[*:{site}]", f"Cl[*:{site}]"):
            self.assertFalse(option_matches((analog,), narrow["r_groups"]["R1"]["options"]))
            self.assertTrue(option_matches((analog,), medium["r_groups"]["R1"]["options"]))
        self.assertTrue(option_matches((f"CCCCCC[*:{site}]",), broad["r_groups"]["R1"]["options"]))
        self.assertFalse(option_matches((f"CCCCCCC[*:{site}]",), broad["r_groups"]["R1"]["options"]))

    def test_active_subset_and_scope_incompatible_family(self):
        molecules = number_compounds(records("Cc1ccccc1", "Fc1ccccc1", "Oc1ccccc1"))
        with tempfile.TemporaryDirectory() as directory:
            result = MarkushBuilder().build(molecules, active_numbers=["Compound 1", "Compound 2"],
                                            output_dir=directory)
            self.assertEqual(result["core_compounds"], ["Compound 1", "Compound 2"])
            self.assertEqual(result["variants"][0]["covered_compounds"],
                             ["Compound 1", "Compound 2", "Compound 3"])
            with self.assertRaisesRegex(ValueError, "cannot cover the full family"):
                MarkushBuilder().build(
                    number_compounds(records("Cc1ccccc1", "CCO")),
                    active_numbers=["Compound 1"], output_dir=directory,
                )
            with self.assertRaisesRegex(ValueError, "consecutive patent numbers"):
                MarkushBuilder().build([NumberedCompound("Compound 2", molecules[0].record)])

    def test_narrow_keeps_observed_combinations_and_positional_isomers(self):
        series = number_compounds(records("Cc1ccc(F)cc1", "Cc1cccc(F)c1", "Fc1ccccc1"))
        with tempfile.TemporaryDirectory() as directory:
            result = MarkushBuilder().build(series, output_dir=directory)
        narrow = result["variants"][0]
        options = narrow["observed_combinations"]
        self.assertNotEqual(options["Compound 1"], options["Compound 2"])
        self.assertEqual(narrow["coverage"], 100.0)
