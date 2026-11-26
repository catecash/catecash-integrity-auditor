#!/bin/sh
set -eu
umask 077

SECRET_DIR="$HOME/.catecash/auditor-secrets/rpc"
KEY_FILE="$HOME/.ssh/catecash_mainnet_ed25519"
REMOTE_COOKIE=/var/lib/catecash-mainnet-candidate/.cache/zebra/.cookie

mkdir -p "$SECRET_DIR"
chmod 700 "$SECRET_DIR"

refresh_one() {
    host=$1
    name=$2
    temporary=$(mktemp "$SECRET_DIR/$name.XXXXXX")
    if scp -q -i "$KEY_FILE" -o BatchMode=yes -o ConnectTimeout=8 \
        -o StrictHostKeyChecking=yes "root@$host:$REMOTE_COOKIE" "$temporary"; then
        chmod 600 "$temporary"
        mv -f "$temporary" "$SECRET_DIR/$name"
    else
        rm -f "$temporary"
        return 1
    fi
}

refresh_one 2.31.189.104 node1.cookie
refresh_one 178.104.149.171 node2.cookie
