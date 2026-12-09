import tempfile
import unittest
import wave
from pathlib import Path

from abm_to_audio import combine_wavs


class SilenceTests(unittest.TestCase):
    def test_pcm_silence_once_after_multiple_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for width in (1, 2, 3, 4):
                for channels in (1, 2):
                    with self.subTest(width=width, channels=channels):
                        speech_frame = b'\x22' * width * channels
                        chunks = [root / 'a.wav', root / 'b.wav']
                        for path in chunks:
                            with wave.open(str(path), 'wb') as w:
                                w.setnchannels(channels)
                                w.setsampwidth(width)
                                w.setframerate(8000)
                                w.writeframes(speech_frame * 10)
                        for seconds in (0, 0.5, 4):
                            destination = root / 'out.wav'
                            combine_wavs(chunks, destination, seconds)
                            with wave.open(str(destination), 'rb') as w:
                                self.assertEqual(w.getnframes(), 20 + round(8000 * seconds))
                                self.assertEqual(w.readframes(20), speech_frame * 20)
                                sample = b'\x80' if width == 1 else b'\x00' * width
                                self.assertEqual(w.readframes(w.getnframes()),
                                                 sample * channels * round(8000 * seconds))

    def test_invalid_duration(self):
        for duration in (-1, 61, float('nan'), float('inf')):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                combine_wavs([], Path('unused.wav'), duration)


if __name__ == '__main__':
    unittest.main()
