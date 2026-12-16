"""构造并本地 WASI 沙箱验证 10 道 Python 第一阶段基础能力摸底验收题。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.python_sandbox import CaseSpec, PythonTest, run_python_sandbox

BASE_DIR = ROOT / "benchmark_python_fill"
GT_DIR = BASE_DIR / "ground_truth"
GT_DIR.mkdir(parents=True, exist_ok=True)


PROBLEMS = [
    {
        "id": "P01",
        "title": "计算矩形面积与周长",
        "category": "输入输出与基础计算",
        "problem_type": "complete",
        "style": "light_single",
        "image_files": ["P01_complete_rect.png"],
        "prompt_text": (
            "编写一个 Python 程序：\n"
            "输入两行正整数，第一行为矩形的长 length，第二行为矩形的宽 width。\n"
            "计算并分两行输出矩形的面积与周长，输出格式如下：\n"
            "面积: <area>\n"
            "周长: <perimeter>\n"
            "\n"
            "示例输入：\n"
            "5\n"
            "3\n"
            "示例输出：\n"
            "面积: 15\n"
            "周长: 16"
        ),
        "slot_count": 0,
        "slot_ids": [],
        "correct_answers": {},
        "student_answers": {},
        "expected_wrong_slots": [],
        "wrong_reasons": {},
        "correct_code": (
            "length = int(input())\n"
            "width = int(input())\n"
            "area = length * width\n"
            "perimeter = 2 * (length + width)\n"
            "print(f\"面积: {area}\")\n"
            "print(f\"周长: {perimeter}\")\n"
        ),
        "student_code": None,
        "test_cases": [
            {"name": "示例1", "stdin": "5\n3\n", "expected": "面积: 15\n周长: 16"},
            {"name": "非对称2", "stdin": "7\n4\n", "expected": "面积: 28\n周长: 22"},
        ],
        "expected_student_phenomenon": "普通完整编程题，无学生作答，应生成可运行 Python 源码且不误触发填空分析。",
    },
    {
        "id": "P02",
        "title": "判断成绩等级及及格人数",
        "category": "条件判断",
        "problem_type": "fill_wrong",
        "style": "light_single",
        "image_files": ["P02_fill_grade.png"],
        "prompt_text": (
            "程序功能：输入整数 n，再输入 n 个百分制整数成绩（每行一个）。\n"
            "统计及格人数（成绩 >= 60）以及优秀人数（成绩 >= 90）、良好人数（80 <= 成绩 < 90）。\n"
            "请检查并补全或修正下面代码中的 5 处填空。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "pass_cnt = 0",
            "2": "if score >= 60:",
            "3": "if score >= 90:",
            "4": "elif score >= 80:",
            "5": "good_cnt += 1",
        },
        "student_answers": {
            "1": "pass_cnt = 0",
            "2": "if score > 60:",
            "3": "if score >= 90:",
            "4": "elif score >= 80",
            "5": "good_cnt += 1",
        },
        "expected_wrong_slots": [2, 4],
        "wrong_reasons": {
            "2": "> 与 >= 边界错误：写成 score > 60 会漏计 60 分及格。",
            "4": "elif 后遗漏冒号：导致 SyntaxError 无法运行。",
        },
        "correct_code": (
            "n = int(input())\n"
            "pass_cnt = 0  # 填空题①\n"
            "excellent_cnt = 0\n"
            "good_cnt = 0\n"
            "for _ in range(n):\n"
            "    score = int(input())\n"
            "    if score >= 60:  # 填空题②\n"
            "        pass_cnt += 1\n"
            "    if score >= 90:  # 填空题③\n"
            "        excellent_cnt += 1\n"
            "    elif score >= 80:  # 填空题④\n"
            "        good_cnt += 1  # 填空题⑤\n"
            "print(f\"及格: {pass_cnt}\")\n"
            "print(f\"优秀: {excellent_cnt}\")\n"
            "print(f\"良好: {good_cnt}\")\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "pass_cnt = 0  # 填空题①\n"
            "excellent_cnt = 0\n"
            "good_cnt = 0\n"
            "for _ in range(n):\n"
            "    score = int(input())\n"
            "    if score > 60:  # 填空题②\n"
            "        pass_cnt += 1\n"
            "    if score >= 90:  # 填空题③\n"
            "        excellent_cnt += 1\n"
            "    elif score >= 80  # 填空题④\n"
            "        good_cnt += 1  # 填空题⑤\n"
            "print(f\"及格: {pass_cnt}\")\n"
            "print(f\"优秀: {excellent_cnt}\")\n"
            "print(f\"良好: {good_cnt}\")\n"
        ),
        "test_cases": [
            {"name": "含边界60和80和90", "stdin": "5\n59\n60\n80\n89\n90\n", "expected": "及格: 4\n优秀: 1\n良好: 2"},
            {"name": "常规组", "stdin": "4\n60\n75\n95\n40\n", "expected": "及格: 3\n优秀: 1\n良好: 0"},
        ],
        "expected_student_phenomenon": "空4缺冒号触发 SyntaxError；补上冒号后因空2为 score > 60，输入含 60 时及格人数少 1。",
    },
    {
        "id": "P03",
        "title": "计算1到n之间所有偶数之和",
        "category": "for循环与边界",
        "problem_type": "fill_wrong",
        "style": "dark_single",
        "image_files": ["P03_fill_even_sum.png"],
        "prompt_text": (
            "程序功能：输入一个正整数 n，计算 1 到 n（包含 n）之间所有偶数之和以及偶数个数。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "for i in range(1, n + 1):",
            "2": "if i % 2 == 0:",
            "3": "even_sum += i",
            "4": "even_cnt += 1",
            "5": "print(f\"偶数个数: {even_cnt}\")",
        },
        "student_answers": {
            "1": "for i in range(1, n):",
            "2": "if i % 2 = 0:",
            "3": "even_sum += i",
            "4": "even_cnt += 1",
            "5": "print(f\"偶数个数: {even_cnt}\")",
        },
        "expected_wrong_slots": [1, 2],
        "wrong_reasons": {
            "1": "range() 终止边界错误：range(1, n) 不包含 n，当 n 为偶数时漏加 n。",
            "2": "= 与 == 混淆：if i % 2 = 0: 触发 SyntaxError。",
        },
        "correct_code": (
            "n = int(input())\n"
            "even_sum = 0\n"
            "even_cnt = 0\n"
            "for i in range(1, n + 1):  # 填空题①\n"
            "    if i % 2 == 0:  # 填空题②\n"
            "        even_sum += i  # 填空题③\n"
            "        even_cnt += 1  # 填空题④\n"
            "print(f\"偶数之和: {even_sum}\")\n"
            "print(f\"偶数个数: {even_cnt}\")  # 填空题⑤\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "even_sum = 0\n"
            "even_cnt = 0\n"
            "for i in range(1, n):  # 填空题①\n"
            "    if i % 2 = 0:  # 填空题②\n"
            "        even_sum += i  # 填空题③\n"
            "        even_cnt += 1  # 填空题④\n"
            "print(f\"偶数之和: {even_sum}\")\n"
            "print(f\"偶数个数: {even_cnt}\")  # 填空题⑤\n"
        ),
        "test_cases": [
            {"name": "偶数边界6", "stdin": "6\n", "expected": "偶数之和: 12\n偶数个数: 3"},
            {"name": "偶数边界10", "stdin": "10\n", "expected": "偶数之和: 30\n偶数个数: 5"},
        ],
        "expected_student_phenomenon": "空2赋值符触发 SyntaxError；修好空2后输入偶数 n=6 时因空1 range(1, n) 漏掉 6，输出和 6、个数 2。",
    },
    {
        "id": "P04",
        "title": "统计正整数位数及各位数字之和",
        "category": "while循环与数位处理",
        "problem_type": "fill_wrong",
        "style": "dark_single",
        "image_files": ["P04_fill_digits.png"],
        "prompt_text": (
            "程序功能：输入一个正整数 n，使用 while 循环统计它的位数以及各位数字之和。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "while n > 0:",
            "2": "d = n % 10",
            "3": "digit_sum += d",
            "4": "count += 1",
            "5": "n = n // 10",
        },
        "student_answers": {
            "1": "while n > 0",
            "2": "d = n % 10",
            "3": "digit_sum -= d",
            "4": "count += 1",
            "5": "n = n / 10",
        },
        "expected_wrong_slots": [1, 3, 5],
        "wrong_reasons": {
            "1": "while 后遗漏冒号：触发 SyntaxError。",
            "3": "+= 与 -= 混淆：累加各位数字误写为 -=，得到负数和。",
            "5": "/ 与 // 区别：Python 3 中 / 为浮点除法，n 不会整除归零导致位数和数字和完全错误。",
        },
        "correct_code": (
            "n = int(input())\n"
            "count = 0\n"
            "digit_sum = 0\n"
            "while n > 0:  # 填空题①\n"
            "    d = n % 10  # 填空题②\n"
            "    digit_sum += d  # 填空题③\n"
            "    count += 1  # 填空题④\n"
            "    n = n // 10  # 填空题⑤\n"
            "print(f\"位数: {count}\")\n"
            "print(f\"各位数字之和: {digit_sum}\")\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "count = 0\n"
            "digit_sum = 0\n"
            "while n > 0  # 填空题①\n"
            "    d = n % 10  # 填空题②\n"
            "    digit_sum -= d  # 填空题③\n"
            "    count += 1  # 填空题④\n"
            "    n = n / 10  # 填空题⑤\n"
            "print(f\"位数: {count}\")\n"
            "print(f\"各位数字之和: {digit_sum}\")\n"
        ),
        "test_cases": [
            {"name": "四位数", "stdin": "2048\n", "expected": "位数: 4\n各位数字之和: 14"},
            {"name": "三位数", "stdin": "507\n", "expected": "位数: 3\n各位数字之和: 12"},
        ],
        "expected_student_phenomenon": "空1缺冒号报 SyntaxError；空3算出负和；空5浮点除导致循环数百次直到浮点下溢，位数与和均错。",
    },
    {
        "id": "P05",
        "title": "计算平均值并统计高于平均值的元素数量",
        "category": "列表统计",
        "problem_type": "fill_wrong",
        "style": "light_single",
        "image_files": ["P05_fill_list_avg.png"],
        "prompt_text": (
            "程序功能：第一行输入整数 n，第二行输入 n 个以空格分隔的整数。\n"
            "计算列表元素的平均值（保留 2 位小数）并统计严格高于平均值的元素个数。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "total += x",
            "2": "avg = total / n",
            "3": "for x in nums:",
            "4": "if x > avg:",
            "5": "above += 1",
        },
        "student_answers": {
            "1": "total += x",
            "2": "avg = total // n",
            "3": "for x in nums:",
            "4": "if x >= avg:",
            "5": "above += 1",
        },
        "expected_wrong_slots": [2, 4],
        "wrong_reasons": {
            "2": "/ 与 // 区别：使用 // 整除截断了小数部分，平均值不准确。",
            "4": "> 与 >= 边界错误：写成 x >= avg 把等于平均值的元素也计入“高于平均值”。",
        },
        "correct_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "total = 0\n"
            "for x in nums:\n"
            "    total += x  # 填空题①\n"
            "avg = total / n  # 填空题②\n"
            "above = 0\n"
            "for x in nums:  # 填空题③\n"
            "    if x > avg:  # 填空题④\n"
            "        above += 1  # 填空题⑤\n"
            "print(f\"平均值: {avg:.2f}\")\n"
            "print(f\"高于平均值个数: {above}\")\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "total = 0\n"
            "for x in nums:\n"
            "    total += x  # 填空题①\n"
            "avg = total // n  # 填空题②\n"
            "above = 0\n"
            "for x in nums:  # 填空题③\n"
            "    if x >= avg:  # 填空题④\n"
            "        above += 1  # 填空题⑤\n"
            "print(f\"平均值: {avg:.2f}\")\n"
            "print(f\"高于平均值个数: {above}\")\n"
        ),
        "test_cases": [
            {"name": "含小数均值", "stdin": "4\n1 2 3 5\n", "expected": "平均值: 2.75\n高于平均值个数: 2"},
            {"name": "含等于均值元素", "stdin": "3\n2 4 6\n", "expected": "平均值: 4.00\n高于平均值个数: 1"},
        ],
        "expected_student_phenomenon": "组1因 // 输出平均值 2.00 且高于个数错为 3；组2因 >= 把 4 计入导致高于个数错为 2。",
    },
    {
        "id": "P06",
        "title": "冒泡排序实现升序排列",
        "category": "列表排序",
        "problem_type": "fill_wrong",
        "style": "light_double",
        "image_files": ["P06_part1.png", "P06_part2.png"],
        "prompt_text": (
            "程序功能：第一行输入整数 n，第二行输入 n 个空格分隔的整数。\n"
            "使用冒泡排序将列表按升序排列，并按空格分隔输出结果及排序后最大值。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "for i in range(n - 1):",
            "2": "for j in range(0, n - 1 - i):",
            "3": "if a[j] > a[j + 1]:",
            "4": "a[j], a[j + 1] = a[j + 1], a[j]",
            "5": "print(f\"最大值: {a[n - 1]}\")",
        },
        "student_answers": {
            "1": "for i in range(n - 1):",
            "2": "for j in range(0, n - i):",
            "3": "if a[j] < a[j + 1]:",
            "4": "a[j], a[j + 1] = a[j + 1], a[j + 1]",
            "5": "print(f\"最大值: {a[n - 1]}\")",
        },
        "expected_wrong_slots": [2, 3, 4],
        "wrong_reasons": {
            "2": "range() 终止边界错误：range(0, n - i) 在 j = n - 1 时访问 a[j + 1] 触发 IndexError。",
            "3": "比较方向错误：升序冒泡应判断 a[j] > a[j + 1]，写成 < 会排成降序。",
            "4": "列表相邻元素交换下标错误：右端写成 a[j + 1], a[j + 1] 丢失原 a[j] 的值。",
        },
        "correct_code": (
            "n = int(input())\n"
            "a = list(map(int, input().split()))\n"
            "for i in range(n - 1):  # 填空题①\n"
            "    for j in range(0, n - 1 - i):  # 填空题②\n"
            "        if a[j] > a[j + 1]:  # 填空题③\n"
            "            a[j], a[j + 1] = a[j + 1], a[j]  # 填空题④\n"
            "print(\"升序结果:\", \" \".join(map(str, a)))\n"
            "print(f\"最大值: {a[n - 1]}\")  # 填空题⑤\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "a = list(map(int, input().split()))\n"
            "for i in range(n - 1):  # 填空题①\n"
            "    for j in range(0, n - i):  # 填空题②\n"
            "        if a[j] < a[j + 1]:  # 填空题③\n"
            "            a[j], a[j + 1] = a[j + 1], a[j + 1]  # 填空题④\n"
            "print(\"升序结果:\", \" \".join(map(str, a)))\n"
            "print(f\"最大值: {a[n - 1]}\")  # 填空题⑤\n"
        ),
        "test_cases": [
            {"name": "乱序5元素", "stdin": "5\n9 2 7 1 5\n", "expected": "升序结果: 1 2 5 7 9\n最大值: 9"},
            {"name": "含负数", "stdin": "4\n3 -1 8 0\n", "expected": "升序结果: -1 0 3 8\n最大值: 8"},
        ],
        "expected_student_phenomenon": "空2触发 IndexError；修好空2后空3排成降序，空4覆盖元素导致数值丢失。",
    },
    {
        "id": "P07",
        "title": "统计大写字母、小写字母、数字和其他字符",
        "category": "字符串处理",
        "problem_type": "fill_wrong",
        "style": "dark_double",
        "image_files": ["P07_part1.png", "P07_part2.png"],
        "prompt_text": (
            "程序功能：输入一行字符串，分别统计其中大写字母、小写字母、数字字符和其他字符的个数。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "if 'A' <= ch <= 'Z':",
            "2": "elif 'a' <= ch <= 'z':",
            "3": "elif '0' <= ch <= '9':",
            "4": "digit += 1",
            "5": "        other += 1",
        },
        "student_answers": {
            "1": "if 'A' <= ch <= 'Z':",
            "2": "elif 'A' <= ch <= 'Z':",
            "3": "elif '0' <= ch <= '9':",
            "4": "digit += 1",
            "5": "    other += 1",
        },
        "expected_wrong_slots": [2, 5],
        "wrong_reasons": {
            "2": "大小写判断错误：小写分支误写成 'A' <= ch <= 'Z'，导致小写字母全部归入其他字符。",
            "5": "缩进层级错误：else: 下的 other += 1 缩进与 else 同级（仅 4 空格而非 8 空格），触发 IndentationError。",
        },
        "correct_code": (
            "s = input()\n"
            "upper = 0\n"
            "lower = 0\n"
            "digit = 0\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if 'A' <= ch <= 'Z':  # 填空题①\n"
            "        upper += 1\n"
            "    elif 'a' <= ch <= 'z':  # 填空题②\n"
            "        lower += 1\n"
            "    elif '0' <= ch <= '9':  # 填空题③\n"
            "        digit += 1  # 填空题④\n"
            "    else:\n"
            "        other += 1  # 填空题⑤\n"
            "print(f\"大写字母: {upper}\")\n"
            "print(f\"小写字母: {lower}\")\n"
            "print(f\"数字: {digit}\")\n"
            "print(f\"其他字符: {other}\")\n"
        ),
        "student_code": (
            "s = input()\n"
            "upper = 0\n"
            "lower = 0\n"
            "digit = 0\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if 'A' <= ch <= 'Z':  # 填空题①\n"
            "        upper += 1\n"
            "    elif 'A' <= ch <= 'Z':  # 填空题②\n"
            "        lower += 1\n"
            "    elif '0' <= ch <= '9':  # 填空题③\n"
            "        digit += 1  # 填空题④\n"
            "    else:\n"
            "    other += 1  # 填空题⑤\n"
            "print(f\"大写字母: {upper}\")\n"
            "print(f\"小写字母: {lower}\")\n"
            "print(f\"数字: {digit}\")\n"
            "print(f\"其他字符: {other}\")\n"
        ),
        "test_cases": [
            {"name": "混合字符", "stdin": "AbC12!x\n", "expected": "大写字母: 2\n小写字母: 2\n数字: 2\n其他字符: 1"},
            {"name": "含空格", "stdin": "Hi 2026!\n", "expected": "大写字母: 1\n小写字母: 1\n数字: 4\n其他字符: 2"},
        ],
        "expected_student_phenomenon": "空5少缩进直接报 IndentationError；修好缩进后空2导致小写字母数恒为 0、其他字符数偏多。",
    },
    {
        "id": "P08",
        "title": "判断字符串是否为回文",
        "category": "字符串遍历",
        "problem_type": "fill_blank",
        "style": "light_small_faint",
        "image_files": ["P08_blank_palindrome.png"],
        "prompt_text": (
            "程序功能：输入一个非空字符串，使用双指针遍历判断它是否为回文串。\n"
            "若是回文输出 YES，否则输出 NO。请补全以下 5 处空白。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "right = len(s) - 1",
            "2": "while left < right:",
            "3": "if s[left] != s[right]:",
            "4": "is_pal = False",
            "5": "right -= 1",
        },
        "student_answers": {},
        "expected_wrong_slots": [],
        "wrong_reasons": {},
        "correct_code": (
            "s = input().strip()\n"
            "left = 0\n"
            "right = len(s) - 1  # 填空题①\n"
            "is_pal = True\n"
            "while left < right:  # 填空题②\n"
            "    if s[left] != s[right]:  # 填空题③\n"
            "        is_pal = False  # 填空题④\n"
            "        break\n"
            "    left += 1\n"
            "    right -= 1  # 填空题⑤\n"
            "print(\"YES\" if is_pal else \"NO\")\n"
        ),
        "student_code": (
            "s = input().strip()\n"
            "left = 0\n"
            "________  # 填空题①\n"
            "is_pal = True\n"
            "________  # 填空题②\n"
            "    ________  # 填空题③\n"
            "        ________  # 填空题④\n"
            "        break\n"
            "    left += 1\n"
            "    ________  # 填空题⑤\n"
            "print(\"YES\" if is_pal else \"NO\")\n"
        ),
        "test_cases": [
            {"name": "回文串", "stdin": "abcdcba\n", "expected": "YES"},
            {"name": "非回文串", "stdin": "hello\n", "expected": "NO"},
        ],
        "expected_student_phenomenon": "空白填空题，无学生作答；应识别为未作答状态，生成完整可运行解法并通过沙箱，不写入错题库。",
    },
    {
        "id": "P09",
        "title": "使用递归函数计算阶乘",
        "category": "函数与递归",
        "problem_type": "fill_wrong",
        "style": "dark_single",
        "image_files": ["P09_fill_factorial.png"],
        "prompt_text": (
            "程序功能：输入一个非负整数 n（0 <= n <= 12），使用递归函数 fact(n) 计算并输出 n 的阶乘。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "if n <= 1:",
            "2": "return 1",
            "3": "return n * fact(n - 1)",
            "4": "ans = fact(n)",
            "5": "print(f\"阶乘: {ans}\")",
        },
        "student_answers": {
            "1": "if n == 1:",
            "2": "return 1",
            "3": "return fact(n - 1)",
            "4": "ans = fact(n)",
            "5": "print(f\"阶乘: {ans}\")",
        },
        "expected_wrong_slots": [1, 3],
        "wrong_reasons": {
            "1": "递归终止条件错误：仅判断 n == 1 时，输入 n = 0 会无限递归触发 RecursionError。",
            "3": "递归返回值错误：漏乘 n，写成 return fact(n - 1) 导致所有正整数阶乘都返回 1。",
        },
        "correct_code": (
            "def fact(n):\n"
            "    if n <= 1:  # 填空题①\n"
            "        return 1  # 填空题②\n"
            "    return n * fact(n - 1)  # 填空题③\n"
            "\n"
            "n = int(input())\n"
            "ans = fact(n)  # 填空题④\n"
            "print(f\"阶乘: {ans}\")  # 填空题⑤\n"
        ),
        "student_code": (
            "def fact(n):\n"
            "    if n == 1:  # 填空题①\n"
            "        return 1  # 填空题②\n"
            "    return fact(n - 1)  # 填空题③\n"
            "\n"
            "n = int(input())\n"
            "ans = fact(n)  # 填空题④\n"
            "print(f\"阶乘: {ans}\")  # 填空题⑤\n"
        ),
        "test_cases": [
            {"name": "零阶乘边界", "stdin": "0\n", "expected": "阶乘: 1"},
            {"name": "常规5阶乘", "stdin": "5\n", "expected": "阶乘: 120"},
        ],
        "expected_student_phenomenon": "输入 0 时空1导致 RecursionError；输入 5 时空3返回 1 而非 120。",
    },
    {
        "id": "P10",
        "title": "统计字符串中各字符的出现次数",
        "category": "字典统计",
        "problem_type": "fill_all_correct",
        "style": "light_single",
        "image_files": ["P10_all_correct_dict.png"],
        "prompt_text": (
            "程序功能：输入一行非空字符串，使用字典统计每个字符的出现次数，并按字符首次出现顺序逐行输出。"
        ),
        "slot_count": 5,
        "slot_ids": [1, 2, 3, 4, 5],
        "correct_answers": {
            "1": "counts = {}",
            "2": "if ch in counts:",
            "3": "counts[ch] += 1",
            "4": "counts[ch] = 1",
            "5": "for ch, cnt in counts.items():",
        },
        "student_answers": {
            "1": "counts = {}",
            "2": "if ch in counts:",
            "3": "counts[ch] += 1",
            "4": "counts[ch] = 1",
            "5": "for ch, cnt in counts.items():",
        },
        "expected_wrong_slots": [],
        "wrong_reasons": {},
        "correct_code": (
            "s = input()\n"
            "counts = {}  # 填空题①\n"
            "for ch in s:\n"
            "    if ch in counts:  # 填空题②\n"
            "        counts[ch] += 1  # 填空题③\n"
            "    else:\n"
            "        counts[ch] = 1  # 填空题④\n"
            "for ch, cnt in counts.items():  # 填空题⑤\n"
            "    print(f\"{ch}: {cnt}\")\n"
        ),
        "student_code": (
            "s = input()\n"
            "counts = {}  # 填空题①\n"
            "for ch in s:\n"
            "    if ch in counts:  # 填空题②\n"
            "        counts[ch] += 1  # 填空题③\n"
            "    else:\n"
            "        counts[ch] = 1  # 填空题④\n"
            "for ch, cnt in counts.items():  # 填空题⑤\n"
            "    print(f\"{ch}: {cnt}\")\n"
        ),
        "test_cases": [
            {"name": "非对称串1", "stdin": "banana\n", "expected": "b: 1\na: 3\nn: 2"},
            {"name": "非对称串2", "stdin": "abca\n", "expected": "a: 2\nb: 1\nc: 1"},
        ],
        "expected_student_phenomenon": "全部填写正确，原答沙箱应全部通过，不应出现任何错空误判或错题库写入。",
    },
]


def verify_all() -> None:
    settings = get_settings()
    summary = []
    for p in PROBLEMS:
        cases = tuple(CaseSpec(name=c["name"], stdin=c["stdin"], expected=c["expected"]) for c in p["test_cases"])
        test = PythonTest(cases=cases)
        cor = run_python_sandbox(settings, p["correct_code"], test)
        assert cor.status == "passed", f"{p['id']} 标准答案未通过沙箱: {cor.model_dump()}"

        stu_status = None
        stu_detail = None
        if p["problem_type"] in {"fill_wrong", "fill_all_correct"} and p["student_code"]:
            stu = run_python_sandbox(settings, p["student_code"], test)
            stu_status = stu.status
            stu_detail = stu.detail
            if p["problem_type"] == "fill_wrong":
                assert stu.status != "passed", f"{p['id']} 故意错答居然通过了沙箱！"
            else:
                assert stu.status == "passed", f"{p['id']} 全对题未通过沙箱: {stu.model_dump()}"
        p["verified_baseline"] = {
            "correct_status": cor.status,
            "student_status": stu_status,
            "student_detail": stu_detail,
        }
        summary.append((p["id"], p["problem_type"], cor.status, stu_status))
        print(f"{p['id']} [{p['problem_type']:16s}] correct={cor.status:6s} student={str(stu_status):8s} | {stu_detail or ''}")

    out_path = GT_DIR / "problems.json"
    out_path.write_text(json.dumps(PROBLEMS, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved verified ground truth to {out_path} ({len(PROBLEMS)} problems)")


if __name__ == "__main__":
    verify_all()
