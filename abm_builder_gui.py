"""Archive-creation tab for ABM Audiobook TTS Studio."""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
                             QPushButton, QSplitter, QVBoxLayout, QWidget)

from abm_builder import Chapter, MAX_INPUT, import_book, write_abm


class ArchiveBuilder(QWidget):
    def __init__(self, open_in_tts, parent=None):
        super().__init__(parent)
        self.open_in_tts = open_in_tts
        self.book = None
        self.active = -1
        self.last_saved = None
        layout = QVBoxLayout(self)
        source = QHBoxLayout()
        self.source_label = QLabel('Choose an EPUB, RTF or TXT file.')
        self.source_label.setWordWrap(True)
        load = QPushButton('Import ebook…')
        load.clicked.connect(self._import)
        source.addWidget(load)
        source.addWidget(self.source_label, 1)
        layout.addLayout(source)
        form = QFormLayout()
        self.title = QLineEdit()
        self.author = QLineEdit()
        self.language = QLineEdit('en')
        form.addRow('Book title:', self.title)
        form.addRow('Author:', self.author)
        form.addRow('Language:', self.language)
        cover_row = QHBoxLayout()
        self.cover_label = QLabel('No cover')
        choose_cover = QPushButton('Choose cover…')
        choose_cover.clicked.connect(self._choose_cover)
        remove_cover = QPushButton('Remove')
        remove_cover.clicked.connect(self._remove_cover)
        cover_row.addWidget(self.cover_label, 1)
        cover_row.addWidget(choose_cover)
        cover_row.addWidget(remove_cover)
        form.addRow('Cover:', cover_row)
        layout.addLayout(form)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.chapters = QListWidget()
        self.chapters.currentRowChanged.connect(self._select)
        splitter.addWidget(self.chapters)
        editor = QWidget()
        edit_layout = QVBoxLayout(editor)
        self.chapter_title = QLineEdit()
        self.chapter_title.setPlaceholderText('Chapter title')
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText('Chapter text — edit before exporting')
        edit_layout.addWidget(self.chapter_title)
        edit_layout.addWidget(self.text, 1)
        splitter.addWidget(editor)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        controls = QHBoxLayout()
        for label, action in [('Add chapter', self._add), ('Remove chapter', self._remove),
                              ('Move up', lambda: self._move(-1)), ('Move down', lambda: self._move(1))]:
            button = QPushButton(label)
            button.clicked.connect(action)
            controls.addWidget(button)
        controls.addStretch()
        layout.addLayout(controls)
        export = QHBoxLayout()
        save = QPushButton('Save ABM archive…')
        save.clicked.connect(self._save)
        self.use = QPushButton('Use saved ABM in TTS tab')
        self.use.setEnabled(False)
        self.use.clicked.connect(self._use)
        export.addWidget(save)
        export.addWidget(self.use)
        layout.addLayout(export)
        self.status = QLabel('Import text, review chapters, then save an ABM archive.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._select(-1)

    def _import(self):
        name, _ = QFileDialog.getOpenFileName(self, 'Import ebook', '', 'Ebooks (*.epub *.rtf *.txt);;All files (*)')
        if not name:
            return
        if self.book and QMessageBox.question(self, 'Replace current import?', 'Importing another book replaces the current chapter edits. Continue?') != QMessageBox.StandardButton.Yes:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            book = import_book(name)
        except Exception as exc:
            QMessageBox.warning(self, 'Import failed', str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.book = book
        self.last_saved = None
        self.use.setEnabled(False)
        self.source_label.setText(str(name))
        self.title.setText(book.title)
        self.author.setText(book.author)
        self.language.setText(book.language)
        self.cover_label.setText('Imported cover' if book.cover else 'No cover')
        self._refresh(0)
        self.status.setText(f'Imported {len(book.chapters)} chapters. Review text and titles before saving.')

    def _save_current(self):
        if self.book and 0 <= self.active < len(self.book.chapters):
            chapter = self.book.chapters[self.active]
            chapter.title = self.chapter_title.text()
            chapter.text = self.text.toPlainText()
            item = self.chapters.item(self.active)
            if item:
                item.setText(f'{self.active + 1:03d} — {chapter.title}')

    def _select(self, row):
        self._save_current()
        self.active = row
        valid = self.book is not None and 0 <= row < len(self.book.chapters)
        self.chapter_title.setEnabled(valid)
        self.text.setEnabled(valid)
        self.chapter_title.setText(self.book.chapters[row].title if valid else '')
        self.text.setPlainText(self.book.chapters[row].text if valid else '')

    def _refresh(self, row):
        self.active = -1
        self.chapters.blockSignals(True)
        self.chapters.clear()
        if self.book:
            for i, chapter in enumerate(self.book.chapters, 1):
                self.chapters.addItem(f'{i:03d} — {chapter.title}')
        self.chapters.setCurrentRow(row)
        self.chapters.blockSignals(False)
        self._select(self.chapters.currentRow())

    def _add(self):
        if not self.book:
            return
        self._save_current()
        row = self.active + 1
        self.book.chapters.insert(row, Chapter(f'Chapter {row + 1}', ''))
        self._refresh(row)

    def _remove(self):
        if not self.book or self.active < 0:
            return
        if QMessageBox.question(self, 'Remove chapter?', 'Remove this chapter from the archive?') != QMessageBox.StandardButton.Yes:
            return
        row = self.active
        del self.book.chapters[row]
        self._refresh(min(row, len(self.book.chapters) - 1))

    def _move(self, delta):
        row = self.active
        target = row + delta
        if not self.book or row < 0 or not 0 <= target < len(self.book.chapters):
            return
        self._save_current()
        self.book.chapters[row], self.book.chapters[target] = self.book.chapters[target], self.book.chapters[row]
        self._refresh(target)

    def _choose_cover(self):
        if not self.book:
            return
        name, _ = QFileDialog.getOpenFileName(self, 'Choose cover', '', 'Images (*.jpg *.jpeg *.png *.webp);;All files (*)')
        if name:
            try:
                path = Path(name)
                if path.stat().st_size > MAX_INPUT:
                    raise ValueError('Cover exceeds 64 MiB limit')
                self.book.cover = path.read_bytes()
                self.cover_label.setText(path.name)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, 'Cover failed', str(exc))

    def _remove_cover(self):
        if self.book:
            self.book.cover = b''
            self.cover_label.setText('No cover')

    def _save(self):
        if not self.book:
            QMessageBox.warning(self, 'No ebook', 'Import an ebook first.')
            return
        self._save_current()
        self.book.title = self.title.text()
        self.book.author = self.author.text()
        self.book.language = self.language.text()
        suggested = Path(self.source_label.text()).with_suffix('.abm')
        name, _ = QFileDialog.getSaveFileName(self, 'Save ABM archive', str(suggested), 'ABM archives (*.abm)')
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != '.abm':
            path = path.with_name(path.name + '.abm')
            if path.exists() and QMessageBox.question(self, 'Overwrite archive?', f'Replace {path.name}?') != QMessageBox.StandardButton.Yes:
                return
        try:
            write_abm(self.book, path)
        except Exception as exc:
            QMessageBox.warning(self, 'Export failed', str(exc))
            return
        self.last_saved = path
        self.use.setEnabled(True)
        self.status.setText(f'Saved {len(self.book.chapters)} chapters to {path}.')

    def _use(self):
        if self.last_saved:
            self.open_in_tts(self.last_saved)
