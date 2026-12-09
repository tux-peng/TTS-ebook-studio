import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication
    import abm_to_audio_gui as gui
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, 'PyQt6 is not installed')
class EngineProfileTests(unittest.TestCase):
    def test_start_switch_and_restore_custom_profiles(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / 'settings.ini'), QSettings.Format.IniFormat)
            with patch.object(gui, 'QSettings', return_value=settings), patch.object(gui, 'Runner') as runner:
                window = gui.Window()
                book = Path(tmp) / 'book.abm'
                book.touch()
                window.archive.setText(str(book))
                window.total_chapters = 1
                window.fmt.setCurrentIndex(window.fmt.findData('wav'))
                window.engine.setCurrentText('Kokoro')
                window.url.setText('http://localhost:9001/custom')
                window._url_edited()
                window.voice.setCurrentText('custom_voice')
                self.assertEqual(window.chapter_silence.value(), 4.0)
                window.chapter_silence.setValue(2.5)
                window._start()
                command = runner.call_args.args[0]
                self.assertEqual(command[command.index('--chapter-silence') + 1], '2.5')
                self.assertEqual(command[command.index('--engine') + 1], 'Kokoro')
                self.assertEqual(command[command.index('--voice') + 1], 'custom_voice')
                self.assertEqual(window._active_engine, 'Kokoro')
                window._on_done(0, False)
                window.engine.setCurrentText('Qwen3')
                self.assertEqual(window.port.value(), 7861)
                self.assertEqual(window.voice.currentText(), 'Ryan')
                window.engine.setCurrentText('Kokoro')
                self.assertEqual(window.port.value(), 9001)
                window._save_settings()
                window.close()
                restored = gui.Window()
                self.assertEqual(restored.engine.currentText(), 'Kokoro')
                self.assertEqual(restored.url.text(), 'http://localhost:9001/custom')
                self.assertEqual(restored.voice.currentText(), 'custom_voice')
                self.assertEqual(restored.chapter_silence.value(), 2.5)
                restored.close()
