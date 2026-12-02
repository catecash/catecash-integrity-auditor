import unittest

from scripts.render_audit_report import render


class RenderAuditReportTests(unittest.TestCase):
    def test_passed_report_is_escaped_and_describes_scope(self):
        report = {"status": "passed", "target_height": 2, "target_hash": "a" * 64,
                  "started_at": "start", "finished_at": "finish", "semantic_checkpoint_height": 0,
                  "transaction_counts": {"coinbase": 3, "non_coinbase": 1, "total": 4},
                  "image_id": "sha256:test", "reference_start": {"node<a>": {"height": 2, "tip": "b" * 64}},
                  "scan_heights": {"node<a>": 2, "fresh-verifier": 2}, "events": []}
        provenance = {"binary_sha256": "c" * 64, "zebra_source_commit": "d" * 40,
                      "auditor_source_commit": "e" * 40}
        page = render(report, provenance)
        self.assertIn("node&lt;a&gt;", page)
        self.assertIn("Input availability", page)
        self.assertIn("not an independent consensus implementation", page)

    def test_failed_report_is_explicit_and_does_not_claim_completion(self):
        report = {"status": "failed", "target_height": 10, "target_hash": "a" * 64,
                  "started_at": "start", "finished_at": "finish", "image_id": "sha256:test",
                  "validated_through_height": 5, "validated_through_hash": "b" * 64,
                  "failure": {"height": 6, "block_hash": "c" * 64,
                              "kind": "InvalidDifficultyThreshold",
                              "block_difficulty_bits": "1f00aaaa",
                              "expected_difficulty_bits": "2000bbbb"},
                  "reference_start": {"reference-a": {"height": 10, "tip": "d" * 64}}}
        provenance = {"binary_sha256": "e" * 64, "zebra_source_commit": "f" * 40,
                      "auditor_source_commit": "1" * 40}
        page = render(report, provenance)
        self.assertIn(">FAILED<", page)
        self.assertIn("No passing audit is claimed", page)
        self.assertIn("InvalidDifficultyThreshold", page)
        self.assertIn("could not be completed", page)
        self.assertIn("Both independently hosted", page)
        self.assertIn("root cause is unestablished", page)


if __name__ == "__main__":
    unittest.main()
