#!/usr/bin/env python3
"""Convert an Audiobook Maker .abm (ZIP) archive into chapter audio via HTTP TTS."""
import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import wave
import zipfile
from pathlib import Path

from audiocpp_support import DEFAULT_URL as AUDIOCPP_URL, MODEL_NAMES, speech_payload


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')
    return name[:110] or 'Chapter'


def split_text(text, limit):
    """Prefer paragraphs, then sentence boundaries, then whitespace."""
    text = text.replace('\r\n', '\n').replace('\r', '\n').strip()
    paragraphs = [re.sub(r'\s+', ' ', p).strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    pieces = []
    for para in paragraphs:
        if len(para) <= limit:
            pieces.append(para)
            continue
        sentences = re.split(r'(?<=[.!?])\s+(?=["“‘A-Z0-9])', para)
        for sent in sentences:
            while len(sent) > limit:
                cut = sent.rfind(' ', 0, limit + 1)
                if cut < limit // 3:
                    cut = limit
                pieces.append(sent[:cut].strip())
                sent = sent[cut:].strip()
            if sent:
                pieces.append(sent)
    chunks = []
    current = ''
    for p in pieces:
        candidate = current + ('\n\n' if current else '') + p
        if len(candidate) > limit and current:
            chunks.append(current)
            current = p
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def fetch_wav(url, text, timeout, attempts, voice=None, model=None):
    request_body = speech_payload(text, voice, model)
    payload = json.dumps(request_body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=payload,
        headers={'Content-Type': 'application/json', 'Accept': 'audio/wav'}, method='POST')
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = response.read()
            with wave.open(io.BytesIO(data), 'rb') as wav:
                if wav.getnframes() == 0:
                    raise ValueError('TTS returned an empty WAV')
                if wav.getcomptype() != 'NONE':
                    raise ValueError('TTS WAV must contain uncompressed PCM audio')
            return data
        except (OSError, ValueError, urllib.error.HTTPError) as exc:
            if attempt == attempts:
                raise RuntimeError(f'TTS request failed after {attempts} attempts: {exc}') from exc
            delay = min(2 ** attempt, 15)
            print(f'    Request failed ({exc}); retrying in {delay}s...', flush=True)
            time.sleep(delay)


def wav_info(data):
    with wave.open(io.BytesIO(data), 'rb') as w:
        return (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getcomptype())


def combine_wavs(chunks, destination, silence_seconds=4.0):
    if not 0 <= silence_seconds <= 60:
        raise ValueError('Chapter silence must be between 0 and 60 seconds')
    temp = destination.with_suffix('.wav.partial')
    params = None
    try:
        with wave.open(str(temp), 'wb') as out:
            for source in chunks:
                data = source.read_bytes()
                with wave.open(io.BytesIO(data), 'rb') as w:
                    current = (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getcomptype())
                    if params is None:
                        params = current
                        out.setnchannels(current[0])
                        out.setsampwidth(current[1])
                        out.setframerate(current[2])
                    elif current != params:
                        raise ValueError(f'Audio format differs in chunk {source.name}: {current} vs {params}')
                    while True:
                        frames = w.readframes(65536)
                        if not frames:
                            break
                        out.writeframesraw(frames)
            if params is None:
                raise ValueError('No WAV chunks to combine')
            # Add PCM silence once, after the final speech chunk. Eight-bit WAV
            # samples are unsigned (128 is silence); wider samples are signed.
            channels, width, rate, _ = params
            remaining = round(rate * silence_seconds)
            sample = b'\x80' if width == 1 else b'\x00' * width
            silent_frame = sample * channels
            while remaining:
                count = min(remaining, 65536)
                out.writeframesraw(silent_frame * count)
                remaining -= count
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)


def encode_audio(wav_path, target, audio_format, bitrate, book_title, author, chapter_title, chapter_index):
    """Encode a combined chapter WAV and atomically publish the output."""
    tmp = target.with_name(target.stem + '.partial' + target.suffix)
    codec_args = {
        'mp3': ['-c:a', 'libmp3lame'],
        'spx': ['-c:a', 'libspeex', '-ar', '16000', '-ac', '1', '-compression_level', '10'],
        'm4b': ['-c:a', 'aac'],
    }[audio_format]
    # The ipod muxer produces an MPEG-4 audiobook (M4B) with AAC audio.
    format_args = ['-f', 'ipod'] if audio_format == 'm4b' else []
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
           '-i', str(wav_path), *codec_args, '-b:a', bitrate,
           '-metadata', f'title={chapter_title}',
           '-metadata', f'album={book_title}',
           '-metadata', f'artist={author}',
           '-metadata', f'track={chapter_index}',
           *format_args, str(tmp)]
    try:
        subprocess.run(cmd, check=True)
        if not tmp.exists() or tmp.stat().st_size == 0:
            raise RuntimeError(f'Encoder produced no audio: {target}')
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)



