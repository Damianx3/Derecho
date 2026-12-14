"""Exercise the actual launcher against fake local services, not Pi hardware."""
from pathlib import Path
import os
import shutil
import signal
import subprocess
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[2] / 'start-derecho.sh'
class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.cleanup)
        self.home=Path(self.temp.name)
        self.repo=self.home/'Projects/Derecho'
        self.bin=self.home/'bin'
        self.bin.mkdir()
        self.repo.mkdir(parents=True)
        shutil.copyfile(SCRIPT,self.repo/'start-derecho.sh')
        files=['backend/derecho/api.py','backend/derecho/languages.py',
               'backend/derecho/asr/live_transcription.py','backend/derecho/tts/piper_worker.py',
               'frontend/package.json','frontend/src/App.jsx','frontend/src/style.css','frontend/src/i18n.mjs']
        for name in files:
            path=self.repo/name; path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        (self.repo/'frontend/node_modules').mkdir()
        self.env={**os.environ,'HOME':str(self.home),'PATH':str(self.bin)+':/usr/bin:/bin',
                  'DERECHO_WHISPER_SERVER':'','DERECHO_LIVE_STT':'1',
                  'DERECHO_LEGAL_EXTRACTIVE':'1','DERECHO_SPEAKER_DEVICE':'',
                  'DERECHO_PIPER_PERSISTENT':'1'}
        self.executable(self.bin/'curl','''#!/bin/bash
for arg in "$@"; do url="$arg"; done
case "$url" in
  *9379*) test -f "$HOME/stub_gemma";;
  *8080*) test -f "$HOME/stub_whisper" || exit 22
    echo 'whisper.cpp server';;
  */api/record/status)
    test -f "$HOME/stub_api" || exit 22
    if test -f "$HOME/stub_live_mismatch"; then
      echo '{"live_enabled":false}'
    elif test "$(cut -d, -f2 "$HOME/backend_environment")" = "1"; then
      echo '{"live_enabled":true}'
    else
      echo '{"live_enabled":false}'
    fi;;
  */api/runtime)
    test -f "$HOME/stub_api" || exit 22
    if test -f "$HOME/stub_runtime_mismatch"; then
      echo '{"legal_extractive":false,"speaker_device":""}'
    else
      echo '{"legal_extractive":true,"speaker_device":""}'
    fi;;
  */api/warmup)
    test -f "$HOME/stub_api" || exit 22
    touch "$HOME/stub_warmup"
    test ! -f "$HOME/fail_warmup" || exit 22
    echo '{"status":"ready"}';;
  */api/health) test -f "$HOME/stub_api";;
  */api/languages) test -f "$HOME/stub_api" && test ! -f "$HOME/stub_old_api";;
  *5173*) test -f "$HOME/stub_ui";;
  *) exit 22;;
esac
''')
        for command in ['arecord','aplay','firefox']:
            self.executable(self.bin/command,'#!/bin/bash\necho "stub '+command+'"\n')
        self.service(self.home/'Projects/gemma-translator/venv/bin/litert-lm','gemma')
        self.service(self.home/'Projects/whisper.cpp/build/bin/whisper-server','whisper')
        model = self.home/'Projects/whisper.cpp/models/ggml-tiny.bin'
        model.parent.mkdir(parents=True, exist_ok=True)
        model.touch()
        self.service(self.repo/'.venv/bin/python','api')
        self.service(self.bin/'npm','ui')

    def executable(self,path,text):
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text);path.chmod(0o755)

    def service(self,path,name):
        self.executable(path, '#!/bin/bash\n'+(
            'if [ -f "$HOME/fail_whisper" ]; then echo "Whisper startup failed" >&2; exit 1; fi\n'
            if name == 'whisper' else '')+('''if [ -f "$HOME/fail_api" ]; then echo 'API import failed' >&2; exit 1; fi
printf '%s,%s,%s' "$DERECHO_WHISPER_SERVER" "$DERECHO_LIVE_STT" "$DERECHO_PIPER_PERSISTENT" > "$HOME/backend_environment"
''' if name=='api' else '')+f'''echo $$ >> "$HOME/test_pids"
echo {name} >> "$HOME/started_services"
touch "$HOME/stub_{name}"
exec /bin/sleep 60
''')

    def run_launcher(self):
        return subprocess.run(['/bin/bash',str(self.repo/'start-derecho.sh')],env=self.env,
                              capture_output=True,text=True,timeout=15)

    def cleanup(self):
        pids=self.home/'test_pids'
        if pids.exists():
            for pid in pids.read_text().splitlines():
                try: os.kill(int(pid),signal.SIGTERM)
                except ProcessLookupError: pass
        self.temp.cleanup()

    def test_starts_all_services_and_reuses_them_on_second_launch(self):
        first=self.run_launcher()
        self.assertEqual(first.returncode,0,first.stdout+first.stderr)
        self.assertIn('Derecho ready',first.stdout)
        self.assertTrue((self.home/'stub_warmup').exists())
        self.assertEqual((self.home/'backend_environment').read_text(),'http://127.0.0.1:8080/inference,1,1')
        self.assertIn('Microphone inventory',(self.home/'derecho-audio-devices.log').read_text())
        second=self.run_launcher()
        self.assertEqual(second.returncode,0,second.stdout+second.stderr)
        self.assertEqual((self.home/'started_services').read_text().splitlines(),['gemma','whisper','api','ui'])

    def test_missing_code_explains_complete_bundle_needed(self):
        (self.repo/'backend/derecho/languages.py').unlink()
        result=self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('complete code bundle',result.stderr)
        self.assertFalse((self.home/'started_services').exists())

    def test_old_backend_is_reported_instead_of_launching_duplicates(self):
        for name in ['stub_gemma','stub_api','stub_old_api']:(self.home/name).touch()
        result=self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('older backend',result.stderr)

    def test_backend_startup_failure_shows_log_and_does_not_open_ui(self):
        (self.home/'stub_gemma').touch();(self.home/'fail_api').touch()
        result=self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('API import failed',result.stderr)
        self.assertFalse((self.home/'stub_ui').exists())

    def test_missing_server_keeps_cli_with_visible_warning(self):
        (self.home/'Projects/whisper.cpp/build/bin/whisper-server').unlink()
        result = self.run_launcher()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Live transcription unavailable", result.stderr)
        self.assertEqual((self.home/'backend_environment').read_text(), ',0,1')

    def test_failed_server_falls_back_without_blocking_ui(self):
        (self.home/'fail_whisper').touch()
        result = self.run_launcher()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Whisper startup failed", result.stderr)
        self.assertEqual((self.home/'backend_environment').read_text(), ',0,1')
        self.assertTrue((self.home/'stub_ui').exists())

    def test_explicit_cli_mode_does_not_start_whisper_server(self):
        self.env["DERECHO_LIVE_STT"] = "0"
        result = self.run_launcher()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.home/'backend_environment').read_text(), ',0,1')
        self.assertNotIn('whisper', (self.home/'started_services').read_text().splitlines())

    def test_persistent_piper_can_be_disabled(self):
        self.env["DERECHO_PIPER_PERSISTENT"] = "0"
        result = self.run_launcher()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.home/'backend_environment').read_text(),
                         'http://127.0.0.1:8080/inference,1,0')

    def test_reused_backend_with_old_live_setting_requires_restart(self):
        first = self.run_launcher()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        (self.home/'stub_live_mismatch').touch()
        second = self.run_launcher()
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("different live-transcription setting", second.stderr)



    def test_reused_backend_with_wrong_pipeline_is_rejected(self):
        first=self.run_launcher()
        self.assertEqual(first.returncode,0,first.stderr)
        (self.home/'stub_runtime_mismatch').touch()
        result=self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('different Rights pipeline',result.stderr)

    def test_explicit_model_overrides_saved_device_default(self):
        (self.repo/'.derecho-device.env').write_text('export DERECHO_WHISPER_MODEL="saved-base.bin"\n')
        self.env['DERECHO_WHISPER_MODEL']=str(self.home/'Projects/whisper.cpp/models/ggml-tiny.bin')
        result=self.run_launcher()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Configured Whisper model: '+self.env['DERECHO_WHISPER_MODEL'],result.stdout)

    def test_warmup_failure_is_visible_without_losing_the_ui(self):
        (self.home/'fail_warmup').touch()
        result=self.run_launcher()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Model warm-up failed',result.stderr)
        self.assertTrue((self.home/'stub_ui').exists())
