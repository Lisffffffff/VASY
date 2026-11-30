import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document
from PIL import Image
from rdkit import Chem
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from patent_mvp.activity import ActivityRule
from patent_mvp.core import Workspace
from patent_mvp.package_workflow import PatentPackages
from patent_mvp.package_schema import Filing
from patent_mvp.upload import UploadPage


class PatentPackageTests(unittest.TestCase):
    project = "pct-demo"

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.input = self.root / "input"
        self.demo = self.input / self.project
        self.demo.mkdir(parents=True)
        with Chem.SDWriter(str(self.demo / "structures.sdf")) as writer:
            for name, smiles in (("C1", "CCO"), ("C2", "CCOC")):
                mol = Chem.MolFromSmiles(smiles)
                mol.SetProp("_Name", name)
                writer.write(mol)
        (self.demo / "results.csv").write_text("id,reading\nC1,<10.00\nC1,12.50\nC2,25.00\nX99,30.00\n")
        (self.demo / "examples.txt").write_text("Example C1\nA reference sample was received.\n"
                                                  "Example C2\nA second sample was received.\n")
        (self.demo / "protocol.txt").write_text("The readings are supplied as fictional analytical observations.")
        self.app = self.open_app()
        self.app.setup(self.project, dict(title="Reference compounds", applicants=["Example Ltd"],
                       inventors=["Alex Example"], technical_field="Chemical reference compounds.",
                       background="Laboratory reference records include structural information.",
                       industrial_applicability="The records illustrate analytical documentation."))
        self.app.set_assay(self.project, "Reading", "Reference reading", "nM", "protocol.txt", False)

    def open_app(self):
        return PatentPackages(Workspace(self.input, self.root / "state", self.root / "exports"))

    def ready(self, variant="Exact"):
        imported = self.app.import_package(self.project)
        self.assertTrue(imported["ok"], imported)
        key = (self.project, imported["version"])
        self.assertEqual(self.app.build(*key)["code"], "pending_review")
        self.app.resolve(*key, "R4", None, "No confirmed structure")
        self.app.select(*key, variant, "Explicit selection")
        return key

    def test_start_and_missing_documents_distinguish_draft_and_filing(self):
        start = self.app.start(None)
        self.assertEqual([step["number"] for step in start["steps"]], list(range(1, 9)))
        self.assertIn("1. ", start["plan"])
        self.assertIn(self.project, start["projects"])
        self.app.setup(self.project, {"filing": Filing(priority_claimed=True, drawings_required=True,
                                                       sequence_listing_required=True, representative_appointed=True)})
        result = self.app.import_package(self.project)
        missing = {entry["code"]: entry["stage"] for entry in result["missing_documents"]}
        self.assertFalse(result["ok"])
        self.assertEqual(missing["drawings"], "draft")
        for key in ("pct_request", "priority_document", "sequence_listing", "representative"):
            self.assertEqual(missing[key], "filing")
        with self.assertRaises(ValueError):
            self.app.start("../outside")

    def test_discovers_inputs_and_asks_about_ambiguous_files(self):
        preview = self.app.inspect(self.project, "results.csv")
        reading = preview["sheets"][0]["columns"][0]
        self.assertEqual(reading["column"], "reading")
        self.assertIn("<10.00", reading["examples"])
        self.assertTrue(self.app.start(self.project)["ready_to_import"])
        (self.demo / "replicates.csv").write_text("id,reading\nC1,4\n")
        needs_selection = self.app.start(self.project)
        self.assertFalse(needs_selection["ready_to_import"])
        self.assertFalse(needs_selection["selected_sources"]["measurements"])
        self.app.setup(self.project, {"measurements": ["results.csv", "replicates.csv"]})
        self.assertTrue(self.open_app().start(self.project)["ready_to_import"])
        self.app.setup(self.project, {"measurements": ["../other/results.csv"]})
        self.assertFalse(self.app.start(self.project)["ready_to_import"])

    def test_attachment_only_project_imports_original_files_and_embeds_sources(self):
        project = "Новая серия"
        entries = [(path.name, base64.b64encode(path.read_bytes()).decode()) for path in self.demo.iterdir()]
        uploaded = self.app.attach_encoded(project, entries)
        self.assertEqual(len(uploaded["received_files"]), 4)
        self.assertEqual({item["origin"] for item in uploaded["files"]}, {"attachment"})
        self.assertFalse((self.input / project).exists())
        app = self.open_app()
        self.assertIn(project, app.start(None)["projects"])
        self.assertIn("<10.00", app.inspect(project, "results.csv")["sheets"][0]["columns"][0]["examples"])
        app.setup(project, dict(title="Reference compounds", applicants=["Example Ltd"], inventors=["Alex Example"],
                                technical_field="Chemical reference compounds.", background="Reference records.",
                                industrial_applicability="Illustrates analytical documentation."))
        app.set_assay(project, "reading", "Reference reading", "nM", "protocol.txt", False)
        imported = app.import_package(project)
        self.assertTrue(imported["ok"], imported)
        key = (project, imported["version"])
        app.resolve(*key, "R4", None, "No confirmed structure")
        app.select(*key, "Exact", "Observed structures")
        draft = app.build(*key)["draft"]
        exported = app.export(*key, draft)
        self.assertTrue(exported["ok"], exported)
        again = app.attach_encoded(project, entries)
        self.assertEqual(again["received_files"], uploaded["received_files"])
        self.assertEqual(app.import_package(project)["version"], imported["version"])

    def test_browser_handoff_uses_same_inventory_and_preserves_existing_names(self):
        upload = UploadPage(self.app)

        async def route(request):
            return await upload(request)

        with TestClient(Starlette(routes=[Route("/upload", route, methods=["GET", "POST"])])) as client:
            link = upload.link(self.project)["upload_url"]
            self.assertEqual(client.get(link).status_code, 200)
            submitted = client.post(link, files={"files": ("results.csv", b"id,reading\nC1,9\n")})
            self.assertEqual(submitted.status_code, 200, submitted.text)
            self.assertIn("results (2).csv", submitted.text)
            self.assertEqual(client.post(link + "bad", files={"files": ("other.csv", b"data")}).status_code, 403)
        discovered = {item["name"]: item["origin"] for item in self.app.start(self.project)["files"]}
        self.assertEqual(discovered["results.csv"], "project_folder")
        self.assertEqual(discovered["results (2).csv"], "attachment")
        self.assertNotIn("other.csv", discovered)
        with self.assertRaises(ValueError):
            self.app.attach(self.project, [("../sample.sdf", b"data")])

    def test_unusable_sources_and_records_without_identifier_are_not_silent(self):
        path = self.demo / "results.csv"
        path.write_text("id,other\nC1,10\n")
        invalid = self.app.import_package(self.project)
        self.assertEqual(invalid["code"], "unusable_sources")
        self.assertIn("assay_results:reading", {item["code"] for item in invalid["missing_documents"]})
        path.write_text("id,reading\nC1,10\n,14\nC2,unknown\n")
        imported = self.app.import_package(self.project)
        key = (self.project, imported["version"])
        review = self.app.review(*key)
        self.assertEqual(review["pending"], ["R2", "R3"])
        self.assertEqual(review["records"][1]["measurements"][0]["cell"], "B3")
        with self.assertRaises(ValueError):
            self.app.resolve(*key, "R3", "Compound 2", "Not a valid numerical result")

    def test_versions_and_decisions_remain_available_independently(self):
        key = self.ready()
        self.app = self.open_app()
        self.assertEqual(self.app.import_package(self.project)["version"], key[1])
        self.assertFalse(self.app.review(*key)["pending"])
        with self.assertRaises(ValueError):
            self.app.resolve(*key, "R4", "Compound 1", "Cannot alter an existing decision")
        path = self.demo / "results.csv"
        path.write_text(path.read_text().replace("30.00", "31.00"))
        updated = self.app.import_package(self.project)
        self.assertNotEqual(updated["version"], key[1])
        self.assertEqual(updated["pending"], ["R4"])

    def test_pct_export_and_evidence_survive_edited_drafts(self):
        image = Image.new("L", (40, 30), 255)
        image.putpixel((15, 12), 0)
        image.save(self.demo / "drawing.png")
        self.app.setup(self.project, {"filing": Filing(drawings_required=True, drawings=["drawing.png"])})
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
