import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from audiocpp_support import CATALOG, GUI_PRESETS, server_config, speech_payload
import abm_to_audio as cli


class AudioCppTests(unittest.TestCase):
    def test_payloads(self):
        self.assertEqual(speech_payload('hello', 'F1', 'supertonic'),
                         {'input': 'hello', 'voice': 'F1', 'model': 'supertonic'})
        self.assertEqual(speech_payload('hello', '', 'voxcpm2'),
                         {'input': 'hello', 'model': 'voxcpm2'})
        self.assertEqual(speech_payload('hello', 'F1'), {'text': 'hello', 'voice': 'F1'})

    def test_catalog_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, 'Missing model weights'):
                server_config(root)
            for model in CATALOG:
                path = root / model['file']
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            config = server_config(root, 'vulkan', 9090)
            self.assertEqual(len(config['models']), 9)
            self.assertEqual(len(GUI_PRESETS), 9)
            self.assertEqual(config['max_loaded_models'], 1)
            self.assertEqual(config['port'], 9090)
            for model, entry in zip(CATALOG, config['models']):
                path = root / model['file']
                self.assertEqual(Path(entry['path']), path.parent if model['package_directory'] else path)
                self.assertEqual(entry['id'], model['id'])
                self.assertEqual(entry['family'], model['family'])

    def test_http_request(self):
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b'\x00\x00' * 20)
        with patch.object(cli.urllib.request, 'urlopen') as open_url:
            open_url.return_value.__enter__.return_value.read.return_value = buf.getvalue()
            self.assertEqual(cli.fetch_wav('http://localhost:8080/v1/audio/speech', 'hello',
                                           10, 1, 'Ryan', 'qwen3-0.6b'), buf.getvalue())
            request = open_url.call_args.args[0]
            self.assertEqual(json.loads(request.data),
                             {'model': 'qwen3-0.6b', 'input': 'hello', 'voice': 'Ryan'})


if __name__ == '__main__':
    unittest.main()
