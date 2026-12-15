#!/usr/bin/env python3
"""LAN-only controller and single-stream compositor. No browser runs on the TV."""
import json
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pipeline import Pipeline

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'runtime'
CATALOG = ROOT / "channels.json"
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def parse_catalog(contents):
    """Load trusted operator configuration, with no website or script dependency."""
    items = json.loads(contents)
    if not isinstance(items, list) or len(items) > 100:
        raise ValueError("The catalog needs a list of up to 100 channels.")

    def source(item):
        if not isinstance(item, dict) or not isinstance(item.get("label"), str) or not item["label"].strip():
            raise ValueError("Each source needs a label.")
        url = item.get("url")
        parts = urlsplit(url) if isinstance(url, str) else None
        if not parts or not parts.hostname or parts.username or parts.password or (
            parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1"})
        ):
            raise ValueError("Use HTTPS or a loopback HTTP test stream.")
        return {"label": item["label"], "url": url}

    channels = []
    labels = set()
    for index, item in enumerate(items):
        channel = source(item)
        if channel["label"] in labels:
            raise ValueError("Channel labels must be unique.")
        labels.add(channel["label"])
        raw_alts = item.get("alts", [])
        if not isinstance(raw_alts, list):
            raise ValueError("Alternatives must be a list.")
        category = item.get("sport", "other")
        if not isinstance(category, str):
            raise ValueError("The channel category must be a string.")
        channels.append({**channel, "id": index, "sport": category,
                         "alts": [source(alt) for alt in raw_alts]})
    return channels


