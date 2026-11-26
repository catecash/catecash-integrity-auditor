import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auditor


GENESIS = "a" * 64
A = "b" * 64
B = "c" * 64


class AuditorTests(unittest.TestCase):
    def test_replacement_and_supply_are_recorded(self):
        chain = [GENESIS, A]
        block_reads = 0
        with tempfile.TemporaryDirectory() as temporary:
            db = auditor.open_db(Path(temporary) / "history.sqlite3")
            config = {"network": "catecash-mainnet", "genesis": GENESIS,
                      "subsidy_zat": 500, "nodes": [{"name": "one"}]}

            def fake_rpc(node, method, params=None):
                nonlocal block_reads
                if method == "getblockchaininfo":
                    return {"chain": "catecash-mainnet", "blocks": len(chain) - 1,
                            "bestblockhash": chain[-1]}
                if method == "getblockhash":
                    return chain[params[0]]
                if method == "getblock":
                    block_reads += 1
                    h = chain.index(params[0])
                    return {"hash": chain[h], "height": h,
                            "previousblockhash": chain[h - 1] if h else None,
                            "chainSupply": {"chainValueZat": str(h * 500)}}
                raise AssertionError(method)

            def fake_batch(node, calls):
                return [fake_rpc(node, method, params) for method, params in calls]

            with patch.object(auditor, "rpc", side_effect=fake_rpc), patch.object(auditor, "rpc_batch", side_effect=fake_batch):
                self.assertEqual(auditor.audit(db, config), {"one": 1})
                self.assertEqual(block_reads, 2)
                self.assertEqual(auditor.audit(db, config), {"one": 1})
                self.assertEqual(block_reads, 2)
                chain[1] = B
                self.assertEqual(auditor.audit(db, config), {"one": 1})
                self.assertEqual(block_reads, 3)
                chain[1] = A
                self.assertEqual(auditor.audit(db, config), {"one": 1})
            observed = db.execute("SELECT hash FROM observations WHERE height=1 ORDER BY id").fetchall()
            self.assertEqual(observed, [(A,), (B,)])
            kinds = [row[0] for row in db.execute("SELECT kind FROM events")]
            self.assertIn("historical_replacement", kinds)

    def test_unstable_tip_is_not_saved(self):
        calls = 0
        with tempfile.TemporaryDirectory() as temporary:
            db = auditor.open_db(Path(temporary) / "history.sqlite3")
            config = {"network": "catecash-mainnet", "genesis": GENESIS,
                      "subsidy_zat": 500, "nodes": [{"name": "one"}]}

            def fake_rpc(node, method, params=None):
                nonlocal calls
                if method == "getblockchaininfo":
                    calls += 1
                    return {"chain": "catecash-mainnet", "blocks": 0,
                            "bestblockhash": GENESIS if calls == 1 else A}
                if method == "getblockhash":
                    return GENESIS
                return {"hash": GENESIS, "height": 0,
                        "chainSupply": {"chainValueZat": "0"}}

            def fake_batch(node, calls):
                return [fake_rpc(node, method, params) for method, params in calls]

            with patch.object(auditor, "rpc", side_effect=fake_rpc), patch.object(auditor, "rpc_batch", side_effect=fake_batch):
                self.assertEqual(auditor.audit(db, config), {"one": None})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
