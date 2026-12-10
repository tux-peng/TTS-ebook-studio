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
    def wav(url, text, timeout, attempts, voice, model=None):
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

    def test_attribution_first_and_cache_invalidation(self):
        args = ('--url', 'http://localhost:9000/custom', '--engine', 'Kokoro', '--voice', 'af_heart')
        self.run_cli(*args, '--assemble-m4b')
        self.assertEqual(self.tts.call_args_list[0].args[1],
                         'This audiobook has been generated with the Kokoro TTS engine, using the af_heart voice.')
        self.assertEqual(self.tts.call_args_list[0].args[4], 'af_heart')
        paths, titles = self.merge.call_args.args[:2]
        self.assertEqual([p.name for p in paths], ['000_Chapter 0 - TTS Attribution.wav', '001_One.wav'])
        self.assertEqual(titles, ['Chapter 0 - TTS Attribution', 'One'])
        self.run_cli(*args, '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 2)
        self.assertEqual(self.merge.call_count, 1)
        self.run_cli(*args, '--engine', 'Supertonic', '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 3)
        self.assertEqual(self.merge.call_count, 2)
        self.run_cli(*args, '--voice', 'af_bella', '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 5)
        self.assertEqual(self.merge.call_count, 3)

    def test_single_chapter_selection_and_defaults(self):
        self.run_cli('--chapter', '1')
        self.assertEqual(self.tts.call_count, 1)
        intro = self.out / '000_Chapter 0 - TTS Attribution.wav'
        self.assertFalse(intro.exists())
        self.run_cli('--chapter', '0')
        self.assertTrue(intro.exists())
        self.assertEqual(self.tts.call_args.args[1],
                         'This audiobook has been generated with the Qwen3 TTS engine, using the server default voice.')
        self.assertIn('unknown TTS engine', cli.attribution_text('', 'http://localhost:9000/tts', ''))
        self.assertIn('Supertonic TTS engine', cli.attribution_text('', 'http://localhost:7788/tts', 'F1'))
        self.assertIn('Kokoro TTS engine', cli.attribution_text('', 'http://localhost:7860/tts', 'af_heart'))

    def test_upgrade_requires_attribution_for_assemble_only(self):
        self.run_cli('--chapter', '1')
        with self.assertRaisesRegex(ValueError, 'stale or unverified'):
            self.run_cli('--assemble-only')
        self.assertEqual(self.tts.call_count, 1)
        self.run_cli('--chapter', '0')
        self.run_cli('--assemble-only')
        self.assertEqual(self.tts.call_count, 2)
        self.assertEqual(self.merge.call_count, 1)

    def test_chapter_silence_rebuilds_without_tts(self):
        self.run_cli('--assemble-m4b')
        paths = sorted(self.out.glob('*.wav'))
        self.assertEqual(len(paths), 2)
        def frames(path):
            with wave.open(str(path), 'rb') as w:
                return w.getnframes(), w.getframerate(), w.readframes(w.getnframes())
        default = [frames(p) for p in paths]
        for count, rate, data in default:
            self.assertGreater(count, rate * 4)
            self.assertEqual(data[-rate * 4 * 2:], bytes(rate * 4 * 2))
        self.run_cli('--assemble-m4b', '--chapter-silence', '1.5')
        self.assertEqual(self.tts.call_count, 2)
        self.assertEqual(self.merge.call_count, 2)
        for path, (count, rate, _) in zip(paths, default):
            self.assertEqual(frames(path)[0], count - round(rate * 2.5))
        self.run_cli('--assemble-m4b', '--chapter-silence', '0')
        self.assertEqual(self.tts.call_count, 2)
        self.assertEqual(self.merge.call_count, 3)
        for path, (count, rate, _) in zip(paths, default):
            self.assertEqual(frames(path)[0], count - rate * 4)
        self.run_cli('--assemble-m4b', '--chapter-silence', '0')
        self.assertEqual(self.merge.call_count, 3)
        with self.assertRaisesRegex(ValueError, 'stale or unverified'):
            self.run_cli('--assemble-only', '--chapter-silence', '2')

    def test_invalid_chapter_silence(self):
        for value in ('-1', '61', 'nan', 'inf'):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                self.run_cli('--chapter-silence', value)
        self.assertEqual(self.tts.call_count, 0)

    def test_audiocpp_model_switch_invalidates_cache(self):
        self.run_cli('--audio-model', 'qwen3-0.6b', '--voice', 'Ryan', '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 2)
        self.run_cli('--audio-model', 'qwen3-0.6b', '--voice', 'Ryan', '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 2)
        self.run_cli('--audio-model', 'qwen3-1.7b', '--voice', 'Ryan', '--assemble-m4b')
        self.assertEqual(self.tts.call_count, 4)
        self.assertEqual(self.merge.call_count, 2)
        self.assertEqual(self.tts.call_args.args[-1], 'qwen3-1.7b')

    def test_text_edit_and_unchanged_cache(self):
        self.run_cli()
        self.run_cli()
        self.assertEqual(self.tts.call_count, 2)
        self.write_book(text='Updated chapter.')
        self.run_cli()
        self.assertEqual(self.tts.call_count, 3)

    def test_bitrate_metadata_and_preserved_wav(self):
        self.run_cli()
        wav = (self.out / '001_One.wav').read_bytes()
        self.run_cli('--format', 'mp3', '--bitrate', '32k')
        self.run_cli('--format', 'mp3', '--bitrate', '64k')
        self.write_book(author='Other')
        self.run_cli('--format', 'mp3', '--bitrate', '64k')
        self.assertEqual(self.encode.call_count, 6)
        self.assertEqual(self.tts.call_count, 2)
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
        self.assertEqual(self.tts.call_count, 2)

    def test_legacy_sidecar_and_modified_audio(self):
        self.run_cli()
        sidecar = self.out / '001_One.wav.tts.json'
        sidecar.write_text('{}')
        self.run_cli()
        (self.out / '001_One.wav').write_bytes(b'tampered')
        self.run_cli()
        self.assertEqual(self.tts.call_count, 2)
        self.assertTrue(cli.cache_matches(self.out / '001_One.wav', sidecar,
                                         json.loads(sidecar.read_text())['identity']))


if __name__ == '__main__':
    unittest.main()
