import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document

from patent_mvp.core import Workspace


class WorkflowTest(unittest.TestCase):
    def test_review_export_and_reimport(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "demo.json"
            shutil.copyfile(Path(__file__).resolve().parents[1] / "input/demo.json", source)
            paths = (root, root / "state", root / "exports")
            workspace = Workspace(*paths)
            version = workspace.import_source("demo", "demo.json")["version"]

            self.assertEqual(workspace.review("demo", version)["matches_pending"], ["E1"])
            self.assertFalse(workspace.export("demo", version)["ok"])
            with self.assertRaises(ValueError):
                workspace.decide("demo", version, "E1", "C3")
            workspace.decide("demo", version, "E1", "C1")

            workspace = Workspace(*paths)
            self.assertEqual(workspace.import_source("demo", "demo.json")["pending"], 0)
            workspace.decide("demo", version, "E1", "C1")
            with self.assertRaises(ValueError):
                workspace.decide("demo", version, "E1", "C2")
            self.assertEqual(workspace.export("demo", version)["code"], "reviewed_draft_missing")
            result = workspace.export_review_report("demo", version)
            document = Document(root / "exports" / result["path"])
            self.assertEqual([p.text for p in document.paragraphs if p.style.name == "Heading 1"],
                             ["SUMMARY", "DETAILED DESCRIPTION", "EXAMPLES", "CLAIMS", "ABSTRACT"])
            self.assertTrue(any("demo.json#/compounds/0" in p.text for p in document.paragraphs))

            payload = json.loads(source.read_text(encoding="utf-8"))
            payload["compounds"][0]["label"] = "Новое обозначение"
            source.write_text(json.dumps(payload), encoding="utf-8")
            revised = workspace.import_source("demo", "demo.json")
            self.assertNotEqual(revised["version"], version)
            self.assertEqual(revised["pending"], 1)
            self.assertEqual(workspace.review("demo", version)["matches_pending"], [])


if __name__ == "__main__":
    unittest.main()
