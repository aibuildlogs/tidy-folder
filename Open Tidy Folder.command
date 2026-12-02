#!/bin/bash
cd "$(dirname "$0")"
exec python3 scripts/tidy.py serve --open
