"""Run against the patched GUI without starting a GPU engine."""
import json
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import unittest

sys.path.append(str(Path(sys.argv.pop(1)).resolve() / "tools/gui"))
import server
import presets
import gufo_api


class GatewayTest(unittest.TestCase):
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "settings.json"
            doc = presets.new_document({"served_model_name": "demo"})
            config.write_text(json.dumps(doc), encoding="utf-8")
            manager = server.ProcessManager()
            stop = threading.Event()
            self.addCleanup(stop.set)
            gui = server.create_app(config, manager, stop)
            key = secrets.token_urlsafe(32)
            api = gufo_api.gateway(gui, manager, config, key, lambda: None)
            client = api.test_client()
            auth = {"Authorization": "Bearer " + key}
            self.assertEqual(client.get("/models").status_code, 401)
            self.assertEqual(client.get("/models", headers=auth).json["data"][0]["id"], "demo")
            self.assertEqual(client.get("/models/demo", headers=auth).json["object"], "model")
            self.assertEqual(client.get("/gufo/status", headers=auth).json["state"], "stopped")
            for body, expected in [({"model": "missing"}, 404),
                                   ({"model": "demo", "executable": "invalid"}, 400)]:
                self.assertEqual(client.post("/gufo/load", headers=auth, json=body).status_code, expected)
            self.assertEqual(client.post("/gufo/unload", headers=auth, json={}).json["state"], "stopped")
            self.assertIsNone(manager.snapshot()["pid"])


if __name__ == "__main__":
    unittest.main()
