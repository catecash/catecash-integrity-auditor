#!/usr/bin/env python3
"""Email Catecash audit failures, recoveries, and positive summaries."""

import argparse
import base64
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def utc_now():
    return datetime.now(timezone.utc)


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def latest_view(db, names, stale_seconds, now):
    scans = {}
    problems = []
    for name in names:
        row = db.execute("SELECT id,height,tip_hash,observed_at FROM scans WHERE node=? ORDER BY id DESC LIMIT 1", (name,)).fetchone()
        if row is None:
            problems.append(f"{name}: no completed scan")
            continue
        scan_id, height, tip, observed_at = row
        age = (now - parse_time(observed_at)).total_seconds()
        scans[name] = {"id": scan_id, "height": height, "tip": tip,
                       "observed_at": observed_at, "age_seconds": round(age)}
        if age > stale_seconds:
            problems.append(f"{name}: last scan is {round(age)} seconds old")
    if len(scans) == len(names) and len(names) > 1:
        common_height = min(item["height"] for item in scans.values())
        hashes = {}
        for name in names:
            row = db.execute("SELECT hash FROM observations WHERE node=? AND height=? ORDER BY id DESC LIMIT 1", (name, common_height)).fetchone()
            hashes[name] = row[0] if row else None
        if len(set(hashes.values())) > 1 or None in hashes.values():
            problems.append(f"nodes disagree at height {common_height}: {hashes}")
    return scans, problems


def new_events(db, last_id):
    return db.execute("SELECT id,observed_at,kind,subject,details FROM events WHERE id>? ORDER BY id", (last_id,)).fetchall()


def mail_text(status, scans, problems, events):
    lines = [f"Catecash mainnet candidate audit: {status}", ""]
    for name, item in scans.items():
        lines.append(f"{name}: height {item['height']}, tip {item['tip']}, checked {item['observed_at']}")
    if problems:
        lines.extend(["", "Problems:", *[f"- {problem}" for problem in problems]])
    if events:
        lines.extend(["", "New audit events:"])
        for _, observed_at, kind, subject, details in events:
            lines.append(f"- {observed_at} {kind} {subject}: {details}")
    lines.extend(["", "Auditor history remains on the local machine outside the blockchain nodes."])
    return "\n".join(lines)


def send_gmail(credential_path, sender, recipients, subject, body):
    credential = json.loads(credential_path.read_text())
    if SEND_SCOPE not in credential.get("scopes", []):
        raise ValueError("Gmail credential lacks gmail.send scope")
    required = ("client_id", "client_secret", "refresh_token", "token_uri")
    if any(not credential.get(key) for key in required):
        raise ValueError("incomplete Gmail OAuth credential")
    from urllib.parse import urlencode
    refresh = urlencode({"client_id": credential["client_id"],
                         "client_secret": credential["client_secret"],
                         "refresh_token": credential["refresh_token"],
                         "grant_type": "refresh_token"}).encode()
    with urlopen(Request(credential["token_uri"], refresh,
                         {"Content-Type": "application/x-www-form-urlencoded"}), timeout=20) as response:
        access_token = json.load(response)["access_token"]
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")
    request = Request("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                      json.dumps({"raw": raw}).encode(),
                      {"Authorization": "Bearer " + access_token,
                       "Content-Type": "application/json"})
    with urlopen(request, timeout=20) as response:
        result = json.load(response)
    if not result.get("id"):
        raise ValueError("Gmail returned no message ID")
    return result["id"]


def load_state(path, db):
    if path.exists():
        return json.loads(path.read_text())
    last_event_id = db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
    return {"status": "unknown", "last_event_id": last_event_id,
            "last_positive_at": None, "failure_at": None}


def save_state(path, state):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as output:
        os.chmod(temporary, 0o600)
        json.dump(state, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def check_once(db, config, state, now, send):
    names = [node["name"] for node in config["nodes"]]
    mail = config["mail"]
    scans, problems = latest_view(db, names, int(mail.get("stale_seconds", 600)), now)
    events = new_events(db, int(state["last_event_id"]))
    if events:
        problems.extend(f"{kind} on {subject}" for _, _, kind, subject, _ in events)
    if state["status"] == "negative" and state.get("failure_at"):
        failure_at = parse_time(state["failure_at"])
        if any(parse_time(item["observed_at"]) <= failure_at for item in scans.values()) or len(scans) != len(names):
            problems.append("waiting for a fresh scan of every node after the last failure")
    negative = bool(problems)
    if negative:
        should_send = state["status"] != "negative" or bool(events)
        subject = "Catecash audit ALERT"
        label = "NEGATIVE"
    else:
        last_positive = parse_time(state["last_positive_at"]) if state.get("last_positive_at") else None
        cadence = mail.get("positive_cadence", "daily")
        last_ids = state.get("last_positive_scan_ids")
        completed_pair = bool(last_ids) and all(scans[name]["id"] > last_ids.get(name, 0) for name in names)
        should_send = (state["status"] != "positive" or
                       (cadence == "every_scan" and completed_pair) or
                       (cadence == "daily" and (last_positive is None or (now - last_positive).total_seconds() >= 86400)))
        subject = "Catecash audit OK"
        label = "POSITIVE"
    if should_send:
        send(subject, mail_text(label, scans, problems, events))
        print(json.dumps({"email_sent": label, "at": now.isoformat(),
                          "nodes": {name: item["height"] for name, item in scans.items()}}), flush=True)
        if negative:
            state["failure_at"] = max((event[1] for event in events), default=now.isoformat())
        else:
            state["last_positive_at"] = now.isoformat()
            state["last_positive_scan_ids"] = {name: item["id"] for name, item in scans.items()}
            state["failure_at"] = None
    if not negative and not state.get("last_positive_scan_ids"):
        state["last_positive_scan_ids"] = {name: item["id"] for name, item in scans.items()}
    state["status"] = "negative" if negative else "positive"
    if events:
        state["last_event_id"] = events[-1][0]
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    mail = config["mail"]
    if not mail.get("sender") or not mail.get("recipients") or any("@" not in address for address in mail["recipients"]):
        parser.error("mail.sender and mail.recipients must contain email addresses")
    credential_path = Path(mail["credential_file"])
    with sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=5) as db:
        state = load_state(args.state, db)
        while True:
            try:
                sender = lambda subject, body: send_gmail(credential_path, mail["sender"], mail["recipients"], subject, body)
                state = check_once(db, config, state, utc_now(), sender)
                save_state(args.state, state)
            except (OSError, ValueError, KeyError, HTTPError, URLError, sqlite3.Error) as error:
                print(json.dumps({"email_error": str(error), "at": utc_now().isoformat()}), file=sys.stderr, flush=True)
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(30)


if __name__ == "__main__":
    sys.exit(main())
