"""P208 第二阶段专项回归测试：保护视频讲解重试中的有效结果与多处无引号数字键恢复。"""
from __future__ import annotations

import json
import unittest

from app.services.local_ide import explanation_delivery_problem
from app.services.video_result import ResultFormatError, decode_video_result
from app.services.videos import _explain_delivery_profile, _should_keep_prior_delivery


def _sample_valid_reply(*, with_comment: bool = False, fill_obj: dict | None = None) -> str:
    checklist = json.dumps(
        {
            "输入来源与字段": "标准输入，一行字符串",
            "字段分隔符": "无",
            "输入样例结构": "题干：一行字符串",
            "异常与边界规则": "逐字符统计",
            "计算与统计口径": "统计元音、数字与其他字符",
            "输出格式要求": "逐行输出三项计数",
        },
        ensure_ascii=False,
    )
    comment_line = "# 读取输入并统计三类字符\n" if with_comment else ""
    code = (
        f"{comment_line}s = input()\n"
        "vowel = digit = other = 0\n"
        "for ch in s:\n"
        "    if ch.lower() in 'aeiou':\n"
        "        vowel += 1\n"
        "    elif '0' <= ch <= '9':\n"
        "        digit += 1\n"
        "    else:\n"
        "        other += 1\n"
        "print(vowel, digit, other)\n"
    )
    prefix = f"[图片填空]{json.dumps(fill_obj, ensure_ascii=False)}\n" if fill_obj else ""
    return (
        f"{prefix}[题意核对]{checklist}\n"
        f"[语言: Python]\n[文件名: main.py]\n```python\n{code}```\n"
        "```visionsoul-cases\n"
        '[{"name":"样例","stdin":"A0!\\n","expected":"1 1 1\\n"}]\n'
        "```\n"
        "一、题意与整体思路\n逐字符分类计数。\n"
        "二、分代码块逐段精讲\n块1：循环判断三类字符。\n"
        "三、样例执行过程推演\n输入 A0! 输出 1 1 1。\n"
        "四、初学者易错点拆解\n注意数字边界和缩进。\n"
    )


class Stage2RetryProtectionTests(unittest.TestCase):
    def test_reread_fallback_preserves_solution_only(self):
        from app.services.videos import _unverified_video_reply, _split_fill_observations, Observation
        from app.services.photo_fill import extract_photo_fill
        reply = _sample_valid_reply(with_comment=True, fill_obj={
            "language":"python", "template":"___1___", "answers":{"1":"x=2"},
            "references":{"1":"x=1"}, "uncertain":[1]})
        cleaned = _unverified_video_reply(reply)
        self.assertFalse(extract_photo_fill(cleaned)[2])
        self.assertIn("visionsoul-cases", cleaned)
        self.assertIn("原答未验证", cleaned)
        row = dict(frame_index=1, keywords=list("甲乙丙丁戊"), description="空1原答")
        result = Observation.model_validate(_split_fill_observations([row])[0])
        self.assertEqual((result.frame_index, result.description), (1, "空1原答"))

    def test_keep_prior_when_retry_degrades_to_followup_without_source(self):
        prior_reply = _sample_valid_reply(with_comment=False)
        degraded_reply = "[讲解追问] 请确认输入是否包含空格。"

        # 严格校验发现缺注释，但硬性交付要素全部完备
        self.assertEqual(
            explanation_delivery_problem(prior_reply, "", check_samples=True),
            "源码缺少中文代码注释。",
        )
        self.assertIsNone(
            explanation_delivery_problem(prior_reply, "", check_samples=True, allow_missing_comment=True)
        )

        prior_prof = _explain_delivery_profile(prior_reply, "", allow_followup=False, check_samples=True)
        retry_prof = _explain_delivery_profile(degraded_reply, "", allow_followup=False, check_samples=True)
        self.assertTrue(prior_prof["usable_delivery"])
        self.assertFalse(retry_prof["usable_delivery"])
        self.assertTrue(_should_keep_prior_delivery(prior_prof, retry_prof, is_reread=False))
        self.assertTrue(_should_keep_prior_delivery(prior_prof, retry_prof, is_reread=True))

    def test_keep_prior_when_same_image_retry_breaks_clean_fill_skeleton(self):
        clean_fill = {
            "language": "python",
            "template": "s = input()\nvowel = digit = other = 0\nfor ch in s:\n    ___1___\n        vowel += 1\n    ___2___\n        digit += 1\n    else:\n        other += 1\nprint(vowel, digit, other)\n",
            "answers": {"1": "if ch.lower() in 'aeiou':", "2": "elif '0' < ch < '9':"},
            "references": {"1": "if ch.lower() in 'aeiou':", "2": "elif '0' <= ch <= '9':"},
            "uncertain": [],
        }
        broken_fill = {
            "language": "python",
            "template": "s = input()\n___1___\n",
            "answers": {"1": "bad"},
            "references": {"1": "bad"},
            "uncertain": [1],
        }
        prior_reply = _sample_valid_reply(with_comment=False, fill_obj=clean_fill)
        retry_reply = _sample_valid_reply(with_comment=True, fill_obj=broken_fill)

        prior_prof = _explain_delivery_profile(prior_reply, "", allow_followup=False, check_samples=True)
        retry_prof = _explain_delivery_profile(retry_reply, "", allow_followup=False, check_samples=True)
        self.assertTrue(prior_prof["fill_clean"])
        self.assertFalse(retry_prof["fill_clean"])
        # 同图交付重试破坏了干净骨架 -> 整份保留前一轮
        self.assertTrue(_should_keep_prior_delivery(prior_prof, retry_prof, is_reread=False))
        # 但若是带新高清画面的复核（is_reread=True）发现新问题且仍有完整可用源码 -> 不掩盖新证据
        self.assertFalse(_should_keep_prior_delivery(prior_prof, retry_prof, is_reread=True))

    def test_decode_video_result_recovers_multiple_unquoted_slot_keys_safely(self):
        raw = (
            '{"observations":[],"summary":"测试","reply":"ok","fill":'
            '{"language":"python","answers":{1:"a",2:"b"},"references":{1:"a",2:"c"},"uncertain":[]}}'
        )
        # 4 处无引号键超过 3 次上限，应严格报错
        with self.assertRaises(ResultFormatError):
            decode_video_result(raw, video_fill=True)

        raw_ok = (
            '{"observations":[],"summary":"测试","reply":"ok","fill":'
            '{"language":"python","answers":{"1":"a",2:"b"},"references":{"1":"a",2:"c"},"uncertain":[]}}'
        )
        decoded = decode_video_result(raw_ok, video_fill=True)
        self.assertEqual(decoded["fill"]["answers"]["2"], "b")
        self.assertEqual(decoded["fill"]["references"]["2"], "c")


if __name__ == "__main__":
    unittest.main()
