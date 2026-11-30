import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from openpyxl import Workbook
from pydantic import ValidationError
from rdkit import Chem

from ingestion import CompoundRecord, SDFParser, TableParser, TextParser, ingest


class FixtureTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, filename, text):
        path = self.root / filename
        path.write_text(text, encoding="utf-8")
        return path

    def sdf(self, filename, smiles="C[C@H](O)F", name="", **properties):
        path = self.root / filename
        molecule = Chem.MolFromSmiles(smiles)
        molecule.SetProp("_Name", name)
        for key, value in properties.items():
            molecule.SetProp(key, value)
        with Chem.SDWriter(str(path)) as writer:
            writer.write(molecule)
        return path


class SDFTests(FixtureTest):
    def test_isomeric_structure_and_aliases(self):
        path = self.sdf("sample.sdf", name="A-12", BatchCode="B-7", assay="other")
        with self.assertLogs("ingestion.sdf", "INFO"):
            record, = SDFParser().parse(path)
        self.assertIn("@", record.smiles)
        self.assertAlmostEqual(record.mol_weight, 64.03244, places=4)
        self.assertIsInstance(record.mol_object, Chem.Mol)
        self.assertEqual(record.internal_codes, ["A-12", "B-7"])
        self.assertEqual(record.raw_properties["assay"], "other")
        self.assertNotIn("mol_object", record.model_dump())

    def test_missing_properties(self):
        record, = SDFParser().parse(self.sdf("empty.sdf"))
        self.assertEqual(record.raw_properties, {})
        self.assertEqual(record.internal_codes, [])

    def test_skips_bad_record_between_valid_records(self):
        valid = self.sdf("good.sdf").read_text()
        broken = "broken\n  RDKit\n\ninvalid counts line with padding\nM  END\n$$$$\n"
        path = self.write("mixed.sdf", valid + broken + valid)
        with self.assertLogs("ingestion.sdf", "WARNING"):
            records = SDFParser().parse(path)
        self.assertEqual([r.sources[0].position for r in records], [1, 3])

    def test_pydantic_rejects_invalid_smiles(self):
        for invalid in ("C(((((", ""):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                CompoundRecord(internal_codes=[], smiles=invalid, mol_weight=46,
                               mol_object=Chem.MolFromSmiles("CCO"))


class TableTests(FixtureTest):
    def test_five_csv_layouts(self):
        fixtures = [
            " ID , IC50 ,EC50\nA-12,10,11.5\n",
            "Compound ID;IC50;Yield %\nA-12;10;11,5\n",
            "SampleCode\tIC50\tPurity\nA-12\t10\t11.5\n",
            "№ соединения;IC50;Purity\nA-12;10;11,5%\n",
            "Name,IC50,Yield\nA-12,10,11.5\n",
        ]
        for index, fixture in enumerate(fixtures):
            with self.subTest(index=index):
                row, = TableParser().parse(self.write(f"format-{index}.csv", fixture))
                self.assertEqual(row.internal_codes, ["A-12"])
                self.assertEqual(list(row.numeric_results.values()), [10.0, 11.5])
                self.assertTrue(all(type(value) is float for value in row.numeric_results.values()))

    def test_duplicate_codes_and_limit_preserved(self):
        path = self.write("limits.csv", "id,IC50,IC50,note\n001,<2,4,ok\n001,8,,\n,10,,\n")
        with self.assertLogs("ingestion.tabular", "WARNING"):
            a, b = TableParser().parse(path)
        self.assertEqual(a.internal_codes, ["001"])
        self.assertEqual(a.internal_codes, b.internal_codes)
        self.assertEqual(a.numeric_results, {"ic50": 2.0, "ic50_2": 4.0})
        self.assertEqual(a.raw_values["ic50"], "<2")
        self.assertEqual(a.operators, {"ic50": "<"})
        self.assertEqual(b.numeric_results, {"ic50": 8.0})

    def test_excel_all_sheets_with_header_offset(self):
        book = Workbook()
        bio = book.active
        bio.title = "Bio"
        bio.append(["Report"])
        bio.append(["Compound No", "IC50"])
        bio.append([1, 0.01])
        chemistry = book.create_sheet("Chemistry")
        chemistry.append(["sample", "Yield"])
        chemistry.append(["1", 65])
        book.create_sheet("Notes").append(["Unstructured notes"])
        path = self.root / "workbook.xlsx"
        book.save(path)
        with self.assertLogs("ingestion.tabular", "WARNING"):
            a, b = TableParser().parse(path)
        self.assertEqual((a.source.sheet, a.source.position), ("Bio", 3))
        self.assertEqual((b.source.sheet, b.source.position), ("Chemistry", 2))
        self.assertEqual(a.numeric_results, {"ic50": 0.01})
        self.assertEqual(b.numeric_results, {"yield": 65.0})


