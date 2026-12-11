# TTS ebook studio

ABM Audiobook TTS Studio is a desktop application and Python command-line converter that turns Audiobook Maker `.abm` archives into chapter audio using an HTTP text-to-speech server.

**AI attribution:** ChatGPT (OpenAI) and Grok (xAI) were used to develop this project. ChatGPT also assisted with the initial repository documentation and code audit.

## wxPython migration branch (experimental)

This branch starts the transition from PyQt6 to wxPython/wxWidgets, based on the audio.cpp branch. Launch the new native desktop interface with:

```bash
python abm_to_audio_wx.py
```

On Artix/Arch Linux: `sudo pacman -S python-wxpython ffmpeg`. For RTF and cover support, also install Pandoc and Pillow. On Windows and macOS, use a supported Python installation and `python -m pip install -r requirements-wx.txt`, then install FFmpeg separately and add it to PATH. On Linux prefer the distribution's wxPython package if available. See [WX_MIGRATION.md](WX_MIGRATION.md) for platform notes, features, licensing and verification steps.

The new launcher does not import PyQt6. The original Qt launcher is still included as a fallback; its setup instructions below refer to that launcher. Both front ends use the same CLI converter, audio.cpp catalog and ABM import/export core. wxPython settings are separate from existing Qt settings; re-enter customized server profiles the first time. No license changes were made.

## audio.cpp branch

