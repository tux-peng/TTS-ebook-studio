import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import studio_frontend as frontend


class FrontendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.book = self.root / 'test.abm'
        with zipfile.ZipFile(self.book, 'w') as z:
            z.writestr('manifest.json', json.dumps({
                'title': 'Test', 'chapters': [{'filename': 'one.txt', 'title': 'One'}]}))
            z.writestr('chapters/one.txt', 'Hello.')

    def test_presets_and_archive(self):
        self.assertEqual(len(frontend.ENGINE_PRESETS), 12)
        meta, chapters = frontend.inspect_archive(self.book)
        self.assertEqual(meta['title'], 'Test')
        self.assertEqual([i for i, _ in chapters], [0, 1])
        self.assertEqual(frontend.output_path(str(self.book)), self.root / 'test_audio')

    def test_audiocpp_arguments(self):
        engine = frontend.DEFAULT_ENGINE
        profile = frontend.default_profile(engine)
        profile.update(url='http://localhost:9999/custom', model='custom-kokoro', voice='af_bella')
        cmd = frontend.build_command(str(self.book), '', engine, profile,
                                     fmt='wav', chapter=0, silence=2.5)
        for flag, expected in [('--audio-model', 'custom-kokoro'), ('--url', profile['url']),
                               ('--voice', 'af_bella'), ('--chapter', '0'), ('--chapter-silence', '2.5')]:
            self.assertEqual(cmd[cmd.index(flag) + 1], expected)
        self.assertNotIn('--bitrate', cmd)

    def test_legacy_and_assembly_arguments(self):
        profile = frontend.default_profile('Qwen3')
        with patch.object(frontend.shutil, 'which', return_value='/mock/tool'):
            cmd = frontend.build_command(str(self.book), '', 'Qwen3', profile,
                                         assemble_only=True, force=True)
        self.assertNotIn('--audio-model', cmd)
        self.assertIn('--assemble-only', cmd)
        self.assertIn('--assemble-m4b', cmd)
        self.assertIn('--force', cmd)

    def test_invalid_settings(self):
        profile = frontend.default_profile(frontend.DEFAULT_ENGINE)
        with self.assertRaisesRegex(ValueError, 'all chapters'):
            frontend.build_command(str(self.book), '', frontend.DEFAULT_ENGINE, profile,
                                   fmt='wav', chapter=0, assemble=True)
        with self.assertRaisesRegex(ValueError, 'silence'):
            frontend.build_command(str(self.book), '', frontend.DEFAULT_ENGINE, profile,
                                   fmt='wav', silence=float('nan'))
        profile['model'] = ''
        with self.assertRaisesRegex(ValueError, 'model ID'):
            frontend.build_command(str(self.book), '', frontend.DEFAULT_ENGINE, profile, fmt='wav')
