"""Construct the teammate ROS node command for WSL and its Windows worker."""
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

from ament_index_python.packages import PackageNotFoundError, get_package_prefix


DEFAULT_CHECKOUT = next(
    (parent.parent / "voice-detect" for parent in Path(__file__).resolve().parents
     if (parent / "src/project_a_llm/setup.py").is_file()),
    Path("/mnt/d/Robotics/voice-detect"),
)


LIVE_FIELDS = {
    'threshold': (.65, -1, 1), 'margin': (.08, 0, 2),
    'window_seconds': (1.5, 1, 10), 'update_seconds': (.5, .1, 3),
    'sample_rate_hz': (48000, 16000, 192000),
}


def live_paths():
    root = Path(os.environ.get("PROJECT_A_VOICE_DETECT_DIR", DEFAULT_CHECKOUT))
    config = Path(os.environ.get("PROJECT_A_VOICE_DETECT_CONFIG", root / "data/project_a_live.json"))
    return root, config


def live_settings():
    root, path = live_paths()
    config = json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}
    profile = root / config.get('database', 'data/speakers.json')
    entries = []
    error = None
    try:
        data = json.loads(profile.read_text(encoding='utf-8-sig'))
        model = json.loads((root / 'models/model_info.json').read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('schema') != 1
                or data.get('model_sha256') != model['sha256']
                or not isinstance(data.get('speakers'), dict)):
            raise ValueError('Profile 格式或模型版本不符')
        entries = sorted(data['speakers'])
    except FileNotFoundError:
        error = '找不到聲紋 profile 或模型資訊'
    except (TypeError, KeyError, ValueError) as exc:
        error = str(exc)
    return config, dict(
        settings={key: config.get(key, spec[0]) for key, spec in LIVE_FIELDS.items()},
        device=next(iter(config.get('devices', [])), None), profile_ids=entries,
        profile_error=error, profile_map=config.get('project_a_profile_map', {}), profile_path=str(profile))


def write_live_settings(data, users):
    _, path = live_paths()
    config, details = live_settings()
    settings = data.get('settings')
    if not isinstance(settings, dict) or settings.keys() != LIVE_FIELDS.keys():
        raise ValueError('請填寫完整的即時辨識參數')
    for key, (_, low, high) in LIVE_FIELDS.items():
        value = settings[key]
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not low <= value <= high or not math.isfinite(value)
                or (key == 'sample_rate_hz' and not isinstance(value, int))):
            raise ValueError(f'{key} 須介於 {low} 至 {high}，取樣率須為整數')
    device = data.get('device')
    if device is not None and (type(device) is not int or device < 0):
        raise ValueError('麥克風須為非負的 WASAPI 裝置編號')
    mappings = data.get('profile_map', {})
    if (not isinstance(mappings, dict) or any(
            profile not in details['profile_ids'] or not isinstance(user, str) or user not in users
            for profile, user in mappings.items())):
        raise ValueError('請將現有聲紋 profile 對應至已登記的工作台使用者')
    devices = config.get('devices', [])
    config.update(settings, devices=([device] + devices[1:] if device is not None else []),
                  project_a_profile_map=mappings, enable_speaker_recognition=True)
    config.setdefault('database', 'data/speakers.json')
    config.setdefault('enable_localization', False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(config, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return live_settings()[1]


def mapped_profile(profile):
    _, path = live_paths()
    if not path.is_file():
        return profile
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    return config.get('project_a_profile_map', {}).get(profile, profile)


def windows_inputs():
    root, _ = live_paths()
    python = root / '.venv-audio/Scripts/python.exe'
    code = ('import json, sounddevice as sd; '
            'print(json.dumps([dict(id=i, name=d["name"]) for i,d in enumerate(sd.query_devices()) '
            'if d["max_input_channels"] and sd.query_hostapis(d["hostapi"])["name"]=="Windows WASAPI"]))')
    try:
        output = subprocess.check_output([str(python), '-X', 'utf8', '-c', code],
                                         encoding='utf-8', timeout=15)
    except subprocess.SubprocessError as exc:
        raise ValueError('無法列出 Windows WASAPI 裝置，請檢查 voice-detect 環境') from exc
    return json.loads(output)


def voice_detect_command():
    root, config = live_paths()
    python = root / ".venv-audio/Scripts/python.exe"
    for path, hint in ((root / "voice_app.py", "請取得組員 voice-detect 專案"),
                       (python, "請先在 Windows 執行 voice-detect 的 setup.cmd"),
                       (config, "請先建立聲紋設定 data/project_a_live.json，參閱對接指南")):
        if not path.is_file():
            raise ValueError(f"{hint}（缺少 {path}）")
    try:
        executable = Path(get_package_prefix("voice_detect_node")) / "lib/voice_detect_node/speaker_identity"
    except PackageNotFoundError as error:
        raise ValueError("尚未建置 voice_detect_node，或目前終端尚未 source install/setup.bash") from error

    def windows_path(path):
        return subprocess.check_output(["wslpath", "-w", str(path.resolve())], text=True).strip()

    worker = [str(python), "-X", "utf8", "-u", windows_path(root / "voice_app.py"),
              "live", "--config", windows_path(config)]
    return [str(executable), "--ros-args", "-p", "worker_command:=" + json.dumps(worker)]
