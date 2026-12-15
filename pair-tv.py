#!/usr/bin/env python3
"""Pair the installed TV app with this running Mac server using authorized ADB."""
import argparse
import json
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument('--tv', required=True)
parser.add_argument('--host', help='Mac LAN IP (defaults to Wi-Fi en0)')
args = parser.parse_args()
root = Path(__file__).resolve().parent
token = json.loads((root / 'backend/runtime/pairing.json').read_text())['token']
host = args.host or subprocess.check_output(['/usr/sbin/ipconfig', 'getifaddr', 'en0'], text=True).strip()
result = subprocess.run(['adb', '-s', args.tv, 'shell', 'am', 'start', '-n', 'com.amogh.multiview/.MainActivity', '--es', 'server', 'http://' + host + ':8765', '--es', 'token', token], capture_output=True, text=True)
if result.returncode or 'Error' in result.stdout:
    raise SystemExit('Pairing failed. Check ADB connection and TV authorization.')
print('Paired TV to Mac at ' + host + ':8765. Pairing key was not logged.')
