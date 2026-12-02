#!/usr/bin/env bash
set -euo pipefail

usage() { echo "usage: $0 CONFIG SEED IMAGE ZEBRA_SOURCE OUTPUT" >&2; exit 2; }
[[ $# -eq 5 ]] || usage
config="$1"; seed="$2"; image="$3"; zebra_source="$4"; output="$5"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

[[ -f "$config" ]] || usage
[[ -d "$zebra_source/.git" ]] || usage
[[ ! -e "$output" ]] || { echo "output must not already exist" >&2; exit 2; }
[[ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ]] || { echo "auditor worktree is not clean" >&2; exit 1; }
[[ -z "$(git -C "$zebra_source" status --porcelain --untracked-files=no)" ]] || { echo "Zebra source worktree is not clean" >&2; exit 1; }

python3 -m unittest -v
auditor_commit="$(git -C "$repo" rev-parse HEAD)"
zebra_commit="$(git -C "$zebra_source" rev-parse HEAD)"
image_hash="$(docker run --rm --entrypoint sha256sum "$image" /usr/local/bin/zebrad | awk '{print $1}')"
image_version="$(docker run --rm --entrypoint /usr/local/bin/zebrad "$image" --version)"
[[ "$image_version" == *"${zebra_commit:0:7}"* ]] || {
  echo "image version does not identify the Zebra source commit" >&2
  exit 1
}

rpc_port="${AUDIT_RPC_PORT:-45342}"
[[ "$rpc_port" =~ ^[0-9]+$ ]] && (( rpc_port >= 1 && rpc_port <= 65535 )) || {
  echo "AUDIT_RPC_PORT must be an integer from 1 through 65535" >&2
  exit 2
}
python3 "$repo/end_to_end.py" --config "$config" --seed "$seed" --image "$image" \
  --rpc-port "$rpc_port" --output "$output"
provenance="$output/public-provenance.json"
python3 - "$provenance" "$auditor_commit" "$zebra_commit" "$image_hash" <<'PY'
import json, sys
with open(sys.argv[1], "w") as target:
    json.dump({"auditor_source_commit": sys.argv[2], "zebra_source_commit": sys.argv[3],
               "binary_sha256": sys.argv[4]}, target, indent=2)
    target.write("\n")
PY

read -r status height block_hash < <(python3 - "$output/report.json" <<'PY'
import json, sys
with open(sys.argv[1]) as source: report=json.load(source)
if report.get("status") not in {"passed", "failed"}: raise SystemExit("audit has no terminal status")
print(report["status"], report["target_height"], report["target_hash"])
PY
)
report_id="${height}-${block_hash:0:16}"
[[ "$status" == "passed" ]] || report_id="${report_id}-failed"
report_dir="$repo/reports/$report_id"
[[ ! -e "$report_dir" ]] || { echo "report already exists: $report_id" >&2; exit 1; }
python3 "$repo/scripts/render_audit_report.py" --report "$output/report.json" \
  --provenance "$provenance" --output "$report_dir/index.html"
python3 - "$repo/reports/latest.json" "$report_id" "$height" "$block_hash" "$status" <<'PY'
import json, sys
with open(sys.argv[1], "w") as target:
    json.dump({"report_id": sys.argv[2], "height": int(sys.argv[3]), "block_hash": sys.argv[4],
               "status": sys.argv[5], "path": f"reports/{sys.argv[2]}/index.html"}, target, indent=2)
    target.write("\n")
PY
python3 - "$repo/reports/index.html" "$report_id" "$height" "$block_hash" "$status" <<'PY'
import html, sys
report_id, height, block_hash, status = map(html.escape, sys.argv[2:])
page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cate Cash integrity audits</title></head><body><h1>Cate Cash integrity audits</h1><p><a href="{report_id}/">Mainnet audit target height {height} — {status.upper()}</a></p><p>Snapshot <code>{block_hash}</code>.</p></body></html>'''
with open(sys.argv[1], "w") as target: target.write(page)
PY

git -C "$repo" add "reports/$report_id/index.html" reports/latest.json reports/index.html
git -C "$repo" diff --cached --check
git -C "$repo" commit -m "Archive ${status^^} mainnet audit at height $height"
git -C "$repo" push origin HEAD:main
printf 'published report %s at commit %s\n' "$report_id" "$(git -C "$repo" rev-parse HEAD)"
