"""构造并本地 WASI 沙箱验证 10 道原创视频填空验收题（5 C + 5 Python，共 50 空 / 20 错空）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.c_sandbox import run_c_sandbox
from app.services.python_sandbox import CaseSpec, PythonTest, run_python_sandbox

BASE_DIR = ROOT / "benchmark_video_fill"
GT_DIR = BASE_DIR / "ground_truth"
GT_DIR.mkdir(parents=True, exist_ok=True)


PROBLEMS = [
    {
        "id": "C01",
        "language": "c",
        "title": "数组遍历与正负数统计",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个整数。\n"
            "统计其中正数个数（>0）、负数个数（<0）以及所有正数之和，0 不计入正数或负数。"
        ),
        "io_rule": "输入两行（n 与 n 个空格分隔整数）；输出三行：正数个数、负数个数、正数之和。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 4],
        "wrong_reasons": {
            "2": "边界错误：a[i] >= 0 把 0 误计入正数，应为 a[i] > 0。",
            "4": "运算符错误：neg_cnt -= 1 导致负数计数递减为负值，应为 neg_cnt += 1。",
        },
        "correct_answers": {
            "1": 'scanf("%d", &a[i]);',
            "2": "if(a[i] > 0)",
            "3": "pos_sum += a[i];",
            "4": "neg_cnt += 1;",
            "5": 'printf("正数之和: %d\\n", pos_sum);',
        },
        "student_answers": {
            "1": 'scanf("%d", &a[i]);',
            "2": "if(a[i] >= 0)",
            "3": "pos_sum += a[i];",
            "4": "neg_cnt -= 1;",
            "5": 'printf("正数之和: %d\\n", pos_sum);',
        },
        "correct_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, a[50];\n"
            "    int pos_cnt = 0, neg_cnt = 0, pos_sum = 0;\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) {\n"
            "        scanf(\"%d\", &a[i]);  // 填空题①\n"
            "    }\n"
            "    for(i = 0; i < n; i++) {\n"
            "        if(a[i] > 0) {  // 填空题②\n"
            "            pos_cnt++;\n"
            "            pos_sum += a[i];  // 填空题③\n"
            "        } else if(a[i] < 0) {\n"
            "            neg_cnt += 1;  // 填空题④\n"
            "        }\n"
            "    }\n"
            "    printf(\"正数个数: %d\\n\", pos_cnt);\n"
            "    printf(\"负数个数: %d\\n\", neg_cnt);\n"
            "    printf(\"正数之和: %d\\n\", pos_sum);  // 填空题⑤\n"
            "    return 0;\n"
            "}\n"
        ),
        "student_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, a[50];\n"
            "    int pos_cnt = 0, neg_cnt = 0, pos_sum = 0;\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) {\n"
            "        scanf(\"%d\", &a[i]);  // 填空题①\n"
            "    }\n"
            "    for(i = 0; i < n; i++) {\n"
            "        if(a[i] >= 0) {  // 填空题②\n"
            "            pos_cnt++;\n"
            "            pos_sum += a[i];  // 填空题③\n"
            "        } else if(a[i] < 0) {\n"
            "            neg_cnt -= 1;  // 填空题④\n"
            "        }\n"
            "    }\n"
            "    printf(\"正数个数: %d\\n\", pos_cnt);\n"
            "    printf(\"负数个数: %d\\n\", neg_cnt);\n"
            "    printf(\"正数之和: %d\\n\", pos_sum);  // 填空题⑤\n"
            "    return 0;\n"
            "}\n"
        ),
        "test_cases": [
            {"name": "含零与正负", "stdin": "5\n4 0 -3 7 -2\n", "expected": "正数个数: 2\n负数个数: 2\n正数之和: 11"},
            {"name": "多零混合", "stdin": "4\n0 -5 0 6\n", "expected": "正数个数: 1\n负数个数: 1\n正数之和: 6"},
        ],
    },
    {
        "id": "C02",
        "language": "c",
        "title": "冒泡排序与相邻元素比较",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个整数。\n"
            "使用冒泡排序将数组按升序排列，输出排序后最小值、最大值和升序序列。"
        ),
        "io_rule": "输入两行；输出三行：最小值、最大值、升序序列。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 3, 4],
        "wrong_reasons": {
            "2": "内层循环边界越界：j < n - i 访问 a[j+1] 越界，应为 j < n - 1 - i。",
            "3": "比较方向写反：a[j] < a[j+1] 排成降序，升序应为 a[j] > a[j+1]。",
            "4": "交换语句写错：a[j+1] = a[j] 丢失临时变量 temp，应为 a[j+1] = temp;。",
        },
        "correct_answers": {
            "1": "for(i = 0; i < n - 1; i++)",
            "2": "for(j = 0; j < n - 1 - i; j++)",
            "3": "if(a[j] > a[j + 1])",
            "4": "a[j + 1] = temp;",
            "5": 'printf("最大值: %d\\n", a[n - 1]);',
        },
        "student_answers": {
            "1": "for(i = 0; i < n - 1; i++)",
            "2": "for(j = 0; j < n - i; j++)",
            "3": "if(a[j] < a[j + 1])",
            "4": "a[j + 1] = a[j];",
            "5": 'printf("最大值: %d\\n", a[n - 1]);',
        },
        "correct_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, j, temp, a[50];\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for(i = 0; i < n - 1; i++) {  // 填空题①\n"
            "        for(j = 0; j < n - 1 - i; j++) {  // 填空题②\n"
            "            if(a[j] > a[j + 1]) {  // 填空题③\n"
            "                temp = a[j];\n"
            "                a[j] = a[j + 1];\n"
            "                a[j + 1] = temp;  // 填空题④\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "    printf(\"最小值: %d\\n\", a[0]);\n"
            "    printf(\"最大值: %d\\n\", a[n - 1]);  // 填空题⑤\n"
            "    for(i = 0; i < n; i++) printf(i ? \" %d\" : \"%d\", a[i]);\n"
            "    printf(\"\\n\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "student_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, j, temp, a[50];\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for(i = 0; i < n - 1; i++) {  // 填空题①\n"
            "        for(j = 0; j < n - i; j++) {  // 填空题②\n"
            "            if(a[j] < a[j + 1]) {  // 填空题③\n"
            "                temp = a[j];\n"
            "                a[j] = a[j + 1];\n"
            "                a[j + 1] = a[j];  // 填空题④\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "    printf(\"最小值: %d\\n\", a[0]);\n"
            "    printf(\"最大值: %d\\n\", a[n - 1]);  // 填空题⑤\n"
            "    for(i = 0; i < n; i++) printf(i ? \" %d\" : \"%d\", a[i]);\n"
            "    printf(\"\\n\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "test_cases": [
            {"name": "乱序5数", "stdin": "5\n8 3 6 1 4\n", "expected": "最小值: 1\n最大值: 8\n1 3 4 6 8"},
            {"name": "含负数", "stdin": "4\n5 -2 9 0\n", "expected": "最小值: -2\n最大值: 9\n-2 0 5 9"},
        ],
    },
    {
        "id": "C03",
        "language": "c",
        "title": "指针遍历与数组求和",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个整数。\n"
            "使用指针 p 从首元素开始遍历整个数组，计算所有元素之和以及偶数元素的个数。"
        ),
        "io_rule": "输入两行；输出两行：总和、偶数个数。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [1, 4],
        "wrong_reasons": {
            "1": "指针初值偏移错误：p = a + 1 跳过首元素并末尾越界，应为 p = a;。",
            "4": "取余条件写反：*p % 2 == 1 统计的是奇数而非偶数，应为 *p % 2 == 0。",
        },
        "correct_answers": {
            "1": "p = a;",
            "2": "for(i = 0; i < n; i++)",
            "3": "sum += *p;",
            "4": "if(*p % 2 == 0)",
            "5": "p++;",
        },
        "student_answers": {
            "1": "p = a + 1;",
            "2": "for(i = 0; i < n; i++)",
            "3": "sum += *p;",
            "4": "if(*p % 2 == 1)",
            "5": "p++;",
        },
        "correct_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, a[50] = {0};\n"
            "    int *p, sum = 0, even_cnt = 0;\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    p = a;  // 填空题①\n"
            "    for(i = 0; i < n; i++) {  // 填空题②\n"
            "        sum += *p;  // 填空题③\n"
            "        if(*p % 2 == 0) {  // 填空题④\n"
            "            even_cnt++;\n"
            "        }\n"
            "        p++;  // 填空题⑤\n"
            "    }\n"
            "    printf(\"总和: %d\\n\", sum);\n"
            "    printf(\"偶数个数: %d\\n\", even_cnt);\n"
            "    return 0;\n"
            "}\n"
        ),
        "student_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, a[50] = {0};\n"
            "    int *p, sum = 0, even_cnt = 0;\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    p = a + 1;  // 填空题①\n"
            "    for(i = 0; i < n; i++) {  // 填空题②\n"
            "        sum += *p;  // 填空题③\n"
            "        if(*p % 2 == 1) {  // 填空题④\n"
            "            even_cnt++;\n"
            "        }\n"
            "        p++;  // 填空题⑤\n"
            "    }\n"
            "    printf(\"总和: %d\\n\", sum);\n"
            "    printf(\"偶数个数: %d\\n\", even_cnt);\n"
            "    return 0;\n"
            "}\n"
        ),
        "test_cases": [
            {"name": "首项非零且奇偶不等", "stdin": "5\n7 2 4 9 6\n", "expected": "总和: 28\n偶数个数: 3"},
            {"name": "常规组", "stdin": "4\n10 3 8 5\n", "expected": "总和: 26\n偶数个数: 2"},
        ],
    },
    {
        "id": "C04",
        "language": "c",
        "title": "数组逆序与双指针移动",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个整数。\n"
            "使用双指针 l 和 r 将数组原地逆序，随后按空格分隔输出逆序结果。"
        ),
        "io_rule": "输入两行；输出一行逆序后的整数序列。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 5],
        "wrong_reasons": {
            "2": "循环条件写反：while(l > r) 初始为假循环不执行，应为 while(l < r)。",
            "5": "右指针移动方向错误：r++ 使右指针向右越界，应为 r--;。",
        },
        "correct_answers": {
            "1": "l = 0; r = n - 1;",
            "2": "while(l < r)",
            "3": "temp = a[l];",
            "4": "a[l] = a[r];",
            "5": "r--;",
        },
        "student_answers": {
            "1": "l = 0; r = n - 1;",
            "2": "while(l > r)",
            "3": "temp = a[l];",
            "4": "a[l] = a[r];",
            "5": "r++;",
        },
        "correct_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, l, r, temp, a[50];\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    l = 0; r = n - 1;  // 填空题①\n"
            "    while(l < r) {  // 填空题②\n"
            "        temp = a[l];  // 填空题③\n"
            "        a[l] = a[r];  // 填空题④\n"
            "        a[r] = temp;\n"
            "        l++;\n"
            "        r--;  // 填空题⑤\n"
            "    }\n"
            "    for(i = 0; i < n; i++) printf(i ? \" %d\" : \"%d\", a[i]);\n"
            "    printf(\"\\n\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "student_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n, i, l, r, temp, a[50];\n"
            "    scanf(\"%d\", &n);\n"
            "    for(i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    l = 0; r = n - 1;  // 填空题①\n"
            "    while(l > r) {  // 填空题②\n"
            "        temp = a[l];  // 填空题③\n"
            "        a[l] = a[r];  // 填空题④\n"
            "        a[r] = temp;\n"
            "        l++;\n"
            "        r++;  // 填空题⑤\n"
            "    }\n"
            "    for(i = 0; i < n; i++) printf(i ? \" %d\" : \"%d\", a[i]);\n"
            "    printf(\"\\n\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "test_cases": [
            {"name": "五元素逆序", "stdin": "5\n1 4 2 9 7\n", "expected": "7 9 2 4 1"},
            {"name": "四元素逆序", "stdin": "4\n10 20 30 40\n", "expected": "40 30 20 10"},
        ],
    },
    {
        "id": "C05",
        "language": "c",
        "title": "字符串遍历与字符分类",
        "prompt_text": (
            "题目要求：输入一个不含空格的字符串（长度不超过 100）。\n"
            "统计其中英文字母个数和数字字符（'0'~'9'）的个数。"
        ),
        "io_rule": "输入一行字符串；输出两行：字母个数、数字个数。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [3],
        "wrong_reasons": {
            "3": "数字边界遗漏等号：s[i] > '0' && s[i] < '9' 会漏计字符 '0' 和 '9'，应为 >= '0' && <= '9'。",
        },
        "correct_answers": {
            "1": "for(i = 0; s[i] != '\\0'; i++)",
            "2": "if((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= 'A' && s[i] <= 'Z'))",
            "3": "else if(s[i] >= '0' && s[i] <= '9')",
            "4": "digit_cnt++;",
            "5": 'printf("数字个数: %d\\n", digit_cnt);',
        },
        "student_answers": {
            "1": "for(i = 0; s[i] != '\\0'; i++)",
            "2": "if((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= 'A' && s[i] <= 'Z'))",
            "3": "else if(s[i] > '0' && s[i] < '9')",
            "4": "digit_cnt++;",
            "5": 'printf("数字个数: %d\\n", digit_cnt);',
        },
        "correct_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    char s[120];\n"
            "    int i, letter_cnt = 0, digit_cnt = 0;\n"
            "    scanf(\"%119s\", s);\n"
            "    for(i = 0; s[i] != '\\0'; i++) {  // 填空题①\n"
            "        if((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= 'A' && s[i] <= 'Z')) {  // 填空题②\n"
            "            letter_cnt++;\n"
            "        } else if(s[i] >= '0' && s[i] <= '9') {  // 填空题③\n"
            "            digit_cnt++;  // 填空题④\n"
            "        }\n"
            "    }\n"
            "    printf(\"字母个数: %d\\n\", letter_cnt);\n"
            "    printf(\"数字个数: %d\\n\", digit_cnt);  // 填空题⑤\n"
            "    return 0;\n"
            "}\n"
        ),
        "student_code": (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    char s[120];\n"
            "    int i, letter_cnt = 0, digit_cnt = 0;\n"
            "    scanf(\"%119s\", s);\n"
            "    for(i = 0; s[i] != '\\0'; i++) {  // 填空题①\n"
            "        if((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= 'A' && s[i] <= 'Z')) {  // 填空题②\n"
            "            letter_cnt++;\n"
            "        } else if(s[i] > '0' && s[i] < '9') {  // 填空题③\n"
            "            digit_cnt++;  // 填空题④\n"
            "        }\n"
            "    }\n"
            "    printf(\"字母个数: %d\\n\", letter_cnt);\n"
            "    printf(\"数字个数: %d\\n\", digit_cnt);  // 填空题⑤\n"
            "    return 0;\n"
            "}\n"
        ),
        "test_cases": [
            {"name": "含0与9边界", "stdin": "Ab09x5!\n", "expected": "字母个数: 3\n数字个数: 3"},
            {"name": "含9与字母", "stdin": "C90k\n", "expected": "字母个数: 2\n数字个数: 2"},
        ],
    },
    {
        "id": "PY01",
        "language": "python",
        "title": "列表遍历与条件统计",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个空格分隔的整数。\n"
            "统计严格大于 50 的元素个数，并计算列表中所有 3 的倍数之和。"
        ),
        "io_rule": "输入两行；输出两行：大于50个数、3的倍数之和。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 4],
        "wrong_reasons": {
            "2": "边界错误：x >= 50 把 50 计入大于 50，应为 x > 50。",
            "4": "取余条件错误：x % 3 == 1 累加的是余 1 的数而非 3 的倍数，应为 x % 3 == 0。",
        },
        "correct_answers": {
            "1": "gt50 = 0",
            "2": "if x > 50:",
            "3": "gt50 += 1",
            "4": "if x % 3 == 0:",
            "5": "mul3_sum += x",
        },
        "student_answers": {
            "1": "gt50 = 0",
            "2": "if x >= 50:",
            "3": "gt50 += 1",
            "4": "if x % 3 == 1:",
            "5": "mul3_sum += x",
        },
        "correct_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "gt50 = 0  # 填空题①\n"
            "mul3_sum = 0\n"
            "for x in nums:\n"
            "    if x > 50:  # 填空题②\n"
            "        gt50 += 1  # 填空题③\n"
            "    if x % 3 == 0:  # 填空题④\n"
            "        mul3_sum += x  # 填空题⑤\n"
            "print(f\"大于50个数: {gt50}\")\n"
            "print(f\"3的倍数之和: {mul3_sum}\")\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "gt50 = 0  # 填空题①\n"
            "mul3_sum = 0\n"
            "for x in nums:\n"
            "    if x >= 50:  # 填空题②\n"
            "        gt50 += 1  # 填空题③\n"
            "    if x % 3 == 1:  # 填空题④\n"
            "        mul3_sum += x  # 填空题⑤\n"
            "print(f\"大于50个数: {gt50}\")\n"
            "print(f\"3的倍数之和: {mul3_sum}\")\n"
        ),
        "test_cases": [
            {"name": "含50与3的倍数", "stdin": "5\n50 60 9 7 12\n", "expected": "大于50个数: 1\n3的倍数之和: 81"},
            {"name": "混合组", "stdin": "4\n50 51 10 6\n", "expected": "大于50个数: 1\n3的倍数之和: 57"},
        ],
    },
    {
        "id": "PY02",
        "language": "python",
        "title": "平均值、浮点除法与边界判断",
        "prompt_text": (
            "题目要求：第一行输入整数 n，第二行输入 n 个空格分隔的整数。\n"
            "计算列表平均值（保留 2 位小数）并统计严格低于平均值的元素个数。"
        ),
        "io_rule": "输入两行；输出两行：平均值（两位小数）、低于平均值个数。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 4],
        "wrong_reasons": {
            "2": "除法运算符错误：total // n 为整除会截断小数，应为 total / n。",
            "4": "边界错误：x <= avg 把等于平均值的元素也计入低于平均值，应为 x < avg。",
        },
        "correct_answers": {
            "1": "total += x",
            "2": "avg = total / n",
            "3": "below = 0",
            "4": "if x < avg:",
            "5": "below += 1",
        },
        "student_answers": {
            "1": "total += x",
            "2": "avg = total // n",
            "3": "below = 0",
            "4": "if x <= avg:",
            "5": "below += 1",
        },
        "correct_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "total = 0\n"
            "for x in nums:\n"
            "    total += x  # 填空题①\n"
            "avg = total / n  # 填空题②\n"
            "below = 0  # 填空题③\n"
            "for x in nums:\n"
            "    if x < avg:  # 填空题④\n"
            "        below += 1  # 填空题⑤\n"
            "print(f\"平均值: {avg:.2f}\")\n"
            "print(f\"低于平均值个数: {below}\")\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "nums = list(map(int, input().split()))\n"
            "total = 0\n"
            "for x in nums:\n"
            "    total += x  # 填空题①\n"
            "avg = total // n  # 填空题②\n"
            "below = 0  # 填空题③\n"
            "for x in nums:\n"
            "    if x <= avg:  # 填空题④\n"
            "        below += 1  # 填空题⑤\n"
            "print(f\"平均值: {avg:.2f}\")\n"
            "print(f\"低于平均值个数: {below}\")\n"
        ),
        "test_cases": [
            {"name": "小数均值", "stdin": "4\n1 2 3 5\n", "expected": "平均值: 2.75\n低于平均值个数: 2"},
            {"name": "含等于均值元素", "stdin": "3\n2 4 6\n", "expected": "平均值: 4.00\n低于平均值个数: 1"},
        ],
    },
    {
        "id": "PY03",
        "language": "python",
        "title": "字符串分类及缩进错误",
        "prompt_text": (
            "题目要求：输入一行字符串，统计其中元音字母（a/e/i/o/u，不区分大小写）、"
            "数字字符（'0'~'9'）和其他字符的个数。"
        ),
        "io_rule": "输入一行字符串；输出三行：元音个数、数字个数、其他字符个数。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [2, 5],
        "wrong_reasons": {
            "2": "数字边界遗漏等号：'0' < ch < '9' 会漏计 '0' 和 '9'，应为 '0' <= ch <= '9'。",
            "5": "缩进层级错误：else: 下方的 other += 1 仅有 4 个空格，与 else 同级导致 IndentationError。",
        },
        "correct_answers": {
            "1": 'if ch.lower() in "aeiou":',
            "2": "elif '0' <= ch <= '9':",
            "3": "digit += 1",
            "4": "else:",
            "5": "        other += 1",
        },
        "student_answers": {
            "1": 'if ch.lower() in "aeiou":',
            "2": "elif '0' < ch < '9':",
            "3": "digit += 1",
            "4": "else:",
            "5": "    other += 1",
        },
        "correct_code": (
            "s = input()\n"
            "vowel = 0\n"
            "digit = 0\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if ch.lower() in \"aeiou\":  # 填空题①\n"
            "        vowel += 1\n"
            "    elif '0' <= ch <= '9':  # 填空题②\n"
            "        digit += 1  # 填空题③\n"
            "    else:  # 填空题④\n"
            "        other += 1  # 填空题⑤\n"
            "print(f\"元音: {vowel}\")\n"
            "print(f\"数字: {digit}\")\n"
            "print(f\"其他: {other}\")\n"
        ),
        "student_code": (
            "s = input()\n"
            "vowel = 0\n"
            "digit = 0\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if ch.lower() in \"aeiou\":  # 填空题①\n"
            "        vowel += 1\n"
            "    elif '0' < ch < '9':  # 填空题②\n"
            "        digit += 1  # 填空题③\n"
            "    else:  # 填空题④\n"
            "    other += 1  # 填空题⑤\n"
            "print(f\"元音: {vowel}\")\n"
            "print(f\"数字: {digit}\")\n"
            "print(f\"其他: {other}\")\n"
        ),
        "test_cases": [
            {"name": "含0与9与元音", "stdin": "Ae09!b\n", "expected": "元音: 2\n数字: 2\n其他: 2"},
            {"name": "常规混合", "stdin": "Hi90?\n", "expected": "元音: 1\n数字: 2\n其他: 2"},
        ],
    },
    {
        "id": "PY04",
        "language": "python",
        "title": "循环终止条件与累加计算",
        "prompt_text": (
            "题目要求：输入正整数 n，使用 for 循环计算 1 到 n（包含 n）之间所有奇数之和与奇数个数。"
        ),
        "io_rule": "输入一个正整数 n；输出两行：奇数之和、奇数个数。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [1, 3, 5],
        "wrong_reasons": {
            "1": "range() 终止边界错误：range(1, n) 不包含 n，n 为奇数时漏计 n。",
            "3": "累加符号错误：odd_sum -= i 误写为减法，应为 odd_sum += i。",
            "5": "输出变量错误：第二行误输出 odd_sum 而非 odd_cnt。",
        },
        "correct_answers": {
            "1": "for i in range(1, n + 1):",
            "2": "if i % 2 == 1:",
            "3": "odd_sum += i",
            "4": "odd_cnt += 1",
            "5": 'print(f"奇数个数: {odd_cnt}")',
        },
        "student_answers": {
            "1": "for i in range(1, n):",
            "2": "if i % 2 == 1:",
            "3": "odd_sum -= i",
            "4": "odd_cnt += 1",
            "5": 'print(f"奇数个数: {odd_sum}")',
        },
        "correct_code": (
            "n = int(input())\n"
            "odd_sum = 0\n"
            "odd_cnt = 0\n"
            "for i in range(1, n + 1):  # 填空题①\n"
            "    if i % 2 == 1:  # 填空题②\n"
            "        odd_sum += i  # 填空题③\n"
            "        odd_cnt += 1  # 填空题④\n"
            "print(f\"奇数之和: {odd_sum}\")\n"
            "print(f\"奇数个数: {odd_cnt}\")  # 填空题⑤\n"
        ),
        "student_code": (
            "n = int(input())\n"
            "odd_sum = 0\n"
            "odd_cnt = 0\n"
            "for i in range(1, n):  # 填空题①\n"
            "    if i % 2 == 1:  # 填空题②\n"
            "        odd_sum -= i  # 填空题③\n"
            "        odd_cnt += 1  # 填空题④\n"
            "print(f\"奇数之和: {odd_sum}\")\n"
            "print(f\"奇数个数: {odd_sum}\")  # 填空题⑤\n"
        ),
        "test_cases": [
            {"name": "奇数边界7", "stdin": "7\n", "expected": "奇数之和: 16\n奇数个数: 4"},
            {"name": "奇数边界5", "stdin": "5\n", "expected": "奇数之和: 9\n奇数个数: 3"},
        ],
    },
    {
        "id": "PY05",
        "language": "python",
        "title": "字典词频统计与更新",
        "prompt_text": (
            "题目要求：输入一行以空格分隔的英文单词，使用字典统计每个单词的出现次数，"
            "并按首次出现顺序逐行输出。"
        ),
        "io_rule": "输入一行空格分隔单词；逐行输出 `单词: 次数`。",
        "slot_ids": [1, 2, 3, 4, 5],
        "expected_wrong_slots": [4],
        "wrong_reasons": {
            "4": "字典更新错误：已存在键时写成 freq[w] = 1 覆盖而非累加，应为 freq[w] += 1。",
        },
        "correct_answers": {
            "1": "freq = {}",
            "2": "for w in words:",
            "3": "if w in freq:",
            "4": "freq[w] += 1",
            "5": "freq[w] = 1",
        },
        "student_answers": {
            "1": "freq = {}",
            "2": "for w in words:",
            "3": "if w in freq:",
            "4": "freq[w] = 1",
            "5": "freq[w] = 1",
        },
        "correct_code": (
            "words = input().split()\n"
            "freq = {}  # 填空题①\n"
            "for w in words:  # 填空题②\n"
            "    if w in freq:  # 填空题③\n"
            "        freq[w] += 1  # 填空题④\n"
            "    else:\n"
            "        freq[w] = 1  # 填空题⑤\n"
            "for k, v in freq.items():\n"
            "    print(f\"{k}: {v}\")\n"
        ),
        "student_code": (
            "words = input().split()\n"
            "freq = {}  # 填空题①\n"
            "for w in words:  # 填空题②\n"
            "    if w in freq:  # 填空题③\n"
            "        freq[w] = 1  # 填空题④\n"
            "    else:\n"
            "        freq[w] = 1  # 填空题⑤\n"
            "for k, v in freq.items():\n"
            "    print(f\"{k}: {v}\")\n"
        ),
        "test_cases": [
            {"name": "重复词频", "stdin": "cat dog cat bird cat\n", "expected": "cat: 3\ndog: 1\nbird: 1"},
            {"name": "双重复", "stdin": "red blue red blue\n", "expected": "red: 2\nblue: 2"},
        ],
    },
]


def verify_all() -> None:
    settings = get_settings()
    total_slots = 0
    total_wrong = 0
    for p in PROBLEMS:
        total_slots += len(p["slot_ids"])
        total_wrong += len(p["expected_wrong_slots"])
        cases = tuple(CaseSpec(name=c["name"], stdin=c["stdin"], expected=c["expected"]) for c in p["test_cases"])
        test = PythonTest(cases=cases)
        if p["language"] == "c":
            cor = run_c_sandbox(settings, p["correct_code"], "c", test)
            stu = run_c_sandbox(settings, p["student_code"], "c", test)
        else:
            cor = run_python_sandbox(settings, p["correct_code"], test)
            stu = run_python_sandbox(settings, p["student_code"], test)
        assert cor.status == "passed", f"{p['id']} 正确源码未通过沙箱: {cor.model_dump()}"
        assert stu.status != "passed", f"{p['id']} 错答源码竟然通过了沙箱!"
        p["verified_baseline"] = {
            "correct_status": cor.status,
            "student_status": stu.status,
            "student_detail": stu.detail,
        }
        print(f"{p['id']} ({p['language']:6s}) wrong={p['expected_wrong_slots']} correct={cor.status} student={stu.status} | {stu.detail}")

    assert total_slots == 50 and total_wrong == 20, f"数量不符: slots={total_slots}, wrong={total_wrong}"
    out_path = GT_DIR / "problems.json"
    out_path.write_text(json.dumps(PROBLEMS, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nVerified all 10 problems (50 slots, 20 wrong slots) -> {out_path}")


if __name__ == "__main__":
    verify_all()
