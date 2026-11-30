#!/usr/bin/env bash
# Launch the dashboard (GUI mode). Pass extra args through, e.g. ./run.sh --cli
cd "$(dirname "$0")"
python3 main.py "$@"
