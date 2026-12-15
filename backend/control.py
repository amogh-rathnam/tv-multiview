#!/usr/bin/env python3
"""Local terminal controls. Secrets and media URLs are omitted from output."""
import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

parser = argparse.ArgumentParser()
parser.add_argument('action', choices=['status', 'catalog', 'choose', 'resume', 'refresh', 'stop'])
parser.add_argument('ids', nargs='*', type=int)
parser.add_argument('--audio', type=int, default=0)
parser.add_argument('--layout', type=int, default=4)
parser.add_argument('--fullscreen', type=int, default=-1)
parser.add_argument('--alts', nargs='*', type=int, default=[])
args = parser.parse_args()
token = json.loads((Path(__file__).parent / 'runtime/pairing.json').read_text())['token']
body = None
path = args.action
if args.action == 'choose':
    path = 'config'
    body = {'channels': [{'id': channel, 'alt': args.alts[i] if i < len(args.alts) else -1} for i, channel in enumerate(args.ids)], 'audio': args.audio, 'layout': args.layout, 'fullscreen': args.fullscreen}
elif args.action in ['resume', 'refresh', 'stop']:
    body = {}
    if args.action == 'stop':
        path = 'shutdown'
request = Request('http://127.0.0.1:8765/api/' + path, data=None if body is None else json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
with urlopen(request, timeout=40) as response:
    result = json.load(response)
result.pop('playlist', None)
print(json.dumps(result, indent=2))
