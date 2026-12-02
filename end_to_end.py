#!/usr/bin/env python3
"""Fresh, read-only genesis-to-tip Catecash consensus and RPC chain audit.

Requires Docker, a Catecash Zebra image with the local-node RPC proxy entrypoint,
and private, host-reachable RPC URLs for the comparison nodes. No existing node
state is mounted into the verifier.
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

from auditor import audit, open_db, rpc, rpc_batch, stamp, valid_hash


CHECKPOINT_LOG = re.compile(r"initializing block verifier router[^\n]*max_checkpoint_height=Height\(0\)")
BAD_EVENTS = {
    "wrong_network", "wrong_genesis", "broken_parent_link",
    "supply_bound_exceeded", "network_disagreement", "node_unavailable",
    "tip_changed_during_scan", "chain_reset_or_rollback", "historical_replacement",
}


def command(*args, timeout=30):
    result = subprocess.run(args, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args[:3])} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def docker_logs(name, tail=None):
    call = ["docker", "logs"] + (["--tail", str(tail)] if tail else []) + [name]
    result = subprocess.run(call, check=True, text=True,
                            capture_output=True, timeout=30)
    return result.stdout + result.stderr


def config_text(seed):
    # JSON strings have the same quoting rules needed for these TOML values.
    return "\n".join([
        "[network]", 'network = "CatecashMainnet"',
        'listen_addr = "127.0.0.1:34334"',
        f"initial_testnet_peers = [{json.dumps(seed)}]",
        "peerset_initial_target_size = 1", "cache_dir = false", "",
        "[consensus]", "checkpoint_sync = false", "",
        "[state]", 'cache_dir = "/var/lib/catecash-verify/state"', "",
        "[rpc]", 'listen_addr = "127.0.0.1:34352"',
        "enable_cookie_auth = true",
        'cookie_dir = "/var/lib/catecash-verify/rpc"', "",
        "[mining]", "internal_miner = false", "",
    ])


def reference_snapshot(nodes, expected_network, expected_genesis,
                       fixed_height=None, fixed_hash=None):
    snapshots = {}
    for node in nodes:
        info = rpc(node, "getblockchaininfo")
        if info["chain"] != expected_network:
            raise RuntimeError(f"{node['name']}: wrong network {info['chain']}")
        if rpc(node, "getblockhash", [0]).lower() != expected_genesis:
            raise RuntimeError(f"{node['name']}: wrong genesis")
        snapshots[node["name"]] = {"height": int(info["blocks"]),
                                   "tip": info["bestblockhash"].lower()}
    target = fixed_height if fixed_height is not None else min(
        item["height"] for item in snapshots.values()
    )
    if any(item["height"] < target for item in snapshots.values()):
        raise RuntimeError(f"a reference node is below fixed target height {target}")
    hashes = {node["name"]: rpc(node, "getblockhash", [target]).lower()
              for node in nodes}
    if len(set(hashes.values())) != 1:
        raise RuntimeError(f"reference nodes disagree at height {target}: {hashes}")
    target_hash = next(iter(hashes.values()))
    if fixed_hash is not None and target_hash != fixed_hash:
        raise RuntimeError("reference nodes do not match the explicit fixed target hash")
    return target, target_hash, snapshots


def free_loopback_port(port):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))


def count_transactions(node, height, manifest_path):
    total = 0
    non_coinbase = 0
    with manifest_path.open("w") as manifest:
        for start in range(0, height + 1, 100):
            end = min(start + 100, height + 1)
            hashes = rpc_batch(node, [("getblockhash", [h]) for h in range(start, end)])
            blocks = rpc_batch(node, [("getblock", [block_hash, 1]) for block_hash in hashes])
            for expected_height, block_hash, block in zip(range(start, end), hashes, blocks):
                if block.get("height") != expected_height or block.get("hash") != block_hash:
                    raise RuntimeError(f"inconsistent transaction block at {expected_height}")
                txs = block.get("tx")
                if not isinstance(txs, list) or not txs or any(not valid_hash(tx) for tx in txs):
                    raise RuntimeError(f"missing or invalid transaction IDs at {expected_height}")
                total += len(txs)
                non_coinbase += len(txs) - 1
                for txid in txs[1:]:
                    manifest.write(json.dumps({"height": expected_height,
                                               "block_hash": block_hash, "txid": txid}) + "\n")
    return {"total": total, "coinbase": height + 1, "non_coinbase": non_coinbase}


def verify_checkpoint_log(logs):
    if not CHECKPOINT_LOG.search(logs):
        raise RuntimeError("verifier did not report max_checkpoint_height=Height(0); "
                           "full semantic validation from height 1 is unproven")


def run(args):
    args.output = args.output.resolve()
    config = json.loads(args.config.read_text())
    if config.get("network") != "catecash-mainnet" or not valid_hash(config.get("genesis")):
        raise ValueError("expected Catecash mainnet config and valid genesis")
    nodes = config.get("nodes", [])
    if len(nodes) < 2 or len({node["name"] for node in nodes}) != len(nodes):
        raise ValueError("configure at least two distinct reference nodes")
    if not args.seed or not re.fullmatch(r"[A-Za-z0-9.:-]+:[0-9]{1,5}", args.seed):
        raise ValueError("--seed must be a host:port P2P address")
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("output directory must be new or empty; fresh state is required")
    target, target_hash, initial = reference_snapshot(
        nodes, config["network"], config["genesis"].lower(),
        args.target_height, args.target_hash,
    )
    free_loopback_port(args.rpc_port)
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    args.output.chmod(0o700)
    (args.output / "state").mkdir()
    (args.output / "rpc").mkdir(mode=0o700)
    (args.output / "zebrad.toml").write_text(config_text(args.seed))
    image_id = command("docker", "image", "inspect", args.image, "--format", "{{.Id}}")
    name = f"catecash-e2e-{os.getpid()}"
    report = {"started_at": stamp(), "status": "running", "image": args.image,
              "image_id": image_id, "target_height": target, "target_hash": target_hash,
              "reference_start": initial, "fresh_state": True,
              "semantic_checkpoint_height": None, "transaction_counts": None}
    started = False
    try:
        command("docker", "run", "-d", "--rm", "--name", name,
                "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--publish", f"127.0.0.1:{args.rpc_port}:34342",
                "--mount", f"type=bind,source={args.output / 'zebrad.toml'},target=/etc/catecash/zebrad.toml,readonly",
                "--mount", f"type=bind,source={args.output / 'state'},target=/var/lib/catecash-verify/state",
                "--mount", f"type=bind,source={args.output / 'rpc'},target=/var/lib/catecash-verify/rpc",
                "--tmpfs", "/tmp", args.image, "-c", "/etc/catecash/zebrad.toml", "start")
        started = True
        verifier = {"name": "fresh-verifier", "url": f"http://127.0.0.1:{args.rpc_port}/",
                    "cookie_file": str(args.output / "rpc" / ".cookie")}
        deadline = time.monotonic() + args.timeout
        last_height = -1
        checkpoint_seen = False
        last_progress = time.monotonic()
        while time.monotonic() < deadline:
            logs = docker_logs(name, tail=200 if checkpoint_seen else None)
            checkpoint_seen = checkpoint_seen or bool(CHECKPOINT_LOG.search(logs))
            if not command("docker", "inspect", name, "--format", "{{.State.Running}}") == "true":
                raise RuntimeError("fresh verifier exited during sync")
            if Path(verifier["cookie_file"]).exists():
                try:
                    info = rpc(verifier, "getblockchaininfo")
                    last_height = int(info["blocks"])
                    if time.monotonic() - last_progress >= 30:
                        print(json.dumps({"sync_height": last_height, "target_height": target}),
                              flush=True)
                        last_progress = time.monotonic()
                    if info["chain"] != config["network"]:
                        raise RuntimeError("fresh verifier reports wrong network")
                    if last_height >= target:
                        if not checkpoint_seen:
                            raise RuntimeError("semantic verifier did not report checkpoint height 0")
                        if rpc(verifier, "getblockhash", [target]).lower() != target_hash:
                            raise RuntimeError("fresh verifier disagrees with reference target")
                        break
                except (OSError, TimeoutError) as exc:
                    if time.monotonic() + 5 >= deadline:
                        raise RuntimeError(f"fresh verifier RPC unavailable: {exc}") from exc
            time.sleep(args.poll_seconds)
        else:
            raise TimeoutError(f"fresh verifier reached {last_height}, target {target}")
        report["semantic_checkpoint_height"] = 0
        report["fresh_validator_tip"] = {"height": last_height,
                                         "hash": rpc(verifier, "getblockhash", [last_height]).lower()}
        report["reference_end_heights"] = {
            node["name"]: int(rpc(node, "getblockchaininfo")["blocks"]) for node in nodes}
        for node in [*nodes, verifier]:
            if rpc(node, "getblockhash", [target]).lower() != target_hash:
                raise RuntimeError(f"{node['name']} diverged at audit target {target}")
        db = open_db(args.output / "history.sqlite3")
        audit_config = {"network": config["network"], "genesis": config["genesis"],
                        "subsidy_zat": config["subsidy_zat"], "nodes": [*nodes, verifier]}
        report["scan_heights"] = audit(db, audit_config)
        report["events"] = [dict(kind=kind, subject=subject, details=json.loads(details))
                            for kind, subject, details in db.execute("SELECT kind,subject,details FROM events ORDER BY id")]
        db.close()
        if any(height is None or height < target for height in report["scan_heights"].values()):
            raise RuntimeError("one or more structural scans did not reach the target")
        if any(item["kind"] in BAD_EVENTS for item in report["events"]):
            raise RuntimeError("structural scan reported a chain error or disagreement")
        for node in [*nodes, verifier]:
            if rpc(node, "getblockhash", [target]).lower() != target_hash:
                raise RuntimeError(f"{node['name']} diverged after structural scan")
        report["transaction_counts"] = count_transactions(
            verifier, target, args.output / "non_coinbase_transactions.jsonl")
        report["transaction_manifest"] = "non_coinbase_transactions.jsonl"
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
    finally:
        if started:
            try:
                (args.output / "verifier.log").write_text(docker_logs(name))
            except Exception as exc:
                report["log_error"] = str(exc)
            try:
                subprocess.run(["docker", "stop", "-t", "10", name], capture_output=True,
                               text=True, timeout=30)
            except Exception as exc:
                report["stop_error"] = str(exc)
        report["finished_at"] = stamp()
        (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="host-reachable auditor config")
    parser.add_argument("--seed", required=True, help="trusted mainnet P2P host:port")
    parser.add_argument("--image", default="catecash-zebra-local:mainnet")
    parser.add_argument("--output", required=True, type=Path, help="new private output directory")
    parser.add_argument("--rpc-port", type=int, default=45342)
    parser.add_argument("--target-height", type=int)
    parser.add_argument("--target-hash")
    parser.add_argument("--timeout", type=int, default=3600, help="fresh sync deadline in seconds")
    parser.add_argument("--poll-seconds", type=int, default=5)
    args = parser.parse_args()
    if not (1 <= args.rpc_port <= 65535) or args.timeout <= 0 or args.poll_seconds <= 0:
        parser.error("RPC port, timeout and poll interval must be positive")
    if (args.target_height is None) != (args.target_hash is None):
        parser.error("--target-height and --target-hash must be used together")
    if args.target_height is not None and (args.target_height < 0 or not valid_hash(args.target_hash)):
        parser.error("invalid explicit target height or hash")
    try:
        result = run(args)
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps({"status": result["status"], "report": str(args.output / 'report.json'),
                      "target_height": result["target_height"],
                      "error": result.get("error")}, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
