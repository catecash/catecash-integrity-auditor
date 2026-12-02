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

    def test_failed_report_is_rejected(self):
        with self.assertRaises(ValueError):
            render({"status": "failed"}, {})


if __name__ == "__main__":
    unittest.main()
