import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as web_app


class MultiSpeakerUploadTests(unittest.TestCase):
    def test_health_and_runtime_config_endpoints(self):
        client = TestClient(web_app.app)
        index = client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn('value="whisper"', index.text)
        self.assertIn('name="auto_speaker_tags"', index.text)
        self.assertIn('id="batchMode"', index.text)
        self.assertIn('id="batchUseSubtitleDirect"', index.text)
        self.assertIn('id="videoFile"', index.text)
        self.assertIn('id="referenceAudio"', index.text)
        self.assertIn('name="source_lang"', index.text)
        self.assertIn('name="demucs_device"', index.text)
        self.assertIn('id="languageSelect"', index.text)
        self.assertIn('/static/i18n.js', index.text)
        translations = client.get("/static/i18n.js")
        self.assertEqual(translations.status_code, 200)
        self.assertIn("dub_ui_language", translations.text)
        frontend = client.get("/static/app.js")
        self.assertEqual(frontend.status_code, 200)
        self.assertIn("dub_ui_voxcpm2_voice_library", frontend.text)
        self.assertIn("async function saveVoiceLibrary", frontend.text)
        self.assertIn("async function runBatch", frontend.text)
        self.assertIn("fd.set('skip_translation', 'true')", frontend.text)
        self.assertIn("fd.append('reference_audio'", frontend.text)
        health = client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        runtime = client.get("/api/runtime-config")
        self.assertEqual(runtime.status_code, 200)
        self.assertIn("cliproxy_base_url", runtime.json())

    def test_upload_builds_voice_manifest_and_pipeline_config(self):
        captured = {}
        ready = threading.Event()

        def capture_run(job, config):
            captured.update(config)
            ready.set()

        with tempfile.TemporaryDirectory() as tmp, patch.object(web_app, "JOBS_DIR", Path(tmp)), patch.object(web_app, "run_job", capture_run):
            client = TestClient(web_app.app)
            response = client.post(
                "/api/jobs",
                data={
                    "voice_ref_names": ["male_1", "female_2"],
                    "voice_ref_texts": ["xin chào", "chào anh"],
                    "tts_backend": "voxcpm",
                    "skip_translation": "true",
                    "source_lang": "English (en)",
                    "batch_output_group": "batch_test_001",
                    "batch_output_name": "input.mp4",
                },
                files=[
                    ("video", ("input.mp4", b"video", "video/mp4")),
                    ("subs", ("input.srt", b"subs", "text/plain")),
                    ("voice_ref_audios", ("man.wav", b"man", "audio/wav")),
                    ("voice_ref_audios", ("woman.wav", b"woman", "audio/wav")),
                ],
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(ready.wait(2))
            manifest_path = Path(captured["voice_refs_json"])
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual([row["speaker"] for row in manifest["voices"]], ["male_1", "female_2"])
            self.assertEqual(Path(manifest["voices"][0]["audio"]).name, "male_1.wav")
            self.assertTrue(captured["skip_translation"])
            self.assertEqual(Path(captured["out"]).name, "input.mp4")
            self.assertEqual(Path(captured["out"]).parent.name, "batch_test_001")
            self.assertEqual(Path(captured["out"]).parent.parent.name, "batch_outputs")
            self.assertEqual(captured["batch_output_group"], "batch_test_001")
            self.assertEqual(captured["batch_output_name"], "input.mp4")
            self.assertEqual(captured["demucs_device"], "cuda")
            self.assertIn("--skip-translation", web_app.build_pipeline_cmd(captured))
            cmd = web_app.build_pipeline_cmd(captured)
            self.assertIn("--source-lang", cmd)
            self.assertIn("English (en)", cmd)
            self.assertIn("--demucs-device", cmd)
            self.assertIn("cuda", cmd)

    def test_whisper_job_does_not_require_subtitle_upload(self):
        captured = {}
        ready = threading.Event()

        def capture_run(job, config):
            captured.update(config)
            ready.set()

        with tempfile.TemporaryDirectory() as tmp, patch.object(web_app, "JOBS_DIR", Path(tmp)), patch.object(web_app, "run_job", capture_run):
            client = TestClient(web_app.app)
            response = client.post(
                "/api/jobs",
                data={
                    "subtitle_source": "whisper",
                    "whisper_model": "medium",
                    "whisper_language": "zh",
                    "whisper_device": "cuda",
                    "whisper_compute_type": "float16",
                },
                files=[("video", ("input.mp4", b"video", "video/mp4"))],
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(ready.wait(2))
            self.assertEqual(captured["subs"], "")
            self.assertEqual(captured["whisper_model"], "medium")
            cmd = web_app.build_pipeline_cmd(captured)
            self.assertIn("--whisper", cmd)
            self.assertNotIn("--subs", cmd)

    def test_batch_outputs_directory_is_not_listed_as_job(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(web_app, "JOBS_DIR", Path(tmp)):
            (Path(tmp) / "batch_outputs").mkdir()
            (Path(tmp) / "abc123").mkdir()
            client = TestClient(web_app.app)
            response = client.get("/api/jobs")
            self.assertEqual(response.status_code, 200)
            ids = [row["id"] for row in response.json()]
            self.assertIn("abc123", ids)
            self.assertNotIn("batch_outputs", ids)

    def test_auto_speaker_tags_requires_llm(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(web_app, "JOBS_DIR", Path(tmp)):
            client = TestClient(web_app.app)
            response = client.post(
                "/api/jobs",
                data={"subtitle_source": "whisper", "auto_speaker_tags": "true", "llm_provider": "none"},
                files=[("video", ("input.mp4", b"video", "video/mp4"))],
            )
            self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
