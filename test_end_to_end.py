import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import end_to_end


class EndToEndTests(unittest.TestCase):
    def test_explicit_target_must_match_both_references(self):
        nodes = [{"name": "one"}, {"name": "two"}]
        responses = {
            ("one", "getblockchaininfo", ()): {"chain": "net", "blocks": 10, "bestblockhash": "a" * 64},
            ("two", "getblockchaininfo", ()): {"chain": "net", "blocks": 11, "bestblockhash": "b" * 64},
            ("one", "getblockhash", (0,)): "c" * 64,
            ("two", "getblockhash", (0,)): "c" * 64,
            ("one", "getblockhash", (7,)): "d" * 64,
            ("two", "getblockhash", (7,)): "d" * 64,
        }
        def fake_rpc(node, method, params=None):
            return responses[(node["name"], method, tuple(params or []))]
        with patch("end_to_end.rpc", side_effect=fake_rpc):
            target = end_to_end.reference_snapshot(nodes, "net", "c" * 64, 7, "d" * 64)
        self.assertEqual(target[0:2], (7, "d" * 64))

    def test_config_forces_semantic_validation_after_genesis(self):
        config = end_to_end.config_text("127.0.0.1:34333")
        self.assertIn("checkpoint_sync = false", config)
        self.assertIn('network = "CatecashMainnet"', config)
        self.assertIn("internal_miner = false", config)

    def test_checkpoint_height_must_be_zero(self):
        end_to_end.verify_checkpoint_log("initializing block verifier router tip=None max_checkpoint_height=Height(0)")
        with self.assertRaisesRegex(RuntimeError, "full semantic validation"):
            end_to_end.verify_checkpoint_log("initializing block verifier router tip=None max_checkpoint_height=Height(13200)")

    def test_reference_disagreement_fails_before_validator_start(self):
        nodes = [{"name": "one"}, {"name": "two"}]
        genesis = "a" * 64
        hashes = {"one": "b" * 64, "two": "c" * 64}

        def fake_rpc(node, method, params=None):
            if method == "getblockchaininfo":
                return {"chain": "catecash-mainnet", "blocks": 10,
                        "bestblockhash": hashes[node["name"]]}
            if params == [0]:
                return genesis
            return hashes[node["name"]]

        with patch.object(end_to_end, "rpc", side_effect=fake_rpc):
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                end_to_end.reference_snapshot(nodes, "catecash-mainnet", genesis)

    def test_invalid_structural_events_are_failures(self):
        for event in ("wrong_genesis", "broken_parent_link", "supply_bound_exceeded",
                      "network_disagreement", "node_unavailable", "tip_changed_during_scan"):
            self.assertIn(event, end_to_end.BAD_EVENTS)

    def test_transaction_manifest_lists_non_coinbase(self):
        block_hash = "a" * 64
        coinbase = "b" * 64
        transfer = "c" * 64
        with TemporaryDirectory() as tmp, patch.object(end_to_end, "rpc_batch") as batch:
            batch.side_effect = [[block_hash], [{"height": 0, "hash": block_hash,
                                                 "tx": [coinbase, transfer]}]]
            counts = end_to_end.count_transactions({}, 0, Path(tmp) / "tx.jsonl")
            self.assertEqual(counts, {"total": 2, "coinbase": 1, "non_coinbase": 1})
            self.assertIn(transfer, (Path(tmp) / "tx.jsonl").read_text())


if __name__ == "__main__":
    unittest.main()
