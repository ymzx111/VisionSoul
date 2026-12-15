"""40道标准C语言填空题（前半部分：题型1-4，共22道）与120组模拟作答定义。"""
from __future__ import annotations

# 每道题结构：
# id, category, title, template (含 /*[1]*/../*[5]*/), references (1..5),
# cases: [{"label": ..., "stdin": ..., "expected": ...}],
# attempts: [A(5错1), B(5错2), C(5错3)]
# 每个 attempt: {"group": "A"|"B"|"C", "wrong_slots": [...], "overrides": {slot: wrong_code},
#                "error_types": [...], "reasons": {slot: ...}, "minimal_fix": {slot: ...},
#                "exposing_case": label}

PROBLEMS_PART1 = [
    # ==================== 1. 数组与遍历（6道：C01-C06） ====================
    {
        "id": "C01",
        "category": "数组与遍历",
        "title": "统计数组正数个数与总和",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, cnt = /*[1]*/, sum = 0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; /*[2]*/; i++) {\n"
            "        scanf(\"%d\", /*[3]*/);\n"
            "        if (/*[4]*/) {\n"
            "            cnt++;\n"
            "            /*[5]*/;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%d %d\\n\", cnt, sum);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "i < n", "3": "&a[i]", "4": "a[i] > 0", "5": "sum += a[i]"},
        "cases": [
            {"label": "混合正负零", "stdin": "5\n-2 0 3 5 -1\n", "expected": "2 8"},
            {"label": "全非正数", "stdin": "3\n-5 0 -1\n", "expected": "0 0"},
            {"label": "含边界0与大正数", "stdin": "4\n0 10 0 20\n", "expected": "2 30"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "a[i] >= 0"},
                "error_types": ["大于等于与大于混淆"],
                "reasons": {"4": "0不是正数，写成>=0会把0也计入正数个数"},
                "minimal_fix": {"4": "a[i] >= 0 -> a[i] > 0"},
                "exposing_case": "混合正负零",
            },
            {
                "group": "B", "wrong_slots": [1, 5],
                "overrides": {"1": "1", "5": "sum -= a[i]"},
                "error_types": ["变量初始化错误", "累加、累减错误"],
                "reasons": {"1": "计数器初值应为0而非1", "5": "求和应累加+=而非累减-="},
                "minimal_fix": {"1": "1 -> 0", "5": "sum -= a[i] -> sum += a[i]"},
                "exposing_case": "混合正负零",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 4],
                "overrides": {"2": "i <= n", "3": "a[i]", "4": "a[i] < 0"},
                "error_types": ["循环边界错误", "scanf地址符错误", "大于、小于方向写反"],
                "reasons": {"2": "数组下标0..n-1，i<=n会越界多读一次", "3": "scanf需要传入元素地址&a[i]", "4": "正数应判断>0而非<0"},
                "minimal_fix": {"2": "i <= n -> i < n", "3": "a[i] -> &a[i]", "4": "a[i] < 0 -> a[i] > 0"},
                "exposing_case": "混合正负零",
            },
        ],
    },
    {
        "id": "C02",
        "category": "数组与遍历",
        "title": "数组原地逆序输出",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, t;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = 0; /*[1]*/; i++) {\n"
            "        t = /*[2]*/;\n"
            "        a[i] = /*[3]*/;\n"
            "        a[n - 1 - i] = /*[4]*/;\n"
            "    }\n"
            "    for (i = 0; i < n; i++) printf(\"%d%c\", a[i], /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "i < n / 2", "2": "a[i]", "3": "a[n - 1 - i]", "4": "t", "5": "i == n - 1 ? '\\n' : ' '"},
        "cases": [
            {"label": "偶数长度", "stdin": "4\n1 2 3 4\n", "expected": "4 3 2 1"},
            {"label": "奇数长度", "stdin": "5\n10 20 30 40 50\n", "expected": "50 40 30 20 10"},
            {"label": "单元素", "stdin": "1\n7\n", "expected": "7"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [1],
                "overrides": {"1": "i < n"},
                "error_types": ["循环边界错误"],
                "reasons": {"1": "交换循环遍历完整数组会导致前后两次交换还原成原序"},
                "minimal_fix": {"1": "i < n -> i < n / 2"},
                "exposing_case": "偶数长度",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "a[n - i]", "4": "a[i]"},
                "error_types": ["数组下标错误", "多空逻辑耦合或错误相互抵消"],
                "reasons": {"3": "对称下标应为n-1-i，n-i会越界", "4": "a[i]已被覆盖，应赋临时变量t"},
                "minimal_fix": {"3": "a[n - i] -> a[n - 1 - i]", "4": "a[i] -> t"},
                "exposing_case": "偶数长度",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 4],
                "overrides": {"1": "i <= n / 2", "2": "a[n - 1 - i]", "4": "a[i]"},
                "error_types": ["循环边界错误", "数组下标错误", "变量初始化错误"],
                "reasons": {"1": "偶数长度时i==n/2会重复交换中间两元素", "2": "t应暂存a[i]而非对称元素", "4": "应把暂存的t写回对称位置"},
                "minimal_fix": {"1": "i <= n / 2 -> i < n / 2", "2": "a[n - 1 - i] -> a[i]", "4": "a[i] -> t"},
                "exposing_case": "偶数长度",
            },
        ],
    },
    {
        "id": "C03",
        "category": "数组与遍历",
        "title": "求数组最大值最小值及其下标",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, max_i = /*[1]*/, min_i = 0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = /*[2]*/; i < n; i++) {\n"
            "        if (/*[3]*/) max_i = i;\n"
            "        if (/*[4]*/) min_i = i;\n"
            "    }\n"
            "    printf(\"%d %d %d %d\\n\", a[max_i], max_i, /*[5]*/, min_i);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "1", "3": "a[i] > a[max_i]", "4": "a[i] < a[min_i]", "5": "a[min_i]"},
        "cases": [
            {"label": "首最大末最小", "stdin": "5\n9 4 7 2 -3\n", "expected": "9 0 -3 4"},
            {"label": "全负数", "stdin": "4\n-10 -2 -8 -5\n", "expected": "-2 1 -10 0"},
            {"label": "单元素", "stdin": "1\n42\n", "expected": "42 0 42 0"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "a[i] < a[max_i]"},
                "error_types": ["最大值、最小值判断错误"],
                "reasons": {"3": "求最大值时比较方向写反成了小于"},
                "minimal_fix": {"3": "a[i] < a[max_i] -> a[i] > a[max_i]"},
                "exposing_case": "首最大末最小",
            },
            {
                "group": "B", "wrong_slots": [4, 5],
                "overrides": {"4": "a[i] > a[min_i]", "5": "a[max_i]"},
                "error_types": ["最大值、最小值判断错误", "printf格式符错误"],
                "reasons": {"4": "求最小值时比较方向写反成了大于", "5": "输出最小值时误输出了a[max_i]"},
                "minimal_fix": {"4": "a[i] > a[min_i] -> a[i] < a[min_i]", "5": "a[max_i] -> a[min_i]"},
                "exposing_case": "首最大末最小",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "1", "3": "a[i] < a[max_i]", "4": "a[i] > a[min_i]"},
                "error_types": ["变量初始化错误", "最大值、最小值判断错误", "最大值、最小值判断错误"],
                "reasons": {"1": "max_i初值应为0，否则漏比首元素且单元素越界", "3": "最大值比较方向反了", "4": "最小值比较方向反了"},
                "minimal_fix": {"1": "1 -> 0", "3": "a[i] < a[max_i] -> a[i] > a[max_i]", "4": "a[i] > a[min_i] -> a[i] < a[min_i]"},
                "exposing_case": "首最大末最小",
            },
        ],
    },
    {
        "id": "C04",
        "category": "数组与遍历",
        "title": "数组循环左移1位",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, first;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    first = /*[1]*/;\n"
            "    for (i = 0; /*[2]*/; i++) {\n"
            "        /*[3]*/ = a[i + 1];\n"
            "    }\n"
            "    /*[4]*/ = first;\n"
            "    for (i = 0; i < n; i++) printf(\"%d%c\", a[i], /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a[0]", "2": "i < n - 1", "3": "a[i]", "4": "a[n - 1]", "5": "i == n - 1 ? '\\n' : ' '"},
        "cases": [
            {"label": "常规5元素", "stdin": "5\n1 2 3 4 5\n", "expected": "2 3 4 5 1"},
            {"label": "两元素", "stdin": "2\n8 9\n", "expected": "9 8"},
            {"label": "单元素", "stdin": "1\n6\n", "expected": "6"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "a[n]"},
                "error_types": ["数组下标错误"],
                "reasons": {"4": "末尾元素下标是n-1，a[n]越界且未改写末位"},
                "minimal_fix": {"4": "a[n] -> a[n - 1]"},
                "exposing_case": "常规5元素",
            },
            {
                "group": "B", "wrong_slots": [1, 2],
                "overrides": {"1": "a[1]", "2": "i < n"},
                "error_types": ["数组下标错误", "循环边界错误"],
                "reasons": {"1": "应暂存首元素a[0]而非a[1]", "2": "循环体访问a[i+1]，上限应为i<n-1"},
                "minimal_fix": {"1": "a[1] -> a[0]", "2": "i < n -> i < n - 1"},
                "exposing_case": "常规5元素",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "a[n - 1]", "3": "a[i + 1]", "4": "a[0]"},
                "error_types": ["数组下标错误", "数组下标错误", "数组下标错误"],
                "reasons": {"1": "左移应保存首元素a[0]", "3": "应将a[i+1]左移到a[i]", "4": "首元素应放回末尾a[n-1]"},
                "minimal_fix": {"1": "a[n - 1] -> a[0]", "3": "a[i + 1] -> a[i]", "4": "a[0] -> a[n - 1]"},
                "exposing_case": "常规5元素",
            },
        ],
    },
    {
        "id": "C05",
        "category": "数组与遍历",
        "title": "求二维矩阵主对角线之和",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[10][10], i, j, sum = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 0; i < n; i++)\n"
            "        for (j = 0; /*[2]*/; j++)\n"
            "            scanf(\"%d\", /*[3]*/);\n"
            "    for (i = 0; i < n; /*[4]*/)\n"
            "        sum += /*[5]*/;\n"
            "    printf(\"%d\\n\", sum);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "j < n", "3": "&a[i][j]", "4": "i++", "5": "a[i][i]"},
        "cases": [
            {"label": "3x3矩阵", "stdin": "3\n1 2 3\n4 5 6\n7 8 9\n", "expected": "15"},
            {"label": "2x2含负数", "stdin": "2\n-3 5\n2 8\n", "expected": "5"},
            {"label": "1x1矩阵", "stdin": "1\n9\n", "expected": "9"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "a[i][n - 1 - i]"},
                "error_types": ["数组下标错误"],
                "reasons": {"5": "主对角线应为a[i][i]，a[i][n-1-i]是副对角线"},
                "minimal_fix": {"5": "a[i][n - 1 - i] -> a[i][i]"},
                "exposing_case": "2x2含负数",
            },
            {
                "group": "B", "wrong_slots": [1, 5],
                "overrides": {"1": "1", "5": "a[0][i]"},
                "error_types": ["变量初始化错误", "数组下标错误"],
                "reasons": {"1": "累加和sum初值应为0", "5": "应累加对角线元素a[i][i]而非第一行a[0][i]"},
                "minimal_fix": {"1": "1 -> 0", "5": "a[0][i] -> a[i][i]"},
                "exposing_case": "3x3矩阵",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 5],
                "overrides": {"2": "j <= n", "3": "a[i][j]", "5": "a[i][0]"},
                "error_types": ["循环边界错误", "scanf地址符错误", "数组下标错误"],
                "reasons": {"2": "列下标范围0..n-1", "3": "scanf缺少取地址符&", "5": "应累加a[i][i]而非第一列a[i][0]"},
                "minimal_fix": {"2": "j <= n -> j < n", "3": "a[i][j] -> &a[i][j]", "5": "a[i][0] -> a[i][i]"},
                "exposing_case": "3x3矩阵",
            },
        ],
    },
    {
        "id": "C06",
        "category": "数组与遍历",
        "title": "删除有序数组中的重复元素并统计新长度",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], i, k = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1 || n <= 0) return 0;\n"
            "    for (i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    for (i = /*[2]*/; i < n; i++) {\n"
            "        if (/*[3]*/) {\n"
            "            /*[4]*/ = a[i];\n"
            "            k++;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "1", "2": "1", "3": "a[i] != a[k - 1]", "4": "a[k]", "5": "k"},
        "cases": [
            {"label": "有重复", "stdin": "6\n1 1 2 2 2 5\n", "expected": "3"},
            {"label": "全相同", "stdin": "4\n7 7 7 7\n", "expected": "1"},
            {"label": "无重复", "stdin": "4\n1 3 5 9\n", "expected": "4"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "a[i] == a[k - 1]"},
                "error_types": ["大于、小于方向写反"],
                "reasons": {"3": "去重应在新元素与前一个唯一元素不等(!=)时保留"},
                "minimal_fix": {"3": "a[i] == a[k - 1] -> a[i] != a[k - 1]"},
                "exposing_case": "有重复",
            },
            {
                "group": "B", "wrong_slots": [1, 5],
                "overrides": {"1": "0", "5": "k - 1"},
                "error_types": ["变量初始化错误", "数组下标错误"],
                "reasons": {"1": "首元素默认保留，k初值应为1", "5": "新长度就是k本身而非k-1"},
                "minimal_fix": {"1": "0 -> 1", "5": "k - 1 -> k"},
                "exposing_case": "无重复",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 4],
                "overrides": {"2": "0", "3": "a[i] == a[k - 1]", "4": "a[k - 1]"},
                "error_types": ["循环边界错误", "大于、小于方向写反", "数组下标错误"],
                "reasons": {"2": "从下标1开始与a[0]比较", "3": "不等时才写入新唯一值", "4": "应写入a[k]而不是覆盖a[k-1]"},
                "minimal_fix": {"2": "0 -> 1", "3": "a[i] == a[k - 1] -> a[i] != a[k - 1]", "4": "a[k - 1] -> a[k]"},
                "exposing_case": "有重复",
            },
        ],
    },
    # ==================== 2. 指针与地址（6道：C07-C12） ====================
    {
        "id": "C07",
        "category": "指针与地址",
        "title": "使用指针交换两个整数",
        "template": (
            "#include <stdio.h>\n"
            "void swap(int *x, int *y) {\n"
            "    int t = /*[1]*/;\n"
            "    /*[2]*/ = *y;\n"
            "    *y = /*[3]*/;\n"
            "}\n"
            "int main(void) {\n"
            "    int a, b;\n"
            "    if (scanf(\"%d %d\", /*[4]*/, &b) != 2) return 0;\n"
            "    swap(&a, /*[5]*/);\n"
            "    printf(\"%d %d\\n\", a, b);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "*x", "2": "*x", "3": "t", "4": "&a", "5": "&b"},
        "cases": [
            {"label": "正负交换", "stdin": "3 -7\n", "expected": "-7 3"},
            {"label": "一大一小", "stdin": "100 5\n", "expected": "5 100"},
            {"label": "相等值", "stdin": "4 4\n", "expected": "4 4"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [1],
                "overrides": {"1": "x"},
                "error_types": ["指针解引用与地址混淆"],
                "reasons": {"1": "t是int类型，应解引用*x获取值而不是赋指针x"},
                "minimal_fix": {"1": "x -> *x"},
                "exposing_case": "正负交换",
            },
            {
                "group": "B", "wrong_slots": [3, 5],
                "overrides": {"3": "*x", "5": "b"},
                "error_types": ["多空逻辑耦合或错误相互抵消", "指针解引用与地址混淆"],
                "reasons": {"3": "*x已被覆盖，应赋临时变量t", "5": "swap形参是int*，实参应传地址&b"},
                "minimal_fix": {"3": "*x -> t", "5": "b -> &b"},
                "exposing_case": "正负交换",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 4],
                "overrides": {"1": "*y", "2": "*y", "4": "a"},
                "error_types": ["指针解引用与地址混淆", "指针解引用与地址混淆", "scanf地址符错误"],
                "reasons": {"1": "应暂存*x", "2": "应把*y写入*x", "4": "scanf需要传入&a"},
                "minimal_fix": {"1": "*y -> *x", "2": "*y -> *x", "4": "a -> &a"},
                "exposing_case": "正负交换",
            },
        ],
    },
    {
        "id": "C08",
        "category": "指针与地址",
        "title": "指针遍历数组求和",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, a[50], *p, sum = 0;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (p = /*[1]*/; p < a + n; /*[2]*/) scanf(\"%d\", /*[3]*/);\n"
            "    for (p = a; /*[4]*/; p++) sum += /*[5]*/;\n"
            "    printf(\"%d\\n\", sum);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a", "2": "p++", "3": "p", "4": "p < a + n", "5": "*p"},
        "cases": [
            {"label": "常规5数", "stdin": "5\n1 2 3 4 5\n", "expected": "15"},
            {"label": "含负数", "stdin": "3\n-4 10 -2\n", "expected": "4"},
            {"label": "单元素", "stdin": "1\n99\n", "expected": "99"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "p"},
                "error_types": ["指针解引用与地址混淆"],
                "reasons": {"5": "累加元素值需解引用*p，不能直接加指针p"},
                "minimal_fix": {"5": "p -> *p"},
                "exposing_case": "常规5数",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "*p", "4": "p <= a + n"},
                "error_types": ["scanf地址符错误", "循环边界错误"],
                "reasons": {"3": "p本身已是地址，scanf不应解引用*p", "4": "有效范围是a到a+n-1，p<=a+n越界"},
                "minimal_fix": {"3": "*p -> p", "4": "p <= a + n -> p < a + n"},
                "exposing_case": "常规5数",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "a + 1", "2": "p--", "5": "*(p + 1)"},
                "error_types": ["数组下标错误", "自增、自减方向错误", "指针解引用与地址混淆"],
                "reasons": {"1": "应从数组首地址a开始", "2": "正向遍历应p++而非p--", "5": "应累加当前元素*p"},
                "minimal_fix": {"1": "a + 1 -> a", "2": "p-- -> p++", "5": "*(p + 1) -> *p"},
                "exposing_case": "常规5数",
            },
        ],
    },
    {
        "id": "C09",
        "category": "指针与地址",
        "title": "指针实现字符串长度计算",
        "template": (
            "#include <stdio.h>\n"
            "int my_strlen(const char *s) {\n"
            "    const char *p = /*[1]*/;\n"
            "    while (/*[2]*/) {\n"
            "        /*[3]*/;\n"
            "    }\n"
            "    return (int)(/*[4]*/);\n"
            "}\n"
            "int main(void) {\n"
            "    char buf[100];\n"
            "    if (scanf(\"%99s\", /*[5]*/) != 1) return 0;\n"
            "    printf(\"%d\\n\", my_strlen(buf));\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "s", "2": "*p != '\\0'", "3": "p++", "4": "p - s", "5": "buf"},
        "cases": [
            {"label": "普通单词", "stdin": "hello\n", "expected": "5"},
            {"label": "单字符", "stdin": "A\n", "expected": "1"},
            {"label": "数字串", "stdin": "12345678\n", "expected": "8"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "s - p"},
                "error_types": ["累加、累减错误"],
                "reasons": {"4": "p已移到末尾，长度应为p-s而非s-p（后者为负数）"},
                "minimal_fix": {"4": "s - p -> p - s"},
                "exposing_case": "普通单词",
            },
            {
                "group": "B", "wrong_slots": [2, 4],
                "overrides": {"2": "*p == '\\0'", "4": "p - s + 1"},
                "error_types": ["字符串结束条件错误", "数组下标错误"],
                "reasons": {"2": "遇到'\\0'才停止，条件应为*p!='\\0'", "4": "p-s已是精确长度，+1会多算结束符"},
                "minimal_fix": {"2": "*p == '\\0' -> *p != '\\0'", "4": "p - s + 1 -> p - s"},
                "exposing_case": "普通单词",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 3],
                "overrides": {"1": "s + 1", "2": "p != '\\0'", "3": "p--"},
                "error_types": ["指针解引用与地址混淆", "字符串结束条件错误", "自增、自减方向错误"],
                "reasons": {"1": "p应从首字符s开始", "2": "应判断字符*p而非指针p", "3": "应向后移动p++"},
                "minimal_fix": {"1": "s + 1 -> s", "2": "p != '\\0' -> *p != '\\0'", "3": "p-- -> p++"},
                "exposing_case": "普通单词",
            },
        ],
    },
    {
        "id": "C10",
        "category": "指针与地址",
        "title": "指针函数查找数组最大值地址",
        "template": (
            "#include <stdio.h>\n"
            "int *find_max(int *a, int n) {\n"
            "    int *best = /*[1]*/;\n"
            "    for (int i = 1; i < n; i++) {\n"
            "        if (/*[2]*/) best = /*[3]*/;\n"
            "    }\n"
            "    return /*[4]*/;\n"
            "}\n"
            "int main(void) {\n"
            "    int n, a[50];\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (int i = 0; i < n; i++) scanf(\"%d\", &a[i]);\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "a", "2": "a[i] > *best", "3": "&a[i]", "4": "best", "5": "*find_max(a, n)"},
        "cases": [
            {"label": "中间最大", "stdin": "5\n3 9 2 7 1\n", "expected": "9"},
            {"label": "全负数", "stdin": "3\n-8 -2 -5\n", "expected": "-2"},
            {"label": "末尾最大", "stdin": "4\n1 2 3 10\n", "expected": "10"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "a[i] < *best"},
                "error_types": ["最大值、最小值判断错误"],
                "reasons": {"2": "找最大值应判断a[i]>*best而非小于"},
                "minimal_fix": {"2": "a[i] < *best -> a[i] > *best"},
                "exposing_case": "中间最大",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "a[i]", "4": "*best"},
                "error_types": ["指针解引用与地址混淆", "函数参数及返回值错误"],
                "reasons": {"3": "best是指针，应赋地址&a[i]", "4": "函数返回int*，应返回best而非*best"},
                "minimal_fix": {"3": "a[i] -> &a[i]", "4": "*best -> best"},
                "exposing_case": "中间最大",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "a + 1", "2": "a[i] < *best", "5": "find_max(a, n)"},
                "error_types": ["数组下标错误", "最大值、最小值判断错误", "指针解引用与地址混淆"],
                "reasons": {"1": "best初值应指向首元素a", "2": "最大值比较方向写反", "5": "printf %d应解引用*find_max(a, n)"},
                "minimal_fix": {"1": "a + 1 -> a", "2": "a[i] < *best -> a[i] > *best", "5": "find_max(a, n) -> *find_max(a, n)"},
                "exposing_case": "中间最大",
            },
        ],
    },
    {
        "id": "C11",
        "category": "指针与地址",
        "title": "指针参数同时返回商和余数",
        "template": (
            "#include <stdio.h>\n"
            "void divmod(int a, int b, int *q, int *r) {\n"
            "    /*[1]*/ = a / b;\n"
            "    /*[2]*/ = a % b;\n"
            "}\n"
            "int main(void) {\n"
            "    int a, b, q = 0, r = 0;\n"
            "    if (scanf(\"%d %d\", &a, &b) != 2 || b == 0) return 0;\n"
            "    divmod(a, b, /*[3]*/, /*[4]*/);\n"
            "    printf(\"%d %d\\n\", /*[5]*/, r);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "*q", "2": "*r", "3": "&q", "4": "&r", "5": "q"},
        "cases": [
            {"label": "有余数", "stdin": "17 5\n", "expected": "3 2"},
            {"label": "整除", "stdin": "20 4\n", "expected": "5 0"},
            {"label": "小于除数", "stdin": "3 7\n", "expected": "0 3"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [5],
                "overrides": {"5": "r"},
                "error_types": ["printf格式符错误"],
                "reasons": {"5": "第一项应输出商q而不是余数r"},
                "minimal_fix": {"5": "r -> q"},
                "exposing_case": "有余数",
            },
            {
                "group": "B", "wrong_slots": [1, 2],
                "overrides": {"1": "*r", "2": "*q"},
                "error_types": ["多空逻辑耦合或错误相互抵消", "函数参数及返回值错误"],
                "reasons": {"1": "商应写入*q而非*r", "2": "余数应写入*r而非*q"},
                "minimal_fix": {"1": "*r -> *q", "2": "*q -> *r"},
                "exposing_case": "有余数",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "q", "3": "q", "4": "r"},
                "error_types": ["指针解引用与地址混淆", "函数参数及返回值错误", "函数参数及返回值错误"],
                "reasons": {"1": "需解引用*q写入", "3": "应传地址&q", "4": "应传地址&r"},
                "minimal_fix": {"1": "q -> *q", "3": "q -> &q", "4": "r -> &r"},
                "exposing_case": "有余数",
            },
        ],
    },
    {
        "id": "C12",
        "category": "指针与地址",
        "title": "双指针反转字符串",
        "template": (
            "#include <stdio.h>\n"
            "#include <string.h>\n"
            "int main(void) {\n"
            "    char s[100], *l, *r, t;\n"
            "    if (scanf(\"%99s\", s) != 1) return 0;\n"
            "    l = /*[1]*/;\n"
            "    r = /*[2]*/;\n"
            "    while (/*[3]*/) {\n"
            "        t = *l; *l = *r; *r = t;\n"
            "        /*[4]*/;\n"
            "        /*[5]*/;\n"
            "    }\n"
            "    printf(\"%s\\n\", s);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "s", "2": "s + strlen(s) - 1", "3": "l < r", "4": "l++", "5": "r--"},
        "cases": [
            {"label": "奇数串", "stdin": "abcde\n", "expected": "edcba"},
            {"label": "偶数串", "stdin": "abcd\n", "expected": "dcba"},
            {"label": "单字符", "stdin": "z\n", "expected": "z"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "s + strlen(s)"},
                "error_types": ["字符串结束条件错误"],
                "reasons": {"2": "s+strlen(s)指向'\\0'，交换后会把结束符放到开头导致空输出"},
                "minimal_fix": {"2": "s + strlen(s) -> s + strlen(s) - 1"},
                "exposing_case": "奇数串",
            },
            {
                "group": "B", "wrong_slots": [3, 5],
                "overrides": {"3": "l > r", "5": "r++"},
                "error_types": ["大于、小于方向写反", "自增、自减方向错误"],
                "reasons": {"3": "左指针小于右指针时继续交换", "5": "右指针应向左收缩r--"},
                "minimal_fix": {"3": "l > r -> l < r", "5": "r++ -> r--"},
                "exposing_case": "奇数串",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 4],
                "overrides": {"1": "s + 1", "3": "l == r", "4": "l--"},
                "error_types": ["数组下标错误", "赋值符号与相等判断混淆", "自增、自减方向错误"],
                "reasons": {"1": "左指针应从s开始", "3": "循环条件应为l<r", "4": "左指针应右移l++"},
                "minimal_fix": {"1": "s + 1 -> s", "3": "l == r -> l < r", "4": "l-- -> l++"},
                "exposing_case": "奇数串",
            },
        ],
    },
    # ==================== 3. 循环与条件判断（6道：C13-C18） ====================
    {
        "id": "C13",
        "category": "循环与条件判断",
        "title": "求1到N中能被3或5整除的数之和",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, i, sum = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    for (i = 1; /*[2]*/; /*[3]*/) {\n"
            "        if (/*[4]*/) {\n"
            "            /*[5]*/;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%d\\n\", sum);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "i <= n", "3": "i++", "4": "i % 3 == 0 || i % 5 == 0", "5": "sum += i"},
        "cases": [
            {"label": "N=10", "stdin": "10\n", "expected": "33"},
            {"label": "N=15含公倍数", "stdin": "15\n", "expected": "60"},
            {"label": "N=2无满足", "stdin": "2\n", "expected": "0"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [4],
                "overrides": {"4": "i % 3 == 0 && i % 5 == 0"},
                "error_types": ["大于、小于方向写反"],
                "reasons": {"4": "题意是能被3或5整除(||)，写成&&只统计15的倍数"},
                "minimal_fix": {"4": "i % 3 == 0 && i % 5 == 0 -> i % 3 == 0 || i % 5 == 0"},
                "exposing_case": "N=10",
            },
            {
                "group": "B", "wrong_slots": [2, 5],
                "overrides": {"2": "i < n", "5": "sum += 1"},
                "error_types": ["大于等于与大于混淆", "累加、累减错误"],
                "reasons": {"2": "范围包含N，应为i<=n", "5": "应累加数值i而不是计数+1"},
                "minimal_fix": {"2": "i < n -> i <= n", "5": "sum += 1 -> sum += i"},
                "exposing_case": "N=10",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 4],
                "overrides": {"1": "1", "2": "i < n", "4": "i % 3 = 0 || i % 5 == 0"},
                "error_types": ["变量初始化错误", "大于等于与大于混淆", "赋值符号与相等判断混淆"],
                "reasons": {"1": "sum初值应为0", "2": "应包含n(i<=n)", "4": "相等判断不能写成单等号="},
                "minimal_fix": {"1": "1 -> 0", "2": "i < n -> i <= n", "4": "i % 3 = 0 || i % 5 == 0 -> i % 3 == 0 || i % 5 == 0"},
                "exposing_case": "N=10",
            },
        ],
    },
    {
        "id": "C14",
        "category": "循环与条件判断",
        "title": "判断整数是否为素数",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, i, is_prime = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    if (/*[2]*/) is_prime = 0;\n"
            "    for (i = 2; /*[3]*/; i++) {\n"
            "        if (/*[4]*/) {\n"
            "            is_prime = /*[5]*/;\n"
            "            break;\n"
            "        }\n"
            "    }\n"
            "    printf(\"%s\\n\", is_prime ? \"YES\" : \"NO\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "1", "2": "n < 2", "3": "i * i <= n", "4": "n % i == 0", "5": "0"},
        "cases": [
            {"label": "素数17", "stdin": "17\n", "expected": "YES"},
            {"label": "合数9完全平方", "stdin": "9\n", "expected": "NO"},
            {"label": "边界1", "stdin": "1\n", "expected": "NO"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "i * i < n"},
                "error_types": ["大于等于与大于混淆"],
                "reasons": {"3": "完全平方数如9在i=3时i*i==n，写成<会误判为素数"},
                "minimal_fix": {"3": "i * i < n -> i * i <= n"},
                "exposing_case": "合数9完全平方",
            },
            {
                "group": "B", "wrong_slots": [2, 4],
                "overrides": {"2": "n <= 2", "4": "n % i != 0"},
                "error_types": ["大于等于与大于混淆", "大于、小于方向写反"],
                "reasons": {"2": "2是素数，非素数边界是n<2", "4": "整除(==0)说明不是素数"},
                "minimal_fix": {"2": "n <= 2 -> n < 2", "4": "n % i != 0 -> n % i == 0"},
                "exposing_case": "素数17",
            },
            {
                "group": "C", "wrong_slots": [1, 3, 5],
                "overrides": {"1": "0", "3": "i * i < n", "5": "1"},
                "error_types": ["变量初始化错误", "大于等于与大于混淆", "多空逻辑耦合或错误相互抵消"],
                "reasons": {"1": "默认假设是素数(1)", "3": "需包含i*i==n", "5": "找到因子应标记为非素数0"},
                "minimal_fix": {"1": "0 -> 1", "3": "i * i < n -> i * i <= n", "5": "1 -> 0"},
                "exposing_case": "素数17",
            },
        ],
    },
    {
        "id": "C15",
        "category": "循环与条件判断",
        "title": "反转正整数的各位数字",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, rev = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    while (/*[2]*/) {\n"
            "        rev = rev * 10 + /*[3]*/;\n"
            "        /*[4]*/;\n"
            "    }\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "n > 0", "3": "n % 10", "4": "n /= 10", "5": "rev"},
        "cases": [
            {"label": "四位数", "stdin": "1234\n", "expected": "4321"},
            {"label": "末尾有0", "stdin": "1200\n", "expected": "21"},
            {"label": "一位数", "stdin": "7\n", "expected": "7"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [3],
                "overrides": {"3": "n / 10"},
                "error_types": ["整数除法与浮点除法错误"],
                "reasons": {"3": "取个位应使用n%10而非n/10"},
                "minimal_fix": {"3": "n / 10 -> n % 10"},
                "exposing_case": "四位数",
            },
            {
                "group": "B", "wrong_slots": [1, 5],
                "overrides": {"1": "1", "5": "n"},
                "error_types": ["变量初始化错误", "printf格式符错误"],
                "reasons": {"1": "rev初值应为0", "5": "循环结束后n已变为0，应输出rev"},
                "minimal_fix": {"1": "1 -> 0", "5": "n -> rev"},
                "exposing_case": "四位数",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 4],
                "overrides": {"2": "n >= 0", "3": "n / 10", "4": "n %= 10"},
                "error_types": ["无输出、非零退出及运行资源上限相关情况", "整数除法与浮点除法错误", "循环边界错误"],
                "reasons": {"2": "n>=0会在n==0时死循环", "3": "取末位用n%10", "4": "去掉末位用n/=10"},
                "minimal_fix": {"2": "n >= 0 -> n > 0", "3": "n / 10 -> n % 10", "4": "n %= 10 -> n /= 10"},
                "exposing_case": "四位数",
            },
        ],
    },
    {
        "id": "C16",
        "category": "循环与条件判断",
        "title": "判断闰年",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int y, leap = 0;\n"
            "    if (scanf(\"%d\", &y) != 1) return 0;\n"
            "    if ((/*[1]*/ && /*[2]*/) || /*[3]*/) {\n"
            "        leap = /*[4]*/;\n"
            "    }\n"
            "    printf(\"%s\\n\", /*[5]*/ ? \"YES\" : \"NO\");\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "y % 4 == 0", "2": "y % 100 != 0", "3": "y % 400 == 0", "4": "1", "5": "leap"},
        "cases": [
            {"label": "世纪闰年2000", "stdin": "2000\n", "expected": "YES"},
            {"label": "世纪平年1900", "stdin": "1900\n", "expected": "NO"},
            {"label": "普通闰年2024", "stdin": "2024\n", "expected": "YES"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "y % 100 == 0"},
                "error_types": ["大于、小于方向写反"],
                "reasons": {"2": "普通闰年要求不能被100整除(!=0)"},
                "minimal_fix": {"2": "y % 100 == 0 -> y % 100 != 0"},
                "exposing_case": "世纪平年1900",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "y % 4 != 0", "3": "y % 400 != 0"},
                "error_types": ["大于、小于方向写反", "大于、小于方向写反"],
                "reasons": {"1": "应能被4整除(==0)", "3": "应能被400整除(==0)"},
                "minimal_fix": {"1": "y % 4 != 0 -> y % 4 == 0", "3": "y % 400 != 0 -> y % 400 == 0"},
                "exposing_case": "世纪平年1900",
            },
            {
                "group": "C", "wrong_slots": [2, 4, 5],
                "overrides": {"2": "y % 100 == 0", "4": "0", "5": "!leap"},
                "error_types": ["大于、小于方向写反", "多空逻辑耦合或错误相互抵消", "变量初始化错误"],
                "reasons": {"2": "应为y%100!=0", "4": "满足条件应设leap=1", "5": "条件应判断leap而非!leap"},
                "minimal_fix": {"2": "y % 100 == 0 -> y % 100 != 0", "4": "0 -> 1", "5": "!leap -> leap"},
                "exposing_case": "世纪平年1900",
            },
        ],
    },
    {
        "id": "C17",
        "category": "循环与条件判断",
        "title": "成绩百分制转五级制",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int s;\n"
            "    char g;\n"
            "    if (scanf(\"%d\", &s) != 1) return 0;\n"
            "    if (/*[1]*/) g = 'A';\n"
            "    else if (/*[2]*/) g = 'B';\n"
            "    else if (/*[3]*/) g = 'C';\n"
            "    else if (/*[4]*/) g = 'D';\n"
            "    else g = 'E';\n"
            "    printf(\"%c\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "s >= 90", "2": "s >= 80", "3": "s >= 70", "4": "s >= 60", "5": "g"},
        "cases": [
            {"label": "边界90", "stdin": "90\n", "expected": "A"},
            {"label": "边界60", "stdin": "60\n", "expected": "D"},
            {"label": "不及格59", "stdin": "59\n", "expected": "E"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [1],
                "overrides": {"1": "s > 90"},
                "error_types": ["大于等于与大于混淆"],
                "reasons": {"1": "90分属于A等，应为s>=90"},
                "minimal_fix": {"1": "s > 90 -> s >= 90"},
                "exposing_case": "边界90",
            },
            {
                "group": "B", "wrong_slots": [1, 4],
                "overrides": {"1": "s > 90", "4": "s > 60"},
                "error_types": ["大于等于与大于混淆", "大于等于与大于混淆"],
                "reasons": {"1": "90分应包含在A等", "4": "60分应包含在D等"},
                "minimal_fix": {"1": "s > 90 -> s >= 90", "4": "s > 60 -> s >= 60"},
                "exposing_case": "边界90",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "s <= 90", "2": "s > 80", "5": "s"},
                "error_types": ["大于、小于方向写反", "大于等于与大于混淆", "printf格式符错误"],
                "reasons": {"1": "比较方向写反", "2": "80分应为B等(>=80)", "5": "%c应输出等级字符g而非分数s"},
                "minimal_fix": {"1": "s <= 90 -> s >= 90", "2": "s > 80 -> s >= 80", "5": "s -> g"},
                "exposing_case": "边界90",
            },
        ],
    },
    {
        "id": "C18",
        "category": "循环与条件判断",
        "title": "统计输入中奇数和偶数的个数",
        "template": (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    int n, x, i = 0, odd = 0, even = /*[1]*/;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    while (i < n) {\n"
            "        scanf(\"%d\", &x);\n"
            "        if (/*[2]*/) /*[3]*/;\n"
            "        else /*[4]*/;\n"
            "        /*[5]*/;\n"
            "    }\n"
            "    printf(\"%d %d\\n\", odd, even);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "0", "2": "x % 2 == 0", "3": "even++", "4": "odd++", "5": "i++"},
        "cases": [
            {"label": "奇偶混合", "stdin": "5\n1 2 3 4 5\n", "expected": "3 2"},
            {"label": "含0与负奇", "stdin": "3\n0 -3 -5\n", "expected": "2 1"},
            {"label": "全偶数", "stdin": "2\n2 8\n", "expected": "0 2"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "x % 2 = 0"},
                "error_types": ["赋值符号与相等判断混淆"],
                "reasons": {"2": "相等判断写成赋值=会导致编译报错"},
                "minimal_fix": {"2": "x % 2 = 0 -> x % 2 == 0"},
                "exposing_case": "奇偶混合",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "odd++", "4": "even++"},
                "error_types": ["多空逻辑耦合或错误相互抵消", "累加、累减错误"],
                "reasons": {"3": "x%2==0是偶数应even++", "4": "else分支是奇数应odd++"},
                "minimal_fix": {"3": "odd++ -> even++", "4": "even++ -> odd++"},
                "exposing_case": "奇偶混合",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "1", "2": "x % 2 != 0", "5": "i--"},
                "error_types": ["变量初始化错误", "大于、小于方向写反", "编译错误与逻辑错误同时存在"],
                "reasons": {"1": "even初值应为0", "2": "条件与even++分支对应应为==0", "5": "循环更新写成i--会导致死循环"},
                "minimal_fix": {"1": "1 -> 0", "2": "x % 2 != 0 -> x % 2 == 0", "5": "i-- -> i++"},
                "exposing_case": "奇偶混合",
            },
        ],
    },
    # ==================== 4. 函数与递归（4道：C19-C22） ====================
    {
        "id": "C19",
        "category": "函数与递归",
        "title": "递归计算阶乘",
        "template": (
            "#include <stdio.h>\n"
            "long long fact(int n) {\n"
            "    if (/*[1]*/) return /*[2]*/;\n"
            "    return /*[3]*/ * fact(/*[4]*/);\n"
            "}\n"
            "int main(void) {\n"
            "    int n;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    printf(\"%lld\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "n <= 1", "2": "1", "3": "(long long)n", "4": "n - 1", "5": "fact(n)"},
        "cases": [
            {"label": "5的阶乘", "stdin": "5\n", "expected": "120"},
            {"label": "0的阶乘", "stdin": "0\n", "expected": "1"},
            {"label": "10的阶乘", "stdin": "10\n", "expected": "3628800"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "0"},
                "error_types": ["函数参数及返回值错误"],
                "reasons": {"2": "基准情况返回0会使所有阶乘乘积变成0"},
                "minimal_fix": {"2": "0 -> 1"},
                "exposing_case": "5的阶乘",
            },
            {
                "group": "B", "wrong_slots": [1, 3],
                "overrides": {"1": "n == 1", "3": "n - 1"},
                "error_types": ["循环边界错误", "函数参数及返回值错误"],
                "reasons": {"1": "n==0时缺少终止条件会无限递归", "3": "应乘以当前n而非n-1"},
                "minimal_fix": {"1": "n == 1 -> n <= 1", "3": "n - 1 -> (long long)n"},
                "exposing_case": "0的阶乘",
            },
            {
                "group": "C", "wrong_slots": [2, 3, 4],
                "overrides": {"2": "0", "3": "1", "4": "n - 2"},
                "error_types": ["函数参数及返回值错误", "函数参数及返回值错误", "自增、自减方向错误"],
                "reasons": {"2": "基准值应返回1", "3": "应乘以n", "4": "递归步长应为n-1"},
                "minimal_fix": {"2": "0 -> 1", "3": "1 -> (long long)n", "4": "n - 2 -> n - 1"},
                "exposing_case": "5的阶乘",
            },
        ],
    },
    {
        "id": "C20",
        "category": "函数与递归",
        "title": "欧几里得递归求最大公约数",
        "template": (
            "#include <stdio.h>\n"
            "int gcd(int a, int b) {\n"
            "    if (/*[1]*/) return /*[2]*/;\n"
            "    return gcd(/*[3]*/, /*[4]*/);\n"
            "}\n"
            "int main(void) {\n"
            "    int a, b;\n"
            "    if (scanf(\"%d %d\", &a, &b) != 2) return 0;\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "b == 0", "2": "a", "3": "b", "4": "a % b", "5": "gcd(a, b)"},
        "cases": [
            {"label": "常规48与18", "stdin": "48 18\n", "expected": "6"},
            {"label": "互质7与13", "stdin": "7 13\n", "expected": "1"},
            {"label": "整除24与8", "stdin": "24 8\n", "expected": "8"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "b"},
                "error_types": ["函数参数及返回值错误"],
                "reasons": {"2": "b==0时最大公约数是a，返回b会恒返回0"},
                "minimal_fix": {"2": "b -> a"},
                "exposing_case": "常规48与18",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "a", "4": "b % a"},
                "error_types": ["函数参数及返回值错误", "函数参数及返回值错误"],
                "reasons": {"3": "辗转相除应传gcd(b, a%b)", "4": "余数应为a%b"},
                "minimal_fix": {"3": "a -> b", "4": "b % a -> a % b"},
                "exposing_case": "常规48与18",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 4],
                "overrides": {"1": "a == 0", "2": "b", "4": "a / b"},
                "error_types": ["循环边界错误", "函数参数及返回值错误", "整数除法与浮点除法错误"],
                "reasons": {"1": "终止条件应为b==0", "2": "应返回a", "4": "应取余a%b而非除法a/b"},
                "minimal_fix": {"1": "a == 0 -> b == 0", "2": "b -> a", "4": "a / b -> a % b"},
                "exposing_case": "常规48与18",
            },
        ],
    },
    {
        "id": "C21",
        "category": "函数与递归",
        "title": "递归求斐波那契数列第N项",
        "template": (
            "#include <stdio.h>\n"
            "int fib(int n) {\n"
            "    if (/*[1]*/) return /*[2]*/;\n"
            "    return fib(/*[3]*/) + fib(/*[4]*/);\n"
            "}\n"
            "int main(void) {\n"
            "    int n;\n"
            "    if (scanf(\"%d\", &n) != 1) return 0;\n"
            "    printf(\"%d\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "n <= 1", "2": "n", "3": "n - 1", "4": "n - 2", "5": "fib(n)"},
        "cases": [
            {"label": "第6项", "stdin": "6\n", "expected": "8"},
            {"label": "第0项", "stdin": "0\n", "expected": "0"},
            {"label": "第1项", "stdin": "1\n", "expected": "1"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [2],
                "overrides": {"2": "1"},
                "error_types": ["函数参数及返回值错误"],
                "reasons": {"2": "fib(0)应返回0，统一返回1会使第0项和后续项整体偏大"},
                "minimal_fix": {"2": "1 -> n"},
                "exposing_case": "第0项",
            },
            {
                "group": "B", "wrong_slots": [3, 4],
                "overrides": {"3": "n - 2", "4": "n - 3"},
                "error_types": ["函数参数及返回值错误", "函数参数及返回值错误"],
                "reasons": {"3": "前一项应为n-1", "4": "前两项应为n-2"},
                "minimal_fix": {"3": "n - 2 -> n - 1", "4": "n - 3 -> n - 2"},
                "exposing_case": "第6项",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "n == 0", "2": "1", "5": "fib(n - 1)"},
                "error_types": ["循环边界错误", "函数参数及返回值错误", "函数参数及返回值错误"],
                "reasons": {"1": "n==1时fib(n-2)会进入负数无限递归", "2": "基准应返回n", "5": "主函数应输出fib(n)"},
                "minimal_fix": {"1": "n == 0 -> n <= 1", "2": "1 -> n", "5": "fib(n - 1) -> fib(n)"},
                "exposing_case": "第6项",
            },
        ],
    },
    {
        "id": "C22",
        "category": "函数与递归",
        "title": "函数实现整数幂计算",
        "template": (
            "#include <stdio.h>\n"
            "long long power(int base, int exp) {\n"
            "    long long res = /*[1]*/;\n"
            "    for (int i = 0; /*[2]*/; i++) {\n"
            "        res = /*[3]*/;\n"
            "    }\n"
            "    return /*[4]*/;\n"
            "}\n"
            "int main(void) {\n"
            "    int a, b;\n"
            "    if (scanf(\"%d %d\", &a, &b) != 2) return 0;\n"
            "    printf(\"%lld\\n\", /*[5]*/);\n"
            "    return 0;\n"
            "}\n"
        ),
        "references": {"1": "1", "2": "i < exp", "3": "res * base", "4": "res", "5": "power(a, b)"},
        "cases": [
            {"label": "2的5次方", "stdin": "2 5\n", "expected": "32"},
            {"label": "0次方", "stdin": "7 0\n", "expected": "1"},
            {"label": "3的4次方", "stdin": "3 4\n", "expected": "81"},
        ],
        "attempts": [
            {
                "group": "A", "wrong_slots": [1],
                "overrides": {"1": "0"},
                "error_types": ["变量初始化错误"],
                "reasons": {"1": "累乘初值必须为1，写成0结果恒为0"},
                "minimal_fix": {"1": "0 -> 1"},
                "exposing_case": "2的5次方",
            },
            {
                "group": "B", "wrong_slots": [2, 3],
                "overrides": {"2": "i <= exp", "3": "res + base"},
                "error_types": ["大于等于与大于混淆", "累加、累减错误"],
                "reasons": {"2": "循环次数应为exp次(i<exp)", "3": "幂运算应累乘res*base而非相加"},
                "minimal_fix": {"2": "i <= exp -> i < exp", "3": "res + base -> res * base"},
                "exposing_case": "2的5次方",
            },
            {
                "group": "C", "wrong_slots": [1, 2, 5],
                "overrides": {"1": "base", "2": "i <= exp", "5": "power(b, a)"},
                "error_types": ["变量初始化错误", "大于等于与大于混淆", "函数参数及返回值错误"],
                "reasons": {"1": "res初值应为1（尤其exp=0时）", "2": "应为i<exp", "5": "实参顺序写反了(a, b)"},
                "minimal_fix": {"1": "base -> 1", "2": "i <= exp -> i < exp", "5": "power(b, a) -> power(a, b)"},
                "exposing_case": "2的5次方",
            },
        ],
    },
]
