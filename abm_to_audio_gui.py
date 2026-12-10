#!/usr/bin/env python3
"""PyQt6 interface for abm_to_audio.py. Place both files together."""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit, urlunsplit
import shutil
import signal
import subprocess
import sys
import zipfile
from pathlib import Path

from PyQt6.QtCore import QSettings, QThread, pyqtSignal, Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget
)
from PyQt6.QtCore import QUrl
from abm_builder_gui import ArchiveBuilder
from audiocpp_support import GUI_PRESETS, DEFAULT_URL as AUDIOCPP_URL

BACKEND = Path(__file__).resolve().with_name('abm_to_audio.py')
DEFAULT_URL = 'http://127.0.0.1:7861/v1/tts'
ENGINE_PRESETS = {
    'Supertonic': {'port': 7788, 'voices': ['F1', 'F2', 'F3', 'F4', 'M1', 'M2', 'M3', 'M4'], 'default': 'F1'},
    'Kokoro': {'port': 7860, 'voices': ['af_heart', 'af_bella', 'af_sarah', 'am_adam', 'am_michael', 'bf_emma', 'bm_george'], 'default': 'af_heart'},
    'Qwen3': {'port': 7861, 'voices': ['Ryan', 'Vivian', 'Serena', 'Aiden', 'Dylan', 'Eric', 'Ono_Anna', 'Sohee'], 'default': 'Ryan'},
}

ENGINE_PRESETS = {**GUI_PRESETS, **ENGINE_PRESETS}
DEFAULT_ENGINE = 'audio.cpp - Kokoro 82M'


def endpoint_with_port(endpoint, port):
    raw = endpoint.strip()
    if not raw:
        raw = DEFAULT_URL
    if '://' not in raw:
        raw = 'http://' + raw
    parsed = urlsplit(raw)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('Enter a valid http:// or https:// endpoint URL.')
    if parsed.username or parsed.password:
        raise ValueError('Endpoint URL cannot include credentials.')
    port_num = int(port)
    if not 1 <= port_num <= 65535:
        raise ValueError('Port must be between 1 and 65535.')
    host = parsed.hostname
    if ':' in host:
        host = f'[{host}]'
    return urlunsplit((parsed.scheme, f'{host}:{port_num}', parsed.path or '/v1/tts', parsed.query, parsed.fragment))



