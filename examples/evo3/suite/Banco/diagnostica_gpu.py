import json
import re
import urllib.request
import gufo_produzione as prod
from pathlib import Path


class GufoGui:
    def __init__(self):
        self.net = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.base = prod.current.base
        with self.net.open(self.base + '/', timeout=4) as response:
            page = response.read()
        match = re.search(rb'name="gufo-token" content="([^"]+)"', page)
        if not match:
            raise ValueError('Token GUI assente')
        self.headers = {'X-Gufo-Token': match[1].decode(), 'Content-Type': 'application/json'}

    def request(self, route, body=None):
        request = urllib.request.Request(
            self.base + '/api/' + route, headers=self.headers,
            data=None if body is None else json.dumps(body).encode(),
        )
        with self.net.open(request, timeout=8) as response:
            return json.load(response)


class LogCapture:
    def __init__(self):
        self.gui = None
        self.last = []
        self.file = Path('gufo-gpu.log')

    def capture(self):
        try:
            if self.gui is None:
                self.gui = GufoGui()
            lines = self.gui.request('status').get('logs', [])
        except (OSError, ValueError):
            self.gui = None
            return
        limit = min(len(lines), len(self.last))
        shared = next((n for n in range(limit, 0, -1) if self.last[-n:] == lines[:n]), 0)
        interesting = re.compile(
            r'HIP (?:error|cleanup)|device.lost|\bfailed\b|state_capacity|'
            r'load_(?:started|completed|failed)|ram_admission|ram_cache_refused|cache_pageable|'
            r'out.of.memory|timeout|\[ERROR\]', re.I,
        )
        new = [line for line in lines[shared:] if interesting.search(line)]
        if new:
            if self.file.exists() and self.file.stat().st_size >= 5_000_000:
                self.file.replace(self.file.with_suffix('.previous.log'))
            with self.file.open('a', encoding='utf-8') as stream:
                stream.write('\n'.join(new) + '\n')
        # Keep cache decisions and timings, never request bodies.
        timing = re.compile(
            r'\[cache\].*event=(?:acquire|host_pressure_release|capture_refused|backing_limited|frontier_capture_refused)\b|'
            r'\[http\].*event=completed method=POST path=/v1/chat/completions .*prompt_tokens='
        )
        events = [line for line in lines[shared:] if timing.search(line)]
        if events:
            path = Path('gufo-cache.log')
            if path.exists() and path.stat().st_size >= 16_000_000:
                path.replace(path.with_suffix('.previous.log'))
            with path.open('a', encoding='utf-8') as stream:
                stream.write('\n'.join(events) + '\n')
        self.last = lines
