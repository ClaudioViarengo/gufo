"""Sorveglia la coda locale e recupera le esecuzioni interrotte."""
import ctypes
import csv
import datetime as dt
import json
import msvcrt
from pathlib import Path
import subprocess
import sys
import time

import recupero as queue
from confronto import report
from diagnostica_gpu import LogCapture


PENDING = {'In coda', 'In esecuzione'}
SUCCESS = ('Terminato,', 'OpenCode terminato')
MAX_SILENCE = 45 * 60


def processes():
    command = """
    $items = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='opencode-cli.exe'" |
        Select-Object ProcessId,ParentProcessId,CommandLine)
    ConvertTo-Json -InputObject $items -Compress
    """
    data = subprocess.check_output(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
        timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return json.loads(data.decode('utf-8', errors='replace'))


def read_queue():
    with Path('stato-coda.csv').open(encoding='utf-8-sig', newline='') as stream:
        header, *rows = csv.reader(stream, delimiter=';')
    if len(rows) != 20:
        raise ValueError(f'La coda contiene {len(rows)} prove')
    return header, rows


def stop_owned(pid):
    subprocess.run(
        ['taskkill.exe', '/PID', str(pid), '/T', '/F'],
        check=True, capture_output=True, timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def gpu_retry_loop(transcript):
    if not transcript.exists():
        return False
    with transcript.open('rb') as stream:
        stream.seek(max(0, transcript.stat().st_size - 256 * 1024))
        lines = stream.read().splitlines()
    errors = []
    for line in reversed(lines):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get('type')
        if kind in {'tool_use', 'text', 'step_finish'}:
            break
        error = event.get('error') or {}
        if kind == 'retry' and 'device_lost' in str(error.get('response', {}).get('body', '')):
            errors.append(event['timestamp'] / 1000)
    return len(errors) >= 3 and time.time() - min(errors) >= 120


def interrupted(row, header, inventory, workers):
    name = row[0]
    transcript = Path(name + '.jsonl')
    begin = dt.datetime.fromisoformat(row[13] or row[4]).timestamp()
    latest = max(begin, transcript.stat().st_mtime) if transcript.exists() else begin
    gpu_lost = gpu_retry_loop(transcript)
    if workers and time.time() - latest < MAX_SILENCE and not gpu_lost:
        return False
    for pid in workers:
        stop_owned(pid)
    remaining = processes() if workers else inventory
    for process in remaining:
        if f'--title "GUFO produzione {name} | Platform React"' in (process['CommandLine'] or ''):
            stop_owned(process['ProcessId'])
    queue.finish(row, queue.now(), 'device_lost' if gpu_lost else 'watchdog', 'Interrotto dal monitor')
    queue.write('interrotto-' + name + '.csv', [header, row])
    base = name.split('-watchdog')[0]
    for attempt in range(1, 4):
        destination = Path(f'{base}-watchdog{attempt}')
        if not destination.exists():
            destination.mkdir()
            row[0] = destination.name
            row[3:9] = ['In coda', '', '', '', '', '']
            row[12:15] = ['', '', '']
            row[15] += ' | Ripreso dal monitor'
            break
    else:
        row[3] = 'Errore dopo 3 riprese del monitor'
    queue.log(name, row[3], row[0])
    return True


def monitor(initial_pid):
    child = None
    gpu_log = LogCapture()
    while True:
        try:
            gpu_log.capture()
            header, rows = read_queue()
            inventory = processes()
            workers = [
                p['ProcessId'] for p in inventory
                if 'benchmark.py' in (p['CommandLine'] or '')
                and (p['ProcessId'] == initial_pid or str(queue.root).lower() in p['CommandLine'].lower())
            ]
            active = next((row for row in rows if row[3] == 'In esecuzione'), None)
            if active and interrupted(active, header, inventory, workers):
                queue.write('stato-coda.csv', [header, *rows])
                queue.write('tempi.csv', [header, *rows])
                workers = []
            if not any(row[3] in PENDING for row in rows):
                report(False)
                successes = sum(row[3].startswith(SUCCESS) for row in rows)
                message = f'20 prove concluse. {successes} completate, {20-successes} con errore o da verificare.'
                Path('esito-finale.txt').write_text(message + '\n', encoding='utf-8')
                queue.log(message)
                ctypes.windll.user32.MessageBoxW(None, message, 'Benchmark Gufo e Vulkan', 0x40)
                return
            if not workers and (child is None or child.poll() is not None):
                with Path('riavvii.log').open('ab', buffering=0) as output:
                    child = subprocess.Popen(
                        [sys.executable, '-u', str(queue.root / 'benchmark.py')],
                        cwd=queue.root, stdin=subprocess.DEVNULL,
                        stdout=output, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                queue.log('Coda riavviata', child.pid)
            report(True)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            queue.log('Controllo da ripetere', repr(error))
        time.sleep(30)


if __name__ == '__main__':
    with Path('monitor.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        monitor(int(sys.argv[1]))
