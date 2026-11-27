#!/usr/bin/env python3
"""Read-only Catecash RPC auditor with an independent, persistent history."""

import argparse
import base64
import hashlib
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


def rpc(node, method, params=None):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                          "params": params or []}).encode()
    headers = {"Content-Type": "application/json"}
    if node.get("cookie_file"):
        cookie = Path(node["cookie_file"]).read_text().strip()
        headers["Authorization"] = "Basic " + base64.b64encode(cookie.encode()).decode()
    request = Request(node["url"], payload, headers)
    with urlopen(request, timeout=15) as response:
        body = json.load(response)
    if body.get("error") is not None:
        raise RuntimeError(f"{method}: {body['error']}")
    return body["result"]


def rpc_batch(node, calls):
    payload = json.dumps([{"jsonrpc": "2.0", "id": index, "method": method,
                           "params": params} for index, (method, params) in enumerate(calls)]).encode()
    headers = {"Content-Type": "application/json"}
    if node.get("cookie_file"):
        cookie = Path(node["cookie_file"]).read_text().strip()
        headers["Authorization"] = "Basic " + base64.b64encode(cookie.encode()).decode()
    with urlopen(Request(node["url"], payload, headers), timeout=60) as response:
        body = json.load(response)
    if not isinstance(body, list) or len(body) != len(calls):
        raise ValueError("incomplete RPC batch response")
    results = {}
    for item in body:
        index = item.get("id")
        if type(index) is not int or index < 0 or index >= len(calls) or index in results:
            raise ValueError("invalid RPC batch response ID")
        if item.get("error") is not None:
            raise RuntimeError(f"{calls[index][0]}: {item['error']}")
        results[index] = item["result"]
    return [results[index] for index in range(len(calls))]


def stamp():
    return datetime.now(timezone.utc).isoformat()


def valid_hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower())


