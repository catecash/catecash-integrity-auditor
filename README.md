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

The Compose example mounts a private home-directory secret folder read-only;
the folder is outside the Docker build context. Add one cookie and node
entry per node. Set owner UID 10001 on `data/` for a Linux deployment, or set
`AUDITOR_UID` and `AUDITOR_GID` to your local numeric IDs on macOS. Ensure that
user can read the mounted cookies. The container publishes no ports and drops
all Linux capabilities. Docker on macOS can reach existing loopback SSH
tunnels via `host.docker.internal`. Do not expose RPC publicly.

For this local macOS candidate deployment, `config.json` points to loopback
SSH forwards on ports 44332 and 44333. User LaunchAgents named
`com.catecash.auditor.tunnel1`, `com.catecash.auditor.tunnel2`, and
`com.catecash.auditor.cookies` keep the forwards running and refresh private
cookie files in `~/.catecash/auditor-secrets/rpc` every 60 seconds. The refresh
helper source is `scripts/refresh-rpc-cookies.sh`; its installed copy is under
`~/.catecash/auditor/`. These are transport helpers; the auditor
itself runs only in Docker. The private SSH key stays on the Mac host and is
never mounted into the container. This is a private mainnet candidate network,
not a reviewed public mainnet release.

## Email results

The optional notifier is a second read-only container that watches the audit
database. It emails each completed two-node audit when
`mail.positive_cadence` is `every_scan`, sends new negative events promptly,
and emails a recovery after both nodes complete fresh scans. It also alerts
when either node's latest completed scan is older than
`mail.stale_seconds`. The two containers have no published ports. The
notifier cannot send while Docker Desktop or the Mac is off.

## Mining concentration monitor

The separate `miner-monitor` container checks the last 100 blocks after three
confirmations once per minute. It emails the configured recipients when a
visible coinbase payout address appears in at least 40% of those blocks, with
a six-hour cooldown per address. It uses the auditor's read-only RPC cookies and
Gmail credential, with its own state in `data/miner-monitor-state.json`.
Set `miner_monitor.window`, `confirmations`, `threshold`, `interval_seconds`,
and `cooldown_seconds` in `config.json` to change these defaults.

The monitor checks that all configured nodes agree at the end of the window
before sending a concentration alert. A disagreement is handled by the
integrity auditor. Block share is an estimate of mining concentration, not a
direct measurement of hash power. Payout addresses do not identify peer IPs;
blocking a peer would not prevent a miner from relaying blocks elsewhere.

Gmail API keys cannot send mail. The notifier needs a one-time OAuth grant with
the `gmail.send` scope. Run `scripts/authorize-gmail-send.py` with a Gmail OAuth
desktop-client JSON using an environment that has `google-auth-oauthlib`, and
save its output as `~/.catecash/auditor-secrets/mail/gmail-send-oauth.json`.
The RPC and mail secret folders are mounted read-only into separate containers,
outside the Docker build context.
The Gmail account granted access must match `mail.sender`. Set
`mail.recipients` to one or more destination addresses. No OAuth token or
client secret belongs in `config.json`, Git, Docker build arguments, or image
layers. `data/notifier-state.json` tracks deliveries so restarts do not resend
every prior event.

For a one-time local run:

```sh
python3 auditor.py once --config config.json --db data/history.sqlite3
python3 auditor.py status --db data/history.sqlite3
python3 -m unittest -v
```

Each cycle reads every historical hash in batches of 100 and fetches full block
details for new or changed hashes. A first run against an empty history fetches
all blocks and takes longer. Set `poll_seconds` accordingly. If a block at or
below the starting tip changes during a scan, that pass is discarded and the
next cycle retries. The event records the scan interval, both tip heights and
hashes, the current hash at the original tip height, and the first changed
height with both hashes when the follow-up comparison stays stable. New blocks
above the starting tip do not invalidate
the scan. Back
up all SQLite database files together while the app is running, or stop it
before copying the database.
