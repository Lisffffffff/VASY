import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document
from PIL import Image

from patent_mvp.activity import ActivityRule
from patent_mvp.core import Workspace
from patent_mvp.package_workflow import PatentPackages


class PatentPackageTests(unittest.TestCase):
    project = "pct-demo"

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.input = self.root / "input"
        self.demo = self.input / self.project
        shutil.copytree(Path(__file__).resolve().parents[1] / "input" / self.project, self.demo)
        self.app = self.open_app()

    def open_app(self):
        return PatentPackages(Workspace(self.input, self.root / "state", self.root / "exports"))

    def update_manifest(self, **changes):
        manifest_path = self.demo / "package.json"
        manifest = json.loads(manifest_path.read_text())
        manifest_path.write_text(json.dumps(dict(manifest, **changes)))

    def ready(self, variant="Exact"):
        imported = self.app.import_package(self.project, None)
        self.assertTrue(imported["ok"], imported)
        key = (self.project, imported["version"])
        self.assertEqual(self.app.build(*key)["code"], "pending_review")
        self.app.resolve(*key, "R4", None, "No confirmed structure")
        self.app.select(*key, variant, "Explicit selection")
        return key

    def test_start_and_missing_documents_distinguish_draft_and_filing(self):
        start = self.app.start(None, None)
        self.assertEqual([step["number"] for step in start["steps"]], list(range(1, 9)))
        self.assertIn("1. ", start["plan"])
        self.update_manifest(filing={"priority_claimed": True, "drawings_required": True,
                                     "sequence_listing_required": True, "representative_appointed": True})
        result = self.app.import_package(self.project, None)
        missing = {entry["code"]: entry["stage"] for entry in result["missing_documents"]}
        self.assertFalse(result["ok"])
        self.assertEqual(missing["drawings"], "draft")
        for key in ("pct_request", "priority_document", "sequence_listing", "representative"):
            self.assertEqual(missing[key], "filing")
        with self.assertRaises(ValueError):
            self.app.start(self.project, "../outside.json")

    def test_unusable_sources_and_records_without_identifier_are_not_silent(self):
        path = self.demo / "results.csv"
        path.write_text("id,other\nC1,10\n")
        invalid = self.app.import_package(self.project, None)
        self.assertEqual(invalid["code"], "unusable_sources")
        self.assertIn("assay_results:reading", {item["code"] for item in invalid["missing_documents"]})
        path.write_text("id,reading\nC1,10\n,14\nC2,unknown\n")
        imported = self.app.import_package(self.project, None)
        key = (self.project, imported["version"])
        review = self.app.review(*key)
        self.assertEqual(review["pending"], ["R2", "R3"])
        self.assertEqual(review["records"][1]["measurements"][0]["cell"], "B3")
        with self.assertRaises(ValueError):
            self.app.resolve(*key, "R3", "Compound 2", "Not a valid numerical result")

    def test_versions_and_decisions_remain_available_independently(self):
        key = self.ready()
        self.app = self.open_app()
        self.assertEqual(self.app.import_package(self.project, None)["version"], key[1])
        self.assertFalse(self.app.review(*key)["pending"])
        with self.assertRaises(ValueError):
            self.app.resolve(*key, "R4", "Compound 1", "Cannot alter an existing decision")
        path = self.demo / "results.csv"
        path.write_text(path.read_text().replace("30.00", "31.00"))
        updated = self.app.import_package(self.project, None)
        self.assertNotEqual(updated["version"], key[1])
        self.assertEqual(updated["pending"], ["R4"])

    def test_pct_export_and_evidence_survive_edited_drafts(self):
        image = Image.new("L", (40, 30), 255)
        image.putpixel((15, 12), 0)
        image.save(self.demo / "drawing.png")
        self.update_manifest(filing={"drawings_required": True, "drawings": ["drawing.png"]})
        key = self.ready("Narrow")
        self.assertTrue(self.app.compare(*key)["core_url"].endswith("markush_core.svg"))
        rule = ActivityRule.model_validate({"unit": "uM", "bands": [
            {"label": "A", "lower": 0, "upper": "0.01"}, {"label": "B", "lower": "0.01"}]})
        self.app.set_rules(*key, {"reading": rule})
        draft = self.app.build(*key)["draft"]
        invalid = self.app.save(*key, draft, {"claims": "## CLAIMS\n\n1. A compound of claim 2."})["draft"]
        self.assertFalse(self.app.export(*key, invalid)["ok"])
        exported = self.open_app().export(*key, draft)
        self.assertTrue(exported["ok"], exported)
        self.assertEqual(exported["missing_documents"][0]["code"], "pct_request")
        path = self.root / "exports" / exported["path"]
        document = Document(path)
        self.assertAlmostEqual(document.sections[1].page_width.cm, 21, places=2)
        self.assertAlmostEqual(document.sections[1].left_margin.cm, 2.5, places=2)
        self.assertEqual(document.styles["Normal"].paragraph_format.line_spacing, 1.5)
        self.assertIn("<10.00 nM (A); 12.50 nM (B)", document.tables[0].cell(1, 2).text)
        self.assertIn("Fig. 1", [p.text for p in document.paragraphs])
        with ZipFile(path) as zipped:
            xml = zipped.read("word/document.xml")
            self.assertEqual(xml.count(b'w:countBy="5"'), 1)
            self.assertIn(b'w:restart="newPage"', xml)
            self.assertIn(b'PAGE', zipped.read("word/footer1.xml"))
        evidence = json.loads((self.root / "exports" / exported["evidence_path"]).read_text())
        self.assertEqual(evidence["records"][3]["resolution"], {"compound": None, "reason": "No confirmed structure"})

    def test_wider_scope_requires_reviewed_claims_and_categories_respect_bounds(self):
        key = self.ready("Broad")
        self.assertEqual(self.app.build(*key)["code"], "expert_claims_required")
        rule = ActivityRule.model_validate({"unit": "nM", "bands": [
            {"label": "A", "lower": 0, "upper": 10}, {"label": "B", "lower": 10}]})
        self.assertEqual(rule.category("10", "nM", "<"), "A")
        self.assertIsNone(rule.category("10", "nM", "≤"))
        self.assertEqual(rule.category("0.010", "uM", "="), "B")
        bad = ActivityRule.model_validate({"unit": "nM", "bands": [
            {"label": "A", "lower": 0, "upper": 10}, {"label": "B", "lower": 9}]})
        with self.assertRaises(ValueError):
            self.app.set_rules(*key, {"reading": bad})