def open_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA busy_timeout=5000")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS observations (
          id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, node TEXT NOT NULL,
          height INTEGER NOT NULL, hash TEXT NOT NULL, previous_hash TEXT,
          supply_zat TEXT, UNIQUE(node,height,hash));
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, kind TEXT NOT NULL,
          subject TEXT NOT NULL, details TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS scans (
          id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, node TEXT NOT NULL,
          height INTEGER NOT NULL, tip_hash TEXT NOT NULL);
    """)
    return db


def event(db, kind, subject, details):
    data = json.dumps(details, sort_keys=True)
    fingerprint = hashlib.sha256(f"{kind}\0{subject}\0{data}".encode()).hexdigest()
    cur = db.execute("INSERT OR IGNORE INTO events(observed_at,kind,subject,details,fingerprint) VALUES(?,?,?,?,?)",
                     (stamp(), kind, subject, data, fingerprint))
    if cur.rowcount:
        print(json.dumps({"event": kind, "subject": subject, "details": details}), flush=True)


def supply_of(block):
    supply = block.get("chainSupply")
    if supply is not None and supply.get("chainValueZat") is not None:
        return int(supply["chainValueZat"])
    pools = block.get("valuePools")
    if pools is not None:
        return sum(int(pool["chainValueZat"]) for pool in pools)
    return None


def first_changed_height(node, rows, comparison_height):
    """Find the first differing hash in the scanned and current chain prefixes."""
    low, high = 0, comparison_height
    while low < high:
        middle = (low + high) // 2
        if rpc(node, "getblockhash", [middle]).lower() == rows[middle][1]:
            low = middle + 1
        else:
            high = middle
    current_hash = rpc(node, "getblockhash", [low]).lower()
    return (low, current_hash) if current_hash != rows[low][1] else (None, None)


def scan_node(db, node, config):
    name = node["name"]
    scan_started_at = stamp()
    info = rpc(node, "getblockchaininfo")
    height = int(info["blocks"])
    if height < 0 or height > 100_000_000:
        raise ValueError("implausible node height")
    if info["chain"] != config["network"]:
        event(db, "wrong_network", name, {"reported": info["chain"]})
        return None
    old = db.execute("SELECT height,tip_hash FROM scans WHERE node=? ORDER BY id DESC LIMIT 1", (name,)).fetchone()
    if old and height < old[0]:
        event(db, "chain_reset_or_rollback", name, {"old_height": old[0], "new_height": height,
                                                     "old_tip": old[1], "new_tip": info["bestblockhash"]})
    previous = None
    rows = []
    pending_events = []
    for offset in range(0, height + 1, 100):
        heights = list(range(offset, min(offset + 100, height + 1)))
        hashes = rpc_batch(node, [("getblockhash", [h]) for h in heights])
        if any(not valid_hash(value) for value in hashes):
            raise ValueError(f"invalid hash in batch starting at {offset}")
        known = []
        fetch = []
        for h, value in zip(heights, hashes):
            prior = db.execute("SELECT hash,previous_hash,supply_zat FROM observations WHERE node=? AND height=? ORDER BY id DESC LIMIT 1", (name, h)).fetchone()
            known.append(prior)
            if prior is None or prior[0] != value.lower() or prior[2] is None or (h and prior[1] is None):
                fetch.append((h, value))
        details = rpc_batch(node, [("getblock", [value, 1]) for _, value in fetch]) if fetch else []
        blocks = {h: block for (h, _), block in zip(fetch, details)}
        for h, block_hash, prior in zip(heights, hashes, known):
            block_hash = block_hash.lower()
            block = blocks.get(h)
            if block is not None:
                if block.get("hash", "").lower() != block_hash or block.get("height") != h:
                    raise ValueError(f"invalid block response at height {h}")
                parent = block.get("previousblockhash")
                supply = supply_of(block)
            else:
                parent = prior[1]
                supply = int(prior[2])
            if h and (not isinstance(parent, str) or parent.lower() != previous):
                pending_events.append(("broken_parent_link", f"{name}:{h}", {"hash": block_hash, "parent": parent, "expected": previous}))
            if h == 0 and block_hash != config["genesis"].lower():
                pending_events.append(("wrong_genesis", name, {"actual": block_hash, "expected": config["genesis"]}))
            if supply is not None and (supply < 0 or supply > h * int(config["subsidy_zat"])):
                pending_events.append(("supply_bound_exceeded", f"{name}:{h}", {"hash": block_hash,
                      "supply_zat": str(supply), "maximum_zat": str(h * int(config["subsidy_zat"]))}))
            rows.append((h, block_hash, parent, supply, prior, block is not None))
            previous = block_hash
    current = rpc(node, "getblockchaininfo")
    current_height = int(current["blocks"])
    current_hash_at_start_height = (rpc(node, "getblockhash", [height]).lower()
                                    if current_height >= height else None)
    if (current["blocks"] < height
            or (current["blocks"] == height and current["bestblockhash"].lower() != info["bestblockhash"].lower())
            or current_hash_at_start_height != info["bestblockhash"].lower()
            or rows[-1][1] != info["bestblockhash"].lower()):
        details = {"scan_started_at": scan_started_at, "scan_ended_at": stamp(),
                   "start_height": height, "start_tip": info["bestblockhash"],
                   "current_height": current_height, "current_tip": current["bestblockhash"],
                   "current_hash_at_start_height": current_hash_at_start_height}
        try:
            comparison_height = min(height, current_height)
            comparison_hash_before = (current_hash_at_start_height if comparison_height == height else
                                      rpc(node, "getblockhash", [comparison_height]).lower())
            changed, changed_hash = first_changed_height(node, rows, comparison_height)
            comparison_hash_after = rpc(node, "getblockhash", [comparison_height]).lower()
            if comparison_hash_before == comparison_hash_after:
                details["first_changed_height"] = (changed if changed is not None else
                                                   current_height + 1 if current_height < height else None)
                if changed is not None:
                    details["old_hash_at_first_changed_height"] = rows[changed][1]
                    details["current_hash_at_first_changed_height"] = changed_hash
            else:
                details["diagnostic_unstable"] = True
        except (OSError, TimeoutError, ValueError, KeyError, RuntimeError) as exc:
            details["diagnostic_error"] = str(exc)
        event(db, "tip_changed_during_scan", name, details)
        return None
    for kind, subject, details in pending_events:
        event(db, kind, subject, details)
    for h, block_hash, parent, supply, prior, fetched in rows:
        if prior and prior[0] != block_hash:
            event(db, "historical_replacement", f"{name}:{h}", {"old_hash": prior[0], "new_hash": block_hash})
        if prior and prior[0] == block_hash:
            if fetched:
                db.execute("UPDATE observations SET previous_hash=?,supply_zat=? WHERE node=? AND height=? AND hash=?",
                           (parent, str(supply) if supply is not None else None, name, h, block_hash))
        else:
            db.execute("INSERT OR IGNORE INTO observations(observed_at,node,height,hash,previous_hash,supply_zat) VALUES(?,?,?,?,?,?)",
                       (stamp(), name, h, block_hash, parent, str(supply) if supply is not None else None))
    db.execute("INSERT INTO scans(observed_at,node,height,tip_hash) VALUES(?,?,?,?)", (stamp(), name, height, rows[-1][1]))
    return [row[1] for row in rows]


def audit(db, config):
    results = {}
    for node in config["nodes"]:
        try:
            results[node["name"]] = scan_node(db, node, config)
        except (OSError, TimeoutError, ValueError, KeyError, RuntimeError) as exc:
            event(db, "node_unavailable", node["name"], {"error": str(exc)})
            results[node["name"]] = None
        db.commit()
    good = {name: hashes for name, hashes in results.items() if hashes is not None}
    if len(good) >= 2:
        common_height = min(len(hashes) for hashes in good.values()) - 1
        values = {name: hashes[common_height] for name, hashes in good.items()}
        if len(set(values.values())) > 1:
            event(db, "network_disagreement", str(common_height), values)
    db.commit()
    return {name: (len(hashes) - 1 if hashes is not None else None) for name, hashes in results.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("once", "run", "status"))
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument("--db", type=Path, default=Path("data/history.sqlite3"))
    args = parser.parse_args()
    if args.mode == "status":
        db = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=5)
        rows = db.execute("SELECT node,height,tip_hash,observed_at FROM scans WHERE id IN (SELECT MAX(id) FROM scans GROUP BY node)").fetchall()
        count = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        print(json.dumps({"latest_scans": rows, "event_count": count}))
        return 0
    db = open_db(args.db)
    config = json.loads(args.config.read_text())
    if not valid_hash(config["genesis"]) or not config["nodes"] or int(config["subsidy_zat"]) <= 0:
        parser.error("invalid genesis, subsidy or node list")
    while True:
        print(json.dumps({"checked_at": stamp(), "heights": audit(db, config)}), flush=True)
        if args.mode == "once":
            return 0
        time.sleep(max(1, int(config.get("poll_seconds", 60))))


if __name__ == "__main__":
    sys.exit(main())
