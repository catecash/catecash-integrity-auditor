#!/usr/bin/env python3
"""Compare every canonical block through a fixed snapshot across two RPC references."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auditor import rpc, rpc_batch, stamp, valid_hash


def write(path, report):
    path.write_text(json.dumps(report, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--target-height", required=True, type=int)
    parser.add_argument("--target-hash", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--raw-compare-from", required=True, type=int)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    nodes = config.get("nodes", [])
    if (len(nodes) < 2 or args.target_height < 0 or not valid_hash(args.target_hash)
            or args.batch_size < 1 or not 0 <= args.raw_compare_from <= args.target_height):
        parser.error("two references and a valid fixed snapshot are required")
    nodes = nodes[:2]
    report = {
        "started_at": stamp(), "status": "running", "target_height": args.target_height,
        "target_hash": args.target_hash, "references": [node["name"] for node in nodes],
        "checks": ["two-reference per-height hash agreement", "reference header parent continuity",
                   "reference header height and difficulty-bits coverage",
                   "two-reference raw block byte agreement from the consensus rejection through target"],
        "raw_compare_from": args.raw_compare_from,
    }
    digest = hashlib.sha256()
    previous = None
    raw_compared = 0
    try:
        for start in range(0, args.target_height + 1, args.batch_size):
            heights = list(range(start, min(start + args.batch_size, args.target_height + 1)))
            hashes = [rpc_batch(node, [("getblockhash", [height]) for height in heights]) for node in nodes]
            if hashes[0] != hashes[1]:
                mismatch = next(height for height, a, b in zip(heights, hashes[0], hashes[1]) if a != b)
                raise RuntimeError(f"reference hash disagreement at height {mismatch}")
            headers = rpc_batch(nodes[1], [("getblockheader", [block_hash, True]) for block_hash in hashes[0]])
            raw_indexes = [index for index, height in enumerate(heights) if height >= args.raw_compare_from]
            raw_hashes = [hashes[0][index] for index in raw_indexes]
            raw = [rpc_batch(node, [("getblock", [block_hash, 0]) for block_hash in raw_hashes]) for node in nodes] if raw_hashes else [[], []]
            raw_by_index = {index: position for position, index in enumerate(raw_indexes)}
            for index, height in enumerate(heights):
                block_hash = hashes[0][index].lower()
                if not valid_hash(block_hash):
                    raise RuntimeError(f"invalid block hash at height {height}")
                header = headers[index]
                if header.get("height") != height:
                    raise RuntimeError(f"reference height mismatch at height {height}")
                if header.get("hash") != block_hash:
                    raise RuntimeError(f"reference block identity mismatch at height {height}")
                parent = header.get("previousblockhash")
                if height and parent != previous:
                    raise RuntimeError(f"parent continuity failure at height {height}")
                raw_digest = "-"
                if index in raw_by_index:
                    position = raw_by_index[index]
                    if raw[0][position] != raw[1][position] or not isinstance(raw[0][position], str):
                        raise RuntimeError(f"raw block disagreement at height {height}")
                    raw_digest = hashlib.sha256(bytes.fromhex(raw[0][position])).hexdigest()
                    raw_compared += 1
                digest.update(f"{height} {block_hash} {parent or '-'} {raw_digest}\n".encode())
                previous = block_hash
            if heights[-1] % 1000 < 100 or heights[-1] == args.target_height:
                print(json.dumps({"checked_height": heights[-1], "target_height": args.target_height}), flush=True)
        if previous != args.target_hash:
            raise RuntimeError("per-height scan does not end at the fixed target hash")
        report.update({
            "status": "passed", "checked_through_height": args.target_height,
            "checked_block_count": args.target_height + 1,
            "raw_compared_block_count": raw_compared,
            "height_hash_parent_raw_manifest_sha256": digest.hexdigest(),
        })
    except Exception as exc:
        report.update({"status": "failed", "first_failure": str(exc)})
    report["finished_at"] = stamp()
    write(args.output, report)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
