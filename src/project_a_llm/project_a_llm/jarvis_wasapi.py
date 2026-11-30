"""Windows worker that writes mono 16 kHz int16 PCM to stdout."""
import math
import msvcrt
import os
import sys

import numpy as np
import sounddevice as sd
from scipy.signal import resample_poly


def main(device):
    info = sd.query_devices(device, 'input')
    if sd.query_hostapis(info['hostapi'])['name'] != 'Windows WASAPI':
        raise ValueError('選擇的裝置不是 Windows WASAPI 輸入')
    options = sd.WasapiSettings(exclusive=False, auto_convert=True)
    rate = round(info['default_samplerate'])
    channels = min(2, info['max_input_channels'])
    block = round(rate / 10)
    divisor = math.gcd(rate, 16000)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    with sd.RawInputStream(device=device, samplerate=rate, channels=channels,
                           dtype='int16', extra_settings=options) as stream:
        while True:
            raw, _ = stream.read(block)
            audio = np.frombuffer(raw, dtype='<i2').reshape(-1, channels).mean(axis=1)
            pcm = resample_poly(audio, 16000 // divisor, rate // divisor)
            sys.stdout.buffer.write(pcm.clip(-32768, 32767).astype('<i2').tobytes())
            sys.stdout.buffer.flush()


if __name__ == '__main__':
    try:
        main(int(sys.argv[1]))
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    except (ValueError, OSError, sd.PortAudioError) as error:
        print(f'Windows 麥克風無法收音：{error}', file=sys.stderr)
        sys.exit(1)
