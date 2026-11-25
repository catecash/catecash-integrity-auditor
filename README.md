# Catecash integrity auditor

A separate, read-only app for the Catecash Zebra JSON-RPC interface. It scans
every height from genesis to the current tip on each cycle. Its SQLite history
is outside the node state and retains every distinct hash ever observed at a
height. It reports replacement, rollback/reset, wrong genesis, broken block
links, excessive reported supply, and disagreement between nodes at their
highest common height. JSON event lines go to standard output.

The first scan establishes a baseline; it cannot discover a replacement that
happened before the auditor began. RPC block responses and supply totals are
node-reported. This app checks them for internal consistency and the issuance
bound; it does **not** independently validate Equihash, transaction consensus,
or the full monetary rules. Use a separately operated validating node and
independent consensus review for those claims. Zebra currently does not offer
`verifychain`, `getchaintips`, or `gettxoutsetinfo` on this fork.

## Run

Copy `config.example.json` to ignored `config.json`. Set each node URL and
cookie file. The example loopback URL assumes an existing private SSH tunnel
on the auditor host; it does not require exposing node RPC or enabling new
methods. Use at least two independently operated nodes for disagreement
checks. Keep RPC bound to loopback or a trusted private network, and mount
each cookie read-only from outside the Docker build context. Store `data/` on
an auditor host separate from the nodes, with backups outside the nodes.
The `.dockerignore` allows only the app source and Dockerfile into the build.

```sh
mkdir -p data
docker compose up --build -d
docker compose logs -f auditor
```

The Compose example mounts an external secret directory read-only. Add one
cookie and node entry per node. Set owner UID 10001 on `data/` and ensure that
user can read the mounted cookie. The container publishes no ports and drops
all Linux capabilities. `network_mode: host` is intended for a Linux
auditor host with a trusted route to node RPC. Docker on macOS needs reachable
hostnames rather than container loopback. Do not expose RPC publicly.

For a one-time local run:

```sh
python3 auditor.py once --config config.json --db data/history.sqlite3
python3 auditor.py status --db data/history.sqlite3
python3 -m unittest -v
```

The full scan takes two RPC calls per height per node and can be expensive as
the chain grows. Set `poll_seconds` accordingly. If a tip changes during the
scan, that pass is discarded and the next cycle retries; no transient hashes
enter the history. Back up all SQLite database files together while the app is
running, or stop it before copying the database.
