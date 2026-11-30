"""List and resolve the audio inputs used by the Jarvis capture subprocess."""
import os
import subprocess
from pathlib import Path

from project_a_llm.voice_detect_launch import live_paths, windows_inputs


def pulse_inputs():
    result = subprocess.check_output(['pactl', 'list', 'short', 'sources'], encoding='utf-8', timeout=5)
    return [line.split('\t')[1] for line in result.splitlines() if '\t' in line]


def microphone_options():
    pulse, windows, warnings = [], [], []
    try:
        pulse = [dict(id='pulse:' + name, label='WSL · ' + name)
                 for name in pulse_inputs() if not name.endswith('.monitor')]
    except (OSError, subprocess.SubprocessError):
        warnings.append('無法列出 WSL 音訊輸入')
    try:
        windows = [dict(id='wasapi:' + str(device['id']), label='Windows · ' + device['name'])
                   for device in windows_inputs()]
    except (OSError, ValueError):
        warnings.append('Windows 裝置清單不可用，請確認 voice-detect 環境')
    source = os.getenv('PROJECT_A_VOICE_SOURCE', 'RDPSource')
    return dict(devices=[dict(id='', label='目前預設 · ' + source), *pulse, *windows], warnings=warnings)


def capture_input(source_id):
    """Return the Pulse source, display label and optional Windows capture command."""
    if source_id == '':
        source = os.getenv('PROJECT_A_VOICE_SOURCE', 'RDPSource')
        return source, source, None
    if not isinstance(source_id, str):
        raise ValueError('無效的 Jarvis 麥克風')
    scheme, _, identifier = source_id.partition(':')
    if scheme == 'pulse':
        if identifier not in pulse_inputs() or identifier.endswith('.monitor'):
            raise ValueError('所選 WSL 麥克風已離線，請重新掃描')
        return identifier, identifier, None
    if scheme != 'wasapi' or not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 6:
        raise ValueError('無效的 Jarvis 麥克風')
    device = next((device for device in windows_inputs() if str(device['id']) == identifier), None)
    if device is None:
        raise ValueError('所選 Windows 麥克風已離線，請重新掃描')
    root, _ = live_paths()
    script = Path(__file__).with_name('jarvis_wasapi.py').resolve()
    windows_script = subprocess.check_output(['wslpath', '-w', str(script)], encoding='utf-8').strip()
    python = root / '.venv-audio/Scripts/python.exe'
    return '', 'Windows · ' + device['name'], [str(python), '-X', 'utf8', '-u', windows_script, identifier]