def assemble_m4b(chapter_paths, chapter_titles, destination, book_title, author,
                 bitrate, cover_bytes=None):
    """Make uniform, tagged AAC chapters, then merge them using m4b-tool."""
    if not chapter_paths:
        raise ValueError('No chapters to assemble')
    with tempfile.TemporaryDirectory(prefix='abm_m4b_') as temp_name:
        staging = Path(temp_name)
        for index, (source, title) in enumerate(zip(chapter_paths, chapter_titles), 1):
            target = staging / f'{index:03d}_{safe_name(title)}.m4a'
            cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                   '-i', str(source), '-vn', '-c:a', 'aac', '-b:a', bitrate,
                   '-ac', '1', '-ar', '24000',
                   '-metadata', f'title={title}',
                   '-metadata', f'album={book_title}',
                   '-metadata', f'artist={author}',
                   '-metadata', f'track={index}',
                   str(target)]
            print(f'    Preparing M4B chapter {index}/{len(chapter_paths)}', flush=True)
            subprocess.run(cmd, check=True)
        if cover_bytes:
            (staging / 'cover.jpg').write_bytes(cover_bytes)
        temporary_output = destination.with_name(destination.stem + '.partial.m4b')
        temporary_output.unlink(missing_ok=True)
        try:
            cmd = ['m4b-tool', 'merge', str(staging),
                   f'--output-file={temporary_output}',
                   '--no-chapter-reindexing']
            print('    Assembling complete audiobook with m4b-tool...', flush=True)
            subprocess.run(cmd, check=True)
            if not temporary_output.is_file() or temporary_output.stat().st_size == 0:
                raise RuntimeError('m4b-tool did not create a nonempty M4B')
            temporary_output.replace(destination)
        finally:
            temporary_output.unlink(missing_ok=True)


def archive_cover(z, meta):
    name = meta.get('cover_file')
    if name and name in z.namelist() and name.lower().endswith(('.jpg', '.jpeg')):
        return z.read(name)
    return None

def load_chapters(z):
    names = set(z.namelist())
    if 'manifest.json' in names:
        manifest = json.loads(z.read('manifest.json'))
        chapters = []
        for i, ch in enumerate(manifest.get('chapters', []), 1):
            filename = 'chapters/' + ch['filename'].lstrip('/')
            if filename not in names:
                raise FileNotFoundError(f'Missing chapter in archive: {filename}')
            chapters.append((i, ch.get('title', Path(filename).stem), filename))
        if chapters:
            return manifest, chapters
    files = sorted(n for n in names if n.startswith('chapters/') and n.lower().endswith('.txt'))
    return {}, [(i, Path(n).stem, n) for i, n in enumerate(files, 1)]


def file_digest(path):
    """Hash an audio file without loading the entire book into memory."""
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def cache_matches(audio, sidecar, identity):
    try:
        recorded = json.loads(sidecar.read_text(encoding='utf-8'))
        return (audio.is_file() and audio.stat().st_size > 0
                and recorded == {'identity': identity, 'audio_sha256': file_digest(audio)})
    except (OSError, ValueError):
        return False


