#!/usr/bin/env python3
import argparse
import html
import json
from pathlib import Path


def esc(value):
    return html.escape(str(value), quote=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    current = report["current_source_failure"]
    historical = report["historical_replay"]
    coverage = report["reference_coverage"]
    cutover = report.get("difficulty_cutover_evidence")
    if historical.get("status") != "passed" or coverage.get("status") != "passed":
        raise SystemExit("expanded report requires completed historical replay and reference coverage")
    failure = current["failure"]
    target = report["target_height"]
    target_hash = report["target_hash"]
    cause = ""
    retry_note = ""
    root_sentence = "The root cause was not established by the initial failure run."
    if cutover:
        root_sentence = "Follow-up source and arithmetic checks identify the missing NU7 cutover in current main as the rule mismatch."
        cause = f'''<h2>Difficulty-cutover root cause</h2><div class="fail"><strong>Identified source/rule mismatch.</strong> Current <code>main</code> is an ancestor of the historical cutover commit and applies DigiShield at height {esc(cutover['activation_height'])}; the live chain and historical rules apply NU7. At the activation block, canonical and NU7 bits are <code>{esc(cutover['canonical_bits'])}</code>, while the current-source DigiShield counterfactual is <code>{esc(cutover['digishield_counterfactual_bits'])}</code>.</div>
<p>The arithmetic check uses static archive commit <code>{esc(cutover['archive_commit'])}</code> with verified parent linkage. All {esc(cutover['digishield_matches_before'])} blocks immediately before activation match DigiShield, and all {esc(cutover['nu7_matches_from_activation'])} blocks from activation match NU7. This arithmetic/source finding is distinct from the full historical consensus replay.</p>'''
    if historical.get("post_replay_collection_retry"):
        retry_note = "<p>After the semantic replay crossed the fixed target, both read-only reference RPC credentials rotated during evidence collection. The preserved isolated verifier state was reopened after a credential refresh; the fixed target/hash, complete reference manifest, structural results, and transaction enumeration were then rechecked successfully. No consensus rejection occurred during this retry.</p>"
    page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cate Cash expanded mainnet audit — target {target:,}</title><style>body{{font:16px/1.55 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#18252b;background:#f9faf7}}h1,h2{{line-height:1.15}}code{{overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.55rem;border-bottom:1px solid #ccd6d5;text-align:left;vertical-align:top}}.warn{{display:inline-block;padding:.35rem .65rem;background:#fff0c7;color:#6b4600;font-weight:700}}.fail{{border-left:4px solid #9f3030;padding:.7rem 1rem;background:#fff0f0}}.pass{{border-left:4px solid #2f7a46;padding:.7rem 1rem;background:#edf8f0}}footer{{margin:3rem 0;color:#52636a;font-size:.9rem}}</style></head><body>
<nav><a href="../">All integrity audits</a> · <a href="https://github.com/catecash/catecash-integrity-auditor">Audit source</a></nav>
<h1>Cate Cash expanded mainnet audit</h1><p class="warn">COMPLETED WITH CURRENT-SOURCE FAILURE</p>
<p>The fixed snapshot is height <strong>{target:,}</strong>, block <code>{esc(target_hash)}</code>. Coverage continued through the full target, but the current <code>main</code> source did not accept the whole live chain.</p>
<h2>Current-source result</h2><div class="fail"><strong>FAILED at height {esc(failure['height'])}.</strong> Both reference nodes reported block <code>{esc(failure['block_hash'])}</code>. The current-source verifier rejected its difficulty bits <code>{esc(failure['block_difficulty_bits'])}</code>, expecting <code>{esc(failure['expected_difficulty_bits'])}</code>. {root_sentence}</div>
<table><tr><th>Current source commit</th><td><code>{esc(report['provenance']['current']['zebra_source_commit'])}</code></td></tr><tr><th>Current verifier binary SHA-256</th><td><code>{esc(report['provenance']['current']['binary_sha256'])}</code></td></tr><tr><th>Network</th><td>{esc(report['chain_config']['network'])}</td></tr><tr><th>Compiled genesis</th><td><code>{esc(report['chain_config']['genesis'])}</code></td></tr></table>
{cause}
<h2>Historical cutover-rules replay</h2><div class="pass"><strong>PASSED through height {target:,}.</strong> A fresh empty-state verifier using the historical NU7-at-25,250 rules replayed from compiled genesis with checkpoint sync disabled and agreed on the fixed target hash.</div>
<table><tr><th>Historical rules commit</th><td><code>{esc(report['provenance']['historical_rules_commit'])}</code></td></tr><tr><th>Arm64 build commit</th><td><code>{esc(report['provenance']['historical_build_commit'])}</code></td></tr><tr><th>Replay binary SHA-256</th><td><code>{esc(report['provenance']['historical_binary_sha256'])}</code></td></tr><tr><th>Reference binary SHA-256</th><td><code>{esc(report['provenance']['reference_binary_sha256'])}</code> (identical on both references)</td></tr><tr><th>Canonical transactions replayed</th><td>{esc(historical['transaction_counts']['total'])}</td></tr></table>
{retry_note}
<h2>Checks continued through the target</h2><div class="pass">Both read-only references agreed on the canonical block hash at every height 0–{target:,}. Both references returned identical raw block bytes for every block from the current-source rejection at height {esc(coverage['raw_compare_from'])} through {target:,}; parsing those raw headers also verified parent continuity across that entire range. The manifest digest is <code>{esc(coverage['height_hash_parent_raw_manifest_sha256'])}</code>.</div>
<p>Checked {esc(coverage['checked_block_count'])} two-reference per-height hashes, including {esc(coverage['raw_compared_block_count'])} two-reference raw blocks after the rejection. Historical consensus replay validated parent continuity from genesis and counted {esc(historical['transaction_counts']['total'])} canonical transactions. This includes the user-requested earlier boundary 28,975 and continues to 29,006.</p>
<h2>Scope and limitations</h2><p>The historical replay uses the same consensus rules as the live reference build: the exact reference source commit and the arm64 build commit have no Rust, Cargo, chain, consensus, state, or node-source differences; intervening changes are documentation and deployment files. It is not an independent consensus implementation. Two-reference hash/raw-byte agreement is structural evidence, not a substitute for consensus validation. Exact raw-byte comparison begins at the rejection height; earlier blocks have two-reference per-height hash agreement plus the historical full consensus replay. The current-source compatibility failure remains and is not hidden by the historical pass.</p>
<p>Live nodes were queried read-only. Endpoints, cookies, private topology, and raw logs are intentionally omitted.</p><footer>Generated by catecash-integrity-auditor. Immutable for the height and hash shown.</footer></body></html>'''
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page)


if __name__ == "__main__":
    main()
