import unittest

from src.generation.patent_generator import generate_sections


class PatentGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.unified = {
            "compounds": [
                {"patent_number": f"Compound {i}", "smiles": smiles, "internal_codes": [f"SECRET-{i}"],
                 "activities": activities}
                for i, smiles, activities in [
                    (1, "Cc1ccccc1", [{"assay": "Primary assay", "unit": "nM", "value": 2.5}]),
                    (2, "Fc1ccccc1", [{"assay": "Primary assay", "unit": "nM", "value": 5.7}]),
                    (3, "Clc1ccccc1", [{"assay": "Primary assay", "unit": "nM", "value": 1, "operator": "<"}]),
                    (4, "Oc1ccccc1", []),
                ]
            ],
            "assays": [{"name": "Primary assay", "unit": "nM"}],
        }
        self.markush = {
            "core_svg_path": "output/markush_core.svg",
            "compounds": [{"patent_number": row["patent_number"], "smiles": row["smiles"]}
                          for row in self.unified["compounds"]],
            "variants": [{
                "scope_level": level,
                "covered_compounds": ["Compound 1"],
                "r_groups": {"R1": {
                    "options": [{"kind": "exact", "fragments": [fragment]} for fragment in options]
                }},
            } for level, options in [
                ("Narrow", ["C[*:1]", "F[*:1]"]),
                ("Medium", ["C[*:1]", "F[*:1]", "CC[*:1]"]),
            ]],
        }

    def test_templates_preserve_values_and_hide_aliases(self):
        result = generate_sections(self.unified, self.markush)
        self.assertIn("ranging from 2.5 to 5.7 nM", result["summary"])
        self.assertNotIn("<1", result["summary"])
        self.assertIn("Primary assay: <1 nM", result["examples"])
        self.assertIn("Compound 4 | N/A | Oc1ccccc1 | N/A | Primary assay: N/A", result["examples"])
        self.assertNotIn("SECRET-", "\n".join(result.values()))
        self.assertNotIn("4. Use", result["claims"])

    def test_swiss_claim_requires_explicit_indication(self):
        self.unified["therapeutic_indication"] = "a specified indication"
        result = generate_sections(self.unified, self.markush)
        self.assertIn("4. Use of a compound of formula (I), or a pharmaceutically acceptable salt "
                      "thereof, for the manufacture of a medicament "
                      "for the treatment of a specified indication.", result["claims"])

    def test_rejects_mismatched_markush_structures(self):
        self.markush["compounds"][0]["smiles"] = "CCO"
        with self.assertRaisesRegex(ValueError, "same numbered structures"):
            generate_sections(self.unified, self.markush)
