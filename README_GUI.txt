ABM Audiobook TTS Studio — PyQt6
================================

Install on Artix Linux:
    sudo pacman -S python-pyqt6 ffmpeg

Run:
    python abm_to_audio_gui.py

Keep abm_to_audio.py, abm_builder.py and abm_builder_gui.py beside abm_to_audio_gui.py.

The Create ABM archive tab imports EPUB, RTF and TXT and exports an ABM ZIP.
For RTF import and cover export, install optional dependencies:
    sudo pacman -S pandoc python-pillow
See README.md for chapter detection, limitations and usage.

Preconfigured local TTS engines (all use POST /v1/tts):
    Supertonic   http://127.0.0.1:7788/v1/tts   F1, F2, F3, F4, M1, M2, M3, M4
    Kokoro       http://127.0.0.1:7860/v1/tts   af_heart, af_bella, af_sarah, am_adam, am_michael, bf_emma, bm_george
    Qwen3        http://127.0.0.1:7861/v1/tts   Ryan, Vivian, Serena, Aiden, Dylan, Eric, Ono_Anna, Sohee

Engine switch remembers each engine's endpoint URL, port and voice.
You can edit the URL directly, edit the port field, and type any voice name.
Requests include {"text": "...", "voice": "..."} when voice is specified.
The server must support the voice parameter and return uncompressed WAV.
The converter cache identifies both endpoint and voice.

Optional: install m4b-tool for merged, chapter-marked M4B audiobooks.
The GUI offers SPX chapter export at 32k by default, WAV, MP3, and M4B.
End-of-chapter silence defaults to 4 seconds; set 0 to disable (CLI: --chapter-silence 0).
The setting is saved and changing it rebuilds chapter audio from reusable speech chunks.
Cancel safely; successful chunk files are cached for reuse.

Direct backend command example:
    python abm_to_audio.py book.abm --url http://127.0.0.1:7860/v1/tts --voice af_heart --format spx --bitrate 32k
