# Initial code audit

## Follow-up fixes

The three high-priority findings below have been addressed: engine selection no longer resets when a conversion starts; versioned chapter sidecars include archive identity, text digest, output settings, metadata and output SHA-256; merged M4B sidecars include ordered chapter identities and audio digests, cover, metadata, and assembly bitrate. Legacy sidecars are invalidated. Assemble-only requires matching verified chapter outputs and never synthesizes audio. Compressed encoding now uses a separate temporary WAV, and empty chapters fail instead of silently being skipped. A merged filename that would collide with a chapter receives a `_book` suffix.

Regression tests: `python -m unittest discover -s tests -v` — five backend tests passed using mock synthesis, encoding and assembly; one GUI profile regression test was skipped because PyQt6 is unavailable. Both application scripts compile. Live GUI, TTS servers and real m4b-tool assembly remain unverified. Other findings below are retained as the historical audit; line numbers refer to the original snapshot.

Scope: the two Python scripts and README_GUI.txt supplied in the initial ZIP, reviewed on 2026-12-09. Original files are imported byte-for-byte. This is a static review plus a limited local smoke test, not a security certification. Findings are not fixes.

## Verification performed

- Both Python scripts passed `python -m py_compile`.
- CLI `--help` ran successfully.
- Using a temporary synthetic ABM archive and a local mock HTTP server returning mono PCM WAV, successfully converted one chapter to WAV, MP3, Speex (SPX), and individual M4B (exit code 0 for each). FFmpeg had libmp3lame, libspeex and AAC encoders. The server received the expected JSON text and voice.
- Reproduced stale chapter reuse after editing the source text, and an out-of-range chapter selection returning success without producing audio.
- No PyQt6 or m4b-tool installed in the audit environment; GUI behavior and merged M4B were not exercised. The three real TTS servers and linked installation scripts could not be verified here.

## Findings and recommendations

| Priority | Location | Finding and proposed remediation |
| --- | --- | --- |
| High | abm_to_audio.py:248–268 | Completed chapter sidecar only tracks URL, voice and chunk size. Changed text, book identity, encoding bitrate and metadata are ignored; old audio can be returned as success. Include source digest, relevant metadata and encoding settings in a versioned sidecar; check the chapter text before skipping. Use separate output directories and force regeneration until fixed. Reproduced with an edited archive. |
| High | abm_to_audio_gui.py:453–464 | Starting conversion resets the internal active engine to Qwen3 even when Kokoro or Supertonic is selected. The next settings save/switch can overwrite Qwen3's profile with another engine's values. Remove this reset and test switching, saving and reopening all engines. |
| High | abm_to_audio.py:303–312 | Existing whole-book M4B is skipped even when chapters have changed. Assemble again if any chapter identity/content or assembly settings differ. In assemble-only mode, validate the chosen chapter set and rebuild the merged result when necessary. |
| Medium | abm_to_audio.py:292–300 | Compressed format conversion uses the final chapter WAV path as an intermediate and deletes it afterwards; a prior WAV export in the same folder is lost. Use a distinct temporary WAV for encoding. |
| Medium | abm_to_audio.py:57–78, 281–290 | Malformed or truncated WAV can raise wave.Error/EOFError outside the retry handler, and validation checks header frame count rather than actual frame data. Catch and validate these errors, bound response size and verify audio before caching. |
| Medium | abm_to_audio_gui.py:64–88 | Cancel may race with process startup, and SIGTERM has no timeout/escalation. Guard process state, check cancel after spawn, and stop the process group with a bounded grace period. |
| Medium | abm_to_audio.py:222–272 | CLI permits zero/negative retries or timeout and invalid chapter indices; an empty chapter can be skipped without failing, or stale audio may be assembled. Validate arguments, explicitly handle empty chapters, and ensure all requested chapters completed. Out-of-range success reproduced. |
| Medium | abm_to_audio.py:174–197, 239–268; GUI:350–375 | Manifest schema/types, duplicate entries, chapter paths and ZIP member sizes are not validated; malformed archives can crash or consume excessive resources. Limit decompression/response sizes and validate a shared manifest parser. No ZIP extraction is performed, reducing direct ZIP-slip risk. |
| Medium | abm_to_audio.py:271–300 | Concurrent jobs sharing the same folder can collide on fixed temporary filenames and sidecars. Use unique temporary paths, atomic sidecar writes and output locking. |
| Medium | abm_to_audio_gui.py:322–333, 407–415 | URL editing and port updates do not consistently enforce the same validation, and URLs without explicit ports can leave the displayed port out of sync. Validate scheme, host, credentials and port in one shared routine before sending. The CLI also needs explicit HTTP(S) validation. |
| Low | abm_to_audio_gui.py:390–402 | Assembly-only checkbox can re-enable assembly when attempting to disable it. Simplify state transitions and add GUI tests. |
| Low | abm_to_audio.py:57–78 | All HTTP failures are retried, including permanent 4xx errors. Retry transient errors only and report useful diagnostics. |

## Security and privacy notes

The converter sends chapter text to the configured HTTP(S) endpoint, potentially a remote service. Use trusted endpoints and HTTPS for remote hosts; do not embed credentials in URLs. No credentials or personal ebook data were found in the three supplied files. No shell=True use was found: FFmpeg and m4b-tool are called with argument lists. External tools and server installation scripts are outside the audit scope. Archive and response size limits, safer output-path handling, redirect policy and local filesystem concurrency remain hardening opportunities. Generated audio, ABM archives, caches and local configuration should not be committed.

## Suggested next steps

1. Engine-profile persistence, output cache identity, and merged M4B invalidation are fixed; verify GUI behavior and real merged M4B output on the target system.
2. Add regression tests for edited chapters, changed bitrate, switching engines, malformed WAV/manifest, cancellation and assembly.
3. Run a real integration test for each server setup (including custom URL and port) and inspect merged M4B chapters and cover.
4. Verify distribution obligations of dependencies before a public release. The project owner has since selected the [Blue Oak Model License 1.0.0](LICENSE.md) (`BlueOak-1.0.0`).
