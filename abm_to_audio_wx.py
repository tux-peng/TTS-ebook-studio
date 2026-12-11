"""First wxPython front end for TTS ebook studio; no Qt imports."""
import json
import os
import re
import signal
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import wx

from studio_frontend import (ENGINE_PRESETS, DEFAULT_ENGINE, BITRATES,
                             default_profile, inspect_archive, output_path, build_command)
from abm_builder_wx import ArchivePanel


class ConversionJob:
    """Run the existing CLI off the GUI thread, forwarding log lines."""
    def __init__(self, command, on_line, on_done):
        self.command = command
        self.on_line = on_line
        self.on_done = on_done
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        self.proc = None
        self.stop_started = False

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        code = 1
        try:
            options = {'start_new_session': True} if os.name == 'posix' else {}
            with subprocess.Popen(self.command, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True,
                                  encoding='utf-8', errors='replace', bufsize=1,
                                  env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, **options) as proc:
                with self.lock:
                    self.proc = proc
                if self.cancelled.is_set():
                    self.cancel()
                for line in proc.stdout:
                    wx.CallAfter(self.on_line, line.rstrip('\r\n'))
                code = proc.wait()
        except Exception as exc:
            wx.CallAfter(self.on_line, f'ERROR: {exc}')
        finally:
            with self.lock:
                self.proc = None
            wx.CallAfter(self.on_done, code, self.cancelled.is_set())

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            proc = self.proc
            if proc is None or self.stop_started or proc.poll() is not None:
                return
            self.stop_started = True
        threading.Thread(target=self._terminate, args=(proc,), daemon=True).start()

    def _terminate(self, proc):
        try:
            if proc.poll() is not None:
                return
            if os.name == 'posix':
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
            elif os.name == 'nt':
                # Stop the converter and its FFmpeg/m4b-tool descendants.
                result = subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        timeout=10, check=False)
                if result.returncode and proc.poll() is None:
                    proc.kill()
            else:
                proc.terminate()
        except (OSError, subprocess.TimeoutExpired):
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass


