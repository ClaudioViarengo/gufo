"""Confronto delle sessioni OpenCode. Tutti gli input sono aperti in lettura."""
import csv
import ctypes
import datetime as dt
import html
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

osdir = Path(__file__).resolve().parent
DATABASE = Path.home() / '.local/share/opencode/opencode.db'
NAMES = ['Deckard', 'Multilingual Fix', 'Uncensored', 'Total Recall', 'TurboFCFusion']
DONE = ('Terminato', 'OpenCode terminato')
HISTORY = re.compile(r'^(?:0[1-9]|1[0-9]|20)-(?:GUFO|Vulkan)-[\w.-]+$')
esc = html.escape


def duration(s):
    if s is None:
        return '—'
    minutes, seconds = divmod(max(0, round(s)), 60)
    return f'{minutes//60}:{minutes%60:02}:{seconds:02}'


def seconds(a, b):
    if not a or not b:
        return None
    return (dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)).total_seconds()


def write(name, text, encoding='utf8'):
    target = osdir / name
    tmp = target.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_bytes(text.encode(encoding))
    tmp.replace(target)


def steps(path):
    # The last line may still be in the process of being written.
    messages = {}
    calls = errors = 0
    if path.exists():
        with path.open('rb') as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                part = event.get('part') or {}
                if event.get('type') == 'tool_use':
                    calls += 1
                    errors += int((part.get('state') or {}).get('status') == 'error')
                if event.get('type') != 'step_finish':
                    continue
                tokens = part.get('tokens') or {}
                key = (part.get('sessionID') or event.get('sessionID'), part.get('messageID'))
                if all(key) and tokens.get('output') is not None:
                    messages[key] = (int(tokens['output']), int(tokens.get('reasoning') or 0))
    return messages, calls, errors


def measure(db, messages):
    # Same client, timestamps and units for both engines. Do not fetch message text.
    measured = {}
    compact_out = compact_reason = 0
    for sid in {key[0] for key in messages}:
        found = False
        for mid, kind, output, reasoning, start, end in db.execute("""
            SELECT id, type, json_extract(data,'$.tokens.output'),
                   coalesce(json_extract(data,'$.tokens.reasoning'),0),
                   json_extract(data,'$.time.firstToken'), json_extract(data,'$.time.streamed')
              FROM session_message
             WHERE session_id=? AND type IN ('assistant','compaction')
        """, (sid,)):
            if kind == 'compaction':
                compact_out += output or 0
                compact_reason += reasoning
                continue
            key = (sid, mid)
            if key not in messages or messages[key] != (output, reasoning):
                continue
            found = True
            if start is not None and end is not None and end > start:
                measured[key] = end - start
        if not found:
            return {}
    if not messages:
        return {}
    return dict(n_timed=len(measured), ms=sum(measured.values()),
                timed_tokens=sum(sum(messages[k]) for k in measured),
                compact_out=compact_out, compact_reason=compact_reason)


def summary(name, db, saved):
    path = osdir / (name + '.jsonl')
    old = saved.get(name, {})
    if not path.is_file():
        return old
    stat = path.stat()
    stamp = [stat.st_size, stat.st_mtime_ns]
    if old.get('stamp') == stamp and old.get('n_timed') == old.get('count') and old.get('count'):
        return old
    messages, calls, errors = steps(path)
    record = dict(stamp=stamp, calls=calls, errors=errors, count=len(messages),
                  output=sum(t[0] for t in messages.values()),
                  reasoning=sum(t[1] for t in messages.values()))
    if db is not None:
        try:
            record.update(measure(db, messages))
        except sqlite3.Error:
            pass
    if old.get('stamp') == stamp and old.get('n_timed', 0) > record.get('n_timed', 0):
        return old
    return record


def speed(m):
    # Ratio of sums, not an unweighted mean of the per-message rates.
    if m.get('ms') and m.get('n_timed') == m.get('count'):
        return m['timed_tokens'] * 1000 / m['ms']


def number(n):
    return '—' if n is None else f'{n:,}'.replace(',', '.')


def decimal(n):
    return '' if n is None else f'{n:.2f}'.replace('.', ',')


def metrics(m):
    if not m.get('count'):
        return [None] * 6
    total = m['output'] + m['reasoning']
    compact = m['compact_out'] + m['compact_reason'] if 'compact_out' in m else None
    return [m['output'], m['reasoning'], total, speed(m), compact,
            total + compact if compact is not None else None]


def export(rows, records):
    buf = io.StringIO(newline='')
    writer = csv.writer(buf, delimiter=';')
    writer.writerow(['Cartella','Motore','Modello','Livello','Stato','Gruppo','Output',
                     'Ragionamento','Totale_risposte','Media_tk_s','Compattazione',
                     'Totale_con_compattazione','Compattazione_output','Compattazione_ragionamento',
                     'Risposte','Risposte_cronometrate','Tempo_stream_ms','Contesto'])
    for r in rows:
        name = r['Cartella']
        m = records.get(name, {})
        values = metrics(m)
        values[3] = decimal(values[3])
        writer.writerow([name, r['Motore_inferenza'], NAMES[(int(name[:2])-1)%5],
                         r['Livello_inviato'], r['Stato'], r.get('Gruppo','Coda'), *values,
                         m.get('compact_out'),m.get('compact_reason'),m.get('count'),
                         m.get('n_timed'),m.get('ms'),r.get('Contesto','')])
    return buf.getvalue()


