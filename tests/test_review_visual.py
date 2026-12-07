import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

from review_visual import annotated_pdf, load_report, page_preview


class VisualReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.pdf = self.root / "paper.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 72), "The study reported 25 participants in this group.")
            doc.save(self.pdf)
        self.report = {
            "inventory": [{"path": "paper.pdf", "sha256": hashlib.sha256(self.pdf.read_bytes()).hexdigest()}],
            "claims": [{"id": 1, "claim": "The group had 25 participants", "paper_location": "paper.pdf, PDF page 1", "quote": "The study reported 25 participants in this group.", "citation_verified": True, "verdict": "Partially supported", "reason": "Summary count matches."}],
        }
        self.report_path = self.root / "report.json"
        self.report_path.write_text(json.dumps(self.report), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_highlight_preview_and_exported_annotation(self):
        png, locations = page_preview(self.pdf, self.report, 1, selected_id=1)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(locations[0]["quality"], "full_quote")
        output = annotated_pdf(self.pdf, self.report)
        with fitz.open(stream=output, filetype="pdf") as doc:
            self.assertEqual(doc.page_count, 1)
            annotations = list(doc[0].annots())
            self.assertEqual(len(annotations), 2)
            self.assertIn("Finding 1", annotations[0].info["title"])

    def test_report_rejects_changed_paper(self):
        self.assertEqual(load_report(self.report_path, self.pdf)["claims"][0]["id"], 1)
        self.pdf.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            load_report(self.report_path, self.pdf)


if __name__ == "__main__":
    unittest.main()
