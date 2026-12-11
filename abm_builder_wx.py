"""Native wxPython ABM archive-creation tab, sharing the existing importer."""
from pathlib import Path

import wx

from abm_builder import Chapter, MAX_INPUT, import_book, write_abm


class ArchivePanel(wx.Panel):
    def __init__(self, parent, open_in_tts):
        super().__init__(parent)
        self.open_in_tts = open_in_tts
        self.book = None
        self.source = None
        self.active = -1
        self.last_saved = None
        layout = wx.BoxSizer(wx.VERTICAL)
        source = wx.BoxSizer(wx.HORIZONTAL)
        load = wx.Button(self, label='Import ebook…')
        self.source_label = wx.StaticText(self, label='Select an EPUB, RTF or TXT file.')
        source.Add(load, 0, wx.RIGHT, 8)
        source.Add(self.source_label, 1, wx.ALIGN_CENTER_VERTICAL)
        layout.Add(source, 0, wx.EXPAND | wx.ALL, 10)
        form = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        form.AddGrowableCol(1)
        self.title = wx.TextCtrl(self)
        self.author = wx.TextCtrl(self)
        self.language = wx.TextCtrl(self, value='en')
        for label, control in [('Title:', self.title), ('Author:', self.author), ('Language:', self.language)]:
            form.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            form.Add(control, 1, wx.EXPAND)
        cover = wx.BoxSizer(wx.HORIZONTAL)
        self.cover_label = wx.StaticText(self, label='No cover')
        choose = wx.Button(self, label='Choose cover…')
        clear = wx.Button(self, label='Remove cover')
        cover.Add(self.cover_label, 1, wx.ALIGN_CENTER_VERTICAL)
        cover.Add(choose, 0, wx.RIGHT, 8)
        cover.Add(clear)
        form.Add(wx.StaticText(self, label='Cover:'), 0, wx.ALIGN_CENTER_VERTICAL)
        form.Add(cover, 1, wx.EXPAND)
        layout.Add(form, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        splitter = wx.SplitterWindow(self, style=wx.SP_LIVE_UPDATE)
        self.chapters = wx.ListBox(splitter, style=wx.LB_SINGLE)
        editor = wx.Panel(splitter)
        editor_sizer = wx.BoxSizer(wx.VERTICAL)
        self.chapter_title = wx.TextCtrl(editor)
        self.chapter_text = wx.TextCtrl(editor, style=wx.TE_MULTILINE)
        editor_sizer.Add(wx.StaticText(editor, label='Chapter title'), 0, wx.ALL, 4)
        editor_sizer.Add(self.chapter_title, 0, wx.EXPAND | wx.ALL, 4)
        editor_sizer.Add(wx.StaticText(editor, label='Narration text'), 0, wx.ALL, 4)
        editor_sizer.Add(self.chapter_text, 1, wx.EXPAND | wx.ALL, 4)
        editor.SetSizer(editor_sizer)
        splitter.SetMinimumPaneSize(100)
        splitter.SplitVertically(self.chapters, editor, 220)
        layout.Add(splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        for label, callback in [('Add chapter', self._add), ('Remove chapter', self._remove),
                                ('Move up', lambda event: self._move(-1)),
                                ('Move down', lambda event: self._move(1))]:
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON, callback)
            actions.Add(button, 0, wx.RIGHT, 6)
        layout.Add(actions, 0, wx.ALL, 10)
        export = wx.BoxSizer(wx.HORIZONTAL)
        save = wx.Button(self, label='Save ABM archive…')
        self.use = wx.Button(self, label='Use saved ABM in TTS tab')
        self.use.Disable()
        export.Add(save, 0, wx.RIGHT, 8)
        export.Add(self.use)
        layout.Add(export, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.status = wx.StaticText(self, label='Import, review, edit and export chapters.')
        layout.Add(self.status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(layout)
        load.Bind(wx.EVT_BUTTON, self._import)
        choose.Bind(wx.EVT_BUTTON, self._choose_cover)
        clear.Bind(wx.EVT_BUTTON, self._clear_cover)
        save.Bind(wx.EVT_BUTTON, self._save)
        self.use.Bind(wx.EVT_BUTTON, self._use)
        self.chapters.Bind(wx.EVT_LISTBOX, self._selected)
        self._show(-1)

    def _warn(self, message):
        wx.MessageBox(str(message), 'ABM archive', wx.OK | wx.ICON_WARNING, self)

    def _import(self, event):
        with wx.FileDialog(self, 'Import ebook',
                           wildcard='Ebooks (*.epub;*.rtf;*.txt)|*.epub;*.rtf;*.txt|All files|*',
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            path = Path(dialog.GetPath())
        if self.book and wx.MessageBox('Replace the current import and any unsaved edits?',
                                       'Import ebook', wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
            return
        wx.BeginBusyCursor()
        try:
            book = import_book(path)
        except Exception as exc:
            self._warn(exc)
            return
        finally:
            wx.EndBusyCursor()
        self.book = book
        self.source = path
        self.last_saved = None
        self.use.Disable()
        self.source_label.SetLabel(path.name)
        self.title.SetValue(book.title)
        self.author.SetValue(book.author)
        self.language.SetValue(book.language)
        self.cover_label.SetLabel('Imported cover' if book.cover else 'No cover')
        self._refresh(0)
        self.status.SetLabel(f'Imported {len(book.chapters)} chapters. Review the text.')

    def _store(self):
        if self.book and 0 <= self.active < len(self.book.chapters):
            chapter = self.book.chapters[self.active]
            chapter.title = self.chapter_title.GetValue()
            chapter.text = self.chapter_text.GetValue()
            self.chapters.SetString(self.active, f'{self.active + 1:03d} — {chapter.title}')

    def _show(self, row):
        self.active = row
        valid = self.book is not None and 0 <= row < len(self.book.chapters)
        self.chapter_title.Enable(valid)
        self.chapter_text.Enable(valid)
        self.chapter_title.ChangeValue(self.book.chapters[row].title if valid else '')
        self.chapter_text.ChangeValue(self.book.chapters[row].text if valid else '')

    def _selected(self, event):
        self._store()
        self._show(event.GetSelection())

    def _refresh(self, row):
        self.chapters.SetItems([f'{i:03d} — {c.title}' for i, c in enumerate(self.book.chapters, 1)])
        if 0 <= row < len(self.book.chapters):
            self.chapters.SetSelection(row)
        self._show(row)

    def _add(self, event):
        if self.book:
            self._store()
            row = self.active + 1
            self.book.chapters.insert(row, Chapter(f'Chapter {row + 1}', ''))
            self._refresh(row)

    def _remove(self, event):
        if self.book and self.active >= 0:
            if wx.MessageBox('Remove the selected chapter?', 'Remove chapter',
                             wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
                return
            row = self.active
            del self.book.chapters[row]
            self._refresh(min(row, len(self.book.chapters) - 1))

    def _move(self, delta):
        if not self.book or self.active < 0:
            return
        row = self.active
        target = row + delta
        if not 0 <= target < len(self.book.chapters):
            return
        self._store()
        chapters = self.book.chapters
        chapters[row], chapters[target] = chapters[target], chapters[row]
        self._refresh(target)

    def _choose_cover(self, event):
        if not self.book:
            return
        with wx.FileDialog(self, 'Choose cover', wildcard='Images|*.jpg;*.jpeg;*.png;*.webp|All files|*',
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            path = Path(dialog.GetPath())
        try:
            if path.stat().st_size > MAX_INPUT:
                raise ValueError('Cover exceeds 64 MiB limit.')
            self.book.cover = path.read_bytes()
            self.cover_label.SetLabel(path.name)
        except (OSError, ValueError) as exc:
            self._warn(exc)

    def _clear_cover(self, event):
        if self.book:
            self.book.cover = b''
            self.cover_label.SetLabel('No cover')

    def _save(self, event):
        if not self.book:
            self._warn('Import an ebook first.')
            return
        self._store()
        self.book.title = self.title.GetValue()
        self.book.author = self.author.GetValue()
        self.book.language = self.language.GetValue()
        suggested = self.source.with_suffix('.abm')
        with wx.FileDialog(self, 'Save ABM archive', defaultDir=str(suggested.parent),
                           defaultFile=suggested.name, wildcard='ABM archives (*.abm)|*.abm',
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            path = Path(dialog.GetPath())
        if path.suffix.lower() != '.abm':
            path = path.with_name(path.name + '.abm')
            if path.exists() and wx.MessageBox(f'Replace {path.name}?', 'Overwrite',
                                               wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
                return
        try:
            write_abm(self.book, path)
        except Exception as exc:
            self._warn(exc)
            return
        self.last_saved = path
        self.use.Enable()
        self.status.SetLabel(f'Saved {len(self.book.chapters)} chapters to {path.name}.')

    def _use(self, event):
        if self.last_saved:
            self.open_in_tts(self.last_saved)
