import base64
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from notifier import SEND_SCOPE, check_once, send_gmail


class NotifierTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE scans (id INTEGER PRIMARY KEY, node TEXT, height INTEGER, tip_hash TEXT, observed_at TEXT);
            CREATE TABLE observations (id INTEGER PRIMARY KEY, node TEXT, height INTEGER, hash TEXT);
            CREATE TABLE events (id INTEGER PRIMARY KEY, observed_at TEXT, kind TEXT, subject TEXT, details TEXT);
        """)
        self.now = datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc)
        self.config = {"nodes": [{"name": "one"}, {"name": "two"}],
                       "mail": {"stale_seconds": 600, "positive_cadence": "daily"}}
        self.state = {"status": "unknown", "last_event_id": 0,
                      "last_positive_at": None, "failure_at": None}
        self.sent = []

    def scan(self, node, when, block_hash="a" * 64):
        self.db.execute("INSERT INTO scans(node,height,tip_hash,observed_at) VALUES(?,?,?,?)",
                        (node, 10, block_hash, when.isoformat()))
        self.db.execute("INSERT INTO observations(node,height,hash) VALUES(?,?,?)",
                        (node, 10, block_hash))

    def check(self, when):
        self.state = check_once(self.db, self.config, self.state, when,
                                lambda subject, body: self.sent.append((subject, body)))

    def test_positive_then_stale_then_recovery(self):
        for node in ("one", "two"):
            self.scan(node, self.now)
        self.check(self.now)
        self.assertEqual(self.sent[-1][0], "Catecash audit OK")
        self.check(self.now + timedelta(minutes=2))
        self.assertEqual(len(self.sent), 1)
        self.check(self.now + timedelta(minutes=11))
        self.assertEqual(self.sent[-1][0], "Catecash audit ALERT")
        self.assertEqual(len(self.sent), 2)
        for node in ("one", "two"):
            self.scan(node, self.now + timedelta(minutes=12))
        self.check(self.now + timedelta(minutes=12))
        self.assertEqual(self.sent[-1][0], "Catecash audit OK")

    def test_new_event_alerts_immediately(self):
        for node in ("one", "two"):
            self.scan(node, self.now)
        self.check(self.now)
        self.db.execute("INSERT INTO events(observed_at,kind,subject,details) VALUES(?,?,?,?)",
                        ((self.now + timedelta(seconds=1)).isoformat(),
                         "historical_replacement", "one:9", "{}"))
        self.check(self.now + timedelta(seconds=2))
        self.assertEqual(self.sent[-1][0], "Catecash audit ALERT")
        self.assertIn("historical_replacement", self.sent[-1][1])

    def test_every_completed_pair_sends_positive(self):
        self.config["mail"]["positive_cadence"] = "every_scan"
        self.scan("one", self.now)
        self.scan("two", self.now + timedelta(seconds=20))
        self.check(self.now)
        self.scan("one", self.now + timedelta(minutes=1))
        self.check(self.now + timedelta(minutes=1))
        self.assertEqual(len(self.sent), 1)
        self.scan("two", self.now + timedelta(minutes=2))
        self.check(self.now + timedelta(minutes=2))
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[-1][0], "Catecash audit OK")

    def test_gmail_message_has_all_three_recipients(self):
        with tempfile.TemporaryDirectory() as temporary:
            credential = Path(temporary) / "credential.json"
            credential.write_text(json.dumps({"scopes": [SEND_SCOPE], "client_id": "id",
                "client_secret": "secret", "refresh_token": "refresh",
                "token_uri": "https://oauth.example/token"}))
            sent = []

            def fake_urlopen(request, timeout):
                if request.full_url.endswith("/token"):
                    return io.BytesIO(b'{"access_token":"access"}')
                sent.append(json.loads(request.data))
                return io.BytesIO(b'{"id":"message-id"}')

            with patch("notifier.urlopen", side_effect=fake_urlopen):
                result = send_gmail(credential, "armenmerikyan@gmail.com",
                    ["am@catecash.com", "armenmerikyan@gmail.com", "armenmerik@gmail.com"],
                    "Catecash audit OK", "height 10")
            self.assertEqual(result, "message-id")
            raw = base64.urlsafe_b64decode(sent[0]["raw"] + "==")
            message = BytesParser(policy=policy.default).parsebytes(raw)
            self.assertEqual(message["To"].addresses[0].addr_spec, "am@catecash.com")
            self.assertEqual(len(message["To"].addresses), 3)


if __name__ == "__main__":
    unittest.main()