This experimental branch adds the native [audio.cpp server](https://github.com/0xShug0/audio.cpp/tree/main/app/server) transport. The GUI defaults to audio.cpp Kokoro 82M, offers all nine installed models and retains the three legacy server profiles. Settings are stored separately from main; each profile remembers its endpoint, port, model ID and voice.

### Start your existing audio.cpp build

From your audio.cpp checkout, generate a config with the absolute path to this studio checkout:

```bash
python /path/to/TTS-ebook-studio/audiocpp_support.py \
  --models-root "$PWD/build/bin/models" --backend cpu > studio-server.json
./build/bin/audiocpp_server --config studio-server.json
```

The generator validates the nine supplied GGUF filenames. It uses package directories for Magpie and Audio8, so preserve any sidecar files. It does not download weights. Choose a backend supported by your build, e.g. `--backend cuda` or `--backend vulkan`. The server binds to localhost:8080, lazy-loads models and keeps at most one loaded model. Override `--port` and update the GUI if needed. If the executable is missing, build the upstream audiocpp_server target.

```bash
curl --fail-with-body http://127.0.0.1:8080/v1/models
curl --fail-with-body http://127.0.0.1:8080/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"kokoro","input":"Hello from audio.cpp.","voice":"af_heart"}' -o test.wav
```

| Engine | Registered model ID | Suggested voice |
|---|---|---|
| VoxCPM2 | voxcpm2 | server default |
| NeuTTS 2E | neutts | emily |
| Kokoro 82M | kokoro | af_heart |
| MagpieTTS Multilingual 357M | magpie | Sofia |
| Supertonic 3 | supertonic | F1 |
| Qwen3-TTS 1.7B CustomVoice | qwen3-1.7b | Ryan |
| Audio8 TTS Realistic 0.6B | audio8 | server default |
| Chatterbox Turbo | chatterbox-turbo | server default |
| Qwen3-TTS 0.6B CustomVoice | qwen3-0.6b | Ryan |

Select the corresponding audio.cpp engine in the TTS tab. Profiles use `/v1/audio/speech` and the model/input JSON contract. The CLI uses `--audio-model` to select the audio.cpp protocol, e.g.:

```bash
python abm_to_audio.py book.abm --audio-model supertonic --voice F1
python abm_to_audio.py book.abm --audio-model qwen3-0.6b --voice Ryan --format spx
```

Without `--audio-model`, the CLI retains the original legacy API and default URL. For models supporting voice cloning, optionally configure a server-side library using `--voice-dir /path/to/voices` when generating the config. See the upstream [voice documentation](https://github.com/0xShug0/audio.cpp/tree/main/app/server) for the reference WAV and prompt_text format. Type the configured reference or preset name into the GUI only for models supporting it. A blank voice uses the server default; not every model supports arbitrary voice IDs. Use a fixed built-in or configured reference voice for consistent narration when supported. Model ID and protocol are included in both chapter and speech chunk caches. Force regeneration after changing weights or voice presets without changing IDs.

The actual server and GGUF files are not bundled. Live inference, GUI and backend compatibility have not been verified on the user's build. The presence of a GGUF alone does not prove all model sidecars or backend support are available. Inspect server logs and upstream model docs if loading fails. Regression tests are included; run `python -m unittest discover -s tests -v` locally.

## Supported server setups

The application was designed to work with these server installations:

| Engine | Default endpoint | Example voice | Setup |
| --- | --- | --- | --- |
| Supertonic serv | `http://127.0.0.1:7788/v1/tts` | F1 | Install and run Supertonic serv separately |
| Qwen3 | `http://127.0.0.1:7861/v1/tts` | Ryan | [Qwen3 installation instructions](https://paste.tuxpeng.me/view.php?id=5y4T47UivH) |
| Kokoro | `http://127.0.0.1:7860/v1/tts` | af_heart | [Kokoro installation instructions](https://paste.tuxpeng.me/view.php?id=ooTz4Ws2TB) |

These are editable presets, not required ports or hosts. The GUI allows changing the endpoint URL, port, and voice; the CLI accepts `--url` and `--voice`. Each server must accept a POST with JSON such as `{"text":"Hello","voice":"F1"}` and return uncompressed PCM WAV audio. The voice field is omitted when empty. Other compatible HTTP TTS implementations may work. The linked installer pages were provided by the project owner and could not be independently retrieved during the initial audit; review them before running any commands.

## Installation

On Artix Linux:

    sudo pacman -S python-pyqt6 ffmpeg

For the archive builder, install optional RTF and cover support:

    sudo pacman -S pandoc python-pillow

Pandoc must support RTF input and `--sandbox` (tested with 3.1.11.1). Pillow is needed only when including a cover. EPUB/TXT import without a cover uses the standard library.

Alternatively, install Python 3.8 or newer, PyQt6 in a compatible Python environment, and FFmpeg separately. FFmpeg needs the MP3, Speex or AAC encoder for the corresponding format. The CLI uses only Python's standard library for WAV conversion. Install `m4b-tool` separately for optional whole-book M4B assembly.

Start your chosen TTS server, keep the application Python scripts and audiocpp_models.json in the same directory, and launch:

    python abm_to_audio_gui.py

Choose an ABM archive, an output folder, the engine and voice, then select WAV, MP3, SPX (Speex), or M4B chapter output. The GUI defaults to SPX at 32k. Optionally assemble a complete chapter-marked M4B.

## Create ABM archive

Open the **Create ABM archive** tab to import a local EPUB, RTF or TXT file, review the detected chapters and save an Audiobook Maker project. No TTS server is needed to create the archive.

- EPUB: reads the package metadata and XHTML/HTML spine in reading order. Each nonempty spine document becomes a chapter; its first H1–H3 heading is used as the title when present. Imports the declared cover if available. DRM-protected, fixed-layout/image-only and other unsupported formats are not supported.
- TXT: detects numbered or named chapter headings (including Roman numerals and common front/back matter). UTF-8, BOM-marked UTF-16 and Windows-1252 fallback are supported. Text without recognizable headings becomes one chapter.
- RTF: Pandoc converts the file to plain text locally, then the same chapter detection is used. Formatting is not preserved.
- Edit title, author, language, chapter titles and narration text. Add, remove or reorder chapters, and choose or remove cover art. Review detected chapter boundaries and text before saving; EPUB documents may not correspond one-to-one to logical chapters.
- **Save ABM archive** writes a ZIP with the `.abm` extension using the Audiobook Maker 1.0 manifest, UTF-8 chapter files under `chapters/`, and optional JPEG `cover.jpg`. **Use saved ABM in TTS tab** opens the exported book for conversion. Chapter 0 attribution is generated later by TTS, not stored in the source archive.

Imports and exports are local and synchronous; large imports may briefly make the window unresponsive. Input files are limited to 64 MiB, EPUB expanded data to 128 MiB and 10,000 entries, and RTF conversion to 60 seconds. Covers are limited to 40 megapixels at export. The builder extracts readable text rather than reproducing the source layout, and does not perform AI rewriting.

Run builder regression tests with `python -m unittest discover -s tests -p test_abm_builder.py -v`. The EPUB, RTF, TXT and cover tests were run on synthetic fixtures, and the exported manifest was checked against a user-provided example without committing its contents. The new PyQt6 tab has not been runtime-tested in the audit environment.

## Spoken TTS attribution (Chapter 0)

Whole-book conversion automatically generates a separate `000_Chapter 0 - TTS Attribution` audio file in the selected format and places it first in the merged M4B. It says:

> This audiobook has been generated with the {engine} TTS engine, using the {voice} voice.

The GUI passes the selected engine and voice explicitly, including when the endpoint URL or port is customized. The CLI accepts `--engine` to name the engine independently of the URL. If omitted, it infers the engine from the preset ports (7788 Supertonic, 7860 Kokoro, 7861 Qwen3); on other ports it says "unknown". With an empty voice, the announcement says "server default" and the request still omits the voice field.

Existing chapter numbering is unchanged. Select Chapter 0 in the GUI or use `--chapter 0` to generate just the announcement. Selecting an individual book chapter does not generate the announcement. Chapter 0 uses the normal audio cache and is regenerated when the attribution changes. To upgrade a previously converted book, run normal conversion with matching settings to add Chapter 0 and rebuild the merged audiobook; unchanged book chapters can be reused. Assemble-only requires a verified Chapter 0 and never sends TTS requests.

## End-of-chapter silence

The **End-of-chapter silence** setting in the TTS conversion tab defaults to 4 seconds, accepts 0–60 seconds (including fractional seconds), and is remembered between sessions. Set it to zero to disable added silence. The CLI equivalent is `--chapter-silence 4`.

Extra silence is appended once after each complete chapter, including Chapter 0 and the last chapter, before encoding to WAV, MP3, SPX or M4B. It is in addition to any silence returned by the server. Whole-book M4B assembly uses the already-padded chapter files, so it does not add the pause again.

Changing the setting invalidates completed chapter and merged audiobook cache records, while preserving reusable speech chunks. Existing exports from older versions are rebuilt on normal conversion to add the configured silence. Assemble-only requires chapters previously generated with the same silence setting; run normal conversion first if the setting changed. No additional server requests are needed when valid speech chunks are available.

## Command-line examples

    python abm_to_audio.py book.abm --url http://localhost:9000/v1/tts --engine Kokoro --voice af_heart --chapter 0


    python abm_to_audio.py book.abm --url http://127.0.0.1:7860/v1/tts --voice af_heart --format spx --bitrate 32k
    python abm_to_audio.py book.abm --url http://127.0.0.1:7788/v1/tts --voice F1 --format wav --assemble-m4b
    python abm_to_audio.py --help

An ABM file is a ZIP containing chapter text under `chapters/`, optionally ordered and described by `manifest.json`. The default output directory is the archive stem plus `_audio`. Successful chunks are cached for reuse.

## Important limitations

This is an initial development snapshot. Use trusted ABM archives and trusted TTS endpoints: book text is sent to the selected server, and plain HTTP is not encrypted. Use a separate output directory per book. Chapter and merged M4B caches automatically invalidate when source text, relevant settings, metadata, or audio content changes. Use `--force` (or Force regeneration in the GUI) if the server model changes without changing its URL or voice. Legacy sidecars are rebuilt automatically during normal conversion; existing valid chunk audio can be reused. Assemble-only mode requires verified chapter files generated with the matching archive and conversion settings; run normal conversion first if a chapter is stale or unverified. Moving the archive to a different path also invalidates completed output records. Avoid simultaneous conversions in the same output folder.

See [AUDIT.md](AUDIT.md) for known defects and verification scope.

## License

This project is licensed under the [Blue Oak Model License 1.0.0](LICENSE.md) (SPDX: `BlueOak-1.0.0`). Third-party dependencies, TTS servers and models remain subject to their own licenses.
