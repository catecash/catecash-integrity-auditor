#!/usr/bin/env bash
set -euo pipefail

usage() { echo "usage: $0 CONFIG SEED IMAGE RULES_SOURCE BUILD_SOURCE CURRENT_FAILURE CURRENT_PROVENANCE ARCHIVE ARCHIVE_COMMIT OUTPUT HEIGHT HASH" >&2; exit 2; }
[[ $# -eq 12 ]] || usage
config="$1"; seed="$2"; image="$3"; rules_source="$4"; build_source="$5"
current_failure="$6"; current_provenance="$7"; archive="$8"; archive_commit="$9"
output="${10}"; height="${11}"; block_hash="${12}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ "$height" =~ ^[0-9]+$ && "$block_hash" =~ ^[0-9a-f]{64}$ ]] || usage
[[ -f "$current_failure" && -f "$current_provenance" ]] || usage
if [[ -e "$output" && ! -f "$output/reference-coverage.json" ]]; then
  echo "existing output does not contain reusable reference coverage" >&2
  exit 2
fi
[[ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ]] || { echo "auditor worktree is not clean" >&2; exit 1; }
python3 -m unittest -q
rules_commit="$(git -C "$rules_source" rev-parse HEAD)"
build_commit="$(git -C "$build_source" rev-parse HEAD)"
image_version="$(docker run --rm --entrypoint /usr/local/bin/zebrad "$image" --version)"
[[ "$image_version" == *"${build_commit:0:7}"* ]] || { echo "image does not identify build source" >&2; exit 1; }
git -C "$build_source" diff --quiet "$rules_commit" "$build_commit" -- \
  '*.rs' Cargo.toml Cargo.lock zebra-chain zebra-consensus zebra-state zebrad || {
  echo "historical rules and build source differ in consensus-relevant files" >&2; exit 1;
}
mkdir -p "$output"
failure_height="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["failure"]["height"])' "$current_failure")"
if [[ -f "$output/reference-coverage.json" ]]; then
  python3 - "$output/reference-coverage.json" "$height" "$block_hash" <<'PY'
import json,sys
report=json.load(open(sys.argv[1]))
if report.get('status') != 'passed' or report.get('target_height') != int(sys.argv[2]) or report.get('target_hash') != sys.argv[3]:
    raise SystemExit('existing reference coverage does not match the fixed snapshot')
print('reusing completed fixed-snapshot reference coverage')
PY
else
  python3 "$repo/scripts/check-fixed-snapshot.py" --config "$config" --target-height "$height" \
    --target-hash "$block_hash" --raw-compare-from "$failure_height" \
    --batch-size "${REFERENCE_BATCH_SIZE:-100}" --output "$output/reference-coverage.json"
fi
if [[ -f "$output/difficulty-cutover.json" ]]; then
  python3 - "$output/difficulty-cutover.json" "$archive_commit" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
if r.get('status') != 'passed' or r.get('archive_commit') != sys.argv[2]:
    raise SystemExit('existing difficulty cutover evidence does not match the pinned archive')
print('reusing completed difficulty-cutover evidence')
PY
else
  python3 "$repo/scripts/check-archive-difficulty-cutover.py" --archive "$archive" \
    --archive-commit "$archive_commit" --output "$output/difficulty-cutover.json"
fi
if [[ -f "$output/historical-replay/report.json" ]]; then
  replay_status="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status"))' "$output/historical-replay/report.json")"
  if [[ "$replay_status" == passed ]]; then
    echo "reusing completed historical replay"
  else
    python3 "$repo/scripts/resume-e2e-postchecks.py" --config "$config" --image "$image" \
      --rpc-port "${AUDIT_RPC_PORT:-45360}" --reference-coverage "$output/reference-coverage.json" \
      --output "$output/historical-replay"
  fi
else
  python3 "$repo/end_to_end.py" --config "$config" --seed "$seed" --image "$image" \
    --rpc-port "${AUDIT_RPC_PORT:-45360}" --target-height "$height" --target-hash "$block_hash" \
    --timeout "${AUDIT_TIMEOUT:-7200}" \
    --output "$output/historical-replay"
fi
python3 - "$current_failure" "$current_provenance" "$output/historical-replay/report.json" "$output/reference-coverage.json" \
  "$output/difficulty-cutover.json" "$output/expanded-report.json" "$rules_commit" "$build_commit" "$image" "$config" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path
current=json.loads(Path(sys.argv[1]).read_text()); current_provenance=json.loads(Path(sys.argv[2]).read_text())
historical=json.loads(Path(sys.argv[3]).read_text()); coverage=json.loads(Path(sys.argv[4]).read_text())
cutover=json.loads(Path(sys.argv[5]).read_text())
if historical.get('status') != 'passed' or coverage.get('status') != 'passed':
    raise SystemExit('expanded checks did not complete')
if cutover.get('status') != 'passed': raise SystemExit('difficulty cutover evidence did not pass')
binary_hash=subprocess.check_output(['docker','run','--rm','--entrypoint','sha256sum',sys.argv[9],'/usr/local/bin/zebrad'],text=True).split()[0]
config=json.loads(Path(sys.argv[10]).read_text())
report={'status':'completed_with_current_source_failure','target_height':historical['target_height'],'target_hash':historical['target_hash'],'chain_config':{k:config[k] for k in ('network','genesis','subsidy_zat')},'current_source_failure':current,'historical_replay':historical,'reference_coverage':coverage,'difficulty_cutover_evidence':cutover,'provenance':{'current':current_provenance,'historical_rules_commit':sys.argv[7],'historical_build_commit':sys.argv[8],'historical_binary_sha256':binary_hash,'reference_binary_sha256':'b1803cd5df19fb7fec6ae24dfee5474f70dc87e601bdfcc9b45d6485ec78c760'}}
Path(sys.argv[6]).write_text(json.dumps(report,indent=2)+'\n')
PY
report_id="${height}-${block_hash:0:16}-expanded"
python3 "$repo/scripts/render-expanded-report.py" --report "$output/expanded-report.json" --output "$repo/reports/$report_id/index.html"
python3 - "$repo/reports/latest.json" "$repo/reports/index.html" "$report_id" "$height" "$block_hash" <<'PY'
import json,sys
from pathlib import Path
latest,index,report_id,height,block_hash=sys.argv[1:]
Path(latest).write_text(json.dumps({'report_id':report_id,'height':int(height),'block_hash':block_hash,'status':'completed_with_current_source_failure','path':f'reports/{report_id}/index.html'},indent=2)+'\n')
Path(index).write_text(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cate Cash integrity audits</title></head><body><h1>Cate Cash integrity audits</h1><p><a href="{report_id}/">Expanded mainnet audit target height {height} — COMPLETED WITH CURRENT-SOURCE FAILURE</a></p><p>Snapshot <code>{block_hash}</code>.</p></body></html>')
PY
git -C "$repo" add "reports/$report_id/index.html" reports/latest.json reports/index.html
git -C "$repo" diff --cached --check
git -C "$repo" commit -m "Archive expanded mainnet audit at height $height"
git -C "$repo" push origin HEAD:main
printf 'published expanded report %s at commit %s\n' "$report_id" "$(git -C "$repo" rev-parse HEAD)"
