import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from starlette.testclient import TestClient

import paperlens_server


class PaperLensServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.uploads = self.root / "uploads"
        self.results = self.root / "results"
        self.paper = self.uploads / "upload_paper_one"
        self.paper.mkdir(parents=True)
        (self.paper / paperlens_server.UPLOAD_MARKER).write_text("test\n", encoding="utf-8")
        (self.paper / "README.md").write_text("# A Test Paper\n", encoding="utf-8")
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 72), "The paper reports 25 cases.")
            doc.save(self.paper / "paper.pdf")
        report_dir = self.results / self.paper.name
        report_dir.mkdir(parents=True)
        self.report = {
            "inventory": [{"path": "paper.pdf", "sha256": hashlib.sha256((self.paper / "paper.pdf").read_bytes()).hexdigest()}],
            "claims": [{
                "id": 1, "claim": "25 cases", "paper_location": "paper.pdf, PDF page 1",
                "quote": "The paper reports 25 cases.", "citation_verified": True,
                "verdict": "Partially supported", "reason": "Summary check only",
            }],
        }
        (report_dir / "report.json").write_text(json.dumps(self.report), encoding="utf-8")
        self.collection_patch = patch.object(paperlens_server, "UPLOADS", self.uploads)
        self.results_patch = patch.object(paperlens_server, "RESULTS", self.results)
        self.collection_patch.start()
        self.results_patch.start()
        self.client = TestClient(paperlens_server.app)

    def tearDown(self):
        self.client.close()
        self.results_patch.stop()
        self.collection_patch.stop()
        self.temp.cleanup()

    def test_source_linked_page_and_pdf_export(self):
        listed = self.client.get("/api/papers").json()["papers"]
        self.assertEqual(listed[0]["title"], "A Test Paper")
        self.assertTrue(listed[0]["has_report"])
        page = self.client.get("/api/papers/upload_paper_one/pages/1").json()
        self.assertEqual(page["annotations"][0]["quality"], "full_quote")
        self.assertTrue(page["annotations"][0]["rects"])
        image = self.client.get("/api/papers/upload_paper_one/pages/1/image")
        self.assertEqual(image.status_code, 200)
        self.assertTrue(image.content.startswith(b"\x89PNG"))
        export = self.client.get("/api/papers/upload_paper_one/downloads/annotated.pdf")
        with fitz.open(stream=export.content, filetype="pdf") as doc:
            self.assertEqual(len(list(doc[0].annots())), 2)

    def test_pending_paper_opens_without_claims(self):
        (self.results / self.paper.name / "report.json").unlink()
        paper = self.client.get("/api/papers/upload_paper_one")
        self.assertEqual(paper.status_code, 200)
        self.assertIsNone(paper.json()["report"])
        page = self.client.get("/api/papers/upload_paper_one/pages/1")
        self.assertEqual(page.json()["annotations"], [])
        self.assertEqual(self.client.get("/api/papers/upload_paper_one/downloads/annotated.pdf").status_code, 404)

    def test_rejects_report_for_changed_pdf(self):
        (self.paper / "paper.pdf").write_bytes(b"changed")
        response = self.client.get("/api/papers/upload_paper_one")
        self.assertEqual(response.status_code, 409)
        self.assertIn("differs", response.json()["error"])

    def test_non_uploaded_sample_is_hidden(self):
        sample = self.uploads / "example_sample"
        sample.mkdir()
        (sample / "paper.pdf").write_bytes((self.paper / "paper.pdf").read_bytes())
        listed = self.client.get("/api/papers").json()["papers"]
        self.assertEqual([item["id"] for item in listed], ["upload_paper_one"])
        self.assertEqual(self.client.get("/api/papers/example_sample").status_code, 404)


if __name__ == "__main__":
    unittest.main()
