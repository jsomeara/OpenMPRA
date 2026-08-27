from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


INDEXER_DIR = Path(__file__).resolve().parents[1] / "agentic-indexer"
sys.path.insert(0, str(INDEXER_DIR))

import openmpra_status  # noqa: E402
from openmpra_utils import (  # noqa: E402
    subprocess_diagnostic,
    usage_limit_detected,
    usage_resume_at_utc,
)


class RuntimeGuardTests(unittest.TestCase):
    def test_usage_message_is_detected_and_retry_time_is_parsed(self) -> None:
        message = (
            "ERROR: You've hit your usage limit. "
            "Try again at Aug 27th, 2026 12:48 AM."
        )
        self.assertTrue(usage_limit_detected(message))
        self.assertIsNotNone(usage_resume_at_utc(message))

    def test_failure_diagnostic_does_not_persist_an_embedded_prompt(self) -> None:
        diagnostic = subprocess_diagnostic(
            "",
            "A title, keyword, citation, or protocol name alone is never enough.",
            "",
            returncode=1,
        )
        self.assertNotIn("A title, keyword", diagnostic)
        self.assertIn("return code 1", diagnostic)

    def test_scheduler_stops_submitting_after_usage_pause(self) -> None:
        started: list[str] = []

        def fake_run_agent(work: dict[str, object], *args: object) -> dict[str, object]:
            started.append(str(work["openalex_id"]))
            paused = len(started) == 1
            return {
                "record_type": "agent_attempt",
                "openalex_id": work["openalex_id"],
                "openmpra_id": work["openmpra_id"],
                "attempt_number": 1,
                "assay_classification": None,
                "package_status": "usage_limited" if paused else "not_applicable",
                "status": "paused" if paused else "completed",
                "usage_limited": paused,
                "error": "usage limit" if paused else "",
            }

        works = [
            {
                "openalex_id": f"W{index}",
                "title": f"Work {index}",
                "authors": ["Author"],
            }
            for index in range(20)
        ]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            results_path = root / "results.jsonl"
            pause_path = root / "usage_pause.json"
            with (
                patch.object(openmpra_status, "RESULTS_PATH", results_path),
                patch.object(openmpra_status, "USAGE_PAUSE_PATH", pause_path),
                patch.object(openmpra_status, "DB_ROOT", root / "db"),
                patch.object(openmpra_status, "database_study_records", return_value=[]),
                patch.object(openmpra_status, "run_agent", side_effect=fake_run_agent),
            ):
                processed, skipped, failures, paused = openmpra_status.evaluate_new_works(
                    works,
                    "prompt",
                    "definition",
                    "format",
                    3,
                    1,
                    1,
                    1,
                    1,
                    1,
                    1,
                )

            self.assertTrue(paused)
            self.assertEqual(skipped, 0)
            self.assertEqual(failures, 0)
            self.assertLessEqual(len(started), 3)
            self.assertEqual(processed, len(started))
            self.assertTrue(pause_path.is_file())
            records = [json.loads(line) for line in results_path.read_text().splitlines()]
            self.assertEqual(records[-1]["record_type"], "final_status_summary")
            self.assertTrue(records[-1]["paused"])


if __name__ == "__main__":
    unittest.main()