class Runner(QThread):
    output = pyqtSignal(str)
    result = pyqtSignal(int, bool)

    def __init__(self, command, parent=None):
        super().__init__(parent)
        self.command = command
        self.proc = None
        self.cancelled = False

    def run(self):
        try:
            startup = {'start_new_session': True} if os.name == 'posix' else {}
            self.proc = subprocess.Popen(
                self.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, errors='replace', **startup)
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self.output.emit(line.rstrip('\r\n'))
            code = self.proc.wait()
            self.result.emit(code, self.cancelled)
        except Exception as exc:
            self.output.emit(f'ERROR: {exc}')
            self.result.emit(1, self.cancelled)

    def stop(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            try:
                if os.name == 'posix':
                    os.killpg(self.proc.pid, signal.SIGTERM)
                else:
                    self.proc.terminate()
            except (ProcessLookupError, OSError):
                pass


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('ABM Audiobook TTS Studio')
        self.resize(850, 780)
        self.settings = QSettings('LocalTools', 'ABM TTS Studio audio.cpp')
        self.runner = None
        self.total_chapters = 0
        self.current_chapter = 0
        self._switching_engine = False
        self._active_engine = DEFAULT_ENGINE
        self._build_ui()
        self._restore_settings()
        self._update_format()
        self._update_assembly()

    def _build_ui(self):
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        root = QWidget()
        self.tabs.addTab(root, 'TTS conversion')
        self.builder = ArchiveBuilder(self._use_created_archive, self)
        self.tabs.addTab(self.builder, 'Create ABM archive')
        main = QVBoxLayout(root)

        source = QGroupBox('Book and output')
        src = QGridLayout(source)
        self.archive = QLineEdit()
        self.archive.setPlaceholderText('Choose an Audiobook Maker .abm archive')
        browse_book = QPushButton('Browse…')
        browse_book.clicked.connect(self._browse_archive)
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText('Leave empty to use <archive>_audio')
        browse_out = QPushButton('Browse…')
        browse_out.clicked.connect(self._browse_output)
        src.addWidget(QLabel('ABM archive:'), 0, 0)
        src.addWidget(self.archive, 0, 1)
        src.addWidget(browse_book, 0, 2)
        src.addWidget(QLabel('Output folder:'), 1, 0)
        src.addWidget(self.output_dir, 1, 1)
        src.addWidget(browse_out, 1, 2)
        self.book_info = QLabel('Choose an archive to inspect its chapter list.')
        self.book_info.setWordWrap(True)
        src.addWidget(self.book_info, 2, 1, 1, 2)
        self.archive.editingFinished.connect(self._load_archive)
        main.addWidget(source)

        endpoint_box = QGroupBox('Text-to-speech server')
        endpoint_form = QFormLayout(endpoint_box)
        self.url = QLineEdit(AUDIOCPP_URL)
        self.url.setPlaceholderText(AUDIOCPP_URL)
        self.engine = QComboBox()
        self.engine.addItems(ENGINE_PRESETS)
        self.engine.setCurrentText(DEFAULT_ENGINE)
        self.engine.currentTextChanged.connect(self._engine_changed)
        endpoint_form.addRow('TTS engine:', self.engine)
        endpoint_form.addRow('Endpoint URL:', self.url)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(8080)
        self.port.valueChanged.connect(self._port_changed)
        self.url.editingFinished.connect(self._url_edited)
        endpoint_form.addRow('Port (editable):', self.port)
        self.audio_model = QLineEdit()
        self.audio_model.setToolTip('Model ID registered in audio.cpp server config. Editable for custom server IDs.')
        endpoint_form.addRow('audio.cpp model ID:', self.audio_model)
        self.voice = QComboBox()
        self.voice.setEditable(True)
        self.voice.addItems(ENGINE_PRESETS[DEFAULT_ENGINE]['voices'])
        self.voice.setCurrentText(ENGINE_PRESETS[DEFAULT_ENGINE]['default'])
        self.voice.setToolTip('Choose a preset or type any voice accepted by your TTS server.')
        endpoint_form.addRow('Voice (editable):', self.voice)
        self.chunk_size = QSpinBox()
        self.chunk_size.setRange(100, 20000)
        self.chunk_size.setValue(650)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 3600)
        self.timeout.setValue(300)
        self.timeout.setSuffix(' seconds')
        self.retries = QSpinBox()
        self.retries.setRange(1, 20)
        self.retries.setValue(3)
        row = QWidget()
        r = QHBoxLayout(row)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(QLabel('Characters/request'))
        r.addWidget(self.chunk_size)
        r.addSpacing(14)
        r.addWidget(QLabel('Timeout'))
        r.addWidget(self.timeout)
        r.addSpacing(14)
        r.addWidget(QLabel('Retries'))
        r.addWidget(self.retries)
        r.addStretch()
        endpoint_form.addRow('Request settings:', row)
        main.addWidget(endpoint_box)

        audio = QGroupBox('Audio and assembly')
        audio_form = QFormLayout(audio)
        self.fmt = QComboBox()
        self.fmt.addItem('WAV (lossless PCM)', 'wav')
        self.fmt.addItem('MP3', 'mp3')
        self.fmt.addItem('Speex / SPX', 'spx')
        self.fmt.addItem('M4B (individual chapters)', 'm4b')
        self.fmt.setCurrentIndex(2)
        self.fmt.currentIndexChanged.connect(self._update_format)
        self.bitrate = QComboBox()
        self.bitrate.setEditable(True)
        format_row = QWidget()
        fr = QHBoxLayout(format_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.addWidget(self.fmt)
        fr.addWidget(QLabel('Bitrate:'))
        fr.addWidget(self.bitrate)
        fr.addStretch()
        audio_form.addRow('Chapter output:', format_row)
        self.chapter_silence = QDoubleSpinBox()
        self.chapter_silence.setRange(0, 60)
        self.chapter_silence.setDecimals(1)
        self.chapter_silence.setSingleStep(0.5)
        self.chapter_silence.setValue(4.0)
        self.chapter_silence.setSuffix(' seconds')
        self.chapter_silence.setToolTip('Extra silence after every chapter, including Chapter 0 and the final chapter. Set to 0 to disable.')
        audio_form.addRow('End-of-chapter silence:', self.chapter_silence)
        self.chapter = QComboBox()
        self.chapter.addItem('Entire book (all chapters)', None)
        audio_form.addRow('Chapters:', self.chapter)
        self.assemble = QCheckBox('Create a complete chapter-marked M4B using m4b-tool')
        self.assemble.toggled.connect(self._update_assembly)
        self.assemble_only = QCheckBox('Assemble only (use previously generated chapter files; no TTS)')
        self.assemble_only.toggled.connect(self._update_assembly)
        self.m4b_bitrate = QComboBox()
        self.m4b_bitrate.setEditable(True)
        self.m4b_bitrate.addItems(['64k', '48k', '32k', '96k', '128k'])
        audio_form.addRow('', self.assemble)
        audio_form.addRow('', self.assemble_only)
        audio_form.addRow('Whole-book AAC bitrate:', self.m4b_bitrate)
        self.force = QCheckBox('Force regeneration (ignore completed files and cached audio)')
        audio_form.addRow('', self.force)
        main.addWidget(audio)

        controls = QHBoxLayout()
        self.start_btn = QPushButton('Start conversion')
        self.start_btn.clicked.connect(self._start)
        self.cancel_btn = QPushButton('Cancel')
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        self.open_btn = QPushButton('Open output folder')
        self.open_btn.clicked.connect(self._open_output)
        controls.addWidget(self.start_btn)
        controls.addWidget(self.cancel_btn)
        controls.addWidget(self.open_btn)
        controls.addStretch()
        main.addLayout(controls)
        self.progress_label = QLabel('Ready')
        main.addWidget(self.progress_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        main.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText('Conversion output will appear here.')
        self.log.setMaximumBlockCount(5000)
        main.addWidget(self.log, 1)
        self.statusBar().showMessage('Ready')

    def _restore_settings(self):
        for widget, key in ((self.output_dir, 'output_dir'), (self.archive, 'archive')):
            widget.setText(str(self.settings.value(key, widget.text())))
        self.engine_profiles = {}
        for name, preset in ENGINE_PRESETS.items():
            self.engine_profiles[name] = {
                'url': str(self.settings.value(f'engine/{name}/url', preset.get('url', f'http://127.0.0.1:{preset["port"]}/v1/tts'))),
                'model': str(self.settings.value(f'engine/{name}/model', preset.get('model', ''))),
                'port': int(self.settings.value(f'engine/{name}/port', preset['port'])),
                'voice': str(self.settings.value(f'engine/{name}/voice', preset['default'])),
            }
        selected = str(self.settings.value('engine', DEFAULT_ENGINE))
        if selected not in ENGINE_PRESETS:
            selected = DEFAULT_ENGINE
        self._switching_engine = True
        self.engine.setCurrentText(selected)
        self._active_engine = selected
        self._apply_profile(selected)
        self._switching_engine = False
        for widget, key in ((self.chunk_size, 'chunk_size'), (self.timeout, 'timeout'), (self.retries, 'retries')):
            widget.setValue(int(self.settings.value(key, widget.value())))
        self.chapter_silence.setValue(self.settings.value('chapter_silence', 4.0, type=float))
        saved_format = str(self.settings.value('format', 'spx'))
        index = self.fmt.findData(saved_format)
        if index >= 0:
            self.fmt.setCurrentIndex(index)
        self._update_format()
        self.bitrate.setCurrentText(str(self.settings.value('bitrate', self.bitrate.currentText())))
        self.m4b_bitrate.setCurrentText(str(self.settings.value('m4b_bitrate', '64k')))
        self.assemble.setChecked(str(self.settings.value('assemble', 'false')).lower() == 'true')
        self.assemble_only.setChecked(False)
        self._load_archive()

    def _save_settings(self):
        self._stash_profile(self._active_engine)
        self.settings.setValue('engine', self._active_engine)
        for name, profile in self.engine_profiles.items():
            for key, value in profile.items():
                self.settings.setValue(f'engine/{name}/{key}', value)
        vals = dict(url=self.url.text(), output_dir=self.output_dir.text(), archive=self.archive.text(),
                    chunk_size=self.chunk_size.value(), timeout=self.timeout.value(), retries=self.retries.value(),
                    format=self.fmt.currentData(), bitrate=self.bitrate.currentText(),
                    chapter_silence=self.chapter_silence.value(),
                    m4b_bitrate=self.m4b_bitrate.currentText(), assemble=self.assemble.isChecked())
        for k, v in vals.items():
            self.settings.setValue(k, v)

    def _stash_profile(self, name):
        if name not in ENGINE_PRESETS:
            return
        self.engine_profiles[name] = {
            'url': self.url.text().strip(),
            'port': self.port.value(),
            'voice': self.voice.currentText().strip(),
            'model': self.audio_model.text().strip(),
        }

    def _apply_profile(self, name):
        profile = self.engine_profiles[name]
        self._switching_engine = True
        self.url.setText(profile['url'])
        self.port.setValue(profile['port'])
        self.audio_model.setText(profile['model'])
        self.audio_model.setEnabled(bool(ENGINE_PRESETS[name].get('model')))
        self.voice.clear()
        self.voice.addItems(ENGINE_PRESETS[name]['voices'])
        self.voice.setCurrentText(profile['voice'])
        self._switching_engine = False

    def _engine_changed(self, name):
        if self._switching_engine or not hasattr(self, 'engine_profiles'):
            return
        self._stash_profile(self._active_engine)
        self._active_engine = name
        self._apply_profile(name)
        self._save_settings()

    def _port_changed(self, value):
        if self._switching_engine:
            return
        try:
            self.url.setText(endpoint_with_port(self.url.text(), value))
        except ValueError:
            pass

    def _url_edited(self):
        if self._switching_engine:
            return
        try:
            parsed = urlsplit(self.url.text().strip())
            port = parsed.port
            if port:
                self._switching_engine = True
                self.port.setValue(port)
                self._switching_engine = False
        except ValueError:
            pass

    def _use_created_archive(self, path):
        if self.runner is not None:
            QMessageBox.warning(self, 'Conversion running', 'Finish or cancel the current conversion before selecting a new archive.')
            return
        self.archive.setText(str(path))
        self._load_archive()
        self.tabs.setCurrentIndex(0)

    def _browse_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose ABM archive',
                 self.archive.text() or str(Path.home()), 'ABM archives (*.abm);;All files (*)')
        if path:
            self.archive.setText(path)
            self._load_archive()

    def _browse_output(self):
        path = QFileDialog.getExistingDirectory(self, 'Output directory',
                   self.output_dir.text() or str(Path.home()))
        if path:
            self.output_dir.setText(path)

    def _load_archive(self):
        self.chapter.clear()
        self.chapter.addItem('Entire book (all chapters)', None)
        self.total_chapters = 0
        path = Path(self.archive.text().strip()).expanduser()
        if not path.is_file():
            self.book_info.setText('Choose an existing .abm file to inspect its chapters.')
            return
        try:
            import json
            with zipfile.ZipFile(path) as z:
                if 'manifest.json' in z.namelist():
                    meta = json.loads(z.read('manifest.json'))
                    chapters = meta.get('chapters', [])
                    if not chapters:
                        chapters = [{'title': Path(n).stem} for n in sorted(z.namelist())
                                    if n.startswith('chapters/') and n.lower().endswith('.txt')]
                else:
                    meta = {}
                    chapters = [{'title': Path(n).stem} for n in sorted(z.namelist())
                                if n.startswith('chapters/') and n.lower().endswith('.txt')]
            self.total_chapters = len(chapters) + 1 if chapters else 0
            if chapters:
                self.chapter.addItem('000 — Chapter 0 - TTS Attribution', 0)
            for idx, ch in enumerate(chapters, 1):
                self.chapter.addItem(f'{idx:03d} — {ch.get("title") or "Chapter " + str(idx)}', idx)
            self.book_info.setText(f'{meta.get("title", path.stem)}  ·  {meta.get("author", "Unknown author")}  ·  '
                                   f'{self.total_chapters} chapters')
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            self.book_info.setText(f'Unable to read archive: {exc}')

    def _update_format(self):
        fmt = self.fmt.currentData()
        previous = self.bitrate.currentText()
        suggested = {'wav': '', 'spx': '32k', 'mp3': '192k', 'm4b': '64k'}
        presets = {'wav': [], 'spx': ['32k', '24k', '16k', '48k'],
                   'mp3': ['192k', '128k', '96k', '64k', '256k'],
                   'm4b': ['64k', '48k', '32k', '96k', '128k']}
        old_fmt = getattr(self, '_last_format', None)
        self.bitrate.clear()
        self.bitrate.addItems(presets[fmt])
        self.bitrate.setEnabled(fmt != 'wav')
        self.bitrate.setCurrentText(previous if old_fmt == fmt and previous else suggested[fmt])
        self._last_format = fmt

    def _update_assembly(self):
        assembling = self.assemble.isChecked() or self.assemble_only.isChecked()
        if self.assemble_only.isChecked() and not self.assemble.isChecked():
            self.assemble.setChecked(True)
        self.chapter.setEnabled(not assembling)
        if assembling:
            self.chapter.setCurrentIndex(0)
        self.assemble_only.setEnabled(self.assemble.isChecked())
        if not self.assemble.isChecked() and self.assemble_only.isChecked():
            self.assemble_only.setChecked(False)
        self.m4b_bitrate.setEnabled(self.assemble.isChecked())

    def _out_path(self):
        entered = self.output_dir.text().strip()
        if entered:
            return Path(entered).expanduser()
        archive = Path(self.archive.text().strip()).expanduser()
        return archive.with_name(archive.stem + '_audio')

    def _start(self):
        if self.runner is not None:
            return
        archive = Path(self.archive.text().strip()).expanduser()
        if not archive.is_file():
            QMessageBox.warning(self, 'Missing archive', 'Select an existing .abm archive.')
            return
        if not self.total_chapters:
            QMessageBox.warning(self, 'No chapters', 'This archive does not contain any detected chapters.')
            return
        self._url_edited()
        url = self.url.text().strip()
        if not re.match(r'^https?://\S+$', url, re.IGNORECASE):
            QMessageBox.warning(self, 'Invalid endpoint', 'Enter an HTTP or HTTPS TTS endpoint URL.')
            return
        if not BACKEND.is_file():
            QMessageBox.critical(self, 'Converter missing', f'Place abm_to_audio.py beside this GUI:\n{BACKEND}')
            return
        fmt = self.fmt.currentData()
        if (fmt != 'wav' or self.assemble.isChecked()) and not shutil.which('ffmpeg'):
            QMessageBox.critical(self, 'Missing FFmpeg', 'Install ffmpeg before encoding audio.')
            return
        if self.assemble.isChecked() and not shutil.which('m4b-tool'):
            QMessageBox.critical(self, 'Missing m4b-tool', 'Install m4b-tool to assemble a full M4B.')
            return
        bitrate = self.bitrate.currentText().strip()
        if fmt != 'wav' and not re.fullmatch(r'\d+[kKmM]?', bitrate):
            QMessageBox.warning(self, 'Invalid bitrate', 'Use a bitrate such as 32k or 192k.')
            return
        m4b_bitrate = self.m4b_bitrate.currentText().strip()
        if self.assemble.isChecked() and not re.fullmatch(r'\d+[kKmM]?', m4b_bitrate):
            QMessageBox.warning(self, 'Invalid M4B bitrate', 'Use a bitrate such as 64k.')
            return
        cmd = [sys.executable, '-u', str(BACKEND), str(archive),
               '--output', str(self._out_path()), '--url', url,
               '--engine', self.engine.currentText(),
               '--voice', self.voice.currentText().strip(),
               '--chunk-size', str(self.chunk_size.value()),
               '--timeout', str(self.timeout.value()), '--retries', str(self.retries.value()),
               '--chapter-silence', str(self.chapter_silence.value()),
               '--format', fmt]
        if ENGINE_PRESETS[self.engine.currentText()].get('model'):
            model = self.audio_model.text().strip()
            if not model:
                QMessageBox.warning(self, 'Missing model ID', 'Enter the registered audio.cpp model ID.')
                return
            cmd.extend(['--audio-model', model])
        if fmt != 'wav':
            cmd.extend(['--bitrate', bitrate])
        if self.assemble.isChecked():
            cmd.extend(['--assemble-m4b', '--m4b-bitrate', m4b_bitrate])
            if self.assemble_only.isChecked():
                cmd.append('--assemble-only')
        elif self.chapter.currentData() is not None:
            cmd.extend(['--chapter', str(self.chapter.currentData())])
        if self.force.isChecked():
            cmd.append('--force')
        self._save_settings()
        self.log.clear()
        self.log.appendPlainText('Launching converter…')
        self.current_chapter = 0
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_label.setText('Running…')
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.runner = Runner(cmd, self)
        self.runner.output.connect(self._on_log)
        self.runner.result.connect(self._on_done)
        self.runner.start()

    def _on_log(self, line):
        self.log.appendPlainText(line)
        match = re.search(r'^\[(\d+)/(\d+)\]', line)
        if match:
            current, total = map(int, match.groups())
            self.current_chapter = current
            self.progress_label.setText(f'Chapter {current} of {max(0, total - 1)}')
            if self.chapter.currentData() is not None:
                self.progress.setValue(5)
            else:
                self.progress.setValue(min(99, int(current / max(1, total) * 100)))
        elif re.search(r'^\s+Generating (\d+)/(\d+)', line):
            m = re.search(r'Generating (\d+)/(\d+)', line)
            n, total = map(int, m.groups())
            if self.chapter.currentData() is not None:
                pct = int(n / max(1, total) * 100)
            else:
                pct = int((self.current_chapter + n / max(1, total)) /
                          max(1, self.total_chapters) * 100)
            self.progress.setValue(min(99, max(0, pct)))
        elif 'Assembling complete audiobook' in line:
            self.progress_label.setText('Assembling M4B…')
        elif 'Preparing M4B chapter' in line:
            self.progress_label.setText(line.strip())

    def _on_done(self, code, cancelled):
        if cancelled:
            msg = 'Cancelled. Finished files and cached chunks are preserved.'
        elif code == 0:
            msg = 'Completed successfully.'
            self.progress.setValue(100)
        else:
            msg = f'Conversion failed (exit code {code}). Review the log.'
        self.log.appendPlainText('\n' + msg)
        self.progress_label.setText(msg)
        self.statusBar().showMessage(msg)
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        worker = self.runner
        self.runner = None
        if worker:
            worker.wait()
            worker.deleteLater()

    def _cancel(self):
        if self.runner:
            self.progress_label.setText('Cancelling…')
            self.cancel_btn.setEnabled(False)
            self.runner.stop()

    def _open_output(self):
        path = self._out_path()
        if not path.exists():
            QMessageBox.information(self, 'Folder not created', f'Output directory does not exist yet:\n{path}')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def closeEvent(self, event):
        if self.runner:
            QMessageBox.information(self, 'Conversion running', 'Cancel the running conversion before closing.')
            event.ignore()
            return
        self._save_settings()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('ABM TTS Studio')
    win = Window()
    win.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
