#!/usr/bin/env bash
# Unit tests and the Current Games stats validator.
# This static site has no package.json and no production build.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
python3 -m scripts.game_stats.validate --root .
python3 -m unittest discover -s scripts/game_stats -p 'test_*.py' -v
