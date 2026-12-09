# TTS ebook studio

ABM Audiobook TTS Studio is a PyQt6 desktop application and Python command-line converter that turns Audiobook Maker `.abm` archives into chapter audio using an HTTP text-to-speech server.

**AI attribution:** ChatGPT (OpenAI) and Grok (xAI) were used to develop this project. ChatGPT also assisted with the initial repository documentation and code audit.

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

Alternatively, install Python 3.8 or newer, PyQt6 in a compatible Python environment, and FFmpeg separately. FFmpeg needs the MP3, Speex or AAC encoder for the corresponding format. The CLI uses only Python's standard library for WAV conversion. Install `m4b-tool` separately for optional whole-book M4B assembly.

Start your chosen TTS server, keep both Python scripts in the same directory, and launch:

    python abm_to_audio_gui.py

Choose an ABM archive, an output folder, the engine and voice, then select WAV, MP3, SPX (Speex), or M4B chapter output. The GUI defaults to SPX at 32k. Optionally assemble a complete chapter-marked M4B.

## Spoken TTS attribution (Chapter 0)

Whole-book conversion automatically generates a separate `000_Chapter 0 - TTS Attribution` audio file in the selected format and places it first in the merged M4B. It says:

> This audiobook has been generated with the {engine} TTS engine, using the {voice} voice.

The GUI passes the selected engine and voice explicitly, including when the endpoint URL or port is customized. The CLI accepts `--engine` to name the engine independently of the URL. If omitted, it infers the engine from the preset ports (7788 Supertonic, 7860 Kokoro, 7861 Qwen3); on other ports it says "unknown". With an empty voice, the announcement says "server default" and the request still omits the voice field.

Existing chapter numbering is unchanged. Select Chapter 0 in the GUI or use `--chapter 0` to generate just the announcement. Selecting an individual book chapter does not generate the announcement. Chapter 0 uses the normal audio cache and is regenerated when the attribution changes. To upgrade a previously converted book, run normal conversion with matching settings to add Chapter 0 and rebuild the merged audiobook; unchanged book chapters can be reused. Assemble-only requires a verified Chapter 0 and never sends TTS requests.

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