class TextTests(FixtureTest):
    def test_synthesis_code_spellings(self):
        path = self.write("synthesis.txt", "Compound A-12\none\nA12: two\nCompound A 12\nthree\nExample 9\nfour")
        records = TextParser().parse(path)
        self.assertEqual([r.internal_codes for r in records], [["A-12"]] * 3 + [["9"]])
        self.assertEqual([r.source.position for r in records], [1, 3, 4, 6])
        self.assertTrue(all(r.kind == "synthesis" for r in records))

    def test_docx_biological_protocol_and_embedded_table(self):
        document = Document()
        document.add_paragraph("Biological assay")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Cell line"
        table.cell(0, 1).text = "Control"
        document.add_paragraph("Fluorescence was recorded.")
        path = self.root / "bio.docx"
        document.save(path)
        protocol, = TextParser().parse(path)
        self.assertEqual(protocol.kind, "bio_protocol")
        self.assertIn("Cell line\tControl\nFluorescence", protocol.text)

    def test_auto_and_explicit_modes(self):
        path = self.write("notes.txt", "General notes\nPreparation of starting material.")
        self.assertEqual(TextParser().parse(path)[0].kind, "synthesis")
        path = self.write("memo.txt", "Internal notes")
        self.assertEqual(TextParser().parse(path)[0].kind, "unclassified")
        self.assertEqual(TextParser("bio_protocol").parse(path)[0].kind, "bio_protocol")
        path = self.write("empty.txt", "  ")
        with self.assertLogs("ingestion.text", "WARNING"):
            self.assertEqual(TextParser().parse(path), [])

    def test_russian_synthesis_heading_and_plain_protocol(self):
        synth = self.write("ru.txt", "Соединение 12\nОписание.")
        bio = self.write("biology.txt", "Регистрировали флуоресценцию в образцах.")
        self.assertEqual(TextParser().parse(synth)[0].internal_codes, ["12"])
        self.assertEqual(TextParser().parse(bio)[0].kind, "bio_protocol")


class IngestTests(FixtureTest):
    def test_merges_structures_without_overwriting_replicates(self):
        one = self.sdf("one.sdf", name="A-12", sample_id="old")
        two = self.sdf("two.sdf", name="A12", sample_id="new")
        table = self.write("result.csv", "code,EC50\nA 12,10\nA12,12\nB-99,14")
        synth = self.write("synth.txt", "Compound A-12\nMethod.")
        bio = self.write("bio.txt", "Assay\nProtocol.")
        result = ingest(sdf_paths=[one, two], table_paths=[table], synthesis_paths=[synth],
                        bio_protocol_paths=[bio])
        compound, = result.compounds
        self.assertEqual(len(compound.sources), 2)
        self.assertEqual(compound.raw_properties["sample_id"], ["old", "new"])
        self.assertEqual(compound.bio_results, {"ec50": [10.0, 12.0]})
        self.assertIn("Method.", compound.synthesis_text)
        self.assertEqual(len(result.unmatched_tables), 1)
        self.assertEqual(result.text_records[1].kind, "bio_protocol")

    def test_ambiguous_code_preserves_unmatched_records(self):
        one = self.sdf("one.sdf", smiles="CCO", name="A-1")
        two = self.sdf("two.sdf", smiles="CCC", name="A1")
        table = self.write("result.csv", "id,ic50\nA1,10")
        synth = self.write("synth.txt", "Compound A 1\nMethod.")
        result = ingest(sdf_paths=[one, two], table_paths=[table], text_paths=[synth])
        self.assertEqual(len(result.compounds), 2)
        self.assertEqual(result.unmatched_tables, result.table_records)
        self.assertEqual(result.unmatched_synthesis, result.text_records)

    def test_no_structures_or_sources(self):
        self.assertEqual(ingest().compounds, [])
        table = self.write("table.csv", "id,ic50\n1,10")
        self.assertEqual(len(ingest(table_paths=[table]).unmatched_tables), 1)
