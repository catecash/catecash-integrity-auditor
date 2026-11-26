#!/usr/bin/env python3
"""One-time Google consent for Gmail send, storing a restricted local token."""

import argparse
import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow


SCOPE = "https://www.googleapis.com/auth/gmail.send"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-secrets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output token already exists; remove or move it explicitly to reauthorize")
    flow = InstalledAppFlow.from_client_secrets_file(str(args.client_secrets), [SCOPE])
    credentials = flow.run_local_server(host="127.0.0.1", port=0,
                                        open_browser=False, access_type="offline",
                                        prompt="consent", login_hint="armenmerikyan@gmail.com")
    if not credentials.refresh_token or SCOPE not in credentials.scopes:
        raise RuntimeError("Google did not grant an offline Gmail send token")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as output:
        output.write(credentials.to_json())
    print("Gmail send authorization saved in the private auditor secret directory")


if __name__ == "__main__":
    main()
