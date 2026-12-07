import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from starlette.testclient import TestClient

import paperlens_server
from reproduction_engine import execute_table_analysis
from review_agent import review_folder


class ReproductionEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = self.root / "study"
        (self.folder / "data").mkdir(parents=True)
        with (self.folder / "data" / "participants.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerows([["group", "age", "case"], ["A", 20, "yes"], ["A", 30, "no"], ["B", 40, "yes"], ["B", 50, "no"]])
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 72), "There were 4 participants and 50 percent cases.")
            doc.save(self.folder / "paper.pdf")

    def tearDown(self):
        self.temp.cleanup()

    def test_table_analysis_recomputes_rows_and_rejects_escape(self):
        base = {"path": "data/participants.csv", "filters": []}
        count = execute_table_analysis(self.folder, {**base, "operation": "count"})
        self.assertEqual(count["value"], 4)
        self.assertEqual(count["rows_used"], 4)
        self.assertEqual(count["sha256"], hashlib.sha256((self.folder / "data" / "participants.csv").read_bytes()).hexdigest())
        mean = execute_table_analysis(self.folder, {**base, "operation": "group_mean", "column": "age", "other_column": "group", "group_value": "B"})
        self.assertEqual(mean["value"], 45)
        proportion = execute_table_analysis(self.folder, {**base, "operation": "proportion", "column": "case", "numerator_value": "yes", "scale": "percent"})
        self.assertEqual(proportion["value"], 50)
        filtered = execute_table_analysis(self.folder, {**base, "operation": "count", "filters": [{"column": "age", "operator": "ge", "value": 30}]})
        self.assertEqual(filtered["value"], 3)
        with self.assertRaises(ValueError):
            execute_table_analysis(self.folder, {**base, "path": "../outside.csv", "operation": "count"})

    def test_report_records_reproduced_calculation_and_mismatch(self):
        plan = {"paper_id": "study", "claims": [
            {"claim": "Four participants", "page": 1, "quote": "There were 4 participants and 50 percent cases.", "reported_value": 4, "analysis": {"path": "data/participants.csv", "operation": "count", "filters": []}, "tolerance": 0},
            {"claim": "Published percentage differs", "page": 1, "quote": "There were 4 participants and 50 percent cases.", "reported_value": 50, "analysis": {"path": "data/participants.csv", "operation": "count", "filters": []}, "tolerance": 0},
        ]}
        plan_path = self.root / "plan.json"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        report = review_folder(self.folder, self.root / "out", "local", 2, "local", plan_path)
        self.assertEqual(report["claims"][0]["reproduction_status"], "tabular_recalculation")
        self.assertEqual(report["claims"][0]["verdict"], "Partially supported")
        self.assertEqual(report["claims"][1]["verdict"], "Not supported")


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.uploads = Path(self.temp.name) / "uploads"
        self.patch = patch.object(paperlens_server, "UPLOADS", self.uploads)
        self.patch.start()
        self.client = TestClient(paperlens_server.app)

    def tearDown(self):
        self.client.close()
        self.patch.stop()
        self.temp.cleanup()

    def test_pdf_and_table_upload(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Study result 4.")
            pdf = doc.tobytes()
        response = self.client.post("/api/uploads", files=[("files", ("study.pdf", pdf, "application/pdf")), ("files", ("participants.csv", b"id\n1\n", "text/csv"))])
        self.assertEqual(response.status_code, 201, response.text)
        folder = self.uploads / response.json()["id"]
        self.assertTrue((folder / "paper.pdf").is_file())
        self.assertTrue((folder / "data" / "participants.csv").is_file())
        self.assertEqual(self.client.get(f"/api/papers/{folder.name}").status_code, 200)

    def test_zip_path_traversal_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("paper.pdf", b"%PDF-bad")
            archive.writestr("../outside.txt", "escape")
        response = self.client.post("/api/uploads", files={"files": ("study.zip", buffer.getvalue(), "application/zip")})
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.uploads.parent / "outside.txt").exists())

    def test_zip_with_supporting_files(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Study result 4.")
            pdf = doc.tobytes()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("study/paper.pdf", pdf)
            archive.writestr("study/data/participants.csv", "id\n1\n")
            archive.writestr("study/supplements/notes.txt", "Method notes")
        response = self.client.post("/api/uploads", files={"files": ("study.zip", buffer.getvalue(), "application/zip")})
        self.assertEqual(response.status_code, 201, response.text)
        folder = self.uploads / response.json()["id"]
        self.assertTrue((folder / "paper.pdf").is_file())
        self.assertTrue((folder / "data" / "participants.csv").is_file())
        self.assertTrue((folder / "supplements" / "notes.txt").is_file())


if __name__ == "__main__":
    unittest.main()
