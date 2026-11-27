import unittest

from miner_monitor import concentration, payout_addresses


def block(*addresses):
    return {"tx": [{"vin": [{"coinbase": "01"}], "vout": [
        {"value": 5000, "scriptPubKey": {"addresses": [address]}}
        for address in addresses
    ]}]}


class MinerMonitorTests(unittest.TestCase):
    def test_each_address_counts_once_per_block(self):
        hits, unknown = concentration(
            [block("A", "A"), block("A"), block("B"), block()], 0.5)
        self.assertEqual(hits, [("A", 2, 0.5)])
        self.assertEqual(unknown, 1)

    def test_missing_coinbase_is_not_counted(self):
        with self.assertRaises(ValueError):
            payout_addresses({"tx": ["transaction-id"]})
        with self.assertRaises(ValueError):
            payout_addresses({"tx": [{"vin": [], "vout": []}]})


if __name__ == "__main__":
    unittest.main()
