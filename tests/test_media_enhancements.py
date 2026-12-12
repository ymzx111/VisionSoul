"""视频短片局部补抽、长片跨段复核、多图合题防挤出与对白规则绑定回归测试。"""
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import av
from fastapi.testclient import TestClient
import httpx
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.api.routes.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.main import app
from app.services.audio_evidence import (
    AudioLink, AudioTranscript, SpeechSegment, SpeechWord,
    audio_prompt, bind_audio_rules, strip_stale_audio_rules,
)
from app.services.chat import ChatService
from app.services.deepseek import DeepSeekClient
from app.services.images import save_image
from app.services.video_reading import review_intervals
from app.services.videos import VideoService


def _text_frame(label: str, bg: str = "white") -> Image.Image:
    image = Image.new("RGB", (640, 360), bg)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    draw.text((40, 80), label, font=font, fill="black")
    draw.rectangle((30, 60, 600, 260), outline="black", width=2)
    return image


def _write_mp4(path: Path, frames: list[Image.Image], fps: int = 2) -> None:
    with av.open(str(path), "w") as output:
        stream = output.add_stream("libx264", rate=fps)
        stream.width, stream.height, stream.pix_fmt = frames[0].width, frames[0].height, "yuv420p"
        stream.options = {"preset": "ultrafast", "crf": "18"}
        for img in frames:
            for packet in stream.encode(av.VideoFrame.from_image(img)):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)


class MediaEnhancementTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="visionsoul-media-enh-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = Settings(
            _env_file=None,
            deepseek_api_key="test-key-not-valid",
            image_storage_dir=root / "images",
            video_storage_dir=root / "videos",
            chat_database_path=root / "chat.sqlite3",
            local_source_workspace=root / "workspace",
        )

    def _save_color_image(self, color: str) -> str:
        buf = BytesIO()
        Image.new("RGB", (64, 64), color).save(buf, format="PNG")
        return save_image(buf.getvalue(), self.settings).image_id

    def test_short_video_explicit_focus_range_extracts_half_second_frames(self):
        mp4 = Path(self.temp.name) / "short6s.mp4"
        frames = [_text_frame(f"T={i * 0.5:.1f}s Rule {i}") for i in range(12)]  # 6 seconds @ 2fps
        _write_mp4(mp4, frames, fps=2)
        calls = []

        def handler(request):
            calls.append(json.loads(request.content))
            payload = {
                "reply": "已查看 2–4 秒重点画面，读取到规则。",
                "summary": "短片重点区间读题",
                "observations": [{"frame_index": 0, "keywords": ["题目"], "description": "短片题面", "uncertain": False}],
                "audio_links": [],
                "evidence_notes": [],
            }
            return httpx.Response(200, json={"model": "test", "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(payload, ensure_ascii=False)}}
            ]})

        client = DeepSeekClient(self.settings, httpx.MockTransport(handler))
        videos = VideoService(self.settings, client)
        info = videos.upload(BytesIO(mp4.read_bytes()))
        self.assertLessEqual(info.duration_seconds, 12)

        snapshot, _ = videos.read_text(info.video_id, "重点看 2–4 秒，帮我读清题目要求", [])
        selection = snapshot["detail_selection"]
        self.assertEqual(selection["focus_range_ms"], [2000, 4000])
        times = set(selection["focus_frames"].values())
        self.assertTrue(times and len(times) <= 4)
        self.assertTrue(all(2000 <= t <= 4000 for t in times))
        self.assertTrue(any(t % 1000 != 0 for t in times))

    def test_long_video_split_rule_and_output_sections_over_5s_extract_two_ranges(self):
        mp4 = Path(self.temp.name) / "long15s.mp4"
        frames = []
        for i in range(30):  # 15 seconds @ 2fps
            t = i * 0.5
            if 1.5 <= t <= 3.5:
                frames.append(_text_frame(f"Rule Section {t:.1f}s: sum > 10"))
            elif 11.5 <= t <= 13.5:
                frames.append(_text_frame(f"Output Format {t:.1f}s: BAD n"))
            else:
                frames.append(_text_frame(f"Scroll {t:.1f}s"))
        _write_mp4(mp4, frames, fps=2)
        calls = []

        def handler(request):
            calls.append(json.loads(request.content))
            if len(calls) == 1:
                payload = {
                    "reply": "[需看清画面]\n题目要求和输出格式字太小看不清。",
                    "summary": "滚动长视频初看",
                    "observations": [
                        {"frame_index": 2, "keywords": ["题目要求"], "description": "题目要求区字迹模糊", "uncertain": True},
                        {"frame_index": 12, "keywords": ["输出格式"], "description": "输出格式区字迹模糊", "uncertain": True},
                    ],
                    "audio_links": [],
                    "evidence_notes": [],
                }
            else:
                payload = {
                    "reply": "已跨段看清题目要求和输出格式。",
                    "summary": "跨段复核完成",
                    "observations": [
                        {"frame_index": 2, "keywords": ["题目要求"], "description": "已看清规则", "uncertain": False},
                    ],
                    "audio_links": [],
                    "evidence_notes": [],
                }
            return httpx.Response(200, json={"model": "test", "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(payload, ensure_ascii=False)}}
            ]})

        client = DeepSeekClient(self.settings, httpx.MockTransport(handler))
        videos = VideoService(self.settings, client)
        info = videos.upload(BytesIO(mp4.read_bytes()))
        self.assertGreater(info.duration_seconds, 12)

        snapshot, _ = videos.start_conversation(info.video_id, "帮我读一下这道编程题", [])
        self.assertEqual(len(calls), 2)
        selection = snapshot["detail_selection"]
        self.assertIsNone(selection["focus_range_ms"])
        self.assertEqual(len(selection["focus_ranges_ms"]), 2)
        r1, r2 = selection["focus_ranges_ms"]
        self.assertLess(r1[1], r2[0])
        times = list(selection["focus_frames"].values())
        self.assertTrue(2 <= len(times) <= 4)
        self.assertTrue(any(r1[0] <= t <= r1[1] for t in times))
        self.assertTrue(any(r2[0] <= t <= r2[1] for t in times))

    def test_multi_photo_assigns_stable_numbers_and_protects_first_problem_photo(self):
        colors = ("red", "green", "blue", "yellow", "purple", "orange")
        imgs = [self._save_color_image(c) for c in colors]
        payloads = []

        def handler(request):
            payloads.append(json.loads(request.content))
            return httpx.Response(200, json={"model": "test", "choices": [
                {"finish_reason": "stop", "message": {"content": "[需确认题意]\n请补充后续图片。"}}
            ]})

        service = ChatService(self.settings, client=DeepSeekClient(self.settings, httpx.MockTransport(handler)))
        overrides = patch.dict(
            app.dependency_overrides,
            {get_chat_service: lambda: service, get_settings: lambda: self.settings},
        )
        overrides.start()
        self.addCleanup(overrides.stop)

        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            t1 = client.post("/api/chat/messages", json={
                "message": "这是原始题干图", "image_ids": [imgs[0]], "request_id": "1" * 32, "space": "work",
            })
            self.assertEqual(t1.status_code, 200, t1.text)
            cid = t1.json()["conversation_id"]

            t2 = client.post("/api/chat/messages", json={
                "conversation_id": cid, "message": "补两张表格图", "image_ids": [imgs[1], imgs[2]],
                "request_id": "2" * 32, "space": "work",
            })
            self.assertEqual(t2.status_code, 200, t2.text)

            t3 = client.post("/api/chat/messages", json={
                "conversation_id": cid, "message": "再补三张样例图，按所有图合并写程序",
                "image_ids": [imgs[3], imgs[4], imgs[5]], "request_id": "3" * 32, "space": "work",
            })
            self.assertEqual(t3.status_code, 200, t3.text)

        last_call = payloads[-1]["messages"]
        self.assertIn("多图合题要求", last_call[0]["content"])
        content = last_call[-1]["content"]
        image_parts = [p for p in content if p["type"] == "image_url"]
        text_parts = [p["text"] for p in content if p["type"] == "text"]
        self.assertEqual(len(image_parts), 5)
        joined = "\n".join(text_parts)
        self.assertIn("图1（原始题干图）", joined)
        self.assertIn("图4", joined)
        self.assertIn("图5", joined)
        self.assertIn("图6", joined)

    def test_audio_rules_bind_segment_id_and_timestamp_and_clear_on_correction(self):
        transcript = AudioTranscript(
            status="ready",
            message="ok",
            language="zh",
            segments=[
                SpeechSegment(id=0, start=0.5, end=2.5, text="按分数降序排列，同分按姓名升序",
                              words=[SpeechWord(text="降序", start=1.0, end=1.5, score=0.95)]),
                SpeechSegment(id=1, start=3.0, end=5.0, text="结果写入 result.txt",
                              words=[SpeechWord(text="result", start=3.5, end=4.0, score=0.4)]),
            ],
        )
        links = [
            AudioLink(segment_id=0, relation="audio_only", detail="口述补充了排序与同分规则"),
            AudioLink(segment_id=1, relation="uncertain", frame_index=0, frame_time=3.0, detail="低分待确认"),
        ]
        base = {
            "输入来源与字段": "标准输入",
            "字段分隔符": "空格",
            "输入样例结构": "题干：每行 2 列",
            "异常与边界规则": "忽略空行",
            "计算与统计口径": "统计成绩",
            "输出格式要求": "屏幕输出",
        }
        bound = bind_audio_rules(base, transcript, links, stale=False)
        self.assertIn("对白依据（S0@0.5-2.5s：按分数降序排列", bound["计算与统计口径"])
        self.assertNotIn("S1@", bound["输出格式要求"])  # uncertain 链接不自动绑定

        cleared = bind_audio_rules(bound, transcript, links, stale=True)
        self.assertEqual(cleared, base)
        self.assertEqual(strip_stale_audio_rules(bound), base)

        prompt_text = audio_prompt(transcript, [])
        self.assertIn("对白 S0@", prompt_text)
        self.assertIn("[需确认题意]", prompt_text)


if __name__ == "__main__":
    unittest.main()
