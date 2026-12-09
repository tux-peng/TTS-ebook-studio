import io
import json
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

import abm_to_audio as cli


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.book = self.root / 'book.abm'
        self.out = self.root / 'audio'
        self.write_book()
        self.tts = patch.object(cli, 'fetch_wav', side_effect=self.wav).start()
        self.merge = patch.object(cli, 'assemble_m4b', side_effect=self.assemble).start()
        self.encode = patch.object(cli, 'encode_audio', side_effect=self.encode_audio).start()
        patch.object(cli.shutil, 'which', return_value='/mock/tool').start()
        self.addCleanup(patch.stopall)

    def write_book(self, text='First chapter.', author='Author', cover=b'cover1'):
        with zipfile.ZipFile(self.book, 'w') as z:
            z.writestr('manifest.json', json.dumps({'title': 'Book', 'author': author,
                       'cover_file': 'cover.jpg', 'chapters': [{'filename': '1.txt', 'title': 'One'}]}))
            z.writestr('chapters/1.txt', text)
            z.writestr('cover.jpg', cover)

    @staticmethod
    def wav(url, text, timeout, attempts, voice):
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(text.encode() * 2)
        return buf.getvalue()

    @staticmethod
    def assemble(paths, titles, destination, book, author, bitrate, cover):
        destination.write_bytes(b''.join(p.read_bytes() for p in paths) + bitrate.encode() + cover)

    @staticmethod
    def encode_audio(source, target, fmt, bitrate, book, author, title, idx):
        target.write_bytes(source.read_bytes() + bitrate.encode() + author.encode())

    def run_cli(self, *args):
        with patch.object(sys, 'argv', ['abm_to_audio.py', str(self.book), '-o', str(self.out), *args]):
            cli.main()

    def test_text_edit_and_unchanged_cache(self):
        self.run_cli()
        self.run_cli()
        self.assertEqual(self.tts.call_count, 1)
        self.write_book(text='Updated chapter.')
        self.run_cli()
        self.assertEqual(self.tts.call_count, 2)

    def test_bitrate_metadata_and_preserved_wav(self):
        self.run_cli()
        wav = (self.out / '001_One.wav').read_bytes()
        self.run_cli('--format', 'mp3', '--bitrate', '32k')
        self.run_cli('--format', 'mp3', '--bitrate', '64k')
        self.write_book(author='Other')
        self.run_cli('--format', 'mp3', '--bitrate', '64k')
        self.assertEqual(self.encode.call_count, 3)
        self.assertEqual(self.tts.call_count, 1)
        self.assertEqual((self.out / '001_One.wav').read_bytes(), wav)

    def test_assembly_invalidation(self):
        self.run_cli('--assemble-m4b')
        self.run_cli('--assemble-m4b')
        self.assertEqual(self.merge.call_count, 1)
        self.write_book(text='Updated chapter.')
        self.run_cli('--assemble-m4b')
        self.run_cli('--assemble-m4b', '--m4b-bitrate', '96k')
        self.write_book(text='Updated chapter.', cover=b'cover2')
        self.run_cli('--assemble-m4b', '--m4b-bitrate', '96k')
        self.assertEqual(self.merge.call_count, 4)
        self.run_cli('--assemble-m4b', '--m4b-bitrate', '96k', '--force')
        self.assertEqual(self.merge.call_count, 5)

    def test_assemble_only_refuses_stale_chapter(self):
        self.run_cli()
        self.run_cli('--assemble-only')
        self.write_book(text='Updated chapter.')
        with self.assertRaisesRegex(ValueError, 'stale or unverified'):
            self.run_cli('--assemble-only')
        self.assertEqual(self.tts.call_count, 1)

    def test_legacy_sidecar_and_modified_audio(self):
        self.run_cli()
        sidecar = self.out / '001_One.wav.tts.json'
        sidecar.write_text('{}')
        self.run_cli()
        (self.out / '001_One.wav').write_bytes(b'tampered')
        self.run_cli()
        self.assertEqual(self.tts.call_count, 1)
        self.assertTrue(cli.cache_matches(self.out / '001_One.wav', sidecar,
                                         json.loads(sidecar.read_text())['identity']))


if __name__ == '__main__':
    unittest.main()