class ConversionPanel(wx.Panel):
    def __init__(self, parent, config):
        super().__init__(parent)
        self.config = config
        self.job = None
        self.loaded_archive = ''
        self.chapter_numbers = [None]
        self.current_chapter = 0
        self.running_single = False
        self.running_total = 1
        self.profiles = {name: default_profile(name) for name in ENGINE_PRESETS}
        self.active_engine = DEFAULT_ENGINE
        self.last_format = 'spx'
        layout = wx.BoxSizer(wx.VERTICAL)
        self.options = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        self.options.SetScrollRate(0, 12)
        form = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        form.AddGrowableCol(1)
        p = self.options

        def field(label, widget):
            form.Add(wx.StaticText(p, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            form.Add(widget, 1, wx.EXPAND)

        self.archive = wx.FilePickerCtrl(p, wildcard='ABM archives (*.abm)|*.abm|All files|*',
                                        style=wx.FLP_OPEN | wx.FLP_FILE_MUST_EXIST | wx.FLP_USE_TEXTCTRL)
        self.output = wx.DirPickerCtrl(p, style=wx.DIRP_USE_TEXTCTRL)
        self.info = wx.StaticText(p, label='Select an ABM archive.')
        field('ABM archive:', self.archive)
        field('Output folder (optional):', self.output)
        field('Book:', self.info)
        self.engine = wx.Choice(p, choices=list(ENGINE_PRESETS))
        self.endpoint = wx.TextCtrl(p)
        self.port = wx.SpinCtrl(p, min=1, max=65535, initial=8080)
        self.model = wx.TextCtrl(p)
        self.voice = wx.ComboBox(p, style=wx.CB_DROPDOWN)
        field('TTS engine:', self.engine)
        field('Endpoint URL:', self.endpoint)
        field('Port:', self.port)
        field('audio.cpp model ID:', self.model)
        field('Voice (editable):', self.voice)
        self.chunk = wx.SpinCtrl(p, min=100, max=20000, initial=650)
        self.timeout = wx.SpinCtrl(p, min=5, max=3600, initial=300)
        self.retries = wx.SpinCtrl(p, min=1, max=20, initial=3)
        request = wx.BoxSizer(wx.HORIZONTAL)
        for label, widget in [('Chars/request', self.chunk), ('Timeout (s)', self.timeout), ('Retries', self.retries)]:
            request.Add(wx.StaticText(p, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
            request.Add(widget, 1, wx.RIGHT, 8)
        field('Request settings:', request)
        self.fmt = wx.Choice(p, choices=list(BITRATES))
        self.bitrate = wx.TextCtrl(p, value='32k')
        audio = wx.BoxSizer(wx.HORIZONTAL)
        audio.Add(self.fmt, 1, wx.RIGHT, 8)
        audio.Add(wx.StaticText(p, label='Bitrate:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        audio.Add(self.bitrate, 1)
        field('Audio format:', audio)
        self.silence = wx.SpinCtrlDouble(p, min=0, max=60, initial=4, inc=0.5)
        self.silence.SetDigits(1)
        field('End-of-chapter silence (s):', self.silence)
        self.chapter = wx.Choice(p, choices=['Entire book (all chapters)'])
        self.chapter.SetSelection(0)
        field('Chapters:', self.chapter)
        self.assemble = wx.CheckBox(p, label='Merge complete audiobook with m4b-tool')
        self.assemble_only = wx.CheckBox(p, label='Assemble only (no TTS requests)')
        self.m4b_bitrate = wx.TextCtrl(p, value='64k')
        self.force = wx.CheckBox(p, label='Force regeneration (ignore cached speech)')
        field('Whole-book M4B:', self.assemble)
        field('', self.assemble_only)
        field('Whole-book AAC bitrate:', self.m4b_bitrate)
        field('', self.force)
        option_layout = wx.BoxSizer(wx.VERTICAL)
        option_layout.Add(form, 0, wx.EXPAND | wx.ALL, 10)
        p.SetSizer(option_layout)
        p.FitInside()
        layout.Add(p, 3, wx.EXPAND)
        controls = wx.BoxSizer(wx.HORIZONTAL)
        self.start_button = wx.Button(self, label='Start conversion')
        self.cancel_button = wx.Button(self, label='Cancel')
        self.cancel_button.Disable()
        self.open_button = wx.Button(self, label='Open output folder')
        for button in (self.start_button, self.cancel_button, self.open_button):
            controls.Add(button, 0, wx.RIGHT, 8)
        layout.Add(controls, 0, wx.ALL, 10)
        self.status = wx.StaticText(self, label='Ready')
        layout.Add(self.status, 0, wx.LEFT | wx.RIGHT, 10)
        self.gauge = wx.Gauge(self, range=100)
        layout.Add(self.gauge, 0, wx.EXPAND | wx.ALL, 10)
        self.log = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.log.SetMinSize((-1, 110))
        layout.Add(self.log, 2, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(layout)
        self.archive.Bind(wx.EVT_FILEPICKER_CHANGED, self._archive_changed)
        self.engine.Bind(wx.EVT_CHOICE, self._engine_changed)
        self.endpoint.Bind(wx.EVT_KILL_FOCUS, self._endpoint_edited)
        self.port.Bind(wx.EVT_SPINCTRL, self._port_changed)
        self.fmt.Bind(wx.EVT_CHOICE, self._format_changed)
        self.assemble.Bind(wx.EVT_CHECKBOX, self._assembly_changed)
        self.assemble_only.Bind(wx.EVT_CHECKBOX, self._assembly_changed)
        self.start_button.Bind(wx.EVT_BUTTON, self._start)
        self.cancel_button.Bind(wx.EVT_BUTTON, self._cancel)
        self.open_button.Bind(wx.EVT_BUTTON, self._open_output)
        self.restore()

    def restore(self):
        try:
            state = json.loads(self.config.Read('conversion', '{}'))
            for name, profile in state.get('profiles', {}).items():
                if name in self.profiles and isinstance(profile, dict):
                    for key in self.profiles[name]:
                        if isinstance(profile.get(key), str):
                            self.profiles[name][key] = profile[key]
            self.active_engine = state.get('engine', DEFAULT_ENGINE)
            if self.active_engine not in self.profiles:
                self.active_engine = DEFAULT_ENGINE
            self.archive.SetPath(str(state.get('archive', '')))
            self.output.SetPath(str(state.get('output', '')))
            for widget, key, default in [(self.chunk, 'chunk', 650), (self.timeout, 'timeout', 300),
                                         (self.retries, 'retries', 3)]:
                widget.SetValue(int(state.get(key, default)))
            self.silence.SetValue(float(state.get('silence', 4)))
            fmt = state.get('format', 'spx')
            self.fmt.SetStringSelection(fmt if fmt in BITRATES else 'spx')
            self.last_format = self.fmt.GetStringSelection()
            self.bitrate.SetValue(str(state.get('bitrate', BITRATES[self.last_format])))
            self.m4b_bitrate.SetValue(str(state.get('m4b_bitrate', '64k')))
            self.assemble.SetValue(bool(state.get('assemble', False)))
        except (ValueError, TypeError, AttributeError):
            self.active_engine = DEFAULT_ENGINE
            self.fmt.SetStringSelection('spx')
            self.last_format = 'spx'
            self.bitrate.SetValue('32k')
        self.engine.SetStringSelection(self.active_engine)
        self._apply_profile()
        self._format_changed()
        self._assembly_changed()
        self._archive_changed()

    def _stash_profile(self):
        self.profiles[self.active_engine] = self._profile()

    def _profile(self):
        return {'url': self.endpoint.GetValue().strip(), 'model': self.model.GetValue().strip(),
                'voice': self.voice.GetValue().strip()}

    def _apply_profile(self):
        profile = self.profiles[self.active_engine]
        self.endpoint.SetValue(profile['url'])
        self.model.SetValue(profile['model'])
        self.model.Enable(bool(ENGINE_PRESETS[self.active_engine].get('model')))
        self.voice.SetItems(ENGINE_PRESETS[self.active_engine]['voices'])
        self.voice.SetValue(profile['voice'])
        self._sync_port()

    def _sync_port(self):
        try:
            url = urlsplit(self.endpoint.GetValue().strip())
            port = url.port or (443 if url.scheme == 'https' else 80)
            self.port.SetValue(port)
        except ValueError:
            pass

    def _endpoint_edited(self, event):
        self._sync_port()
        event.Skip()

    def _port_changed(self, event):
        try:
            parsed = urlsplit(self.endpoint.GetValue().strip())
            if not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('Invalid endpoint')
            host = f'[{parsed.hostname}]' if ':' in parsed.hostname else parsed.hostname
            self.endpoint.SetValue(urlunsplit((parsed.scheme, f'{host}:{self.port.GetValue()}',
                                               parsed.path, parsed.query, parsed.fragment)))
        except ValueError:
            self.status.SetLabel('Edit the endpoint URL first.')

    def _engine_changed(self, event):
        self._stash_profile()
        self.active_engine = self.engine.GetStringSelection()
        self._apply_profile()
        self.save()

    def _format_changed(self, event=None):
        fmt = self.fmt.GetStringSelection()
        if fmt != self.last_format:
            self.bitrate.SetValue(BITRATES[fmt])
            self.last_format = fmt
        self.bitrate.Enable(fmt != 'wav')

    def _assembly_changed(self, event=None):
        if not self.assemble.GetValue():
            self.assemble_only.SetValue(False)
        enabled = self.assemble.GetValue()
        self.assemble_only.Enable(enabled)
        self.m4b_bitrate.Enable(enabled)
        self.chapter.Enable(not enabled)
        if enabled:
            self.chapter.SetSelection(0)

    def _archive_changed(self, event=None):
        path = self.archive.GetPath().strip()
        old = self.chapter.GetSelection() if self.loaded_archive == path else 0
        self.loaded_archive = ''
        self.chapter_numbers = [None]
        self.chapter.SetItems(['Entire book (all chapters)'])
        self.chapter.SetSelection(0)
        if not path:
            self.info.SetLabel('Select an ABM archive.')
            return False
        try:
            meta, chapters = inspect_archive(path)
            for index, title in chapters:
                self.chapter.Append(f'{index:03d} — {title}')
                self.chapter_numbers.append(index)
            self.chapter.SetSelection(max(0, min(old, len(chapters))))
            self.info.SetLabel(f"{meta.get('title', Path(path).stem)} — {len(chapters)} chapters including attribution")
            self.loaded_archive = path
            return True
        except Exception as exc:
            self.info.SetLabel(f'Unable to read archive: {exc}')
            return False

    def select_archive(self, path):
        self.archive.SetPath(str(path))
        self._archive_changed()

    def save(self):
        self._stash_profile()
        state = {'profiles': self.profiles, 'engine': self.active_engine,
                 'archive': self.archive.GetPath(), 'output': self.output.GetPath(),
                 'chunk': self.chunk.GetValue(), 'timeout': self.timeout.GetValue(),
                 'retries': self.retries.GetValue(), 'silence': self.silence.GetValue(),
                 'format': self.fmt.GetStringSelection(), 'bitrate': self.bitrate.GetValue(),
                 'm4b_bitrate': self.m4b_bitrate.GetValue(), 'assemble': self.assemble.GetValue()}
        self.config.Write('conversion', json.dumps(state))
        self.config.Flush()

    def _start(self, event):
        if self.job:
            return
        if not self._archive_changed():
            wx.MessageBox('Select a readable ABM archive first.', 'Invalid archive', wx.OK | wx.ICON_WARNING, self)
            return
        chapter = self.chapter_numbers[self.chapter.GetSelection()]
        try:
            command = build_command(self.archive.GetPath(), self.output.GetPath(),
                                    self.active_engine, self._profile(),
                                    fmt=self.fmt.GetStringSelection(), bitrate=self.bitrate.GetValue().strip(),
                                    chapter=chapter, chunk_size=self.chunk.GetValue(),
                                    timeout=self.timeout.GetValue(), retries=self.retries.GetValue(),
                                    silence=self.silence.GetValue(), assemble=self.assemble.GetValue(),
                                    assemble_only=self.assemble_only.GetValue(),
                                    m4b_bitrate=self.m4b_bitrate.GetValue().strip(), force=self.force.GetValue())
            self.save()
        except (ValueError, OSError) as exc:
            wx.MessageBox(str(exc), 'Cannot start', wx.OK | wx.ICON_WARNING, self)
            return
        self.running_single = chapter is not None
        self.running_total = len(self.chapter_numbers) - 1
        self.current_chapter = 0
        self.log.Clear()
        self.gauge.SetValue(0)
        self.status.SetLabel('Running…')
        self.options.Disable()
        self.start_button.Disable()
        self.cancel_button.Enable()
        self.job = ConversionJob(command, self._on_line, self._on_done)
        self.job.start()

    def _on_line(self, line):
        self.log.AppendText(line + '\n')
        match = re.match(r'\[(\d+)/(\d+)\]', line)
        if match:
            self.current_chapter, self.running_total = map(int, match.groups())
            self.status.SetLabel(f'Chapter {self.current_chapter}')
            if not self.running_single:
                self.gauge.SetValue(min(99, int(100 * self.current_chapter / max(1, self.running_total))))
        match = re.match(r'\s+Generating (\d+)/(\d+)', line)
        if match:
            n, total = map(int, match.groups())
            fraction = n / max(1, total)
            if not self.running_single:
                fraction = (self.current_chapter + fraction) / max(1, self.running_total)
            self.gauge.SetValue(max(0, min(99, int(100 * fraction))))
        elif 'Assembling complete audiobook' in line:
            self.status.SetLabel('Assembling M4B…')

    def _on_done(self, code, cancelled):
        self.job = None
        message = 'Cancelled.' if cancelled else ('Completed successfully.' if code == 0 else f'Conversion failed (exit code {code}).')
        if code == 0 and not cancelled:
            self.gauge.SetValue(100)
        self.status.SetLabel(message)
        self.log.AppendText(message + '\n')
        self.options.Enable()
        self.start_button.Enable()
        self.cancel_button.Disable()
        self._format_changed()
        self._assembly_changed()
        self.model.Enable(bool(ENGINE_PRESETS[self.active_engine].get('model')))

    def _cancel(self, event):
        if self.job:
            self.status.SetLabel('Cancelling…')
            self.cancel_button.Disable()
            self.job.cancel()

    def _open_output(self, event):
        try:
            path = output_path(self.archive.GetPath(), self.output.GetPath()).resolve()
            if not path.is_dir():
                raise ValueError('Output directory does not exist yet.')
            if not wx.LaunchDefaultApplication(str(path)):
                raise ValueError('Unable to open the output folder.')
        except (ValueError, OSError) as exc:
            wx.MessageBox(str(exc), 'Output folder', wx.OK | wx.ICON_INFORMATION, self)


class StudioFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title='TTS ebook studio — wxPython', size=(900, 850))
        self.SetMinSize((650, 520))
        self.config = wx.Config('TTS ebook studio wxPython', 'LocalTools')
        self.tabs = wx.Notebook(self)
        self.conversion = ConversionPanel(self.tabs, self.config)
        self.builder = ArchivePanel(self.tabs, self._use_archive)
        self.tabs.AddPage(self.conversion, 'TTS conversion')
        self.tabs.AddPage(self.builder, 'Create ABM archive')
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(self.tabs, 1, wx.EXPAND)
        self.SetSizer(layout)
        self.Bind(wx.EVT_CLOSE, self._close)

    def _use_archive(self, path):
        if self.conversion.job:
            wx.MessageBox('Finish or cancel the active conversion first.', 'Conversion running', wx.OK, self)
            return
        self.conversion.select_archive(path)
        self.tabs.SetSelection(0)

    def _close(self, event):
        if self.conversion.job and event.CanVeto():
            wx.MessageBox('Cancel or finish conversion before closing.', 'Conversion running', wx.OK, self)
            event.Veto()
            return
        if self.conversion.job:
            self.conversion.job.cancel()
        self.conversion.save()
        event.Skip()


def main():
    app = wx.App(False)
    frame = StudioFrame()
    frame.Show()
    app.MainLoop()


if __name__ == '__main__':
    main()
