"""Read-only device/voice preflight; never change sound routes or system volume."""
from pathlib import Path
import os
import subprocess
from derecho.audio.devices import resolve_device
from derecho.languages import LANGUAGES, VOICE_DIR
from derecho.tts.piper_client import PIPER_BIN


def inspect_readiness():
    issues = []
    devices = {}
    for direction, label in [('capture', 'Microphone'), ('playback', 'Speaker')]:
        try:
            devices[direction] = resolve_device(direction)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            devices[direction] = None
            issues.append(f'{label}: {error}')
    # An ALSA override named pipewire exists even when its sink is Dummy Output.
    if devices.get('playback') in {'pipewire', 'pulse'}:
        try:
            import re
            status = subprocess.run(['wpctl', 'status'], capture_output=True, text=True,
                                    timeout=3, check=True, env={**os.environ, 'LC_ALL': 'C'}).stdout
            sinks = re.search(r'Sinks:(.*?)Sources:', status, re.S)
            if not sinks or not re.search(r'\*\s*\d+\.', sinks.group(1)) or 'Dummy Output' in sinks.group(1):
                issues.append('Speaker: no usable default audio output. Reconnect the Bluetooth speaker and retry.')
        except (OSError, subprocess.SubprocessError):
            issues.append('Speaker: could not verify the default audio output. Check the speaker connection.')
    voices = {name: (VOICE_DIR / item['voice']).is_file()
              and Path(str(VOICE_DIR / item['voice']) + '.json').is_file()
              for name, item in LANGUAGES.items() if item['enabled']}
    missing = [name for name, available in voices.items() if not available]
    if missing:
        issues.append('Missing speech voices: ' + ', '.join(missing))
    if not PIPER_BIN.is_file():
        issues.append('Piper speech executable is missing.')
    return {'ready': not issues, 'issues': issues, 'devices': devices, 'voices': voices}
