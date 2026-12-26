"""Exercise both stop actions and pairing errors without opening the real launcher."""
from pathlib import Path
import re
import sys
import tempfile
import threading
import runpy
from unittest.mock import patch, Mock

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import server, lan, gufo_api

with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    config=folder/'launcher-coding.json'
    flag=folder/'manual-stop.flag'
    manager=Mock()
    manager.stop.return_value={'state':'stopped'}
    event=threading.Event()
    with patch('evo_perf.mount'):
        app=server.create_app(config,manager,event)
    gufo_api.gateway(app,manager,config,'test-key',lambda:None)
    client=app.test_client()
    page=client.get('/').text
    token=re.search('name="gufo-token" content="([^"]+)"',page)[1]
    headers={'X-Gufo-Token':token}
    assert 'Stop model' in page and 'Stop server' in page and 'Stop all' not in page
    assert 'id="server-view"' in page and 'id="shutdown-server"' in page
    launcher=page.split('id="launcher-view"',1)[1].split('id="server-view"',1)[0]
    for name in ['x3-project-options','evo-idle','tb-mode','api-options','tuning']:
        assert f'id="{name}"' in page and f'id="{name}"' not in launcher
    assert 'id="template-prompt"' in launcher
    assert client.post('/api/stop',json={'scope':'all'}).status_code==403
    assert client.post('/api/stop',json={},headers=headers).status_code==200
    assert not event.is_set() and not flag.exists()
    assert client.post('/api/stop',json={'scope':'all'},headers=headers).status_code==200
    assert event.wait(2) and flag.exists()
    scope=runpy.run_path(str(root/'gufo-coding.py'),run_name='test')
    manual=scope['manual_stop']
    with patch.dict(manual.__globals__,root=folder), patch.dict('os.environ',{'GUFO_X3_HEADLESS':'0'}):
        for arg in ('--gateway','--search-only'):
            with patch.object(sys,'argv',['gufo-coding.py',arg]):assert manual()
        with patch.object(sys,'argv',['gufo-coding.py']):assert not manual()
    with patch.object(lan.socket,'getaddrinfo',return_value=[]), patch('builtins.input',side_effect=['bad-ip','127.0.0.1','192.168.10.90','']),patch.object(lan.socket,'socket') as sock:
        sock.return_value.__enter__.return_value.bind.side_effect=OSError(10049,'not local')
        assert lan.server_address()==''
    pair=folder/'Gufo-pair.json'
    pair.write_text('{"host":"192.168.10.20"}')
    (folder/'lan.key').touch()
    with patch.object(lan,'ROOT',folder),patch.object(lan,'PAIR',pair),patch.object(lan,'server_address',return_value='192.168.10.20'),patch.object(lan,'pair') as generate,patch('builtins.input',side_effect=['','192.168.10.20','','']):
        lan.configure_server()
        generate.assert_not_called()
print('PASS: model-only stop, full exit, auto-start inhibition, explicit restart, IPv4 retry, reuse pairing')
