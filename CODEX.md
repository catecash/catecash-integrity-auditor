# Codex quick start: chain integrity and mining monitor

## Start with Codex

Open this repository as the Codex workspace and ask Codex to read `AGENTS.md` (if present), `README.md`, and this guide. Tell it your operating system, target network, and whether you want a local preview or a hosted instance. Let it inspect the current branch, available tools, and configuration before it changes anything. Ask it to report the commands it ran and the observed result.

## Credentials

Give Codex **paths and variable names**, never secret values in a prompt. Put API keys, RPC cookies, OAuth credentials, wallet material, and SSH keys in ignored local files or restricted host secret storage. If a service needs a secret, mount a read-only file from outside the Docker build context. Keep server-side secrets out of Git, image layers, build arguments, and container environment variables. Client API keys embedded in browser or mobile builds can be extracted by users; use only keys intended for public clients. Public payout and receiving addresses are configuration, not private keys. Have Codex check tracked and staged files for secrets before any commit or push.

## Install and verify

Requires Docker Compose and Python 3 for local checks. Copy `config.example.json` to ignored `config.json`, configure at least two independently operated node URLs and cookie file paths, create `data/`, then run `docker compose up --build -d`.

## Configuration for this repository

Mount RPC cookies read-only from an external secret directory. Email requires a Gmail OAuth desktop client and a one-time `gmail.send` grant using `scripts/authorize-gmail-send.py`; a Gmail API key alone cannot send. Keep the resulting OAuth JSON outside the build context and mount it read-only.

## Launch and monitor

Use `docker compose ps` and `docker compose logs -f auditor` to observe scans. `python3 auditor.py status --db data/history.sqlite3` shows history. The notifier and miner monitor are separate Compose services described in `README.md`. Review alert recipients and cadence before enabling mail.

## Prompt to give Codex

> Configure the auditor for my two private node RPC endpoints and cookie paths, run its tests, start the containers, then report scan freshness, chain agreement, and miner concentration status without exposing credentials.

Ask Codex to state the target repository, branch, network, and proposed changes before any push or hosted deployment. For production, have it follow the repository’s release runbook and verify the running instance after the change.
