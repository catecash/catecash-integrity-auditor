#!/usr/bin/env python3
"""Feed canonical raw blocks to an isolated Zebra through its consensus RPC path."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auditor import rpc, stamp, valid_hash


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--verifier-url", required=True)
    parser.add_argument("--verifier-cookie", required=True, type=Path)
    parser.add_argument("--start-height", required=True, type=int)
    parser.add_argument("--target-height", required=True, type=int)
    parser.add_argument("--target-hash", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.start_height < 1 or args.target_height < args.start_height:
        parser.error("invalid height range")
    if not valid_hash(args.target_hash):
        parser.error("target hash must be 64 lowercase hexadecimal characters")
    if args.output.exists():
        raise SystemExit("refusing to overwrite an existing feed manifest")

    config = json.loads(args.config.read_text())
    matches = [node for node in config["nodes"] if node["name"] == args.reference]
    if len(matches) != 1:
        raise SystemExit("reference must name exactly one configured node")
    reference = matches[0]
    verifier = {
        "name": "isolated-verifier",
        "url": args.verifier_url,
        "cookie_file": str(args.verifier_cookie),
    }
    if rpc(reference, "getblockhash", [args.target_height]).lower() != args.target_hash:
        raise SystemExit("reference no longer matches the fixed audit target")
    verifier_info = rpc(verifier, "getblockchaininfo")
    current = int(verifier_info["blocks"])
    if current != args.start_height - 1:
        raise SystemExit(
            f"isolated verifier is at {current}, expected {args.start_height - 1}"
        )

    digest = hashlib.sha256()
    first_hash = None
    for height in range(args.start_height, args.target_height + 1):
        expected_hash = rpc(reference, "getblockhash", [height]).lower()
        if not valid_hash(expected_hash):
            raise RuntimeError(f"invalid reference hash at height {height}")
        raw_block = rpc(reference, "getblock", [expected_hash, 0])
        if not isinstance(raw_block, str) or len(raw_block) % 2:
            raise RuntimeError(f"invalid raw block at height {height}")
        response = rpc(verifier, "submitblock", [raw_block])
        if response is not None:
            raise RuntimeError(f"submitblock rejected height {height}: {response}")
        committed_hash = rpc(verifier, "getblockhash", [height]).lower()
        if committed_hash != expected_hash:
            raise RuntimeError(f"isolated verifier hash mismatch at height {height}")
        first_hash = first_hash or committed_hash
        digest.update(f"{height} {committed_hash}\n".encode())
        if height % 100 == 0 or height == args.target_height:
            print(json.dumps({"fed_height": height, "target_height": args.target_height}), flush=True)

    manifest = {
        "started_from_height": args.start_height,
        "finished_at": stamp(),
        "target_height": args.target_height,
        "target_hash": args.target_hash,
        "first_hash": first_hash,
        "verified_block_count": args.target_height - args.start_height + 1,
        "height_hash_manifest_sha256": digest.hexdigest(),
        "reference": args.reference,
        "transport": "read-only reference getblock plus isolated-verifier submitblock",
        "consensus_path": "zebra RPC submitblock to block_verifier_router Commit",
    }
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
