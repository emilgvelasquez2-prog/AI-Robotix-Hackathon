import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pypdf import PdfWriter

from review_agent import build_prompt, calculate, evaluate, propose_claims, read_numeric_cell, review_folder, safe_file


class ReviewAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name) / "paper_a"
        (self.folder / "data").mkdir(parents=True)
        with (self.folder / "data" / "counts.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerows([["cases", "total"], ["25", "100"]])
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        with (self.folder / "paper.pdf").open("wb") as stream:
            writer.write(stream)

    def tearDown(self):
        self.temp.cleanup()

    def proposal(self):
        return {
            "claim": "Incidence was 25 percent",
            "page": 1,
            "quote": "The incidence was 25 percent among participants.",
            "reported_value": 25,
            "operation": "percent",
            "inputs": [
                {"path": "data/counts.csv", "row": 2, "column": 1},
                {"path": "data/counts.csv", "row": 2, "column": 2},
            ],
            "tolerance": 0.1,
        }

    def test_recalculates_verified_summary_without_claiming_full_reproduction(self):
        finding = evaluate(self.folder, {1: self.proposal()["quote"]}, self.proposal(), 1)
        self.assertEqual(finding["computed_value"], 25)
        self.assertEqual(finding["verdict"], "Partially supported")
        self.assertEqual(finding["reproduction_status"], "published_summary_recalculation")

    def test_rejects_fake_pdf_quote(self):
        finding = evaluate(self.folder, {1: "Different text"}, self.proposal(), 1)
        self.assertFalse(finding["citation_verified"])
        self.assertEqual(finding["verdict"], "Cannot be assessed")

    def test_rejects_reported_number_absent_from_quote(self):
        proposal = self.proposal()
        proposal["reported_value"] = 30
        finding = evaluate(self.folder, {1: proposal["quote"]}, proposal, 1)
        self.assertEqual(finding["verdict"], "Cannot be assessed")

    def test_rejects_path_escape(self):
        with self.assertRaises(ValueError):
            safe_file(self.folder, "../outside.csv")

    def test_reads_csv_cell_and_division_guard(self):
        value, location = read_numeric_cell(self.folder, {"path": "data/counts.csv", "row": 2, "column": 1})
        self.assertEqual(value, 25)
        self.assertIn("row 2", location)
        with self.assertRaises(ValueError):
            calculate("percent", [25, 0])
        self.assertAlmostEqual(calculate("percent_of_sum", [25, 25, 75]), 25)
        with self.assertRaises(ValueError):
            calculate("percent_of_sum", [25, 0, 0])

    def test_local_plan_runs_without_model_call(self):
        plan_path = Path(self.temp.name) / "plan.json"
        plan_path.write_text(json.dumps({"paper_id": "paper_a", "claims": [self.proposal()]}), encoding="utf-8")
        stages = []
        with patch("review_agent.propose_claims", side_effect=AssertionError("API should not be called")), patch("review_agent.read_pdf", return_value={1: self.proposal()["quote"]}):
            report = review_folder(self.folder, Path(self.temp.name) / "out", "source-checked-local-plan", 4, "local", plan_path, on_progress=lambda stage, done, total: stages.append((stage, done, total)))
        self.assertEqual(report["claims"][0]["verdict"], "Partially supported")
        self.assertEqual([stage for stage, _, _ in stages], ["reading", "planning", "checking", "checking", "saving"])
        self.assertEqual(stages[-2], ("checking", 1, 1))

    def test_report_artifacts_created_with_mock_planner(self):
        output = Path(self.temp.name) / "out"
        output.mkdir()
        (output / "error.txt").write_text("previous run failed", encoding="utf-8")
        with patch("review_agent.propose_claims", return_value=[self.proposal()]), patch("review_agent.read_pdf", return_value={1: self.proposal()["quote"]}):
            report = review_folder(self.folder, output, "mock-model", 1)
        self.assertEqual(len(report["claims"]), 1)
        self.assertTrue((output / "dossier.md").is_file())
        self.assertTrue((output / "report.json").is_file())
        self.assertFalse((output / "error.txt").exists())

    def test_prompt_requires_reported_number_in_exact_quote(self):
        prompt = build_prompt(self.folder, {1: self.proposal()["quote"]}, 2)
        self.assertIn("reported_value MUST occur as a numeral in the exact quote", prompt)

    def test_gemini_provider_uses_json_response_without_network(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only"}), patch("google.genai.Client") as client:
            client.return_value.models.generate_content.return_value.text = '{"claims": []}'
            claims = propose_claims(self.folder, {1: self.proposal()["quote"]}, "gemini-3.5-flash-lite", 2, "gemini")
        self.assertEqual(claims, [])
        self.assertEqual(client.call_args.kwargs["api_key"], "test-only")
        self.assertEqual(client.return_value.models.generate_content.call_args.kwargs["model"], "gemini-3.5-flash-lite")

    def test_one_run_key_overrides_environment(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "environment-key"}), patch("google.genai.Client") as client:
            client.return_value.models.generate_content.return_value.text = '{"claims": []}'
            propose_claims(self.folder, {1: self.proposal()["quote"]}, "gemini-3.5-flash-lite", 1, "gemini", "one-run-key")
        self.assertEqual(client.call_args.kwargs["api_key"], "one-run-key")

    def test_anthropic_provider_uses_json_response_without_network(self):
        response = SimpleNamespace(content=[SimpleNamespace(type="text", text='{"claims": []}')])
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-only"}), patch("anthropic.Anthropic") as client:
            client.return_value.messages.create.return_value = response
            claims = propose_claims(self.folder, {1: self.proposal()["quote"]}, "claude-opus-5-5", 2, "anthropic")
        self.assertEqual(claims, [])
        self.assertEqual(client.call_args.kwargs["api_key"], "test-only")
        self.assertEqual(client.return_value.messages.create.call_args.kwargs["model"], "claude-opus-5-5")


if __name__ == "__main__":
    unittest.main()