def record_cache(audio, sidecar, identity):
    record = {'identity': identity, 'audio_sha256': file_digest(audio)}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=sidecar.parent,
                                         prefix=sidecar.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(record, stream, indent=2)
            stream.write('\n')
        temporary.replace(sidecar)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def attribution_text(engine, url, voice):
    if not engine:
        port = urlsplit(url).port
        engine = {7788: 'Supertonic', 7860: 'Kokoro', 7861: 'Qwen3'}.get(port, 'unknown')
    return (f'This audiobook has been generated with the {engine} TTS engine, '
            f'using the {voice or "server default"} voice.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path, help='Input .abm file')
    p.add_argument('-o', '--output', type=Path, help='Output directory (default: archive stem + _audio)')
    p.add_argument('--url', help='TTS endpoint (defaults to audio.cpp when --audio-model is set, otherwise legacy Qwen3)')
    p.add_argument('--audio-model', default='', help='audio.cpp server model ID; omit to use the legacy API')
    p.add_argument('--engine', default='', help='Engine name for spoken attribution (defaults to preset port inference)')
    p.add_argument('--voice', default='', help='Optional TTS voice name sent as JSON voice field')
    p.add_argument('--chunk-size', type=int, default=650, help='Maximum characters per request (default: 650)')
    p.add_argument('--format', choices=('wav', 'mp3', 'spx', 'm4b'), default='wav',
                   help='Chapter audio format: WAV, MP3, Speex (.spx), or AAC audiobook (.m4b)')
    p.add_argument('--chapter-silence', type=float, default=4.0,
                   help='Seconds of silence appended to each chapter (0-60, default: 4; 0 disables)')
    p.add_argument('--bitrate', default=None,
                   help='Audio bitrate (default: mp3=192k, spx=32k, m4b=64k)')
    p.add_argument('--timeout', type=int, default=300, help='Timeout in seconds per TTS request')
    p.add_argument('--retries', type=int, default=3)
    p.add_argument('--chapter', type=int, help='Only convert this chapter index (0=TTS attribution, 1=first book chapter)')
    p.add_argument('--force', action='store_true', help='Regenerate completed output and all cached chunks')
    p.add_argument('--assemble-m4b', action='store_true',
                   help='After generating every chapter, merge them into a chapter-marked M4B using m4b-tool')
    p.add_argument('--assemble-only', action='store_true',
                   help='Only assemble previously generated chapter audio (no TTS requests)')
    p.add_argument('--m4b-bitrate', default='64k',
                   help='AAC bitrate for the assembled M4B (default: 64k)')
    args = p.parse_args()
    if not 0 <= args.chapter_silence <= 60:
        p.error('--chapter-silence must be between 0 and 60 seconds')
    args.audio_model = args.audio_model.strip()
    args.url = args.url or (AUDIOCPP_URL if args.audio_model else 'http://127.0.0.1:7861/v1/tts')
    args.engine = args.engine.strip()
    if args.audio_model and not args.engine:
        args.engine = MODEL_NAMES.get(args.audio_model, args.audio_model)
    args.voice = args.voice.strip()
    if args.assemble_only:
        args.assemble_m4b = True
    if args.assemble_m4b and args.chapter is not None:
        p.error('--assemble-m4b requires the whole book; remove --chapter')
    if args.assemble_m4b and not shutil.which('m4b-tool'):
        p.error('m4b-tool is required for --assemble-m4b')
    if args.assemble_m4b and not shutil.which('ffmpeg'):
        p.error('ffmpeg is required for M4B assembly')
    if args.chunk_size < 100:
        p.error('--chunk-size must be at least 100')
    if args.format != 'wav' and not shutil.which('ffmpeg'):
        p.error('ffmpeg is required for --format mp3, spx, or m4b')
    bitrate = args.bitrate or {'mp3': '192k', 'spx': '32k', 'm4b': '64k'}.get(args.format)
    output = args.output or args.archive.with_name(args.archive.stem + '_audio')
    output.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.archive) as z:
        meta, chapters = load_chapters(z)
        if not chapters:
            p.error('No .txt chapter files found under chapters/ in the archive')
        if args.chapter is not None and not 0 <= args.chapter <= len(chapters):
            p.error(f'--chapter must be between 0 and {len(chapters)}')
        chapters.insert(0, (0, 'Chapter 0 - TTS Attribution', None))
        print(f"Book: {meta.get('title', args.archive.stem)} | {len(chapters)} chapters")
        complete_files = []
        chapter_titles = []
        for idx, title, member in chapters:
            if args.chapter is not None and idx != args.chapter:
                continue
            stem = f'{idx:03d}_{safe_name(title)}'
            result = output / f'{stem}.{args.format}'
            complete_files.append(result)
            chapter_titles.append(title)
            # Read the source before considering completed audio for reuse.
            profile_file = output / f'{stem}.{args.format}.tts.json'
            raw_content = (attribution_text(args.engine, args.url, args.voice).encode('utf-8')
                           if member is None else z.read(member))
            profile = {
                'version': 2, 'archive': str(args.archive.resolve()),
                'member': member, 'text_sha256': hashlib.sha256(raw_content).hexdigest(),
                'url': args.url, 'voice': args.voice, 'chunk_size': args.chunk_size,
                'format': args.format, 'bitrate': bitrate if args.format != 'wav' else None,
                'chapter_silence': args.chapter_silence,
                'book_title': meta.get('title', args.archive.stem),
                'author': meta.get('author', ''), 'chapter_title': title, 'chapter_index': idx,
            }
            if args.audio_model:
                profile['audio_model'] = args.audio_model
                profile['api'] = 'audio.cpp'
            if (args.assemble_only or not args.force) and cache_matches(result, profile_file, profile):
                print(f'[{idx}/{len(chapters)}] Skipping completed: {result.name}')
                continue
            if args.assemble_only:
                raise ValueError(f'Cannot assemble: missing, stale or unverified chapter {result}; '
                                 'run conversion with matching settings first')
            content = raw_content.decode('utf-8-sig')
            texts = split_text(content, args.chunk_size)
            if not texts:
                raise ValueError(f'Empty chapter: {title}')
            cache_dir = output / '.tts_chunks' / stem
            cache_dir.mkdir(parents=True, exist_ok=True)
            print(f'[{idx}/{len(chapters)}] {title}: {len(texts)} chunks', flush=True)
            chunk_files = []
            for n, chunk in enumerate(texts, 1):
                # Cache identity includes server URL and text to avoid stale audio after edits.
                digest = hashlib.sha256((args.url + '\n' + args.voice + '\n' + chunk).encode('utf-8')).hexdigest()[:16]
                if args.audio_model:
                    identity = json.dumps(['audio.cpp', args.url, args.audio_model, args.voice, chunk],
                                          ensure_ascii=False, separators=(',', ':'))
                    digest = hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]
                target = cache_dir / f'{n:04d}_{digest}.wav'
                usable = False
                if target.exists() and not args.force:
                    try:
                        with wave.open(str(target), 'rb') as w:
                            usable = w.getnframes() > 0 and w.getcomptype() == 'NONE'
                    except (OSError, EOFError, wave.Error):
                        pass
                if not usable:
                    print(f'    Generating {n}/{len(texts)} ({len(chunk)} characters)', flush=True)
                    if args.audio_model:
                        data = fetch_wav(args.url, chunk, args.timeout, args.retries, args.voice, args.audio_model)
                    else:
                        data = fetch_wav(args.url, chunk, args.timeout, args.retries, args.voice)
                    temporary = target.with_suffix('.tmp')
                    temporary.write_bytes(data)
                    temporary.replace(target)
                chunk_files.append(target)
            if args.format == 'wav':
                combine_wavs(chunk_files, result, args.chapter_silence)
            else:
                # Never overwrite a previously exported WAV while encoding another format.
                with tempfile.TemporaryDirectory(prefix='abm_encode_', dir=output) as tmp_dir:
                    wav_out = Path(tmp_dir) / 'chapter.wav'
                    combine_wavs(chunk_files, wav_out, args.chapter_silence)
                    encode_audio(wav_out, result, args.format, bitrate,
                                 meta.get('title', args.archive.stem),
                                 meta.get('author', ''), title, idx)
            record_cache(result, profile_file, profile)
            print(f'    Saved: {result}', flush=True)
        if args.assemble_m4b:
            for source in complete_files:
                if not source.is_file() or source.stat().st_size == 0:
                    raise FileNotFoundError(f'Cannot assemble: missing chapter audio {source}')
            assembled = output / f"{safe_name(meta.get('title', args.archive.stem))}.m4b"
            # A book title may collide with the filename of an individual M4B chapter.
            chapter_names = {source.name.casefold() for source in complete_files}
            while assembled.name.casefold() in chapter_names:
                assembled = assembled.with_name(assembled.stem + '_book.m4b')
            cover = archive_cover(z, meta)
            assembly_profile = {
                'version': 2, 'archive': str(args.archive.resolve()),
                'book_title': meta.get('title', args.archive.stem), 'author': meta.get('author', ''),
                'bitrate': args.m4b_bitrate,
                'cover_sha256': hashlib.sha256(cover).hexdigest() if cover else None,
                'chapters': [{'file': source.name, 'title': title,
                              'audio_sha256': file_digest(source),
                              'profile_sha256': file_digest(source.with_suffix(source.suffix + '.tts.json'))}
                             for source, title in zip(complete_files, chapter_titles)],
            }
            assembly_sidecar = assembled.with_suffix('.m4b.tts.json')
            if not args.force and cache_matches(assembled, assembly_sidecar, assembly_profile):
                print(f'Skipping existing assembled book: {assembled} (cache matches)')
            else:
                assemble_m4b(complete_files, chapter_titles, assembled,
                             meta.get('title', args.archive.stem), meta.get('author', ''),
                             args.m4b_bitrate, cover)
                record_cache(assembled, assembly_sidecar, assembly_profile)
                print(f'    Saved full audiobook: {assembled}', flush=True)
    print('Done.')

if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
