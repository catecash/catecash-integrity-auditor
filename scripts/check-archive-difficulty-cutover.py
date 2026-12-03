#!/usr/bin/env python3
"""Check the Cate Cash difficulty cutover using a pinned static HTML archive."""

import argparse
import html
import json
import re
import subprocess
from pathlib import Path


POW_LIMIT = int("0fffff" + "00" * 29, 16)
FIELD = re.compile(r"<tr><th>([^<]+)</th><td><code>([^<]+)</code></td></tr>")


def target(bits):
    value = int(bits, 16)
    size, mantissa = value >> 24, value & 0x7FFFFF
    if value & 0x800000 or mantissa == 0:
        raise ValueError(f"invalid compact difficulty: {bits}")
    return mantissa << (8 * (size - 3)) if size >= 3 else mantissa >> (8 * (3 - size))


def compact(value):
    size = (value.bit_length() + 7) // 8
    mantissa = value >> (8 * (size - 3)) if size >= 3 else value << (8 * (3 - size))
    if mantissa & 0x800000:
        mantissa >>= 8
        size += 1
    return f"{(size << 24) | mantissa:08x}"


def trunc_div(value, divisor):
    return value // divisor if value >= 0 else -((-value) // divisor)


def digishield(previous, parent):
    gap = previous["time"] - parent["time"]
    filtered = max(19, min(38, 25 + trunc_div(gap - 25, 8)))
    return compact(min(target(previous["bits"]) * filtered // 25, POW_LIMIT))


def median(values):
    return sorted(values)[len(values) // 2]


def nu7(headers, height):
    recent = [headers[h] for h in range(height - 1, height - 114, -1)]
    newer = median([block["time"] for block in recent[:11]])
    older = median([block["time"] for block in recent[102:113]])
    damped = 2550 + trunc_div(newer - older - 2550, 4)
    bounded = max(2142, min(3366, damped))
    mean_target = sum(target(block["bits"]) for block in recent[:102]) // 102
    return compact(min((mean_target // 2550) * bounded, POW_LIMIT))


def load(root, height):
    page = root / "blocks" / f"{height // 1000:03d}" / f"{height:07d}.html"
    fields = {key: html.unescape(value) for key, value in FIELD.findall(page.read_text())}
    return {"height": height, "hash": fields["hash"], "previousblockhash": fields.get("previousblockhash"),
            "time": int(fields["time"]), "bits": fields["bits"].lower()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--archive-commit", required=True)
    parser.add_argument("--activation-height", type=int, default=25250)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    actual_commit = subprocess.check_output(["git", "-C", str(args.archive), "rev-parse", "HEAD"], text=True).strip()
    if actual_commit != args.archive_commit:
        raise SystemExit("archive checkout does not match the pinned commit")
    start, end = args.activation_height - 113, args.activation_height + 19
    headers = {height: load(args.archive, height) for height in range(start, end + 1)}
    for height in range(start + 1, end + 1):
        if headers[height]["previousblockhash"] != headers[height - 1]["hash"]:
            raise SystemExit(f"archive parent linkage failed at height {height}")
    old_matches = new_matches = 0
    for height in range(args.activation_height - 20, args.activation_height + 20):
        expected = digishield(headers[height - 1], headers[height - 2]) if height < args.activation_height else nu7(headers, height)
        if headers[height]["bits"] != expected:
            raise SystemExit(f"difficulty mismatch at height {height}: expected {expected}, got {headers[height]['bits']}")
        if height < args.activation_height: old_matches += 1
        else: new_matches += 1
    activation = headers[args.activation_height]
    evidence = {
        "status": "passed", "archive_commit": actual_commit,
        "activation_height": args.activation_height, "activation_hash": activation["hash"],
        "canonical_bits": activation["bits"],
        "digishield_counterfactual_bits": digishield(headers[args.activation_height - 1], headers[args.activation_height - 2]),
        "nu7_expected_bits": nu7(headers, args.activation_height),
        "digishield_matches_before": old_matches, "nu7_matches_from_activation": new_matches,
        "checked_range": [args.activation_height - 20, args.activation_height + 19],
        "archive_parent_linkage_checked_range": [start, end],
    }
    args.output.write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
