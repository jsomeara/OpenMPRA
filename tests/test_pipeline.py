from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agentic-indexer"))

import openmpra_selector as selector
from full_text import extract_html_text, retrieve_full_text, save_abstract
from openai_classifier import CRITERIA, classify_paper, screen_abstract
from openmpra_utils import abstract_from_inverted_index
from run_mpra_packaging import codex_environment


class SelectorTests(unittest.TestCase):
    def test_deduplicates_versions_and_retains_access_locations(self) -> None:
        article = {
            "id": "https://openalex.org/W1",
            "display_name": "A reporter assay",
            "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
            "publication_year": 2020,
            "publication_date": "2020-01-01",
            "type": "article",
            "doi": "https://doi.org/10.1000/example",
            "locations": [
                {"pdf_url": "https://example.org/paper.pdf", "is_oa": True}
            ],
            "abstract_inverted_index": {"Reporter": [0], "assay": [1]},
        }
        preprint = {
            "id": "https://openalex.org/W2",
            "display_name": "A reporter assay",
            "authors": ["Ada Lovelace"],
            "publication_year": 2019,
            "type": "preprint",
            "doi": "10.1101/example",
            "locations": [{"landing_page_url": "https://example.org/paper"}],
        }
        index = {}
        selector.merge_work(index, article, "A")
        selector.merge_work(index, preprint, "B")
        works = selector.deduplicate_publications(list(index.values()))
        self.assertEqual(len(works), 1)
        self.assertEqual(works[0]["openalex_id"], "W1")
        self.assertEqual(works[0]["merged_openalex_ids"], ["W1", "W2"])
        self.assertEqual(works[0]["abstract"], "Reporter assay")
        self.assertEqual(
            works[0]["best_oa_location"]["pdf_url"],
            "https://example.org/paper.pdf",
        )
        self.assertEqual(len(works[0]["locations"]), 2)


class FullTextTests(unittest.TestCase):
    def test_html_extraction_removes_non_evidence_content(self) -> None:
        payload = (
            b"<html><head><script>ignore()</script></head><body>"
            b"<h1>Methods</h1><p>Reporter library and sequencing.</p></body></html>"
        )
        text = extract_html_text(payload)
        self.assertIn("Methods", text)
        self.assertIn("Reporter library", text)
        self.assertNotIn("ignore", text)

    def test_abstract_reconstruction(self) -> None:
        self.assertEqual(
            abstract_from_inverted_index({"A": [1], "small": [0], "test": [2]}),
            "small A test",
        )

    def test_abstract_is_saved_and_reused_when_full_text_is_not_requested(self) -> None:
        work = {"openalex_id": "W1", "abstract": "A short abstract."}
        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            saved = save_abstract(work, work["abstract"], cache_dir)
            self.assertFalse(saved.cached)
            self.assertTrue(saved.cache_path.endswith("W1.abstract.txt"))
            self.assertEqual(Path(saved.cache_path).read_text(), "A short abstract.")

            reused = retrieve_full_text(
                work,
                cache_dir=cache_dir,
                timeout_seconds=1,
                max_download_bytes=1024,
                abstract_text="",
            )
            self.assertTrue(reused.cached)
            self.assertEqual(reused.source_kind, "abstract")
            self.assertEqual(reused.text, "A short abstract.")


class ClassifierTests(unittest.TestCase):
    def test_structured_response_is_parsed(self) -> None:
        payload = {
            "classification": "MPRA",
            "confidence": "high",
            "criteria": {criterion: True for criterion in CRITERIA},
            "evidence_summary": "The paper describes a pooled reporter library.",
            "evidence_locations": ["Methods", "Figure 1"],
        }

        class Responses:
            def create(self, **kwargs):
                self.kwargs = kwargs
                return SimpleNamespace(
                    status="completed",
                    output_text=json.dumps(payload),
                    usage=SimpleNamespace(
                        input_tokens=10,
                        output_tokens=20,
                        total_tokens=30,
                    ),
                    id="resp_test",
                )

        client = SimpleNamespace(responses=Responses())
        result = classify_paper(
            client,
            {"openalex_id": "W1", "title": "Test", "authors": []},
            "definition",
            "paper text",
            "pdf",
            "gpt-5.6-luna",
            "high",
            1000,
            1,
        )
        self.assertEqual(result.classification, "MPRA")
        self.assertEqual(result.response_id, "resp_test")
        self.assertTrue(all(result.criteria.values()))

    def test_abstract_screen_returns_full_text_decision(self) -> None:
        payload = {
            "classification": "Not MPRA",
            "confidence": "low",
            "criteria": {criterion: False for criterion in CRITERIA},
            "evidence_summary": "The abstract does not establish the assay details.",
            "evidence_locations": ["Abstract"],
            "needs_full_text": True,
        }

        class Responses:
            def create(self, **kwargs):
                self.kwargs = kwargs
                return SimpleNamespace(
                    status="completed",
                    output_text=json.dumps(payload),
                    usage=SimpleNamespace(input_tokens=10, output_tokens=20, total_tokens=30),
                    id="resp_screen",
                )

        responses = Responses()
        client = SimpleNamespace(responses=responses)
        result = screen_abstract(
            client,
            {"openalex_id": "W1", "title": "Test", "authors": []},
            "definition",
            "An abstract about a reporter assay.",
            "gpt-5.6-luna",
            "high",
            1000,
            1,
        )
        self.assertTrue(result.needs_full_text)
        self.assertEqual(result.response_id, "resp_screen")
        self.assertIn("abstract about a reporter assay", responses.kwargs["input"][1]["content"])
        self.assertNotIn("FULL TEXT", responses.kwargs["input"][1]["content"])

    def test_final_inference_keeps_abstract_with_full_text(self) -> None:
        payload = {
            "classification": "MPRA",
            "confidence": "high",
            "criteria": {criterion: True for criterion in CRITERIA},
            "evidence_summary": "The full text confirms the pooled reporter assay.",
            "evidence_locations": ["Methods"],
        }

        class Responses:
            def create(self, **kwargs):
                self.kwargs = kwargs
                return SimpleNamespace(
                    status="completed",
                    output_text=json.dumps(payload),
                    usage=SimpleNamespace(input_tokens=10, output_tokens=20, total_tokens=30),
                    id="resp_final",
                )

        responses = Responses()
        classify_paper(
            SimpleNamespace(responses=responses),
            {"openalex_id": "W1", "title": "Test", "authors": []},
            "definition",
            "Full text confirms the assay.",
            "abstract_and_full_text",
            "gpt-5.6-luna",
            "high",
            1000,
            1,
            abstract_text="The abstract describes the assay.",
        )
        evidence = responses.kwargs["input"][1]["content"]
        self.assertIn("The abstract describes the assay.", evidence)
        self.assertIn("Full text confirms the assay.", evidence)


class PackagingEnvironmentTests(unittest.TestCase):
    def test_packaging_does_not_pass_classifier_api_key_to_codex(self) -> None:
        with patch.dict("os.environ", {"OPENAI_API_KEY": "classifier-secret"}):
            environment = codex_environment(Path("/tmp/openmpra-test-workspace"))
        self.assertNotIn("OPENAI_API_KEY", environment)
        self.assertEqual(
            environment["CODEX_SQLITE_HOME"],
            "/tmp/openmpra-test-workspace/.codex-sqlite",
        )


if __name__ == "__main__":
    unittest.main()