def table(rows, records, now, active, archive=False):
    titles = ['Progetto','Modello','Livello','Turbo','Stato','Output','Ragionamento',
              'Totale risposte','Media tk/s','Compattazione','Totale generale']
    if not archive:
        titles += ['Avvio','OpenCode','Strumenti / errori','Build']
    parts = ['<div class="scroll"><table><thead><tr>' + ''.join(
        f'<th scope="col">{t}</th>' for t in titles) + '</tr></thead><tbody>']
    for r in rows:
        name = r['Cartella']
        status = r['Stato']
        live = status == 'In esecuzione'
        if live and not active:
            status = 'Interrotto'
        m = records.get(name, {})
        out, reason, total, rate, compact, grand = metrics(m)
        idx = (int(name[:2]) - 1) % 5
        engine = r.get('Motore_inferenza','Gufo') if '-GUFO-' in name else 'Vulkan'
        label = f'{name[:2]} · {engine}' if not archive else name
        project = f'<a title="{esc(name)}" href="{esc(name)}/">{esc(label)}</a>'
        cells = [project, NAMES[idx], esc(r['Livello_inviato'] or '—'), esc(r['Turbo'] or '—'),
                 esc(status), number(out), number(reason), '<b>'+number(total)+'</b>',
                 '<b>'+ (decimal(rate) or '—') +'</b>', number(compact), number(grand)]
        if not archive:
            start = r['Avvio_OpenCode']
            end = r['Fine'] or (now.isoformat() if live and active else '')
            built = 'Sì' if (osdir/name/'dist/index.html').is_file() else '—'
            calls = f"{m['calls']} / {m['errors']}" if m else '—'
            cells += [duration(seconds(r['Inizio'], start or end)), duration(seconds(start,end)),
                      calls, built]
        tag = 'live' if live and active else ''
        parts.append(f'<tr class="{tag}">'+''.join(f'<td>{x}</td>' for x in cells)+'</tr>')
    parts.append('</tbody></table></div>')
    return ''.join(parts)

def history(rows):
    current = {r['Cartella'] for r in rows}
    previous = {}
    files = [osdir/'prima-del-recupero.csv', *osdir.glob('tentativo-*.csv'),
             *osdir.glob('interrotto-*.csv')]
    for file in files:
        if file.is_file():
            with file.open(encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f, delimiter=';'):
                    previous[r['Cartella']] = r
    archive = []
    for path in sorted(osdir.glob('*.jsonl')):
        name = path.stem
        if name in current or not HISTORY.fullmatch(name):
            continue
        r = previous.get(name, {})
        archive.append(dict(Cartella=name, Gruppo='Archivio',
            Stato='Tentativo precedente', Livello_inviato=r.get('Livello_inviato',''),
            Turbo=r.get('Turbo',''), Contesto=r.get('Contesto',''),
            Motore_inferenza='GUFO EVO-X2' if '-GUFO-' in name else 'LM Studio Vulkan'))
    return archive


STYLE = """
*{box-sizing:border-box}body{margin:0;padding:clamp(14px,3vw,48px);font:15px/1.5 system-ui;color:#172c38;background:#f6f7f5}
h1{font-size:clamp(24px,3vw,36px);letter-spacing:-.04em;margin:.35em 0}h2{font-size:19px;margin:1.6em 0 .4em}
small{font-size:12px;letter-spacing:.06em;color:#486270}a,b{color:#006958}a{text-underline-offset:3px}
nav{display:flex;flex-wrap:wrap;gap:8px 20px;margin:10px 0 24px}p{margin:.5em 0;max-width:100ch}
.scroll{overflow:auto;max-height:76vh;border:1px solid #d6e1de;border-radius:10px;margin:12px 0}
table{width:100%;border-spacing:0;font:13px system-ui;font-variant-numeric:tabular-nums;background:white}
td,th{padding:10px 12px;border-bottom:1px solid #e3ebe9;text-align:right;white-space:nowrap}
:is(td,th):nth-child(-n+5){text-align:left}tr{background:#fff}tr:nth-child(even){background:#f8faf9}
td:first-child,th:first-child{position:sticky;left:0;z-index:1}td:first-child{background:inherit}
th{position:sticky;top:0;background:#193a45;color:white;z-index:2}th:first-child{z-index:3}
th:nth-child(9){background:#006958}td:nth-child(9){background:#1080670c}tr.live{background:#fff0cb}
tr:hover{background:#e5f4ec}summary{cursor:pointer;color:#006958;font-weight:650}details{margin:20px 0}
"""


