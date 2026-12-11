# wxPython migration — phase 1

Base: audio.cpp branch, commit `32db76dcd086f3d3c4b293db9ee661c26ddfd6bf`. This is a parallel implementation, not yet a replacement release.

## Installation and launch

- Artix/Arch: `sudo pacman -S python-wxpython ffmpeg`. Optional imports: `sudo pacman -S pandoc python-pillow`.
- Debian/Ubuntu: prefer the distribution's `python3-wxgtk4.0` and FFmpeg packages with the system Python; install optional Pandoc and Pillow separately.
- Windows and macOS: in a supported Python environment, `python -m pip install -r requirements-wx.txt`. Install FFmpeg separately and put it on PATH; install Pandoc for RTF import and Pillow for cover export. If a compatible wxPython wheel is unavailable, follow the [official installation guide](https://wxpython.org/pages/downloads/).
- Start audio.cpp separately using the existing setup in README.md; the GUI is a client, not a server manager. Remote endpoints are supported. Whole-book assembly still requires m4b-tool and FFmpeg on PATH and has its own platform-specific installation requirements.

Launch `python abm_to_audio_wx.py`. For the original Qt fallback, use `python abm_to_audio_gui.py` (requires PyQt6). CLI conversion remains unchanged.

## First-phase implementation

- wx.Notebook: TTS conversion and Create ABM archive tabs.
- All nine audio.cpp models plus three legacy HTTP presets; editable URL, port, model ID, voice, and separately saved per-engine profiles via wx.Config.
- Chapter selection including Chapter 0, chunk size, timeout, retries, output format/bitrate, configurable silence, force regeneration, optional M4B assembly and assemble-only.
- CLI runs in a background thread with wx.CallAfter log/progress updates. Cancellation uses a POSIX process group or Windows taskkill tree termination with fallback. Process cleanup needs platform testing.
- Existing EPUB/RTF/TXT import, metadata and cover editing, editable/reorderable chapters, ABM export and transfer to conversion tab. Imports remain synchronous and may block the UI for large books.
- New toolkit-independent frontend helper builds validated CLI arguments without shell invocation, and uses the same archive parser as the converter. The Qt interface has not yet been refactored to consume this helper.

Settings use a separate wx.Config namespace; existing Qt settings are not migrated. Both interfaces can use the same output directories and caches, but must not run simultaneous jobs against them.

## License

The original project remains under Blue Oak Model License 1.0.0 (`BlueOak-1.0.0`). The wxPython/wxWidgets library is separately licensed under the wxWindows Library Licence, which includes an exception permitting distribution of binary applications under their own terms. See the [wxPython license](https://www.wxpython.org/pages/license/). No third-party source or binaries are bundled by this change. If distributing packaged builds, review the specific dependency licenses and preserve required notices; this includes FFmpeg, m4b-tool, Pandoc, audio.cpp, model weights, wxPython and the optional Qt fallback. The exception is not a blanket relicensing of those dependencies. ChatGPT and Grok attribution is retained.

## Verification and next steps

No wxPython runtime is installed in the development environment, and the repository could not be cloned into that environment (network unavailable). The added tests have not been executed here. This is an experimental implementation pending runtime checks on each OS. Run:

```bash
python -m compileall -q abm_to_audio_wx.py abm_builder_wx.py studio_frontend.py
python -m unittest discover -s tests -v
```

The optional desktop smoke test needs a display (on Linux, run from the desktop or under Xvfb). Confirm that both tabs launch; switch among model profiles; save and restart; generate chapter 0 and a short chapter with a real server; cancel during generation and encoding; import a small book and hand it off to TTS. Test Linux, Windows and macOS before treating this branch as a replacement. Particular follow-up areas: cancellation and shutdown across platforms, long import responsiveness, packaging and dependency discovery, settings migration if desired, and UI parity. No native installers are provided yet.
