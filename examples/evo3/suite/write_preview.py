"""Bounded incremental preview of top-level write arguments only."""
import json

LIMIT = 32768
WINDOW = 16384


def period(text):
    if len(text) < WINDOW:
        return 0
    tail = text[-WINDOW:]
    # Find candidate periods up to 2048 characters, then verify every character.
    pos = tail.find(tail[:128], 1, 2048 + 128)
    while pos > 0:
        if tail[pos:] == tail[:-pos]:
            return pos
        pos = tail.find(tail[:128], pos + 1, 2048 + 128)
    return 0


class WritePreview:
    def __init__(self):
        self.depth = 0
        self.field = ''
        self.key = ''
        self.string = False
        self.reading_key = False
        self.escape = ''
        self.high = ''
        self.path = ''
        self.tail = ''
        self.count = 0
        self.check_at = WINDOW
        self.period = 0
        self.loop = False
        self.complete = False

    def feed(self, fragment):
        if not isinstance(fragment, str) or self.complete:
            return
        text = []
        for c in fragment:
            if not self.string:
                if c in '{[':
                    self.depth += 1
                    if self.depth == 1:
                        self.reading_key = True
                elif c in '}]':
                    self.depth -= 1
                    if self.depth == 0:
                        self.complete = True
                        break
                elif c == ',' and self.depth == 1:
                    self.reading_key = True
                    self.field = ''
                elif c == '"':
                    self.string = True
                    self.key = ''
                continue
            if self.escape:
                self.escape += c
                if self.escape.startswith('\\u') and len(self.escape) < 6:
                    continue
                raw, self.escape = self.escape, ''
                try:
                    c = json.loads('"'+raw+'"')
                except ValueError:
                    c = '�'
            elif c == '\\':
                self.escape = c
                continue
            elif c == '"':
                self.string = False
                self.high = ''
                if self.depth == 1 and self.reading_key:
                    self.field = self.key
                    self.reading_key = False
                continue
            if self.depth != 1:
                continue
            if 0xd800 <= ord(c) <= 0xdbff:
                self.high = c
                continue
            if 0xdc00 <= ord(c) <= 0xdfff:
                c = chr(65536 + (ord(self.high)-0xd800)*1024 + ord(c)-0xdc00) if self.high else '�'
            self.high = ''
            if self.reading_key:
                self.key = (self.key+c)[:64]
            elif self.field in ('path','filePath','file_path'):
                self.path = (self.path+c)[:512]
            elif self.field in ('content','text'):
                text.append(c)
        if text:
            self.count += len(text)
            self.tail = (self.tail + ''.join(text))[-LIMIT:]
            if self.count >= self.check_at:
                size = period(self.tail)
                self.loop = bool(size and size == self.period)
                self.period = size
                self.check_at = self.count + 2048

    def view(self):
        return dict(path=self.path, content=self.tail, count=self.count, period=self.period,
                    loop=self.loop, complete=self.complete, truncated=self.count>LIMIT)
