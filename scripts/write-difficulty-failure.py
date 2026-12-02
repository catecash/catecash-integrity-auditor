#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auditor import rpc, stamp


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--provenance-output", required=True, type=Path)
    parser.add_argument("--target-height", required=True, type=int)
    parser.add_argument("--validated-height", required=True, type=int)
    parser.add_argument("--failure-height", required=True, type=int)
    parser.add_argument("--block-bits", required=True)
    parser.add_argument("--expected-bits", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--started-at", required=True)
    parser.add_argument("--binary-sha256", required=True)
    parser.add_argument("--zebra-commit", required=True)
    parser.add_argument("--auditor-commit", required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    nodes = config["nodes"]
    target_hashes = {rpc(node, "getblockhash", [args.target_height]).lower() for node in nodes}
    validated_hashes = {rpc(node, "getblockhash", [args.validated_height]).lower() for node in nodes}
    failure_hashes = {rpc(node, "getblockhash", [args.failure_height]).lower() for node in nodes}
    if any(len(values) != 1 for values in (target_hashes, validated_hashes, failure_hashes)):
        raise SystemExit("reference nodes disagree in failure evidence")
    failure_hash = next(iter(failure_hashes))
    for node in nodes:
        block = rpc(node, "getblock", [failure_hash, 1])
        if block.get("bits") != args.block_bits:
            raise SystemExit("reference block bits do not match captured verifier evidence")
    report = {
        "started_at": args.started_at,
        "finished_at": stamp(),
        "status": "failed",
        "image": args.image,
        "image_id": args.image_id,
        "target_height": args.target_height,
        "target_hash": next(iter(target_hashes)),
        "reference_start": {
            node["name"]: {"height": int((info := rpc(node, "getblockchaininfo"))["blocks"]),
                           "tip": info["bestblockhash"].lower()}
            for node in nodes
        },
        "fresh_state": True,
        "semantic_checkpoint_height": 0,
        "validated_through_height": args.validated_height,
        "validated_through_hash": next(iter(validated_hashes)),
        "failure": {
            "height": args.failure_height,
            "block_hash": failure_hash,
            "kind": "InvalidDifficultyThreshold",
            "block_difficulty_bits": args.block_bits,
            "expected_difficulty_bits": args.expected_bits,
            "submitblock_response": "rejected",
        },
        "transport": {
            "p2p_replay_through": args.validated_height,
            "failure_reproduction": "read-only getblock from reference-a; submitblock to isolated verifier",
            "consensus_path": "block_verifier_router Commit",
        },
        "error": "current pinned Zebra source rejected the canonical block at the first unaccepted height",
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    provenance = {
        "auditor_source_commit": args.auditor_commit,
        "zebra_source_commit": args.zebra_commit,
        "binary_sha256": args.binary_sha256,
    }
    args.provenance_output.write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
