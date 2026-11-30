import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from docx import Document
from rdkit import Chem

from src.export.docx_generator import export_docx
from src.generation.final_export import evidence_groups, final_sections
from src.generation.reviewed_structures import render_figures, reviewed_fragments


class ReviewedPatentTests(unittest.TestCase):
    def setUp(self):
        self.unified = {
            "therapeutic_indication": "cancer",
            "compounds": [],
            "assays": [
                {"name": "USP1/UAF1 enzymatic assay", "unit": "nM"},
                {"name": "MDA-MB-436 cell viability assay", "unit": "nM"},
            ],
        }
        self.review = {
            "compounds": {},
            "assay_protocols": {assay["name"]: ["Recorded procedure."] for assay in self.unified["assays"]},
        }
        combinations = {}
        for index, (atom, value) in enumerate((("F", 20), ("Cl", 176), ("Br", 1), ("I", 600)), 1):
            name = f"Compound {index}"
            structure = Chem.MolToSmiles(Chem.MolFromSmiles(f"COc1ncnc(C2CC2)c1{atom}"))
            self.unified["compounds"].append({
                "patent_number": name, "smiles": structure,
                "activities": [{"assay": "USP1/UAF1 enzymatic assay", "unit": "nM", "value": value}],
            })
            self.review["compounds"][name] = {
                "smiles": structure, "visual_structure_review": "mismatch" if index == 3 else "corresponds",
            }
            if index <= 2:
                self.review["compounds"][name]["synthesis_paragraphs"] = ["Recorded synthesis."]
                self.review["compounds"][name]["r1_name"] = {"F": "fluoro", "Cl": "chloro"}[atom]
            combinations[name] = {"R1": [f"{atom}[*:1]"]}
        self.markush = {"variants": [{
            "scope_level": "Narrow", "r_groups": {"R1": {"attachments": [1]}},
            "observed_combinations": combinations,
        }]}

    def test_held_identity_is_excluded_from_claims_and_activity_ranges(self):
        prepared, reference = evidence_groups(self.unified, self.review)
        self.assertEqual(prepared, ["Compound 1", "Compound 2"])
        self.assertEqual(reference, ["Compound 4"])
        sections = final_sections(self.unified, self.review, prepared, reference)
        self.assertIn("Compound 1 exhibited potent inhibition (IC50 < 100 nM)", sections["summary"])
        self.assertIn("ranging from 176 to 600 nM", sections["summary"])
        self.assertIn("Compound 3 | On hold | On hold | On hold | On hold", sections["examples"])
        self.assertNotIn("Synthesis of Compound 3", sections["examples"])
        self.assertNotIn("4. Use", sections["claims"])
        self.assertIn("group consisting of (a) fluoro, and (b) chloro", sections["claims"])
        self.assertNotIn("depicted below", sections["claims"])
        self.assertIn("MDA-MB-436 cell viability assay", sections["examples"])

    def test_limits_usp1_draft_to_twelve_and_notes_compound_ten_omission(self):
        for index in range(5, 16):
            name = f"Compound {index}"
            compound = deepcopy(self.unified["compounds"][3])
            compound["patent_number"] = name
            self.unified["compounds"].append(compound)
            self.review["compounds"][name] = deepcopy(self.review["compounds"]["Compound 4"])
        self.review["compounds"]["Compound 10"]["visual_structure_review"] = "mismatch"
        prepared, reference = evidence_groups(self.unified, self.review)
        sections = final_sections(self.unified, self.review, prepared, reference)
        examples = sections["examples"]
        self.assertTrue(examples.startswith("## EXAMPLES\n[Note: Synthesis of Compound 10 is omitted"))
        rows = [line for line in examples.splitlines() if line.startswith("| Compound ") and not line.startswith("| Compound |")]
        self.assertEqual(len(rows), 12)
        self.assertIn("Compound 10 | On hold", examples)
        self.assertIn("Compound 12 |", examples)
        self.assertNotIn("Compound 13 |", examples)

    def test_rejects_fragment_that_cannot_rebuild_its_numbered_structure(self):
        self.markush["variants"][0]["observed_combinations"]["Compound 1"]["R1"] = ["Cl[*:1]"]
        with self.assertRaisesRegex(ValueError, "do not reconstruct Compound 1"):
            reviewed_fragments(self.unified, self.markush, self.review)

    def test_docx_embeds_claim_formulae_and_uses_regular_paragraphs(self):
        prepared, reference = evidence_groups(self.unified, self.review)
        fragments = reviewed_fragments(self.unified, self.markush, self.review)
        sections = final_sections(self.unified, self.review, prepared, reference)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            figures = render_figures(fragments, prepared, reference, folder)
            output = folder / "draft.docx"
            export_docx(sections, None, output, figures=figures, review_draft=True)
            document = Document(output)
        claims = [p for p in document.paragraphs if ". The compound of claim" in p.text
                  or ". A compound of formula" in p.text]
        self.assertEqual(len(claims), 3)
        self.assertTrue(all(p._p.pPr is None or p._p.pPr.numPr is None for p in claims))
        self.assertEqual(len(document.inline_shapes), 4)
        self.assertEqual(document.tables[0].rows[3].cells[1].text, "On hold")
