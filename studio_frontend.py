"""Toolkit-independent frontend configuration and command construction."""
import math
import re
import shutil
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from abm_to_audio import load_chapters
from audiocpp_support import GUI_PRESETS

BACKEND = Path(__file__).resolve().with_name('abm_to_audio.py')
ENGINE_PRESETS = {
    'Supertonic': {'port': 7788, 'voices': ['F1', 'F2', 'F3', 'F4', 'M1', 'M2', 'M3', 'M4'], 'default': 'F1'},
    'Kokoro': {'port': 7860, 'voices': ['af_heart', 'af_bella', 'af_sarah', 'am_adam', 'am_michael', 'bf_emma', 'bm_george'], 'default': 'af_heart'},
    'Qwen3': {'port': 7861, 'voices': ['Ryan', 'Vivian', 'Serena', 'Aiden', 'Dylan', 'Eric', 'Ono_Anna', 'Sohee'], 'default': 'Ryan'},
}

ENGINE_PRESETS = {**GUI_PRESETS, **ENGINE_PRESETS}
DEFAULT_ENGINE = 'audio.cpp - Kokoro 82M'

BITRATES = {'wav': '', 'mp3': '192k', 'spx': '32k', 'm4b': '64k'}


def default_profile(name):
    p = ENGINE_PRESETS[name]
    return {'url': p.get('url', f"http://127.0.0.1:{p['port']}/v1/tts"),
            'model': p.get('model', ''), 'voice': p['default']}


def inspect_archive(path):
    with zipfile.ZipFile(Path(path).expanduser()) as archive:
        meta, chapters = load_chapters(archive)
    if not chapters:
        raise ValueError('No book chapters found in the archive.')
    return meta, [(0, 'Chapter 0 - TTS Attribution')] + [(i, title) for i, title, _ in chapters]


def output_path(archive, output=''):
    if output.strip():
        return Path(output.strip()).expanduser()
    if not archive.strip():
        raise ValueError('Select an ABM archive first.')
    path = Path(archive.strip()).expanduser()
    return path.with_name(path.stem + '_audio')


def build_command(archive, output, engine, profile, *, fmt='spx', bitrate='32k',
                  chapter=None, chunk_size=650, timeout=300, retries=3,
                  silence=4.0, assemble=False, assemble_only=False,
                  m4b_bitrate='64k', force=False):
    source = Path(archive).expanduser()
    if not source.is_file():
        raise ValueError('Select an existing ABM archive.')
    if engine not in ENGINE_PRESETS:
        raise ValueError('Select a supported engine.')
    url = profile['url'].strip()
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or any(c.isspace() for c in url):
        raise ValueError('Enter an HTTP(S) endpoint without credentials or fragments.')
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError('Invalid endpoint port.')
    if fmt not in BITRATES or not math.isfinite(silence) or not 0 <= silence <= 60:
        raise ValueError('Invalid audio format or silence duration.')
    if chunk_size < 100 or timeout < 1 or retries < 1:
        raise ValueError('Invalid TTS request settings.')
    assembling = assemble or assemble_only
    if assembling and chapter is not None:
        raise ValueError('M4B assembly requires all chapters.')
    if (fmt != 'wav' or assembling) and not shutil.which('ffmpeg'):
        raise ValueError('Install FFmpeg and add it to PATH.')
    if assembling and not shutil.which('m4b-tool'):
        raise ValueError('Install m4b-tool and add it to PATH.')
    if fmt != 'wav' and not re.fullmatch(r'[1-9]\d*[kKmM]?', bitrate):
        raise ValueError('Enter a valid audio bitrate, such as 32k.')
    if assembling and not re.fullmatch(r'[1-9]\d*[kKmM]?', m4b_bitrate):
        raise ValueError('Enter a valid whole-book AAC bitrate.')
    cmd = [sys.executable, '-u', str(BACKEND), str(source.resolve()),
           '--output', str(output_path(str(source), output).resolve()), '--url', url,
           '--engine', engine, '--voice', profile['voice'].strip(),
           '--chunk-size', str(chunk_size), '--timeout', str(timeout),
           '--retries', str(retries), '--chapter-silence', str(silence),
           '--format', fmt]
    if ENGINE_PRESETS[engine].get('model'):
        model = profile['model'].strip()
        if not model:
            raise ValueError('Enter an audio.cpp model ID.')
        cmd.extend(['--audio-model', model])
    if fmt != 'wav':
        cmd.extend(['--bitrate', bitrate])
    if assembling:
        cmd.extend(['--assemble-m4b', '--m4b-bitrate', m4b_bitrate])
    if assemble_only:
        cmd.append('--assemble-only')
    if chapter is not None:
        cmd.extend(['--chapter', str(chapter)])
    if force:
        cmd.append('--force')
    return cmd
