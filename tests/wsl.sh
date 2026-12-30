#!/usr/bin/env bash
# The whole test suite on Linux or in WSL, where it takes 1 to 3 minutes instead of 20 on Windows.
set -u
cd "$(dirname "$0")/.." || exit 1
exec python3 tests/run_parallel.py
