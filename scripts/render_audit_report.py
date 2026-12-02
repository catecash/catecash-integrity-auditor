#!/usr/bin/env python3
import argparse
import html
import json
from pathlib import Path


def esc(value):
    return html.escape(str(value), quote=True)


def render_failure(report, provenance):
    height = int(report["target_height"])
    block_hash = report["target_hash"]
    failure = report.get("failure", {})
    references = report.get("reference_start", {})
    rows = "".join(
        f"<tr><th>{esc(name)}</th><td>{esc(item['height'])}</td><td><code>{esc(item['tip'])}</code></td></tr>"
        for name, item in sorted(references.items())
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cate Cash mainnet integrity audit — FAILED at height {esc(failure.get('height', 'unknown'))}</title>
<style>
body{{font:16px/1.55 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#18252b;background:#f9faf7}}
h1,h2{{line-height:1.15}}code{{overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.55rem;border-bottom:1px solid #ccd6d5;text-align:left;vertical-align:top}}.fail{{display:inline-block;padding:.35rem .65rem;background:#f6d7d7;color:#742020;font-weight:700}}.note{{border-left:4px solid #9f3030;padding:.5rem 1rem;background:#fff0f0}}footer{{margin:3rem 0;color:#52636a;font-size:.9rem}}
</style></head><body>
<nav><a href="../">All integrity audits</a> · <a href="https://github.com/catecash/catecash-integrity-auditor">Audit source</a></nav>
<h1>Cate Cash mainnet integrity audit</h1><p class="fail">FAILED</p>
<p>A fresh empty-state Cate Cash Zebra verifier did <strong>not</strong> accept the full canonical chain through fixed snapshot height <strong>{height:,}</strong>, block <code>{esc(block_hash)}</code>. No passing audit is claimed.</p>
<h2>First consensus failure</h2><table>
<tr><th>Last accepted height</th><td>{esc(report.get('validated_through_height'))}</td></tr>
<tr><th>Last accepted hash</th><td><code>{esc(report.get('validated_through_hash'))}</code></td></tr>
<tr><th>Rejected height</th><td>{esc(failure.get('height'))}</td></tr>
<tr><th>Rejected block hash</th><td><code>{esc(failure.get('block_hash'))}</code></td></tr>
<tr><th>Failure</th><td><code>{esc(failure.get('kind'))}</code></td></tr>
<tr><th>Block difficulty bits</th><td><code>{esc(failure.get('block_difficulty_bits'))}</code></td></tr>
<tr><th>Verifier expected bits</th><td><code>{esc(failure.get('expected_difficulty_bits'))}</code></td></tr>
</table>
<p class="note">Both independently hosted read-only reference nodes reported the same rejected block hash at height {esc(failure.get('height'))}. The raw canonical block was fetched read-only from one agreed reference and submitted only to the isolated verifier. Zebra's <code>submitblock</code> implementation deserialized it and called the same <code>block_verifier_router</code> consensus <code>Commit</code> path. It returned <code>rejected</code> with <code>InvalidDifficultyThreshold</code>.</p>
<h2>What this means</h2><p>The pinned current source and the live canonical chain diverge at the first rejected height. Checks after that height—including complete-chain signature, value-balance, amount, and double-spend validation—could not be completed. The live nodes were not changed, and this report must not be interpreted as a passing integrity audit.</p>
<h2>Fixed evidence</h2><table>
<tr><th>Audit target height</th><td>{height:,}</td></tr><tr><th>Audit target hash</th><td><code>{esc(block_hash)}</code></td></tr>
<tr><th>Run started</th><td>{esc(report['started_at'])}</td></tr><tr><th>Run finished</th><td>{esc(report['finished_at'])}</td></tr>
<tr><th>Verifier image ID</th><td><code>{esc(report['image_id'])}</code></td></tr><tr><th>Verifier binary SHA-256</th><td><code>{esc(provenance['binary_sha256'])}</code></td></tr>
<tr><th>Cate Cash Zebra source commit</th><td><code>{esc(provenance['zebra_source_commit'])}</code></td></tr><tr><th>Auditor source commit</th><td><code>{esc(provenance['auditor_source_commit'])}</code></td></tr>
</table>
<h2>Reference snapshots</h2><table><tr><th>Reference</th><th>Observed height</th><th>Observed tip</th></tr>{rows}</table>
<h2>Method and limitations</h2><p>The verifier began with an empty state, checkpoint sync disabled, and mining disabled. P2P replay accepted genesis through height {esc(report.get('validated_through_height'))}. After P2P stalled at the same boundary across trusted peers, the rejected block was tested through the isolated verifier's full consensus RPC path. Public evidence omits endpoints, credentials, private topology, and raw logs.</p>
<p class="note"><strong>Scope:</strong> this failure is evidence about the pinned source and fixed canonical snapshot. The root cause is unestablished: this audit does not determine whether historical live-chain software or parameters, the current source, or another factor is responsible. It makes no claim about blocks after the rejection.</p>
<footer>Generated by catecash-integrity-auditor. This immutable result is intentionally marked FAILED.</footer>
</body></html>"""


def render(report, provenance):
    if report.get("status") == "failed":
        return render_failure(report, provenance)
    if report.get("status") != "passed":
        raise ValueError("audit status must be passed or failed")
    height = int(report["target_height"])
    block_hash = report["target_hash"]
    counts = report["transaction_counts"]
    scans = report["scan_heights"]
    references = report["reference_start"]
    events = report.get("events", [])
    bad_events = [event for event in events if event["kind"] in {
        "wrong_network", "wrong_genesis", "broken_parent_link",
        "supply_bound_exceeded", "network_disagreement", "node_unavailable",
        "tip_changed_during_scan", "chain_reset_or_rollback", "historical_replacement",
    }]
    if bad_events:
        raise ValueError("refusing to render an audit with negative events")
    rows = "".join(
        f"<tr><th>{esc(name)}</th><td>{esc(item['height'])}</td><td><code>{esc(item['tip'])}</code></td></tr>"
        for name, item in sorted(references.items())
    )
    scan_rows = "".join(
        f"<tr><th>{esc(name)}</th><td>{esc(value)}</td></tr>"
        for name, value in sorted(scans.items())
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cate Cash mainnet integrity audit — height {height:,}</title>
<style>
body{{font:16px/1.55 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#18252b;background:#f9faf7}}
h1,h2{{line-height:1.15}}code{{overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.55rem;border-bottom:1px solid #ccd6d5;text-align:left;vertical-align:top}}.pass{{display:inline-block;padding:.35rem .65rem;background:#d9f1df;color:#164c28;font-weight:700}}.note{{border-left:4px solid #b08a32;padding:.5rem 1rem;background:#fff8df}}footer{{margin:3rem 0;color:#52636a;font-size:.9rem}}
</style></head><body>
<nav><a href="../">All integrity audits</a> · <a href="https://github.com/catecash/catecash-integrity-auditor">Audit source</a></nav>
<h1>Cate Cash mainnet integrity audit</h1><p class="pass">PASSED</p>
<p>A fresh empty-state Cate Cash Zebra verifier replayed the canonical chain from compiled genesis through fixed snapshot height <strong>{height:,}</strong>, block <code>{esc(block_hash)}</code>. Two separately hosted read-only RPC reference nodes and the fresh verifier agreed on that block.</p>
<h2>What passed</h2><ul>
<li><strong>Fresh consensus replay:</strong> checkpoint sync was disabled and the verifier logged a maximum semantic checkpoint height of {esc(report['semantic_checkpoint_height'])}. Blocks after compiled genesis followed Zebra's semantic validation path.</li>
<li><strong>Signatures and spends:</strong> the semantic transaction verifier accepted scripts, signatures, shielded proofs where present, and input availability for every canonical block in scope. Input availability and state commitment prevent an accepted input from being spent twice in the replayed chain.</li>
<li><strong>Amounts and value balance:</strong> transaction value balances, coinbase subsidy, and fees were accepted under the consensus rules implemented by the pinned image. The structural scan also found no supply-bound violation.</li>
<li><strong>Chain agreement:</strong> genesis, parent links, and the fixed-height block hash agreed across both reference nodes and the fresh verifier. No negative structural event was recorded.</li>
</ul>
<h2>Fixed evidence</h2><table>
<tr><th>Snapshot height</th><td>{height:,}</td></tr><tr><th>Snapshot hash</th><td><code>{esc(block_hash)}</code></td></tr>
<tr><th>Run started</th><td>{esc(report['started_at'])}</td></tr><tr><th>Run finished</th><td>{esc(report['finished_at'])}</td></tr>
<tr><th>Coinbase transactions</th><td>{esc(counts['coinbase'])}</td></tr><tr><th>Non-coinbase transactions</th><td>{esc(counts['non_coinbase'])}</td></tr><tr><th>Total canonical transactions</th><td>{esc(counts['total'])}</td></tr>
<tr><th>Verifier image ID</th><td><code>{esc(report['image_id'])}</code></td></tr><tr><th>Verifier binary SHA-256</th><td><code>{esc(provenance['binary_sha256'])}</code></td></tr>
<tr><th>Cate Cash Zebra source commit</th><td><code>{esc(provenance['zebra_source_commit'])}</code></td></tr><tr><th>Auditor source commit</th><td><code>{esc(provenance['auditor_source_commit'])}</code></td></tr>
</table>
<h2>Reference snapshots</h2><table><tr><th>Reference</th><th>Start height</th><th>Start tip</th></tr>{rows}</table>
<h2>Full structural scan coverage</h2><table><tr><th>Scanner</th><th>Highest scanned height</th></tr>{scan_rows}</table>
<h2>Method and limitations</h2>
<p>The verifier started with an empty state, mining disabled, one trusted P2P seed, and RPC bound to host loopback. Live nodes were queried read-only. The public report intentionally omits private endpoints, cookies, topology, and verifier logs.</p>
<p class="note"><strong>Scope:</strong> this is strong evidence that the pinned Cate Cash Zebra implementation accepted the agreed canonical chain through the fixed snapshot. It is not an independent consensus implementation or a proof that the software is bug-free. Compiled genesis is the trust anchor; full semantic replay begins at height 1. Orphaned blocks, mempool transactions, wallet-local history, and blocks mined after the snapshot are outside scope.</p>
<footer>Generated by catecash-integrity-auditor. Evidence is immutable for the height and hash shown above.</footer>
</body></html>"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provenance", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    provenance = json.loads(args.provenance.read_text())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(report, provenance))


if __name__ == "__main__":
    main()
