#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
exec python3 -m http.server 8899 --directory web
