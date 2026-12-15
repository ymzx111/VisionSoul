"""40道标准C语言填空题（后半部分：题型5-8，共18道：C23-C40）与模拟作答定义。"""
from __future__ import annotations

PROBLEMS_PART2 = [
    # ==================== 5. 字符串与字符处理（5道：C23-C27） ====================
    {
        "id": "C23",
        "category": "字符串与字符处理",
        "title": "统计字符串中大写、小写、数字和其他字符个数",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    char s[100];\n"
            "    int i = 0, up = 0, low = 0, dig = 0, oth = 0;\n"
            "    if (scanf(\"%99s\", s) != 1) return 0;\n"
            "    while (/*[1]*/) {\n"
            "        if (s[i] >= 'A' && s[i] <= 'Z') up++;\n"
            "        else if (/*[2]*/) low++;\n"
            "        else if (s[i] >= '0' && s[i] <= '9') /*[3]*/;\n"
            "        else oth++;\n"
            "        /*[4]*/\n"
            "    }\n"
            "    printf(\"%d %d %d %d\\n\", up, /*[5]*/, dig, oth);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "s[i] != '\\0'", "2": "s[i] >= 'a' && s[i] <= 'z'", "3": "dig++", "4": "i++;", "5": "low"},
        "cases": [
            {"label": "混合字符", "stdin": "Aa12!#\n", "expected": "1 1 2 2"},
            {"label": "大小写不对称", "stdin": "Abb9\n", "expected": "1 2 1 0"},
            {"label": "纯数字", "stdin": "0123\n", "expected": "0 0 4 0"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "up"},
                "error_types": ["printf格式符错误"],
                "reasons": {"5": "第二项应输出小写字母计数low，误写成了up"},
                "minimal_fix": {"5": "up -> low"},
                "exposing_case": "大小写不对称",
            },
            {
                "group": "B", "wrong_slots": [4, 5],
                "overrides": {"4": "i++", "5": "up"},
                "error_types": ["编译错误与逻辑错误同时存在", "printf格式符错误"],
                "reasons": {"4": "语句末尾漏写分号;", "5": "输出小写字母数时误输出了up"},
                "minimal_fix": {"4": "i++ -> i++;", "5": "up -> low"},
                "exposing_case": "大小写不对称",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 3],
                "overrides": {"1": "s[i] != '0'", "2": "s[i] > 'a' && s[i] < 'z'", "3": "oth++"},
                "error_types": ["字符串结束条件错误", "大于等于与大于混淆", "累加、累减错误"],
                "reasons": {"1": "字符串结束符是'\\0'而非字符'0'", "2": "应包含边界字符'a'和'z'", "3": "数字分支应dig++"},
                "minimal_fix": {"1": "s[i] != '0' -> s[i] != '\\0'", "2": "s[i] > 'a' && s[i] < 'z' -> s[i] >= 'a' && s[i] <= 'z'", "3": "oth++ -> dig++"},
                "exposing_case": "纯数字",
            },
        ],
    },
    {
        "id": "C24",
        "category": "字符串与字符处理",
        "title": "小写字母转大写字母",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    char s[100];\n"
            "    int i;\n"
            "    if (scanf(\"%99s\", s) != 1) return 0;\n"
            "    for (i = 0; /*[1]*/; /*[2]*/) {\n"
            "        if (/*[3]*/ && /*[4]*/) {\n"
            "            s[i] = /*[5]*/;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%s\\n\", s);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "s[i] != '\\0'", "2": "i++", "3": "s[i] >= 'a'", "4": "s[i] <= 'z'", "5": "s[i] - 'a' + 'A'"},
        "cases": [
            {"label": "混合大小写", "stdin": "aBz12\n", "expected": "ABZ12"},
            {"label": "全小写", "stdin": "hello\n", "expected": "HELLO"},
            {"label": "无小写", "stdin": "C99!\n", "expected": "C99!"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "s[i] + 32"},
                "error_types": ["累加、累减错误"],
                "reasons": {"5": "小写转大写ASCII码应减32(或-'a'+'A')，加32方向反了"},
                "minimal_fix": {"5": "s[i] + 32 -> s[i] - 'a' + 'A'"},
                "exposing_case": "全小写",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "s[i] > 'a'", "4": "s[i] < 'z'"},
                "error_types": ["大于等于与大于混淆", "大于等于与大于混淆"],
                "reasons": {"3": "漏掉了边界字符'a'", "4": "漏掉了边界字符'z'"},
                "minimal_fix": {"3": "s[i] > 'a' -> s[i] >= 'a'", "4": "s[i] < 'z' -> s[i] <= 'z'"},
                "exposing_case": "混合大小写",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "s[i] == '\\0'", "3": "s[i] >= 'A'", "5": "s[i] + 32"},
                "error_types": ["字符串结束条件错误", "大于、小于方向写反", "累加、累减错误"],
                "reasons": {"1": "循环条件应为s[i]!='\\0'", "3": "应判断小写'a'", "5": "转大写应减32"},
                "minimal_fix": {"1": "s[i] == '\\0' -> s[i] != '\\0'", "3": "s[i] >= 'A' -> s[i] >= 'a'", "5": "s[i] + 32 -> s[i] - 'a' + 'A'"},
                "exposing_case": "混合大小写",
            },
        ],
    },
    {
        "id": "C25",
        "category": "字符串与字符处理",
        "title": "判断字符串是否为回文",
        "template": (
            "#include <stdio.h>\n"
            "#include <string.h>\n"
            "int main(void) {\n"
            "    char s[100];\n"
            "    int i, n, ok = /*[1]*/;\n"
            "    if (scanf(\"%99s\", s) != 1) return 0;\n"
            "    n = (int)strlen(s);\n"
            "    for (i = 0; /*[2]*/; i++) {\n"
            "        if (/*[3]*/) {\n"
            "            ok = /*[4]*/;\n"
            "            break;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%s\\n\", /*[5]*/ ? \"YES\" : \"NO\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "1", "2": "i < n / 2", "3": "s[i] != s[n - 1 - i]", "4": "0", "5": "ok"},
        "cases": [
            {"label": "回文串", "stdin": "abccba\n", "expected": "YES"},
            {"label": "非回文串", "stdin": "abca\n", "expected": "NO"},
            {"label": "单字符", "stdin": "x\n", "expected": "YES"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "s[i] == s[n - 1 - i]"},
                "error_types": ["大于、小于方向写反"],
                "reasons": {"3": "首尾不相等(!=)时才判定为非回文"},
                "minimal_fix": {"3": "s[i] == s[n - 1 - i] -> s[i] != s[n - 1 - i]"},
                "exposing_case": "回文串",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "0", "3": "s[i] != s[n - i]"},
                "error_types": ["变量初始化错误", "数组下标错误"],
                "reasons": {"1": "ok默认应为1（假设是回文）", "3": "对称下标是n-1-i，n-i会越界取到'\\0'"},
                "minimal_fix": {"1": "0 -> 1", "3": "s[i] != s[n - i] -> s[i] != s[n - 1 - i]"},
                "exposing_case": "回文串",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "0", "3": "s[i] == s[n - 1 - i]", "4": "1"},
                "error_types": ["变量初始化错误", "大于、小于方向写反", "多空逻辑耦合或错误相互抵消"],
                "reasons": {"1": "初值应为1", "3": "发现不等才判非回文", "4": "应置ok=0"},
                "minimal_fix": {"1": "0 -> 1", "3": "s[i] == s[n - 1 - i] -> s[i] != s[n - 1 - i]", "4": "1 -> 0"},
                "exposing_case": "非回文串",
            },
        ],
    },
    {
        "id": "C26",
        "category": "字符串与字符处理",
        "title": "手动实现字符串拼接",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    char a[200], b[100];\n"
            "    int i = 0, j = 0;\n"
            "    if (scanf(\"%99s %99s\", a, b) != 2) return 0;\n"
            "    while (/*[1]*/) i++;\n"
            "    while (/*[2]*/) {\n"
            "        /*[3]*/ = b[j];\n"
            "        i++;\n"
            "        /*[4]*/;\n"
            "    }\n"
            "    a[i] = /*[5]*/;\n"
            "    printf(\"%s\\n\", a);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a[i] != '\\0'", "2": "b[j] != '\\0'", "3": "a[i]", "4": "j++", "5": "'\\0'"},
        "cases": [
            {"label": "两单词拼接", "stdin": "hello world\n", "expected": "helloworld"},
            {"label": "短拼长", "stdin": "a bcde\n", "expected": "abcde"},
            {"label": "数字字母", "stdin": "C 99\n", "expected": "C99"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "'0'"},
                "error_types": ["字符串结束条件错误"],
                "reasons": {"5": "字符串结束符是'\\0'而非字符'0'，会导致末尾多出0或越界"},
                "minimal_fix": {"5": "'0' -> '\\0'"},
                "exposing_case": "两单词拼接",
            },
            {
                "group": "B", "wrong_slots": [3, 5],
                "overrides": {"3": "a[j]", "5": "' '"},
                "error_types": ["数组下标错误", "字符串结束条件错误"],
                "reasons": {"3": "应写入a[i]而非覆盖开头a[j]", "5": "末尾必须补结束符'\\0'"},
                "minimal_fix": {"3": "a[j] -> a[i]", "5": "' ' -> '\\0'"},
                "exposing_case": "两单词拼接",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "a[i] == '\\0'", "3": "a[j]", "5": "'0'"},
                "error_types": ["字符串结束条件错误", "数组下标错误", "字符串结束条件错误"],
                "reasons": {"1": "找a末尾应判断a[i]!='\\0'", "3": "应写入a[i]", "5": "结束符应为'\\0'"},
                "minimal_fix": {"1": "a[i] == '\\0' -> a[i] != '\\0'", "3": "a[j] -> a[i]", "5": "'0' -> '\\0'"},
                "exposing_case": "两单词拼接",
            },
        ],
    },
    {
        "id": "C27",
        "category": "字符串与字符处理",
        "title": "统计字符串中元音字母个数",
        "template": (
            "#include <stdio.h>\n"
            "int is_vowel(char c) {\n"
            "    if (c >= 'A' && c <= 'Z') c = c - 'A' + /*[1]*/;\n"
            "    return c == 'a' || c == 'e' || c == 'i' || c == 'o' || /*[2]*/;\n"
            "}\n"
            "int main(void) {\n"
            "    char s[100];\n"
            "    int i, cnt = /*[3]*/;\n"
            "    if (scanf(\"%99s\", s) != 1) return 0;\n"
            "    for (i = 0; s[i] != '\\0'; i++) {\n"
            "        if (/*[4]*/) /*[5]*/;\n"
            "    }\n"
            "    printf(\"%d\\n\", cnt);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "'a'", "2": "c == 'u'", "3": "0", "4": "is_vowel(s[i])", "5": "cnt++"},
        "cases": [
            {"label": "大小写元音", "stdin": "AEiouXYZ\n", "expected": "5"},
            {"label": "无元音", "stdin": "bcdfg\n", "expected": "0"},
            {"label": "含u与U", "stdin": "umbrellaU\n", "expected": "4"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "c = 'u'"},
                "error_types": ["赋值符号与相等判断混淆"],
                "reasons": {"2": "c='u'是赋值表达式恒为真，导致所有字符都被当成元音"},
                "minimal_fix": {"2": "c = 'u' -> c == 'u'"},
                "exposing_case": "无元音",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "'A'", "3": "1"},
                "error_types": ["变量初始化错误", "变量初始化错误"],
                "reasons": {"1": "大写转小写应加'a'而非'A'", "3": "cnt初值应为0"},
                "minimal_fix": {"1": "'A' -> 'a'", "3": "1 -> 0"},
                "exposing_case": "大小写元音",
            },
            {
                "group": "C", "wrong_slots": [2, 4, 5],
                "overrides": {"2": "c == 'y'", "4": "!is_vowel(s[i])", "5": "cnt--"},
                "error_types": ["大于、小于方向写反", "大于、小于方向写反", "累加、累减错误"],
                "reasons": {"2": "第五个元音是'u'不是'y'", "4": "是元音时才计数，不应取反", "5": "计数应自增cnt++"},
                "minimal_fix": {"2": "c == 'y' -> c == 'u'", "4": "!is_vowel(s[i]) -> is_vowel(s[i])", "5": "cnt-- -> cnt++"},
                "exposing_case": "大小写元音",
            },
        ],
    },
    # ==================== 6. 排序与查找（5道：C28-C32） ====================
    {
        "id": "C28",
        "category": "排序与查找",
        "title": "冒泡排序（升序）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, j, t;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = 0; /*[1]*/; i++) {\n"
            "        for (j = 0; /*[2]*/; j++) {\n"
            "            if (/*[3]*/) {\n"
            "                t = a[j]; a[j] = /*[4]*/; a[j + 1] = t;\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "    for (i = 0; i < n; i++) printf(\"%d%c\", a[i], /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "i < n - 1", "2": "j < n - 1 - i", "3": "a[j] > a[j + 1]", "4": "a[j + 1]", "5": "i == n - 1 ? '\\n' : ' '"},
        "cases": [
            {"label": "乱序5数", "stdin": "5\n4 1 5 2 3\n", "expected": "1 2 3 4 5"},
            {"label": "逆序含负", "stdin": "4\n3 0 -2 -5\n", "expected": "-5 -2 0 3"},
            {"label": "已有序", "stdin": "3\n1 2 3\n", "expected": "1 2 3"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "a[j] < a[j + 1]"},
                "error_types": ["大于、小于方向写反"],
                "reasons": {"3": "升序冒泡应在前大于后(>)时交换，写成<会变成降序"},
                "minimal_fix": {"3": "a[j] < a[j + 1] -> a[j] > a[j + 1]"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "B", "wrong_slots": [2, 3],
                "overrides": {"2": "j < n - i", "3": "a[j] < a[j + 1]"},
                "error_types": ["循环边界错误", "大于、小于方向写反"],
                "reasons": {"2": "内层访问a[j+1]，上限应为n-1-i", "3": "升序比较方向应为>"},
                "minimal_fix": {"2": "j < n - i -> j < n - 1 - i", "3": "a[j] < a[j + 1] -> a[j] > a[j + 1]"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "i < 1", "3": "a[j] < a[j + 1]", "4": "a[j]"},
                "error_types": ["循环边界错误", "大于、小于方向写反", "数组下标错误"],
                "reasons": {"1": "外层循环只跑1轮无法完成冒泡排序", "3": "升序应为>", "4": "交换应把a[j+1]赋给a[j]"},
                "minimal_fix": {"1": "i < 1 -> i < n - 1", "3": "a[j] < a[j + 1] -> a[j] > a[j + 1]", "4": "a[j] -> a[j + 1]"},
                "exposing_case": "乱序5数",
            },
        ],
    },
    {
        "id": "C29",
        "category": "排序与查找",
        "title": "选择排序（升序）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, j, min_i, t;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = 0; i < n - 1; i++) {\n"
            "        min_i = /*[1]*/;\n"
            "        for (j = /*[2]*/; j < n; j++) {\n"
            "            if (/*[3]*/) min_i = /*[4]*/;\n"
            "        }\n"
            "        t = a[i]; a[i] = a[min_i]; a[min_i] = /*[5]*/;\n"
            "    }\n"
            "    for (i = 0; i < n; i++) printf(\"%d%c\", a[i], i == n - 1 ? '\\n' : ' ');\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "i", "2": "i + 1", "3": "a[j] < a[min_i]", "4": "j", "5": "t"},
        "cases": [
            {"label": "乱序5数", "stdin": "5\n9 2 7 1 5\n", "expected": "1 2 5 7 9"},
            {"label": "含重复", "stdin": "4\n3 1 3 1\n", "expected": "1 1 3 3"},
            {"label": "两元素", "stdin": "2\n8 2\n", "expected": "2 8"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "a[j] > a[min_i]"},
                "error_types": ["最大值、最小值判断错误"],
                "reasons": {"3": "升序选择排序应找最小值(<)，写成>变成降序"},
                "minimal_fix": {"3": "a[j] > a[min_i] -> a[j] < a[min_i]"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "B", "wrong_slots": [1, 4],
                "overrides": {"1": "0", "4": "i"},
                "error_types": ["变量初始化错误", "数组下标错误"],
                "reasons": {"1": "每轮应假设当前位置i为最小下标", "4": "找到更小元素应更新min_i=j"},
                "minimal_fix": {"1": "0 -> i", "4": "i -> j"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "0", "3": "a[j] > a[min_i]", "5": "a[i]"},
                "error_types": ["变量初始化错误", "最大值、最小值判断错误", "多空逻辑耦合或错误相互抵消"],
                "reasons": {"1": "min_i初值应为i", "3": "应找最小值<", "5": "交换应赋回暂存值t"},
                "minimal_fix": {"1": "0 -> i", "3": "a[j] > a[min_i] -> a[j] < a[min_i]", "5": "a[i] -> t"},
                "exposing_case": "乱序5数",
            },
        ],
    },
    {
        "id": "C30",
        "category": "排序与查找",
        "title": "二分查找目标值下标",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], key, l = 0, r, mid, pos = -1;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (int i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    scanf(\"%d\", &key);\n"
            "    r = /*[1]*/;\n"
            "    while (/*[2]*/) {\n"
            "        mid = l + (r - l) / 2;\n"
            "        if (a[mid] == key) { pos = mid; break; }\n"
            "        else if (/*[3]*/) l = /*[4]*/;\n"
            "        else r = /*[5]*/;\n"
            "    }\n"
            "    printf(\"%d\\n\", pos);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "n - 1", "2": "l <= r", "3": "a[mid] < key", "4": "mid + 1", "5": "mid - 1"},
        "cases": [
            {"label": "命中末尾", "stdin": "5\n1 3 5 7 9\n9\n", "expected": "4"},
            {"label": "命中首元素", "stdin": "5\n1 3 5 7 9\n1\n", "expected": "0"},
            {"label": "未找到", "stdin": "4\n2 4 6 8\n5\n", "expected": "-1"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "l < r"},
                "error_types": ["大于等于与大于混淆"],
                "reasons": {"2": "闭区间二分条件应为l<=r，写成l<r会漏掉l==r时的目标值"},
                "minimal_fix": {"2": "l < r -> l <= r"},
                "exposing_case": "命中末尾",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "a[mid] > key", "4": "mid"},
                "error_types": ["大于、小于方向写反", "无输出、非零退出及运行资源上限相关情况"],
                "reasons": {"3": "a[mid]<key时才向右半区收缩", "4": "l=mid在区间剩2元素时可能死循环，应为mid+1"},
                "minimal_fix": {"3": "a[mid] > key -> a[mid] < key", "4": "mid -> mid + 1"},
                "exposing_case": "命中末尾",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "n", "2": "l < r", "5": "mid + 1"},
                "error_types": ["数组下标错误", "大于等于与大于混淆", "自增、自减方向错误"],
                "reasons": {"1": "闭区间右边界应为n-1", "2": "循环条件应为l<=r", "5": "向左收缩应为mid-1"},
                "minimal_fix": {"1": "n -> n - 1", "2": "l < r -> l <= r", "5": "mid + 1 -> mid - 1"},
                "exposing_case": "命中首元素",
            },
        ],
    },
    {
        "id": "C31",
        "category": "排序与查找",
        "title": "顺序查找目标值首次出现位置",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], key, i, pos = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    scanf(\"%d\", &key);\n"
            "    for (i = 0; /*[2]*/; i++) {\n"
            "        if (/*[3]*/) {\n"
            "            pos = /*[4]*/;\n"
            "            /*[5]*/;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%d\\n\", pos);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "-1", "2": "i < n", "3": "a[i] == key", "4": "i", "5": "break"},
        "cases": [
            {"label": "重复目标取首次", "stdin": "5\n4 7 2 7 9\n7\n", "expected": "1"},
            {"label": "未找到", "stdin": "4\n1 2 3 4\n9\n", "expected": "-1"},
            {"label": "首元素命中", "stdin": "3\n5 6 7\n5\n", "expected": "0"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "continue"},
                "error_types": ["循环边界错误"],
                "reasons": {"5": "找到首次出现后应break跳出，continue会覆盖成最后一次出现位置"},
                "minimal_fix": {"5": "continue -> break"},
                "exposing_case": "重复目标取首次",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "0", "3": "a[i] = key"},
                "error_types": ["变量初始化错误", "赋值符号与相等判断混淆"],
                "reasons": {"1": "未找到应返回-1，初值0会与首元素下标混淆", "3": "相等判断写成赋值=会恒真"},
                "minimal_fix": {"1": "0 -> -1", "3": "a[i] = key -> a[i] == key"},
                "exposing_case": "未找到",
            },
            {
                "group": "C", "wrong_slots": [1, 4, 5],
                "overrides": {"1": "0", "4": "a[i]", "5": "continue"},
                "error_types": ["变量初始化错误", "数组下标错误", "循环边界错误"],
                "reasons": {"1": "初值应为-1", "4": "应记录下标i而非元素值a[i]", "5": "找到首次应break"},
                "minimal_fix": {"1": "0 -> -1", "4": "a[i] -> i", "5": "continue -> break"},
                "exposing_case": "重复目标取首次",
            },
        ],
    },
    {
        "id": "C32",
        "category": "排序与查找",
        "title": "插入排序（升序）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, j, key;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = 1; i < n; i++) {\n"
            "        key = /*[1]*/;\n"
            "        j = /*[2]*/;\n"
            "        while (j >= 0 && /*[3]*/) {\n"
            "            a[j + 1] = a[j];\n"
            "            /*[4]*/;\n"
            "        }\n"
            "        /*[5]*/ = key;\n"
            "    }\n"
            "    for (i = 0; i < n; i++) printf(\"%d%c\", a[i], i == n - 1 ? '\\n' : ' ');\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a[i]", "2": "i - 1", "3": "a[j] > key", "4": "j--", "5": "a[j + 1]"},
        "cases": [
            {"label": "乱序5数", "stdin": "5\n5 2 4 1 3\n", "expected": "1 2 3 4 5"},
            {"label": "逆序3数", "stdin": "3\n9 5 1\n", "expected": "1 5 9"},
            {"label": "已有序", "stdin": "3\n2 4 6\n", "expected": "2 4 6"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "a[j]"},
                "error_types": ["数组下标错误"],
                "reasons": {"5": "循环结束时j已多减1，插入位置应为a[j+1]"},
                "minimal_fix": {"5": "a[j] -> a[j + 1]"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "B", "wrong_slots": [2, 3],
                "overrides": {"2": "i", "3": "a[j] < key"},
                "error_types": ["数组下标错误", "大于、小于方向写反"],
                "reasons": {"2": "应从前一个元素i-1开始比较", "3": "升序插入应将大于key的元素后移"},
                "minimal_fix": {"2": "i -> i - 1", "3": "a[j] < key -> a[j] > key"},
                "exposing_case": "乱序5数",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "a[i - 1]", "3": "a[j] < key", "5": "a[j]"},
                "error_types": ["数组下标错误", "大于、小于方向写反", "数组下标错误"],
                "reasons": {"1": "待插入元素是a[i]", "3": "升序应为a[j]>key", "5": "插入位置是a[j+1]"},
                "minimal_fix": {"1": "a[i - 1] -> a[i]", "3": "a[j] < key -> a[j] > key", "5": "a[j] -> a[j + 1]"},
                "exposing_case": "乱序5数",
            },
        ],
    },
    # ==================== 7. 数学计算与统计（4道：C33-C36） ====================
    {
        "id": "C33",
        "category": "数学计算与统计",
        "title": "求N个整数的平均值（保留2位小数）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, x, sum = /*[1]*/;\n"
            "    double avg;\n"
            "    if (scanf(\"%d\", &n) != 1 || n <= 0) return 0;\n"
            "    for (int i = 0; /*[2]*/; i++) {\n"
            "        scanf(\"%d\", /*[3]*/);\n"
            "        sum += x;\n"
            "    }\n"
            "    avg = /*[4]*/;\n"
            "    printf(/*[5]*/, avg);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "i < n", "3": "&x", "4": "(double)sum / n", "5": "\"%.2f\\n\""},
        "cases": [
            {"label": "非整除平均", "stdin": "3\n1 2 4\n", "expected": "2.33"},
            {"label": "含负数", "stdin": "4\n-1 2 3 5\n", "expected": "2.25"},
            {"label": "整除", "stdin": "2\n4 6\n", "expected": "5.00"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "sum / n"},
                "error_types": ["整数除法与浮点除法错误"],
                "reasons": {"4": "sum和n都是int，sum/n会进行整数除法截断小数部分"},
                "minimal_fix": {"4": "sum / n -> (double)sum / n"},
                "exposing_case": "非整除平均",
            },
            {
                "group": "B", "wrong_slots": [4, 5],
                "overrides": {"4": "sum / n", "5": "\"%d\\n\""},
                "error_types": ["整数除法与浮点除法错误", "printf格式符错误"],
                "reasons": {"4": "整数除法丢失小数", "5": "double变量应用%.2f而非%d输出"},
                "minimal_fix": {"4": "sum / n -> (double)sum / n", "5": "\"%d\\n\" -> \"%.2f\\n\""},
                "exposing_case": "非整除平均",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "1", "3": "x", "4": "sum / n"},
                "error_types": ["变量初始化错误", "scanf地址符错误", "整数除法与浮点除法错误"],
                "reasons": {"1": "sum初值应为0", "3": "scanf需要传入&x", "4": "需转为浮点除法(double)sum/n"},
                "minimal_fix": {"1": "1 -> 0", "3": "x -> &x", "4": "sum / n -> (double)sum / n"},
                "exposing_case": "非整除平均",
            },
        ],
    },
    {
        "id": "C34",
        "category": "数学计算与统计",
        "title": "求交错调和级数前N项和",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, sign = /*[1]*/;\n"
            "    double sum = 0.0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (int i = 1; /*[2]*/; i++) {\n"
            "        sum += /*[3]*/;\n"
            "        sign = /*[4]*/;\n"
            "    }\n"
            "    printf(\"%.3f\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "1", "2": "i <= n", "3": "(double)sign / i", "4": "-sign", "5": "sum"},
        "cases": [
            {"label": "N=3", "stdin": "3\n", "expected": "0.833"},
            {"label": "N=4", "stdin": "4\n", "expected": "0.583"},
            {"label": "N=1", "stdin": "1\n", "expected": "1.000"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "sign / i"},
                "error_types": ["整数除法与浮点除法错误"],
                "reasons": {"3": "sign和i都是int，i>=2时sign/i整除为0"},
                "minimal_fix": {"3": "sign / i -> (double)sign / i"},
                "exposing_case": "N=3",
            },
            {
                "group": "B", "wrong_slots": [2, 4],
                "overrides": {"2": "i < n", "4": "sign"},
                "error_types": ["大于等于与大于混淆", "累加、累减错误"],
                "reasons": {"2": "前N项应包含i==n", "4": "符号未翻转，应为-sign"},
                "minimal_fix": {"2": "i < n -> i <= n", "4": "sign -> -sign"},
                "exposing_case": "N=3",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "-1", "3": "sign / i", "4": "sign + 1"},
                "error_types": ["变量初始化错误", "整数除法与浮点除法错误", "累加、累减错误"],
                "reasons": {"1": "首项为正，sign初值应为1", "3": "整数除法截断为0", "4": "符号交替应为-sign"},
                "minimal_fix": {"1": "-1 -> 1", "3": "sign / i -> (double)sign / i", "4": "sign + 1 -> -sign"},
                "exposing_case": "N=3",
            },
        ],
    },
    {
        "id": "C35",
        "category": "数学计算与统计",
        "title": "求水仙花数判定（三位数）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a, b, c;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    a = /*[1]*/;\n"
            "    b = /*[2]*/;\n"
            "    c = /*[3]*/;\n"
            "    if (/*[4]*/) printf(\"YES\\n\");\n"
            "    else /*[5]*/;\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "n / 100", "2": "n / 10 % 10", "3": "n % 10", "4": "a * a * a + b * b * b + c * c * c == n", "5": "printf(\"NO\\n\")"},
        "cases": [
            {"label": "水仙花数153", "stdin": "153\n", "expected": "YES"},
            {"label": "非水仙花数123", "stdin": "123\n", "expected": "NO"},
            {"label": "水仙花数370", "stdin": "370\n", "expected": "YES"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "n % 100"},
                "error_types": ["整数除法与浮点除法错误"],
                "reasons": {"2": "n%100得到的是后两位数，十位应为n/10%10"},
                "minimal_fix": {"2": "n % 100 -> n / 10 % 10"},
                "exposing_case": "水仙花数153",
            },
            {
                "group": "B", "wrong_slots": [1, 4],
                "overrides": {"1": "n % 100", "4": "a * a + b * b + c * c == n"},
                "error_types": ["整数除法与浮点除法错误", "累加、累减错误"],
                "reasons": {"1": "百位应为n/100", "4": "水仙花数是各位立方和而非平方和"},
                "minimal_fix": {"1": "n % 100 -> n / 100", "4": "a * a + b * b + c * c == n -> a * a * a + b * b * b + c * c * c == n"},
                "exposing_case": "水仙花数153",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 4],
                "overrides": {"2": "n / 10", "3": "n / 10", "4": "a * a * a + b * b * b + c * c * c = n"},
                "error_types": ["整数除法与浮点除法错误", "整数除法与浮点除法错误", "赋值符号与相等判断混淆"],
                "reasons": {"2": "十位应为n/10%10", "3": "个位应为n%10", "4": "相等判断不能写成单等号="},
                "minimal_fix": {"2": "n / 10 -> n / 10 % 10", "3": "n / 10 -> n % 10", "4": "a * a * a + b * b * b + c * c * c = n -> a * a * a + b * b * b + c * c * c == n"},
                "exposing_case": "水仙花数153",
            },
        ],
    },
    {
        "id": "C36",
        "category": "数学计算与统计",
        "title": "求两个正整数的最小公倍数",
        "template": (
            "#include <stdio.h>\n"
            "int gcd(int a, int b) {\n"
            "    while (/*[1]*/) {\n"
            "        int r = /*[2]*/;\n"
            "        a = b;\n"
            "        b = /*[3]*/;\n"
            "    }\n"
            "    return /*[4]*/;\n"
            "}\n"
            "int main(void) {\n"
            "    int a, b;\n"
            "    if (scanf(\"%d %d\", &a, &b) != 2) return 0;\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "b != 0", "2": "a % b", "3": "r", "4": "a", "5": "a / gcd(a, b) * b"},
        "cases": [
            {"label": "12与18", "stdin": "12 18\n", "expected": "36"},
            {"label": "互质5与7", "stdin": "5 7\n", "expected": "35"},
            {"label": "倍数关系4与16", "stdin": "4 16\n", "expected": "16"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "a * b"},
                "error_types": ["函数参数及返回值错误"],
                "reasons": {"5": "最小公倍数需要除以最大公约数，直接a*b在非互质时偏大"},
                "minimal_fix": {"5": "a * b -> a / gcd(a, b) * b"},
                "exposing_case": "12与18",
            },
            {
                "group": "B", "wrong_slots": [2, 4],
                "overrides": {"2": "a / b", "4": "b"},
                "error_types": ["整数除法与浮点除法错误", "函数参数及返回值错误"],
                "reasons": {"2": "辗转相除应取余a%b", "4": "循环结束b==0，应返回a"},
                "minimal_fix": {"2": "a / b -> a % b", "4": "b -> a"},
                "exposing_case": "12与18",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "b == 0", "3": "a", "5": "gcd(a, b)"},
                "error_types": ["循环边界错误", "多空逻辑耦合或错误相互抵消", "函数参数及返回值错误"],
                "reasons": {"1": "b!=0时继续辗转相除", "3": "b应更新为余数r", "5": "应输出最小公倍数而非最大公约数"},
                "minimal_fix": {"1": "b == 0 -> b != 0", "3": "a -> r", "5": "gcd(a, b) -> a / gcd(a, b) * b"},
                "exposing_case": "12与18",
            },
        ],
    },
    # ==================== 8. 综合编程题（4道：C37-C40） ====================
    {
        "id": "C37",
        "category": "综合编程题",
        "title": "统计大于10的元素个数、总和、最大值与长度奇偶",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, cnt = 0, sum = 0, maxv;\n"
            "    if (scanf(\"%d\", &n) != 1 || n <= 0) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    maxv = a[0];\n"
            "    for (i = 0; i < n; i++) {\n"
            "        if (/*[1]*/) cnt++;\n"
            "        sum += a[i];\n"
            "        if (/*[2]*/) maxv = a[i];\n"
            "    }\n"
            "    printf(\"%d %d %d\\n\", cnt, sum, /*[3]*/);\n"
            "    if (/*[4]*/) printf(\"EVEN\\n\");\n"
            "    else /*[5]*/;\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a[i] > 10", "2": "a[i] > maxv", "3": "maxv", "4": "n % 2 == 0", "5": "printf(\"ODD\\n\")"},
        "cases": [
            {"label": "奇数长度含边界10", "stdin": "5\n12 10 25 3 18\n", "expected": "3 68 25\nODD"},
            {"label": "偶数长度全小于10", "stdin": "4\n2 8 5 1\n", "expected": "0 16 8\nEVEN"},
            {"label": "首最大末最小", "stdin": "3\n30 11 5\n", "expected": "2 46 30\nODD"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [1],
                "overrides": {"1": "a[i] >= 10"},
                "error_types": ["大于等于与大于混淆"],
                "reasons": {"1": "题意是严格大于10，写成>=10会把10计入"},
                "minimal_fix": {"1": "a[i] >= 10 -> a[i] > 10"},
                "exposing_case": "奇数长度含边界10",
            },
            {
                "group": "B", "wrong_slots": [2, 4],
                "overrides": {"2": "a[i] < maxv", "4": "n % 2 = 0"},
                "error_types": ["最大值、最小值判断错误", "赋值符号与相等判断混淆"],
                "reasons": {"2": "求最大值比较方向反了", "4": "判断长度偶数把==写成单等号="},
                "minimal_fix": {"2": "a[i] < maxv -> a[i] > maxv", "4": "n % 2 = 0 -> n % 2 == 0"},
                "exposing_case": "奇数长度含边界10",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 4],
                "overrides": {"1": "a[i] > 30", "2": "a[i] < maxv", "4": "n % 2 != 0"},
                "error_types": ["大于、小于方向写反", "最大值、最小值判断错误", "大于、小于方向写反"],
                "reasons": {"1": "阈值应为10而非30", "2": "最大值比较应为>", "4": "偶数判断应为n%2==0"},
                "minimal_fix": {"1": "a[i] > 30 -> a[i] > 10", "2": "a[i] < maxv -> a[i] > maxv", "4": "n % 2 != 0 -> n % 2 == 0"},
                "exposing_case": "奇数长度含边界10",
            },
        ],
    },
    {
        "id": "C38",
        "category": "综合编程题",
        "title": "统计负数个数、负数总和及负数平均值",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, x, cnt = 0, sum = 0;\n"
            "    double avg = 0.0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (int i = 0; i < n; i++) {\n"
            "        scanf(\"%d\", &x);\n"
            "        if (/*[1]*/) {\n"
            "            cnt++;\n"
            "            /*[2]*/;\n"
            "        }\n"
            "    }\n"
            "    if (cnt > 0) avg = /*[3]*/;\n"
            "    printf(/*[4]*/, cnt, sum, /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "x < 0", "2": "sum += x", "3": "(double)sum / cnt", "4": "\"%d %d %.2f\\n\"", "5": "avg"},
        "cases": [
            {"label": "有负数且非整除", "stdin": "5\n-1 -2 3 -4 0\n", "expected": "3 -7 -2.33"},
            {"label": "无负数", "stdin": "3\n0 2 5\n", "expected": "0 0 0.00"},
            {"label": "全负数", "stdin": "2\n-5 -6\n", "expected": "2 -11 -5.50"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "sum / cnt"},
                "error_types": ["整数除法与浮点除法错误"],
                "reasons": {"3": "sum/cnt为整数除法，会截断小数部分"},
                "minimal_fix": {"3": "sum / cnt -> (double)sum / cnt"},
                "exposing_case": "有负数且非整除",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "x <= 0", "3": "sum / cnt"},
                "error_types": ["大于等于与大于混淆", "整数除法与浮点除法错误"],
                "reasons": {"1": "0不是负数，<=0会把0计入负数个数", "3": "整数除法截断小数"},
                "minimal_fix": {"1": "x <= 0 -> x < 0", "3": "sum / cnt -> (double)sum / cnt"},
                "exposing_case": "有负数且非整除",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 3],
                "overrides": {"1": "x > 0", "2": "sum -= x", "3": "sum / cnt"},
                "error_types": ["大于、小于方向写反", "累加、累减错误", "整数除法与浮点除法错误"],
                "reasons": {"1": "负数应判断x<0", "2": "应累加sum+=x", "3": "应使用浮点除法(double)sum/cnt"},
                "minimal_fix": {"1": "x > 0 -> x < 0", "2": "sum -= x -> sum += x", "3": "sum / cnt -> (double)sum / cnt"},
                "exposing_case": "有负数且非整除",
            },
        ],
    },
    {
        "id": "C39",
        "category": "综合编程题",
        "title": "结构体数组查找最高分学生编号与分数",
        "template": (
            "#include <stdio.h>\n"
            "struct Stu { int id; int score; };\n"
            "int main(void) {\n"
            "    int n, i, best = /*[1]*/;\n"
            "    struct Stu s[50];\n"
            "    if (scanf(\"%d\", &n) != 1 || n <= 0) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d %d\", /*[2]*/, &s[i].score);\n"
            "    for (i = 1; /*[3]*/; i++) {\n"
            "        if (/*[4]*/) best = i;\n"
            "    }\n"
            "    printf(\"%d %d\\n\", s[best].id, /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "&s[i].id", "3": "i < n", "4": "s[i].score > s[best].score", "5": "s[best].score"},
        "cases": [
            {"label": "常规3学生", "stdin": "3\n101 85\n102 96\n103 91\n", "expected": "102 96"},
            {"label": "首学生最高", "stdin": "2\n201 99\n202 70\n", "expected": "201 99"},
            {"label": "末学生最高", "stdin": "3\n1 60\n2 70\n3 80\n", "expected": "3 80"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "s[i].score < s[best].score"},
                "error_types": ["最大值、最小值判断错误"],
                "reasons": {"4": "找最高分应使用>而非<"},
                "minimal_fix": {"4": "s[i].score < s[best].score -> s[i].score > s[best].score"},
                "exposing_case": "常规3学生",
            },
            {
                "group": "B", "wrong_slots": [2, 5],
                "overrides": {"2": "s[i].id", "5": "best"},
                "error_types": ["scanf地址符错误", "printf格式符错误"],
                "reasons": {"2": "scanf缺少取地址符&", "5": "第二项应输出最高分s[best].score而非下标best"},
                "minimal_fix": {"2": "s[i].id -> &s[i].id", "5": "best -> s[best].score"},
                "exposing_case": "常规3学生",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "1", "3": "i <= n", "4": "s[i].score < s[best].score"},
                "error_types": ["变量初始化错误", "循环边界错误", "最大值、最小值判断错误"],
                "reasons": {"1": "best初值应为0", "3": "循环边界应为i<n", "4": "最高分比较方向应为>"},
                "minimal_fix": {"1": "1 -> 0", "3": "i <= n -> i < n", "4": "s[i].score < s[best].score -> s[i].score > s[best].score"},
                "exposing_case": "首学生最高",
            },
        ],
    },
    {
        "id": "C40",
        "category": "综合编程题",
        "title": "等价写法容错与边界统计（统计偶数和及个数）",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, cnt = 0, sum = 0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; /*[1]*/; /*[2]*/) scanf(\"%d\", &a[i]);\n"
            "    for (i = 0; i < n; i++) {\n"
            "        if (/*[3]*/) {\n"
            "            /*[4]*/;\n"
            "            /*[5]*/;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%d %d\\n\", cnt, sum);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "i < n", "2": "i++", "3": "a[i] % 2 == 0", "4": "cnt++", "5": "sum += a[i]"},
        "cases": [
            {"label": "奇偶混合", "stdin": "5\n1 2 3 4 6\n", "expected": "3 12"},
            {"label": "全奇数", "stdin": "3\n1 3 5\n", "expected": "0 0"},
            {"label": "含0与负偶", "stdin": "4\n0 -2 5 8\n", "expected": "3 6"},
        ],
        "attempts": [
            {
                # A组：空2写等价写法 ++i（正确但与标准不同），空3写错 a[i] % 2 != 0（5空错1）
                "group": "A", "wrong_slots": [3],
                "overrides": {"2": "++i", "3": "a[i] % 2 != 0"},
                "error_types": ["正确但与标准答案写法不同的等价答案", "大于、小于方向写反"],
                "reasons": {"3": "偶数应判断a[i]%2==0，空2的++i是等价正确写法不应误判"},
                "minimal_fix": {"3": "a[i] % 2 != 0 -> a[i] % 2 == 0"},
                "exposing_case": "奇偶混合",
            },
            {
                # B组：空4写等价写法 cnt += 1，空3和空5写错（5空错2）
                "group": "B", "wrong_slots": [3, 5],
                "overrides": {"3": "a[i] % 2 != 0", "4": "cnt += 1", "5": "sum -= a[i]"},
                "error_types": ["正确但与标准答案写法不同的等价答案", "累加、累减错误"],
                "reasons": {"3": "偶数条件写反", "5": "应累加+=而非累减-=，空4的cnt+=1是等价正确写法"},
                "minimal_fix": {"3": "a[i] % 2 != 0 -> a[i] % 2 == 0", "5": "sum -= a[i] -> sum += a[i]"},
                "exposing_case": "奇偶混合",
            },
            {
                # C组：分号/括号语法错 + 逻辑错（5空错3）
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "i <= n", "3": "a[i] % 2 == 1", "5": "sum = a[i]"},
                "error_types": ["循环边界错误", "大于、小于方向写反", "累加、累减错误"],
                "reasons": {"1": "数组下标0..n-1", "3": "应判断偶数==0而非奇数==1", "5": "应累加sum+=a[i]而非覆盖赋值"},
                "minimal_fix": {"1": "i <= n -> i < n", "3": "a[i] % 2 == 1 -> a[i] % 2 == 0", "5": "sum = a[i] -> sum += a[i]"},
                "exposing_case": "奇偶混合",
            },
        ],
    },
]