def render(rows, archive, records, active, removed=()):
    original=rows
    rows=[r for r in rows if r['Cartella'] not in removed]
    archive=[r for r in archive if r['Cartella'] not in removed]
    now = dt.datetime.now().astimezone()
    done = sum(r['Stato'].startswith(DONE) for r in rows)
    page = ['<!doctype html><html lang="it"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>Gufo · confronto OpenCode</title>', f'<style>{STYLE}</style>']
    if active:
        page.append('<meta http-equiv="refresh" content="20">')
    page += ['</head><body>', f'<small>GUFO &nbsp; / &nbsp; OPENCODE &nbsp; / &nbsp; {now:%d.%m.%Y %H:%M:%S}</small>',
             '<h1>Gufo e Vulkan · High e XHigh</h1>',
             f'<nav><b>{done} di {len(rows)} prove terminate</b><span>{"Coda attiva" if active else "Coda ferma"}</span>',
             '<a href="metriche.csv">Token e velocità CSV</a><a href="tempi.csv">Tempi CSV</a>',
             '<a href="prompt.txt">Prompt</a></nav>',
             table(rows, records, now, active),
             '<p><b>Totale risposte</b> somma output e ragionamento dei passaggi conclusi. '
             'Il totale generale include anche i token generati per compattare la cronologia.</p>',
             '<p><b>Media tk/s</b> divide il totale delle risposte per la somma dei tempi dal primo token '
             'alla fine di ciascuna risposta, rilevati da OpenCode. Sono esclusi il caricamento, '
             'l’attesa del primo token, le pause tra le risposte e la compattazione. '
             'Il trattino indica un dato assente o tempi incompleti.</p>']
    if archive:
        page += [f'<details><summary>Tentativi precedenti ({len(archive)})</summary>',
                 '<p>Questi tentativi restano separati dalle prove in coda. I conteggi includono solo le risposte concluse.</p>',
                 table(archive, records, now, active, True), '</details>']
    page.append('<h2>Deckard · Coder e XCoder</h2>')
    for i, engine in [(0,'Gufo'),(5,'Vulkan')]:
        pair = [original[i], original[i+10]]
        if any(r['Cartella'] in removed for r in pair):continue
        values = [r['Secondi_OpenCode'].replace(',','.') for r in pair]
        if all(r['Stato'].startswith(DONE) for r in pair) and all(values) and float(values[0]) > 0:
            x,y = map(float, values)
            page.append(f'<p>{engine} · Coder {duration(x)} · XCoder {duration(y)} · variazione del tempo {100*(y/x-1):+.1f}%</p>')
        else:
            page.append(f'<p>{engine} · confronto in attesa delle due prove.</p>')
    page += ['<h2>Come leggere le prove</h2>',
             '<p>Total Recall non ha un livello regolabile. TurboFCFusion usa Medium nel primo ciclo e XHigh nel secondo. '
             'La colonna Livello indica il valore inviato al motore.</p>',
             '<p>Avvio comprende rilascio del modello precedente e caricamento. OpenCode comprende generazione, '
             'esecuzione degli strumenti e verifiche fino alla risposta finale. Una build presente non certifica la giocabilità.</p>',
             '</body></html>']
    return '\n'.join(page)


def report(active):
    with (osdir/'stato-coda.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f, delimiter=';'))
    if len(rows) != 20:
        raise ValueError('Coda incompleta')
    archive = history(rows)
    all_rows = rows + archive
    try:
        saved = json.loads((osdir/'metriche-cache.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        saved = {}
    db = None
    try:
        db = sqlite3.connect(DATABASE.as_uri()+'?mode=ro', uri=True, timeout=.4)
    except sqlite3.Error:
        pass
    try:
        records = {r['Cartella']: summary(r['Cartella'], db, saved) for r in all_rows}
    finally:
        if db is not None:
            db.close()
    if records != saved:
        write('metriche-cache.json', json.dumps(records, indent=2))
    state=osdir/'Studio/stato.json'
    removed=set(json.loads(state.read_text(encoding='utf8')).get('removedReports',[])) if state.is_file() else set()
    removed.difference_update(r['Cartella'] for r in rows if r['Stato'] in ('In coda','In esecuzione'))
    write('confronto.html', render(rows, archive, records, active, removed))
    all_rows=[r for r in all_rows if r['Cartella'] not in removed]
    try:
        write('metriche.csv', export(all_rows, records), 'utf-8-sig')
    except PermissionError:
        # Excel may be holding the CSV. Keep supervision and the HTML live.
        print('CSV delle metriche occupato, nuovo tentativo al prossimo aggiornamento', flush=True)


if __name__=='__main__':
    k=ctypes.WinDLL('kernel32');k.OpenProcess.restype=ctypes.c_void_p
    h=k.OpenProcess(0x100000,False,int(sys.argv[1]))
    while True:
        alive=bool(h) and k.WaitForSingleObject(ctypes.c_void_p(h),0)==258
        try:report(alive)
        except OSError as e:print(e,flush=True)
        if not alive:break
        time.sleep(15)

