#!/usr/bin/env python3
"""Email when a visible coinbase payout address wins many recent blocks."""

import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError

from auditor import rpc, rpc_batch
from notifier import send_gmail


def payout_addresses(block):
    transactions = block.get("tx") or []
    if not transactions or not isinstance(transactions[0], dict):
        raise ValueError("getblock verbosity 2 did not return a coinbase transaction")
    coinbase = transactions[0]
    if not coinbase.get("vin") or "coinbase" not in coinbase["vin"][0]:
        raise ValueError("first transaction is not coinbase")
    addresses = set()
    for output in coinbase.get("vout", []):
        if float(output.get("value", 0)) <= 0:
            continue
        addresses.update(output.get("scriptPubKey", {}).get("addresses") or [])
    return addresses


def concentration(blocks, threshold):
    counts = Counter()
    unknown = 0
    for block in blocks:
        addresses = payout_addresses(block)
        if not addresses:
            unknown += 1
        counts.update(addresses)
    return [(address, count, count / len(blocks)) for address, count in counts.items()
            if count / len(blocks) >= threshold], unknown


def save_state(path, state):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as output:
        os.chmod(temporary, 0o600)
        json.dump(state, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def check(config, state_path):
    settings = config.get("miner_monitor", {})
    window = int(settings.get("window", 100))
    confirmations = int(settings.get("confirmations", 3))
    threshold = float(settings.get("threshold", 0.4))
    cooldown = int(settings.get("cooldown_seconds", 21600))
    if window < 1 or confirmations < 0 or not 0 < threshold <= 1 or cooldown < 0:
        raise ValueError("invalid miner monitor settings")
    nodes = config["nodes"]
    if not nodes:
        raise ValueError("miner monitor requires at least one node")
    end = min(int(rpc(node, "getblockcount")) for node in nodes) - confirmations
    if end + 1 < window:
        print(f"miner monitor waiting for {window + confirmations} blocks", flush=True)
        return
    start = end - window + 1
    end_hashes = [rpc(node, "getblockhash", [end]) for node in nodes]
    if len(set(end_hashes)) != 1:
        raise RuntimeError(f"nodes disagree at height {end}; concentration alert deferred")
    blocks = []
    for offset in range(start, end + 1, 10):
        blocks.extend(rpc_batch(nodes[0], [("getblock", [str(height), 2])
                                           for height in range(offset, min(offset + 10, end + 1))]))
    if rpc(nodes[0], "getblockhash", [end]) != end_hashes[0]:
        raise RuntimeError("chain changed during miner monitor scan")
    hits, unknown = concentration(blocks, threshold)
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    now = time.time()
    for address, count, share in hits:
        if now - state.get(address, 0) < cooldown:
            continue
        body = (f"Catecash mining concentration alert\n\n"
                f"Payout address: {address}\n"
                f"Blocks with this address: {count} of {window} ({share:.1%})\n"
                f"Block heights: {start}–{end}\n"
                f"Blocks without a visible payout address: {unknown}\n\n"
                "This is recent block share, not measured hash power. A pool may use "
                "multiple addresses, and multiple miners may share an address. "
                "A payout address does not identify a peer IP or prove a 51% attack.\n")
        mail = config["mail"]
        send_gmail(Path(mail["credential_file"]), mail["sender"], mail["recipients"],
                   f"Catecash mining concentration: {count}/{window} blocks", body)
        state[address] = now
        save_state(state_path, state)
        print(json.dumps({"alerted_address": address, "blocks": count, "window": window,
                          "height": end}), flush=True)


def main():
    config = json.loads(Path("/config/config.json").read_text())
    state_path = Path("/data/miner-monitor-state.json")
    interval = int(config.get("miner_monitor", {}).get("interval_seconds", 60))
    if interval < 1:
        raise ValueError("invalid miner monitor interval")
    while True:
        try:
            check(config, state_path)
        except (OSError, ValueError, KeyError, RuntimeError, HTTPError, URLError) as error:
            print(json.dumps({"miner_monitor_error": str(error)}), file=sys.stderr, flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    main()
