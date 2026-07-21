import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from dub_pipeline_web import (
    Cue,
    Segment,
    Translator,
    VoxCPMTTS,
    count_speech_units,
    merge_cues_to_segments,
    mix_final_audio,
    parse_subtitle,
    save_cues_srt,
    save_dub_subtitles_srt,
    separate_background_demucs,
    transcribe_video_with_whisper,
    translate_segments,
)


class MultiSpeakerTests(unittest.TestCase):
    def test_khmer_and_myanmar_speech_units_do_not_depend_on_spaces(self):
        khmer = "\u1781\u17d2\u1789\u17bb\u17c6\u179f\u17d2\u179a\u17a1\u17b6\u1789\u17cb\u17a2\u17d2\u1793\u1780"
        myanmar = "\u1019\u1004\u103a\u1039\u1002\u101c\u102c\u1015\u102b"
        self.assertGreater(count_speech_units(khmer, "km"), 1)
        self.assertGreater(count_speech_units(myanmar, "my"), 1)
        self.assertEqual(count_speech_units("[male_1] " + khmer, "Khmer"), count_speech_units(khmer, "km"))

    def test_skip_translation_keeps_llm_available_for_rewrite(self):
        translator = Translator("openai", "test-model", "km")
        translator._call = lambda prompt: (_ for _ in ()).throw(AssertionError("translation LLM should not be called"))
        segment = Segment(1, [1], 0, 1200, "\u1781\u17d2\u1789\u17bb\u17c6")
        segment.available_duration_ms = 1200
        with tempfile.TemporaryDirectory() as tmp:
            translate_segments([segment], translator, None, Path(tmp), skip_translation=True)
        self.assertEqual(segment.adapted_text, segment.source_text)
        self.assertTrue(translator.enabled())
        self.assertIn("translation_skipped_used_subtitle_text", segment.notes)

    def test_khmer_rewrite_prompt_uses_language_specific_budget(self):
        translator = Translator("openai", "test-model", "km")
        captured = {}
        def capture_prompt(prompt):
            captured["prompt"] = prompt
            return '[{"id": 1, "text": "ខ្លី"}]'
        translator._call = capture_prompt
        segment = Segment(1, [1], 0, 1000, "source")
        segment.available_duration_ms = 1000
        segment.max_words_hint = 4
        translator.rewrite_shorter_batch([(segment, "\u1781\u17d2\u1789\u17bb\u17c6", 1600)])
        self.assertIn("Khmer", translator.target_label)
        self.assertIn("max_speech_units_hint", captured["prompt"])
        self.assertIn("chữ Khmer", captured["prompt"])

    def test_english_source_is_explicit_in_translation_prompt(self):
        translator = Translator("openai", "test-model", "km", source_lang="English (en)")
        captured = {}
        def capture_prompt(prompt):
            captured["prompt"] = prompt
            return '[{"id": 1, "text": "ខ្លី"}]'
        translator._call = capture_prompt
        segment = Segment(1, [1], 0, 1000, "I will be back.")
        segment.available_duration_ms = 1000
        segment.max_words_hint = 4
        translator.translate_batch([segment])
        self.assertIn("English (ISO 639-1: en)", captured["prompt"])
        self.assertIn('"source_text": "I will be back."', captured["prompt"])
        self.assertNotIn("thoại tiếng Trung", captured["prompt"])

    def test_llm_assigns_only_uploaded_speaker_names(self):
        translator = Translator("openai", "test-model", "vi", batch_size=10)
        translator._call = lambda prompt: '[{"id": 1, "speaker": "female_2"}, {"id": 2, "speaker": "male_999"}]'
        cues = [Cue(1, 0, 1000, "Xin chào"), Cue(2, 1100, 2000, "Chào cô")]
        assigned = translator.assign_speakers(cues, ["male_1", "female_2"])
        self.assertEqual(assigned[1], "female_2")
        self.assertEqual(assigned[2], "male_1")

    def test_faster_whisper_transcription_writes_srt(self):
        captured = {}

        class FakeModel:
            def __init__(self, name, **kwargs):
                captured.update({"name": name, **kwargs})

            def transcribe(self, video, **kwargs):
                captured.update({"video": video, **kwargs})
                segments = [
                    types.SimpleNamespace(start=0.25, end=1.5, text=" Xin chào "),
                    types.SimpleNamespace(start=1.7, end=2.8, text="Tạm biệt"),
                ]
                return iter(segments), types.SimpleNamespace(language="vi", language_probability=0.99)

        fake_module = types.SimpleNamespace(WhisperModel=FakeModel)
        with tempfile.TemporaryDirectory() as tmp, patch.dict("sys.modules", {"faster_whisper": fake_module}):
            output = Path(tmp) / "generated.srt"
            cues = transcribe_video_with_whisper(
                Path(tmp) / "video.mp4",
                output,
                model_name="small",
                language="vi",
                device="cpu",
                compute_type="int8",
                initial_prompt="Tên riêng",
            )
            self.assertEqual(len(cues), 2)
            self.assertEqual(cues[0].start_ms, 250)
            self.assertIn("00:00:00,250 --> 00:00:01,500", output.read_text(encoding="utf-8"))
            self.assertEqual(captured["compute_type"], "int8")
            self.assertEqual(captured["initial_prompt"], "Tên riêng")

    def test_save_cues_srt_keeps_speaker_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "tagged.srt"
            save_cues_srt([Cue(1, 0, 1000, "Xin chào", "male_1")], output)
            self.assertIn("[male_1] Xin chào", output.read_text(encoding="utf-8"))

    def test_tagged_srt_sets_speaker_and_prevents_cross_speaker_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tagged.srt"
            path.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\n[male_1] Xin chào\n\n"
                "2\n00:00:01,050 --> 00:00:02,000\n[female_2] Chào anh\n",
                encoding="utf-8",
            )
            cues = parse_subtitle(path)
            self.assertEqual([(c.speaker, c.text) for c in cues], [("male_1", "Xin chào"), ("female_2", "Chào anh")])
            segments = merge_cues_to_segments(
                cues,
                merge_gap_ms=220,
                guard_ms=120,
                max_extend_ms=450,
                speech_rate_words_per_sec=4.5,
                max_segment_ms=4200,
                max_segment_cues=3,
                max_source_chars=42,
            )
            self.assertEqual([s.speaker for s in segments], ["male_1", "female_2"])

    def test_translation_json_tag_is_metadata_not_tts_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            translation = root / "translation.json"
            translation.write_text(json.dumps([{"id": 1, "text": "[male_1000] Tôi có 2 vé"}]), encoding="utf-8")
            segment = Segment(1, [1], 0, 1000, "source", original_end_ms=1000, available_end_ms=1000, available_duration_ms=1000)
            translator = Translator("none", "", "vi")
            translate_segments([segment], translator, translation, root)
            self.assertEqual(segment.speaker, "male_1000")
            self.assertNotIn("[male_1000]", segment.adapted_text)
            self.assertIn("hai", segment.adapted_text)

    def test_pretranslated_srt_maps_tags_through_original_cue_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            translation = root / "translation.srt"
            translation.write_text(
                "1\n00:00:00,000 --> 00:00:00,500\n[female_1] Xin\n\n"
                "2\n00:00:00,550 --> 00:00:01,000\n[female_1] chào bạn\n",
                encoding="utf-8",
            )
            segment = Segment(1, [1, 2], 0, 1000, "source", original_end_ms=1000, available_end_ms=1000, available_duration_ms=1000)
            translate_segments([segment], Translator("none", "", "vi"), translation, root)
            self.assertEqual(segment.speaker, "female_1")
            self.assertEqual(segment.adapted_text, "Xin chào bạn")

    def test_missing_numbered_voice_falls_back_to_gender_one(self):
        tts = VoxCPMTTS(
            "unused",
            cfg_value=2.0,
            inference_timesteps=10,
            reference_audio="default.wav",
            voice_references={
                "male_1": {"audio": "male-one.wav", "text": ""},
                "female_1": {"audio": "female-one.wav", "text": ""},
                "male_2": {"audio": "male-two.wav", "text": ""},
            },
        )
        self.assertEqual(tts._resolve_reference("male_2")[:2], ("male_2", "male-two.wav"))
        self.assertEqual(tts._resolve_reference("male_1000")[:2], ("male_1", "male-one.wav"))
        self.assertEqual(tts._resolve_reference("female_99")[:2], ("female_1", "female-one.wav"))

    def test_exported_srt_keeps_speaker_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            segment = Segment(1, [1], 0, 1000, "source", speaker="female_1", adapted_text="Xin chào", original_end_ms=1000)
            actual = Path(tmp) / "actual.srt"
            original = Path(tmp) / "original.srt"
            save_dub_subtitles_srt([segment], actual, original)
            self.assertIn("[female_1] Xin chào", actual.read_text(encoding="utf-8"))


    def test_mix_final_audio_defaults_demucs_to_cuda_device(self):
        seen = {}

        with tempfile.TemporaryDirectory() as tmp, \
             patch("dub_pipeline_web.ffprobe_has_audio", return_value=True), \
             patch("dub_pipeline_web.mix_background_with_dub"), \
             patch("dub_pipeline_web.separate_background_demucs", return_value=Path(tmp) / "bg.wav") as separate:
            mix_final_audio(
                Path(tmp) / "input.mp4",
                Path(tmp) / "dub.wav",
                Path(tmp) / "final.wav",
                "separate_background",
                0.75,
                Path(tmp),
            )
            seen["device"] = separate.call_args.args[3]

        self.assertEqual(seen["device"], "cuda")

    def test_demucs_can_use_cpu_device(self):
        commands = []

        def fake_run_cmd(cmd, **kwargs):
            commands.append(cmd)
            if "-m" in cmd and "demucs" in cmd:
                out_dir = Path(cmd[cmd.index("-o") + 1]) / "htdemucs" / "original_audio_for_demucs"
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "no_vocals.wav").write_bytes(b"wav")
            return types.SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as tmp, \
             patch("dub_pipeline_web.extract_audio_for_separation"), \
             patch("dub_pipeline_web.ffprobe_duration_ms", return_value=0), \
             patch("dub_pipeline_web.run_cmd", fake_run_cmd):
            separate_background_demucs(Path(tmp) / "input.mp4", Path(tmp), device="cpu")

        demucs_cmd = commands[0]
        self.assertIn("--device", demucs_cmd)
        self.assertEqual(demucs_cmd[demucs_cmd.index("--device") + 1], "cpu")


if __name__ == "__main__":
    unittest.main()
