import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from safe_runner import run

class IncrementalCheckpointTest(unittest.TestCase):
    def test_checkpoint_before_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "producer.py"
            checkpoint = root / "checkpoint.json"
            ack = root / "ack"
            script.write_text("import pathlib, time\np=pathlib.Path(__file__).parent\n(p/'checkpoint.json').write_text('{\\\"symbol\\\":\\\"TEST\\\"}')\nwhile not (p/'ack').exists(): time.sleep(.05)\n")
            seen = []
            def ingest():
                if checkpoint.exists() and not ack.exists():
                    seen.append(json.loads(checkpoint.read_text()))
                    ack.touch()
            run(str(script), timeout=10, on_checkpoint=ingest)
            self.assertEqual(seen, [{"symbol": "TEST"}])

    def test_timeout_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "producer.py"
            checkpoint = root / "checkpoint"
            script.write_text("import pathlib, time\n(pathlib.Path(__file__).parent/'checkpoint').touch()\ntime.sleep(30)\n")
            seen = []
            with self.assertRaises(subprocess.TimeoutExpired):
                run(str(script), timeout=4, on_checkpoint=lambda: seen.append(checkpoint.exists()))
            self.assertIn(True, seen)
