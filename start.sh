#!/bin/bash
cd "$(dirname "$0")"
python3 -m pip install -q feedparser requests 2>/dev/null || python3 -m pip install -q --user --break-system-packages feedparser requests
python3 science_pulse.py
