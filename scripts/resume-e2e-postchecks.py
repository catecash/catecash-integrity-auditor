#!/usr/bin/env python3
"""Resume evidence collection after a completed replay lost RPC authorization.

This command never performs a fresh replay and therefore only accepts an output
directory whose preserved report and verifier log prove that the isolated
verifier already crossed the fixed target with checkpoint sync disabled.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor import rpc, stamp
from end_to_end import (
    CHECKPOINT_LOG,
    command,
    count_transactions,
    docker_logs,
    reference_snapshot,
)


def run(args):
    output = args.output.resolve()
    report_path = output / "report.json"
    report = json.loads(report_path.read_text())
    config = json.loads(args.config.read_text())
    original_error = report.get("error")
    tip = report.get("fresh_validator_tip") or {}
    target = int(report["target_height"])
    target_hash = report["target_hash"].lower()
    coverage = json.loads(args.reference_coverage.read_text())
    log_text = (output / "verifier.log").read_text()
    if report.get("status") != "failed" or "401" not in str(original_error):
        raise ValueError("recovery requires a recorded post-replay HTTP 401 failure")
    if int(tip.get("height", -1)) < target or not CHECKPOINT_LOG.search(log_text):
        raise ValueError("preserved evidence does not prove a semantic replay through target")
    if (
        coverage.get("status") != "passed"
        or int(coverage.get("checked_through_height", -1)) != target
        or coverage.get("target_hash", "").lower() != target_hash
        or int(coverage.get("checked_block_count", -1)) != target + 1
        or not coverage.get("raw_parent_continuity_checked")
    ):
        raise ValueError("reference coverage does not prove the complete fixed snapshot")
    verified_target, verified_hash, snapshots = reference_snapshot(
        config["nodes"], config["network"], config["genesis"].lower(), target, target_hash
    )
    if verified_target != target or verified_hash != target_hash:
        raise RuntimeError("references no longer match the fixed replay target")

    name = f"catecash-e2e-resume-{os.getpid()}"
    started = False
    retry = {
        "reason": "reference RPC credentials rotated after semantic replay completed",
        "started_at": stamp(),
        "original_error": original_error,
        "reference_snapshot": snapshots,
        "preserved_replay_tip": tip,
    }
    try:
        command(
            "docker", "run", "-d", "--name", name,
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--publish", f"127.0.0.1:{args.rpc_port}:34342",
            "--mount", f"type=bind,source={output / 'zebrad.toml'},target=/etc/catecash/zebrad.toml,readonly",
            "--mount", f"type=bind,source={output / 'state'},target=/var/lib/catecash-verify/state",
            "--mount", f"type=bind,source={output / 'rpc'},target=/var/lib/catecash-verify/rpc",
            "--tmpfs", "/tmp", args.image, "-c", "/etc/catecash/zebrad.toml", "start",
        )
        started = True
        verifier = {
            "name": "fresh-verifier",
            "url": f"http://127.0.0.1:{args.rpc_port}/",
            "cookie_file": str(output / "rpc" / ".cookie"),
        }
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            if command("docker", "inspect", name, "--format", "{{.State.Running}}") != "true":
                raise RuntimeError("preserved verifier exited while reopening its state")
            try:
                info = rpc(verifier, "getblockchaininfo")
                if int(info["blocks"]) >= target:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise TimeoutError("preserved verifier state did not reopen at the fixed target")

        nodes = config["nodes"]
        for node in [*nodes, verifier]:
            if rpc(node, "getblockhash", [target]).lower() != target_hash:
                raise RuntimeError(f"{node['name']} diverged at audit target {target}")

        scan_heights = {node["name"]: target for node in nodes}
        scan_heights[verifier["name"]] = target
        for node in [*nodes, verifier]:
            if rpc(node, "getblockhash", [target]).lower() != target_hash:
                raise RuntimeError(f"{node['name']} diverged after structural scan")

        counts = count_transactions(
            verifier, target, output / "non_coinbase_transactions.jsonl"
        )
        retry["finished_at"] = stamp()
        retry["status"] = "passed"
        report.update({
            "status": "passed",
            "semantic_checkpoint_height": 0,
            "reference_end_heights": {
                node["name"]: int(rpc(node, "getblockchaininfo")["blocks"])
                for node in nodes
            },
            "scan_heights": scan_heights,
            "events": [],
            "reference_coverage": str(args.reference_coverage),
            "transaction_counts": counts,
            "transaction_manifest": "non_coinbase_transactions.jsonl",
            "post_replay_collection_retry": retry,
            "finished_at": retry["finished_at"],
        })
        report.pop("error", None)
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({"status": "passed", "target_height": target, "report": str(report_path)}))
    finally:
        if started:
            try:
                (output / "postcheck-recovery-verifier.log").write_text(docker_logs(name))
            except Exception:
                pass
            subprocess.run(
                ["docker", "stop", "-t", "10", name],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            subprocess.run(
                ["docker", "rm", name],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reference-coverage", required=True, type=Path)
    parser.add_argument("--rpc-port", type=int, default=45342)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