class Compositor:
    def __init__(self):
        RUN.mkdir(exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.token_file = RUN / 'pairing.json'
        if self.token_file.exists():
            self.token = json.loads(self.token_file.read_text())['token']
        else:
            self.token = secrets.token_urlsafe(24)
            self.token_file.write_text(json.dumps({'token': self.token}))
            self.token_file.chmod(0o600)
        self.catalog = []
        self.proc = None
        self.pipeline = None
        self.log = None
        self.generation = ''
        self.last_request = time.monotonic()
        self.last_restart = 0
        self.closed = False
        self.error = ''
        self.state = {'channels': [], 'audio': 0, 'layout': 4, 'fullscreen': -1}
        state_file = RUN / 'selection.json'
        if state_file.exists():
            self.saved = json.loads(state_file.read_text())
        else:
            self.saved = None

    def refresh(self):
        channels = parse_catalog(CATALOG.read_text()) if CATALOG.is_file() else []
        with self.lock:
            previous = [self.catalog[c["id"]]["label"] for c in self.state["channels"]] if self.catalog else []
            self.catalog = channels
            if previous:
                by_label = {c['label']: c['id'] for c in channels}
                restored = []
                for name, old in zip(previous, self.state['channels']):
                    if name in by_label:
                        index = by_label[name]
                        alt = old['alt'] if -1 <= old['alt'] < len(channels[index]['alts']) else -1
                        restored.append({'id': index, 'alt': alt})
                self.configure({**self.state, 'channels': restored, 'audio': 0, 'fullscreen': -1})

    def url(self, choice):
        item = self.catalog[choice['id']]
        alt = choice.get('alt', -1)
        src = item if alt == -1 else item.get('alts', [])[alt]
        return src['url']

    def configure(self, config):
        with self.lock:
            channels = config.get('channels', [])
            if not isinstance(channels, list) or len(channels) > 4:
                raise ValueError('Choose up to four channels')
            cleaned = []
            for choice in channels:
                index, alt = int(choice['id']), int(choice.get('alt', -1))
                if not 0 <= index < len(self.catalog) or not -1 <= alt < len(self.catalog[index].get('alts', [])):
                    raise ValueError('Unknown channel or source')
                cleaned.append({'id': index, 'alt': alt})
            layout = int(config.get('layout', 4))
            audio = int(config.get('audio', 0))
            fullscreen = int(config.get('fullscreen', -1))
            if layout not in (1, 2, 4) or not 0 <= audio < max(1, len(cleaned)) or not -1 <= fullscreen < len(cleaned):
                raise ValueError('Invalid layout or audio selection')
            old_state = self.state
            self.state = {'channels': cleaned, 'audio': audio, 'layout': layout, 'fullscreen': fullscreen}
            saved = dict(self.state)
            saved['channels'] = [{'label': self.catalog[c['id']]['label'], 'alt': c['alt']} for c in cleaned]
            (RUN / 'selection.json').write_text(json.dumps(saved))
            def visible(state):
                return [state['channels'][state['fullscreen']]] if state['fullscreen'] >= 0 else state['channels'][:state['layout']]
            previous, current = visible(old_state), visible(self.state)
            if self.pipeline and self.proc and self.proc.poll() is None and len(previous) == len(current):
                for i, (old, new) in enumerate(zip(previous, current)):
                    if old != new:
                        self.pipeline.replace_source(i, self.url(new))
                self.pipeline.audio = 0 if fullscreen >= 0 else min(audio, layout - 1)
            else:
                self.start()

    def stop(self):
        if self.pipeline:
            self.pipeline.stop()
            self.pipeline = None
        self.proc = None

    def start(self):
        self.stop()
        self.error = ''
        active = self.state['channels'][:self.state['layout']]
        audio = min(self.state['audio'], len(active) - 1)
        if self.state['fullscreen'] >= 0:
            active = [self.state['channels'][self.state['fullscreen']]]
            audio = 0
        self.generation = secrets.token_hex(6)
        if not active:
            return
        output = RUN / self.generation
        output.mkdir()
        self.pipeline = Pipeline(FFMPEG, [self.url(choice) for choice in active], audio, output)
        self.proc = self.pipeline.proc
        self.last_restart = time.monotonic()
        # Keep just the current and previous output generation for an in-flight TV player.
        old = sorted([p for p in RUN.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime)
        for path in old[:-2]:
            shutil.rmtree(path, ignore_errors=True)

    def status(self):
        with self.lock:
            self.last_request = time.monotonic()
            playlist = RUN / self.generation / 'live.m3u8'
            running = self.proc is not None and self.proc.poll() is None
            if self.state['channels'] and not running and not self.error:
                self.error = 'A source stopped or could not be opened. Try another source from Menu.'
            ready = running and playlist.exists() and playlist.read_text().count('#EXTINF') >= 3
            return {**self.state, 'ready': ready, 'running': running, 'error': self.error,
                    'playlist': f'/media/{self.token}/{self.generation}/live.m3u8' if ready else '',
                    'generation': self.generation, 'mode': 'Mac hardware compositor',
                    'sources': self.pipeline.health() if self.pipeline else []}

    def monitor(self):
        while not self.closed:
            time.sleep(5)
            with self.lock:
                if self.proc and time.monotonic() - self.last_request > 120:
                    self.stop()  # Home/exit releases Mac processing after two minutes.
                if self.proc and self.proc.poll() is None:
                    for source in self.pipeline.sources:
                        age = time.monotonic() - (source.last_frame or self.pipeline.started)
                        if age > 35:
                            source.terminate()
                    playlist = RUN / self.generation / 'live.m3u8'
                    if time.monotonic() - self.last_restart > 90 and (not playlist.exists() or time.time() - playlist.stat().st_mtime > 45):
                        self.stop()
                        self.error = 'A source is buffering. Try another source from Menu.'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Media paths contain the pairing secret; never log request URLs.

    def json_response(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        return secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + engine.token)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith('/api/'):
            if not self.authorized():
                return self.json_response({'error': 'Pairing required'}, 401)
            if path == '/api/status':
                return self.json_response(engine.status())
            if path == '/api/catalog':
                return self.json_response({'channels': [{'id': c['id'], 'label': c['label'], 'sport': c.get('sport', 'other'), 'alternatives': [a.get('label', 'Alternative') for a in c.get('alts', [])]} for c in engine.catalog]})
            return self.json_response({'error': 'Not found'}, 404)
        parts = path.split('/')
        if len(parts) != 5 or parts[1] != 'media' or not secrets.compare_digest(parts[2], engine.token) or not re.fullmatch(r'[a-f0-9]{12}', parts[3]) or not re.fullmatch(r'live\.m3u8|seg\d+\.ts', parts[4]):
            return self.json_response({'error': 'Not found'}, 404)
        target = RUN / parts[3] / parts[4]
        if not target.is_file():
            return self.json_response({'error': 'Not ready'}, 404)
        body = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', 'application/vnd.apple.mpegurl' if target.suffix == '.m3u8' else 'video/mp2t')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store' if target.suffix == '.m3u8' else 'private, max-age=30')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self.authorized():
            return self.json_response({'error': 'Pairing required'}, 401)
        length = int(self.headers.get('Content-Length', 0))
        if not 0 < length <= 8192:
            return self.json_response({'error': 'Invalid request size'}, 400)
        try:
            data = json.loads(self.rfile.read(length))
            if self.path == '/api/config':
                engine.configure(data)
            elif self.path == '/api/refresh':
                engine.refresh()
            elif self.path == '/api/resume':
                with engine.lock:
                    if engine.state['channels'] and (not engine.proc or engine.proc.poll() is not None):
                        engine.start()
            elif self.path == '/api/restart':
                with engine.lock:
                    engine.start()
            elif self.path == '/api/shutdown':
                self.json_response({'stopping': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            else:
                return self.json_response({'error': 'Not found'}, 404)
            return self.json_response(engine.status())
        except (ValueError, KeyError, IndexError, TypeError):
            return self.json_response({'error': 'Invalid channel selection'}, 400)
        except Exception:
            return self.json_response({'error': 'Cannot open the source or refresh the catalog'}, 502)


if __name__ == '__main__':
    engine = Compositor()
    engine.refresh()
    if engine.saved:
        ids = {c['label']: c['id'] for c in engine.catalog}
        restored = []
        for choice in engine.saved['channels']:
            if choice['label'] in ids:
                index = ids[choice['label']]
                alt = choice.get('alt', -1)
                restored.append({'id': index, 'alt': alt if -1 <= alt < len(engine.catalog[index].get('alts', [])) else -1})
        engine.configure({**engine.saved, 'channels': restored, 'audio': 0, 'fullscreen': -1})
    # IPv4 listener for the paired TV; control and media both require a secret.
    server = ThreadingHTTPServer(('0.0.0.0', 8765), Handler)
    def terminate(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    threading.Thread(target=engine.monitor, daemon=True).start()
    print('Multiview server listening on LAN port 8765. Ctrl-C stops it.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.closed = True
        engine.stop()
        server.server_close()
