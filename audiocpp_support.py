"""Shared audio.cpp model catalog and server configuration generator."""
import argparse
import json
from pathlib import Path

DEFAULT_URL = 'http://127.0.0.1:8080/v1/audio/speech'
CATALOG = json.loads(Path(__file__).with_name('audiocpp_models.json').read_text(encoding='utf-8'))
MODEL_NAMES = {m['id']: m['name'] for m in CATALOG}
GUI_PRESETS = {
    'audio.cpp - ' + m['name']: {
        'port': 8080, 'url': DEFAULT_URL, 'model': m['id'],
        'voices': m['voices'], 'default': m['voices'][0],
    }
    for m in CATALOG
}


def speech_payload(text, voice=None, model=None):
    body = {'model': model, 'input': text} if model else {'text': text}
    if voice:
        body['voice'] = voice
    return body


def server_config(models_root, backend='cpu', port=8080, threads=4, voice_dir=None):
    root = Path(models_root).expanduser().resolve()
    if not 1 <= port <= 65535 or threads < 1:
        raise ValueError('Invalid port or thread count')
    missing = [str(root / m['file']) for m in CATALOG if not (root / m['file']).is_file()]
    if missing:
        raise ValueError('Missing model weights:\n' + '\n'.join(missing))
    config = {'host': '127.0.0.1', 'port': port, 'backend': backend, 'threads': threads,
              'lazy_load': True, 'max_loaded_models': 1, 'models': []}
    if voice_dir:
        directory = Path(voice_dir).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError(f'Voice library does not exist: {directory}')
        config['voice_dir'] = str(directory)
    for m in CATALOG:
        file = root / m['file']
        entry = {'id': m['id'], 'family': m['family'],
                 'path': str(file.parent if m['package_directory'] else file),
                 'task': 'tts', 'mode': 'offline'}
        if m['voices'][0]:
            entry['default_voice_preset'] = {'voice_id': m['voices'][0]}
        config['models'].append(entry)
    return config


def main():
    p = argparse.ArgumentParser(description='Generate a local audio.cpp server config for the nine installed models')
    p.add_argument('--models-root', type=Path, required=True)
    p.add_argument('--backend', default='cpu', choices=('cpu', 'cuda', 'vulkan', 'hip', 'metal'))
    p.add_argument('--port', type=int, default=8080)
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--voice-dir', type=Path, help='Optional server-side reference WAV library')
    args = p.parse_args()
    try:
        config = server_config(args.models_root, args.backend, args.port, args.threads, args.voice_dir)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(json.dumps(config, indent=2))


if __name__ == '__main__':
    main()
