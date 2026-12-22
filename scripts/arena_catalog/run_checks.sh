#!/usr/bin/env bash
# Unit tests and the Arena catalog validator.
# This static site has no package.json and no production build.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
python3 -m unittest scripts.arena_catalog.test_arena_catalog -v
python3 -m scripts.arena_catalog.validate --root "$ROOT"
python3 -m scripts.arena_catalog.render_static --root "$ROOT" --check
python3 -m scripts.arena_catalog.render_static --root "$ROOT" --check-home
