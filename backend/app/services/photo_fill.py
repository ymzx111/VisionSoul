"""Read photo fill evidence from the same model reply as the complete solution."""
from dataclasses import dataclass, field, replace
import json
import logging
import sys
import re
from time import perf_counter
from typing import Callable, Iterable
import tokenize
from io import StringIO

from app.core.config import Settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_analysis import (
    Language, MAX_BLANKS, MAX_RUNS, TEMPLATE_TOKEN, analyze_fill, filled_source, marker_matches, run_summary, template_blanks,
)
from app.services.fill_review import evidence_text, whole_outline, wrong_explanation
from app.services.fill_presentation import ReviewSections, compact_review
from app.services.python_sandbox import PythonCheck, PythonTest, run_python_sandbox
from app.services.source_files import FENCE_BLOCK, TASK_CHECKLIST_LINE, parse_generated_code_or_infer, strip_repeated_checklist


IMAGE_FILL_TASK = """本轮附有题目图片。若图片是 C 或 Python 代码填空题，仍按完整题规范交付正确源码、中文注释、自测和四段讲解，即使图片只有部分作答或完全空白。
只输出一份填空资料。原答逐字保留缩进与错误，references 逐空取自最终修正版，不重复抄写整份原答。除题面确有的空外错误外，保留输入语句、变量、循环起点和输出顺序，不额外重写函数或增加防御分支。空外修复仅在修正版和讲解中说明，不回写原答。
多图时，存疑空位的 anchors.region 必须注明随图给出的原图号和位置（如 图2右栏下方），普通题在 [需看清画面] 同一行写图号与位置。不要用空号代替图号，来源不明时不要猜图号。
先用当前精度读图，读清就直接交付，不主动要求高清。若普通完整题缺少会改变答案的题面字符，先写 [需确认题意]，再单独一行写 [需看清画面] 并指出具体位置，系统会按需复核一次；纯语义歧义不写画面标记。填空题的局部存疑仍只记入 uncertain，已读清的骨架、作答和整题解法照常输出，不因一空阻断整题。
先判断版面，再读代码。双栏或多栏题面按每栏从上到下分别读取，结合函数、缩进和原空号连接代码；不要把同一高度的左右两行拼成一行。学生手写作答与印刷骨架分开识读，0/O、1/l、负号、星号、&、< 与 <= 重点核对。保留非连续和乱序编号，不按视觉位置擅自重编号。局部读不清时仅将该空加入 uncertain，其余清晰作答继续保留。anchors 可加 region（例如左栏中部、右下手写作答区），便于只定位存疑处。anchors.line 如填写，应使用合并后完整代码的行号；页面或栏内的位置只写入 region。
转写与解题分开处理：先逐字转写骨架，空位外严禁补值、插入分号或改语句。例如 int count = /*[2]*/; 不可变成 int count = 0; /*[2]*/;。图中不完整的学生作答也保留原样。语法错误不等于识读不确定：能读清的 `0 +`、`i < / 3` 或 `*(p + / i)` 均原样放入 answers，不因语法不合法放入 uncertain。实际输出、退出码、试跑结论及错空数量由后端实测填写，不要在讲解里猜测或声称已运行。
保留原有 [题意核对] 的六个中文键，它是独立清单，不可混入填空字段。无输入题的「字段分隔符」写「无」，「输入样例结构」写「不适用」。在该清单后、文件名之前额外输出一行 [图片填空] 加另一份 JSON。只在图片是填空题时输出，普通完整题不要加此行。若同时上传了空白题图与另一张作答/错码图，也属于代码填空题，必须输出 [图片填空]，将题图骨架写入 template、将作答/错码图对应各空的填写内容写入 answers。示例：[图片填空]{"language":"c","template":"原始代码骨架，含 /*[1]*/ 和 /*[2]*/","answers":{"1":"图片中可确认的作答"},"uncertain":[2],"references":{"1":"参考片段","2":"参考片段"}}
template 尽量逐字保留空位外的原始代码、换行和缩进，用 JSON 转义换行；C 用 /*[编号]*/，Python 用 ___编号___。空位不可写在引号内：若题图空位位于字符串内部（如 printf("_____\n");），应将整个字符串参数设为该空位（如 printf(/*[5]*/);），并在 answers/references 中填写带引号的完整字符串（如 "\"相等\\n\""）。保留原有编号，无编号时按顺序编号。answers 只写图中能确认或用户明确补充的原作答，必须逐字照抄图片里的真实写法（包括写反的 < / >、写错的变量名 a / b、语法错误等），严禁把修正版或正确答案抄进 answers；空白用空对象，勿把题目印刷文字、猜测或参考片段当作作答。uncertain 只列需用户确认的编号（字迹或是否填过不清楚），不把明确空白列为存疑；不要为局部存疑停下整题。若用户补充或更正存疑空位，按最新作答重新交付和验证。references 写与本轮修正版一致、可直接代入骨架的最小片段；修正版须只替换空位并加注释，其他语句不改。骨架无法可靠恢复时也输出此标记，可把 template 留空，继续正常交付。已有可读题意就构造最小自测并给出预期，不声称你已实跑。
已填代码若用行尾 // 填空题①、// 填空2、# 空3、# (4) 等标空，按标注编号（①至⑩对应1至10）提取该行学生已填片段，原样放入 answers。C 行尾已作答题在 template 中原样保留代码与行尾标号；其他题型使用编号占位符。例如 i++ // 填空题④ 应转为 /*[4]*/，answers["4"] 为 i++，若缺分号则仅在 references["4"] 写 i++;。无法确定片段范围时标 uncertain，不得猜测原答。
缺失符号不得移入 template。
逐空比较 answers 与 references。若两者不同，visionsoul-cases 必须至少包含一组能暴露原答与参考答案输出差异的非对称区分用例，expected 按题意独立计算。统计大小写须测大写数 != 小写数（如 Abb，大写 1、小写 2），比较大小须分别测 a < b 与 a > b，不能只测相等或对称输入。若有语法错，按仅修复语法后仍保留原逻辑的情况设计区分用例，不改写 answers。若写法等价，不得虚构输出差异。
JSON 另加 version:2、visible_ids（图中全部空号）和 anchors。anchors 按空号记录从图片独立读到的该行原文，例如 "anchors":{"2":{"line":4,"text":"    int count = /*[2]*/;"}}。不要从修正版反推骨架。输出前核对图中编号、骨架与 anchors 一致，参考片段代入后与完整源码逐语句相同。
多张代码截图可能上下半页倒序，先找到 #include 和 main 所在首页，再按声明和数据流拼接。仔细辨认每行末尾小号圈码，①②③④⑤分别为1、2、3、4、5，不能从上传首图的末尾编号开始续编。已填行尾标号题优先用以下特例：C 行尾标号题 template 保留原语句与原标号，不在语句后追加占位符。其余题型按原有占位符规则。answers 必须同时列出每个标号的原片段，if 只取括号内条件，赋值只取右值，行尾标号的 printf 单空须逐字抄录整个 printf 语句（包含原格式串、参数和分号），即使格式符与变量类型不匹配也不能提前改正，修正仅写入 references 和修正版；若同一行双空，则依次取带引号的整个格式串和逗号后的完整表达式。anchors.text 必须先独立逐字抄写该行学生原文（含真实运算符和变量名，不含占位符）。先抄 anchors，接着从 anchors 提取 answers，最后才写 references。最重要的是学生原答可以是错误代码，不要把正确写法替换进原答。references 与 answers 严格同一范围，正确空照抄原答，禁止在一个空中追加整段循环或重复输出。空外错误仅在完整修正版更正。自测必须包含程序实际打印的所有输入提示。若题目要求数组逆序，交换循环只遍历前半，原题即使写错也保留在 template。若要求判断长度 n 的奇偶，按输入的 n 本身核算，禁止把元素当成长度。数组综合题自测尽量覆盖不对称边界，如首元素最大、末元素最小、奇偶数量不同。严格保留提示文字和空格。"""
SLOT_CONTEXT_TASK = """
先按题干核对统计对象、端点与排序方向，不从错答推断题意。自拟小样例逐项计数，分组先合计再比较，反向核对预期和样例名；题意清单、源码和预期必须一致。
沿代码基线逐个核对行尾标号与原行，倾斜时不能按水平高度猜行；原答保留错误缩进。相邻空的参考语句分别填写，不要挤在上一空。
逐空假设仅该空换回原答，合并区分用例，不另列推算表。
首尾互换、漏端点或排序同分时，至少一组应能区分错误逻辑，不要用程序输出反推预期。
在同一个填空对象中追加 contexts，按原空号给已读清且原答与参考不同的每一空写上下文分析。
格式 "contexts":{"1":"中文分析"}，值为纯文本，引用代码用反引号。
不限定题型。沿实际代码追踪该值从哪里来、这一空改变了什么、下一步谁使用它。用 2 句通俗中文（约 60 字）引用真实变量或函数名，解释原写法的具体影响和改法依据。
若涉及递归、容器或函数调用，按本题说明终止条件、有效范围或参数与返回值的关系。异常风险须说明触发条件，不能把推测写成运行事实。
不要复述修改建议、泛泛要求读者检查，禁止声称实测、报告具体输出、退出码、空号或判定。无把握时省略，不影响代码交付。"""
IMAGE_FILL_TASK += SLOT_CONTEXT_TASK
IMAGE_FILL_TASK += (
    "\n行尾填空标号前已有代码就是学生原答，不能留空。逐字核对数字和单、双等号。"
    "同一 printf 标两个空时，按顺序分别提取带引号的格式串和输出表达式。"
    "读入校验不算错答；平均值须计入首项，避免整数除法，独立核算小数。"
    "\nC 填空题原答只在转写资料里保留。交付源码必须代入 references，不能按‘保留原答’要求交付错码。"
    "有标准输入时必附 visionsoul-cases，按题意独立手算每行 expected，不得照抄原答输出；单个整数的字段分隔符写空白。"
    "\n已作答的 C 或 Python 行尾单空题必须采用原码模式，严禁把单个数字（如 2、1）或孤立符号抠作空位而把运算符（/、//、%、/=、%=、<、>）留在模板外。"
    "JSON 首先写 raw_source 代替 template，"
    "完整照抄学生代码、原始缩进及 // 填空题① 或 # 填空题① 等标记，禁止提前改正格式符、运算符、冒号、缩进层级和类型。"
    "Python 代码块头（if/elif/else/for/while/def 冒号行）的下一行必须按图片中实际左边界相对上一行的对齐位置逐空格抄录进 raw_source 和 anchors；若图中该行与上一行块头左端对齐（缺少缩进），严禁擅自补齐缩进，只在 references 和修正版中更正缩进。"
    "然后列 visible_ids、anchors 和 uncertain，answers 可省略，由本机按标号提取。"
    "最后 references 逐号给出修正后的完整标号行，正确行照抄。特别核对 printf 引号中的原始占位符与实参类型。"
    "空白、同行多空或行内占位题仍按原协议。"
    "\n独立判断题意与排序方向：必须以输出标签和变量语义为准（如输出 a[0] 为最小值、a[n-1] 为最大值或使用 min_i 时为升序，反之降序），"
    "严禁顺着学生可能写反的 < / > 倒推题意。原样保留 printf 与 print 提示语中的中英文冒号与空格，references 中不要附带 // 或 # 说明注释。"
    "\n设计 visionsoul-cases 时优先使用 3～4 个小整数或 3～5 个字符的极简非对称输入，填写 expected 前必须按修正版逐行演算每一项输出，严禁估算。"
    "\n涉及递归函数时须核查终止条件是否覆盖全部递推落点（如含 f(n-2) 时须覆盖 n <= 1 或 n <= 2，不能只判 n == 0 或 n == 1 导致无限递归），"
    "逐一核对二分查找分支方向（升序时 a[mid] < key 才令 left = mid + 1）与循环上界（如前 n 项和须 i <= n），严禁把错条件或死循环原答照抄进 references 与修正版。"
    "\n本机已支持常见简单统计的独立核算（如单值最值/和/阶乘/最大公约数、数组整除统计/均值与高于均值人数/最值下标、明确排序前后的偶数下标之和、字符串大小写与数字元音计数、起止年份闰年与总天数、二维矩阵每行最值之和与全局最值）。"
    "先完成原有输出。若自拟样例涉及本地简单统计无法可靠覆盖的多步计算，可在末尾追加唯一的 ```visionsoul-verifier 专用块，内容为简短 Python 程序。"
    "仅依据题面，从标准输入读取数据，用不同于主解的直接算法计算待核对结果。不要翻译修正版、抄 expected、硬编码样例、读写文件或联网。"
    "简单题、可靠标准样例或语义不明时省略。不要省略原有测试和讲解。"
)
PHOTO_FILL_LINE = re.compile(r"^[ \t]*\[图片填空\][ \t]*[:：]?[ \t]*", re.M)
_SPACED_C_MARKER = re.compile(r"/\*\s*\[\s*([1-9]\d{0,2})\s*\]\s*\*/", re.ASCII)
_ALT_BLANK_MARKERS = (
    re.compile(r"/\*\s*(?:填空|空位?|第)?\s*[\[(（]?\s*([1-9]\d{0,2})\s*[\])）]?\s*空?\s*\*/"),
    re.compile(r"_{2,}\s*(?:填空|空位?|第)?\s*[\[(（]?\s*([1-9]\d{0,2})\s*[\])）]?\s*空?\s*_{2,}"),
    re.compile(r"_{3,}\s*(?:填空|空位?|第)?\s*[\[(（]\s*([1-9]\d{0,2})\s*[\])）]\s*空?"),
    re.compile(r"(?:填空|空位?|第)?\s*[\[(（]\s*([1-9]\d{0,2})\s*[\])）]\s*空?\s*_{3,}"),
)
_BARE_UNDERLINE = re.compile(r"(?<![A-Za-z0-9_])_{3,}(?![A-Za-z0-9_])")
_SLOT_KEY = re.compile(r"(?:(?:填空题?|空位?|第)\s*)?(?:[\[(（]\s*)?([1-9][0-9]{0,2})(?:\s*[\])）])?(?:\s*空)?")
_CIRCLED = {ord("①") + i: str(i + 1) for i in range(20)}
_END_LABEL = re.compile(
    r"(?://|#)[ \t]*(?=[填空第①-⑳\[(（])(?:(?:填空题?|空位?|第)[ \t]*)?(?:[\[(（][ \t]*)?"
    r"([1-9][0-9]{0,2}|[①-⑳])(?:[ \t]*[\])）])?(?:[ \t]*空)?[ \t]*$", re.M
)
_FENCED_PHOTO_FILL = re.compile(r"^[ \t]*\[图片填空\][ \t]*[:：]?[ \t]*\r?\n[ \t]*```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*```[ \t]*\r?\n?", re.M | re.I)
_MISSING_FILL_SIGNAL = re.compile(
    r"(?://|#)\s*(?:填空|填|空位?)\s*[1-9]|填空题|补全程序|(?:题面|程序中)的?\s*\d+\s*个空|第\s*[1-9]\s*空"
)
logger = logging.getLogger(__name__)


def looks_like_missing_photo_fill(reply: str, message: str = "") -> bool:
    """判断讲解回复或提问是否明显指向代码填空题，但模型漏输出了 [图片填空]。"""
    return bool(_MISSING_FILL_SIGNAL.search(reply) or _MISSING_FILL_SIGNAL.search(message or ""))


def _normalize_slot_keys(data: dict) -> None:
    """Normalize IDs only, never digits in source or student answers."""
    for field in ("answers", "references", "anchors"):
        mapping = data.get(field)
        if not isinstance(mapping, dict):
            continue
        normalized = {}
        for key, value in mapping.items():
            match = _SLOT_KEY.fullmatch(key.strip().translate(_CIRCLED))
            number = match[1] if match else key
            if number in normalized and normalized[number] != value:
                raise ValueError("同一空号存在冲突的转写")
            normalized[number] = value
        data[field] = normalized
    for field in ("visible_ids", "uncertain"):
        if isinstance(data.get(field), list):
            data[field] = [n.translate(_CIRCLED) if isinstance(n, str) else n for n in data[field]]


_UNNUMBERED_END_LABEL = re.compile(r"[ \t]*(?://|#)[ \t]*填空题?[ \t]*(?=$|\r?\n)")


def _recover_end_labels(text: str, language: Language, answers: dict, data: dict) -> str:
    """Only replace an unambiguous original answer on its own labelled line."""
    if language == "c":
        # OCR sometimes wraps the line number in a second comment: // /*[1]*/.
        # Only normalize actual line comments, never strings or executable code.
        def normalize_label(token):
            match = re.fullmatch(r"//[ \t]*/\*\[([1-9]\d{0,2})\]\*/[ \t]*", token[0])
            if match and match[1] in answers:
                return f"// [{match[1]}]"
            return token[0]

        text = TEMPLATE_TOKEN["c"].sub(normalize_label, text)
    marked = {int(m[1] or m[2]) for m in marker_matches(text, language)}
    if not _END_LABEL.search(text):
        # 兼容模型漏抄行尾圆圈数字、只写了 `// 填空题` 的情况：当数量与 answers 一致时按序编号。
        unnumbered = list(_UNNUMBERED_END_LABEL.finditer(text))
        if unnumbered and len(unnumbered) == len(answers):
            idx = 0

            def _add_seq(m: re.Match) -> str:
                nonlocal idx
                idx += 1
                prefix = "//" if "//" in m[0] else "#"
                return f" {prefix} 填空题{idx}"

            text = _UNNUMBERED_END_LABEL.sub(_add_seq, text)
        else:
            return text
    # A whole quoted fragment can be an answer, but never cut inside a literal or comment.
    interior = set()
    for token in TEMPLATE_TOKEN[language].finditer(text):
        interior.update(range(token.start() + 1, token.end()))
    edits = []
    for label in _END_LABEL.finditer(text):
        if label.start() in interior:
            continue
        number = label[1].translate(_CIRCLED)
        if int(number) in marked:
            start = text.rfind("\n", 0, label.start()) + 1
            if any((m[1] or m[2]) == number for m in marker_matches(text[start:label.start()], language)):
                edits.append((label.start(), label.end(), ""))
            continue
        value = answers.get(number)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_SNIPPET_LENGTH:
            continue
        start = text.rfind("\n", 0, label.start()) + 1
        code = text[start:label.start()].rstrip()
        if language == "python" and _is_python_blank_placeholder(code.strip()):
            indent = code[:len(code) - len(code.lstrip(" \t"))]
            edits.append((start, label.end(), indent + f"___{number}___"))
            answers.pop(number, None)
            continue
        answer = _END_LABEL.sub("", value).strip() if language == "python" else value.strip()
        if language == "c" and code.strip().startswith("printf"):
            args = re.fullmatch(r'printf\s*\(\s*"([^"]*)"\s*,\s*(\w+)\s*\)\s*;', code.strip())
            # A quoted format slot is lifted after labels on real statements.
            if args and args[1] == f"/*[{number}]*/":
                edits.append((label.start(), label.end(), ""))
                continue
            partial = re.fullmatch(r'(%[^"]*)"\s*,\s*(\w+)', answer)
            if args and (re.fullmatch(re.escape(args[1]) + r",\s*" + re.escape(args[2]), answer)
                         or (partial and args[1].endswith(partial[1]) and partial[2] == args[2])):
                refs = data.get("references")
                if isinstance(refs, dict) and refs.get(number) == answer:
                    refs[number] = args[2]
                answer = answers[number] = args[2]
        pattern = (r"(?<!\w)" if re.match(r"\w", answer) else "") + re.escape(answer)
        if re.match(r"\w", answer[-1]):
            pattern += r"(?!\w)"
        hits = [m for m in re.finditer(pattern, code)
                if start + m.start() not in interior and start + m.end() not in interior]
        marker = f"/*[{number}]*/" if language == "c" else f"___{number}___"
        refs_map = data.get("references")
        py_ref = refs_map.get(number) if isinstance(refs_map, dict) else None
        # Python 行尾标号题：若原答在标注行无法唯一命中（如重复数字、中英文冒号差异），
        # 或参考答案是整行语句而原答仅截取片段，则安全提升为同粒度的整行空位并保留缩进。
        py_full_stmt_ref = (
            language == "python" and isinstance(py_ref, str) and py_ref.strip()
            and _looks_like_python_full_stmt(py_ref.strip())
            and _python_line_tokens(code.strip()) != _python_line_tokens(answer)
        )
        if len(hits) == 1 and not py_full_stmt_ref:
            hit = hits[0]
            edits.append((start, label.end(), code[:hit.start()] + marker + code[hit.end():]))
        elif language == "python" and code.strip() and len(code.strip()) <= MAX_SNIPPET_LENGTH:
            indent = code[:len(code) - len(code.lstrip(" \t"))]
            line_body = code.strip()
            answers[number] = line_body
            if isinstance(refs_map, dict) and isinstance(py_ref, str) and py_ref.strip():
                refs_map[number] = _wrap_python_ref(line_body, py_ref)
            edits.append((start, label.end(), indent + marker))
        else:
            # The model sometimes writes the solution into the skeleton. Recover only
            # when replacing that exact reference reconstructs the original anchor.
            refs, anchors = data.get("references"), data.get("anchors")
            ref = refs.get(number) if isinstance(refs, dict) else None
            anchor = anchors.get(number) if isinstance(anchors, dict) else None
            # The model sometimes copies the corrected RHS into both fields
            # while the numbered assignment still shows a different array read.
            if (language == "c" and not hits and not anchor and ref == answer
                    and re.fullmatch(r"[A-Za-z_]\w*", answer)):
                assignment = re.fullmatch(
                    r"\s*(\w+)\s*\[[\w +\-]+\]\s*=\s*(\1\s*\[\s*\w+\s*\])\s*;\s*", code)
                if assignment and isinstance(data.get("uncertain", []), list):
                    data.setdefault("uncertain", []).append(int(number))
                    edits.append((start, label.end(), code[:assignment.start(2)] + marker
                                  + code[assignment.end(2):]))
                    continue
            raw = anchor.get("text") if isinstance(anchor, dict) else None
            if (not hits and language == "c" and isinstance(raw, str) and isinstance(ref, str)
                    and ref.strip() and code.count(ref) == 1 and start + code.index(ref) not in interior):
                observed = _anchor_line(raw, number, language)
                if (answer in observed and source_tokens(observed, language) ==
                        source_tokens(code.replace(ref, answer), language)):
                    edits.append((start, label.end(), code.replace(ref, marker)))
                    continue
            raise ValueError(f"空位 [{number}] 的原答无法在标注行唯一匹配")
    for start, end, replacement in reversed(edits):
        text = text[:start] + replacement + text[end:]
    return text


def _normalize_blank_markers(text: str, language: Language) -> str:
    """将常见题图空位写法（如 /*(1)*/、/* 填空1 */、____(1)____、裸下划线等）规范为标准占位符。"""
    if language == "c":
        text = _SPACED_C_MARKER.sub(r"/*[\1]*/", text)
    if next(marker_matches(text, language), None):
        return text
    replacement = r"/*[\1]*/" if language == "c" else r"___\1___"
    for pattern in _ALT_BLANK_MARKERS:
        text = pattern.sub(replacement, text)
    if not next(marker_matches(text, language), None) and _BARE_UNDERLINE.search(text):
        counter = 0

        def _number_bare(_: re.Match) -> str:
            nonlocal counter
            counter += 1
            return f"/*[{counter}]*/" if language == "c" else f"___{counter}___"

        text = _BARE_UNDERLINE.sub(_number_bare, text)
    return text


_PRINTF_NEWLINE = re.compile(
    r'\bprintf\s*\(\s*(?P<q>")?(?P<slot>/\*\[[1-9]\d{0,2}\]\*/|_{3,})(?(q)(?:\\n|\n)"|\\n)\s*\)'
)


def _normalize_printf_slot(text: str, missing: set[int]) -> str:
    """Recover a fixed newline printed outside the blank, including a missing pair of quotes."""
    def replace_call(match: re.Match) -> str:
        slot = match["slot"]
        if slot.startswith("_"):
            if len(missing) != 1:
                return match[0]
            slot = f"/*[{next(iter(missing))}]*/"
        return f'printf("{slot}\\n")'

    return _PRINTF_NEWLINE.sub(replace_call, text)


def _lift_quoted_blanks(template: str, language: Language, data: dict) -> tuple[str, dict]:
    """当模型将空位写在字符串字面量内（如 printf("/*[5]*/\\n");）且该空号在答案/参考/visible_ids 中声明时，自动提升为整串空位。"""
    existing = {int(m[1] or m[2]) for m in marker_matches(template, language)}
    declared: set[int] = set()
    raw_ids = data.get("visible_ids")
    if isinstance(raw_ids, list):
        for n in raw_ids:
            if type(n) is int:
                declared.add(n)
            elif isinstance(n, str) and n.isdecimal():
                declared.add(int(n))
    for field_name in ("answers", "references"):
        mapping = data.get(field_name)
        if isinstance(mapping, dict):
            for raw_key in mapping:
                m = _SLOT_KEY.fullmatch(str(raw_key).strip())
                if m:
                    declared.add(int(m[1]))
    missing = declared - existing
    if language == "c":
        template = _normalize_printf_slot(template, missing)
        missing = declared - {int(m[1] or m[2]) for m in marker_matches(template, language)}
    if not missing:
        return template, data

    marker_pat = re.compile(r"/\*\[([1-9]\d{0,2})\]\*/" if language == "c" else r"___([1-9]\d{0,2})___", re.ASCII)
    lifted: dict[int, tuple[str, str, str]] = {}

    def _replace_quoted(tok: re.Match) -> str:
        raw = tok[0]
        if len(raw) < 2 or raw[0] not in ('"', "'") or raw[-1] != raw[0]:
            return raw
        inner_matches = list(marker_pat.finditer(raw, 1, len(raw) - 1))
        if len(inner_matches) != 1:
            return raw
        slot = int(inner_matches[0][1])
        if slot not in missing:
            return raw
        quote = raw[0]
        prefix = raw[1:inner_matches[0].start()]
        suffix = raw[inner_matches[0].end():-1]
        lifted[slot] = (quote, prefix, suffix)
        return f"/*[{slot}]*/" if language == "c" else f"___{slot}___"

    new_template = TEMPLATE_TOKEN[language].sub(_replace_quoted, template)
    if not lifted:
        return template, data

    updated = dict(data)
    for field_name in ("answers", "references"):
        mapping = updated.get(field_name)
        if isinstance(mapping, dict):
            new_map = dict(mapping)
            for raw_key, val in mapping.items():
                m = _SLOT_KEY.fullmatch(str(raw_key).strip())
                if m and int(m[1]) in lifted and isinstance(val, str) and val.strip():
                    quote, prefix, suffix = lifted[int(m[1])]
                    stripped = val.strip()
                    quoted = len(stripped) >= 2 and stripped[0] == quote and stripped[-1] == quote
                    if language == "c" and quote == '"' and not prefix and suffix == r"\n":
                        # The template owns the newline. The model may supply the inner text
                        # or the entire literal, with or without that same fixed suffix.
                        inner = stripped[1:-1] if quoted else val
                        if '"' not in inner:
                            if inner.endswith("\n"):
                                inner = inner[:-1] + r"\n"
                            elif not inner.endswith(r"\n"):
                                inner += r"\n"
                            new_map[raw_key] = f'"{inner}"'
                            continue
                    if not quoted:
                        new_map[raw_key] = f"{quote}{prefix}{val}{suffix}{quote}"
            updated[field_name] = new_map
    anchors = updated.get("anchors")
    if isinstance(anchors, dict):
        new_anchors = {}
        for k, v in anchors.items():
            if isinstance(k, str) and k.isdecimal() and int(k) in lifted and isinstance(v, dict) and isinstance(v.get("text"), str):
                text = _normalize_printf_slot(v["text"], missing) if language == "c" else v["text"]
                new_anchors[k] = {**v, "text": TEMPLATE_TOKEN[language].sub(_replace_quoted, text)}
            else:
                new_anchors[k] = v
        updated["anchors"] = new_anchors
    return new_template, updated
MAX_TEMPLATE_LENGTH = 16_000
MAX_SNIPPET_LENGTH = 1_000


def blank_labels(numbers: Iterable[int]) -> str:
    return "、".join(f"[{number}]" for number in sorted(numbers))


@dataclass(frozen=True)
class PhotoFill:
    language: Language
    template: str
    answers: dict[int, str]
    uncertain: frozenset[int]
    references: dict[int, str]
    numbers: frozenset[int]
    problem: str | None = None
    regions: dict[int, str] = field(default_factory=dict)
    contexts: dict = field(default_factory=dict)

    @property
    def blocked(self):
        if (self.language == "c" and self.answers and not self.missing and not self.uncertain
                and self.problem == "参考片段无法还原为可核对的完整源码。"):
            return False
        return bool(self.problem and self.problem != "参考片段代入后与修正版的骨架语句不一致。")

    @property
    def missing(self) -> frozenset[int]:
        return self.numbers - self.answers.keys() - self.uncertain

    @property
    def notice(self) -> str:
        if self.problem and not self.blocked and self.answers:
            return "修正版与参考填入后的代码存在空外差异，原答按题面单独核验。"
        if self.problem:
            return "原答转写待核对：" + self.problem + " 整题解法继续验证。"
        positions = "、".join(f'[{number}]' + (f'（{self.regions[number]}）' if number in self.regions else '')
                             for number in sorted(self.uncertain))
        return f"请核对题面里的空位 {positions}。整题解法和自测继续。" if self.uncertain else ""


def source_tokens(source: str, language: Language):
    if language == "c":
        clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], source)
        return re.findall(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|==|!=|<=|>=|\+\+|--|&&|\|\||<<|>>|\+=|-=|\S', clean)
    return [(token.type, token.string) for token in tokenize.generate_tokens(StringIO(source).readline)
            if token.type not in {tokenize.COMMENT, tokenize.NL, tokenize.ENDMARKER}]


def _comparison_print(tokens: list[str], start: int):
    """Read only 'if (x > y) printf(format, x);' with optional braces."""
    head = tokens[start:start + 6]
    if len(head) != 6 or head[:2] != ["if", "("] or head[5] != ")" or head[3] not in ("<", ">"):
        return None
    left, op, right = head[2:5]
    if not (left.isidentifier() and right.isidentifier() and left != right):
        return None
    pos = start + 6
    braced = tokens[pos:pos + 1] == ["{"]
    pos += int(braced)
    body = tokens[pos:pos + 7]
    if (len(body) != 7 or body[:2] != ["printf", "("] or not body[2].startswith('"')
            or body[3] != "," or body[4] not in (left, right) or body[5:] != [")", ";"]):
        return None
    pos += 7
    if braced:
        if tokens[pos:pos + 1] != ["}"]:
            return None
        pos += 1
    smaller, larger = (left, right) if op == "<" else (right, left)
    return (smaller, larger, body[2], body[4]), pos


def _comparison_key(tokens: list[str]):
    """Only reorder disjoint, side-effect-free comparisons together with their print bodies."""
    if tokens.count("if") != 2 or "define" in tokens or "volatile" in tokens:
        return None
    start = tokens.index("if")
    first = _comparison_print(tokens, start)
    if not first or tokens[first[1]:first[1] + 1] != ["else"]:
        return None
    second = _comparison_print(tokens, first[1] + 1)
    if not second or first[0][:2] != second[0][:2][::-1]:
        return None
    tail = tokens[second[1]:]
    # The equality case may also have braces around its single literal printf.
    if (len(tail) >= 8 and tail[:4] == ["else", "{", "printf", "("] and tail[4].startswith('"')
            and tail[5:8] == [")", ";", "}"]):
        tail = ["else", *tail[2:7], *tail[8:]]
    return tokens[:start], sorted((first[0], second[0])), tail


def _guarded_input(tokens: list[str], i: int) -> tuple[list[str], int] | None:
    """Only discard an immediate failure return, preserving the complete input call."""
    if tokens[i:i + 2] != ["if", "("] or i == 0 or tokens[i - 1] not in ("{", ";", "}"):
        return None
    negated = tokens[i + 2:i + 3] == ["!"]
    start = i + 2 + int(negated)
    if tokens[start:start + 2] not in (["scanf", "("], ["fgets", "("]):
        return None
    depth = 1
    pos = start + 2
    while pos < len(tokens) and depth:
        if tokens[pos] in (";", "{", "}"):
            return None
        depth += (tokens[pos] == "(") - (tokens[pos] == ")")
        pos += 1
    call = tokens[start:pos]
    if depth or len(call) < 5:
        return None
    if call[0] == "scanf":
        count = call.count(",")
        fmt = call[2].replace("%%", "")
        if (negated or not count or not fmt.startswith('"') or fmt.count("%") != count
                or "%*" in fmt or "%n" in fmt or tokens[pos:pos + 2] != ["!=", str(count)]):
            return None
    elif not negated and tokens[pos:pos + 2] not in (["==", "NULL"], ["==", "0"]):
        return None
    pos += 0 if negated else 2
    if tokens[pos:pos + 1] != [")"]:
        return None
    braced = tokens[pos + 1:pos + 2] == ["{"]
    pos += 1 + int(braced)
    if tokens[pos:pos + 3] not in (["return", "1", ";"], ["return", "0", ";"]):
        return None
    if braced and tokens[pos + 3:pos + 4] != ["}"]:
        return None
    return [*call, ";"], pos + 3 + int(braced)


def _unwrap_input_checks(tokens: list[str]) -> list[str]:
    result = []
    i = 0
    while i < len(tokens):
        if guard := _guarded_input(tokens, i):
            call, i = guard
            result.extend(call)
        else:
            result.append(tokens[i])
            i += 1
    return result


def _normalize_input_loops(tokens):
    """Ignore optional braces only around one input statement in a for loop."""
    result = []
    i = 0
    while i < len(tokens):
        if tokens[i:i+2] == ["for", "("]:
            depth = 1
            j = i + 2
            while j < len(tokens) and depth:
                depth += (tokens[j] == "(") - (tokens[j] == ")")
                j += 1
            if not depth and tokens[j:j+2] == ["{", "scanf"]:
                end = next((k for k in range(j+2, len(tokens)) if tokens[k] in (";", "{", "}")), len(tokens))
                if tokens[end-1:end+2] == [")", ";", "}"]:
                    result.extend(tokens[i:j] + tokens[j+1:end+1])
                    i = end + 2
                    continue
        result.append(tokens[i])
        i += 1
    return result


def _gets_array(tokens: list[str]) -> tuple[int, str, str] | None:
    """Recognize a standalone gets on a fixed char array, never a pointer or macro."""
    if tokens.count("gets") != 1 or "define" in tokens:
        return None
    start = tokens.index("gets")
    if not start or tokens[start - 1] not in ("{", ";", "}") or start + 5 > len(tokens):
        return None
    name = tokens[start + 2]
    if not name.isidentifier() or tokens[start:start + 5] != ["gets", "(", name, ")", ";"]:
        return None
    sizes = [tokens[i + 3] for i in range(start - 5)
             if tokens[i:i + 3] == ["char", name, "["] and tokens[i + 4:i + 6] == ["]", ";"]]
    if len(sizes) != 1 or not re.fullmatch(r"[1-9][0-9]*", sizes[0]) or sizes[0] == "1":
        return None
    return start, name, sizes[0]


def _newline_cleanup(tokens: list[str], name: str, outside: list[str]) -> bool:
    """Accept only a complete, local newline removal idiom. No arbitrary statements."""
    def matches(statement):
        return tokens == source_tokens(statement, "c")

    for newline in (r"\n", r"\r\n"):
        for zero in (r"'\0'", "0"):
            if matches(f'{name}[strcspn({name}, "{newline}")] = {zero};'):
                return True
    if len(tokens) < 2:
        return False
    index = tokens[3] if tokens[0] == "for" and len(tokens) > 3 else tokens[1]
    if not index.isidentifier() or index in outside:
        return False
    last = f"{name}[{index}-1]"
    item = f"{name}[{index}]"
    for kind in ("int", "size_t"):
        for braces in (False, True):
            assign = rf"{last} = '\0';"
            if braces:
                assign = "{ " + assign + " }"
            if matches(rf"{kind} {index} = strlen({name}); if ({index} > 0 && {last} == '\n') {assign}"):
                return True
        stop = rf"if ({item} == '\n') {{ {item} = '\0'; break; }}"
        for step in (f"{index}++", f"++{index}"):
            for condition in (rf"{item} != '\0'", item):
                if matches(f"{kind} {index}=0; while ({condition}) {{ {stop} {step}; }}"):
                    return True
                if matches(f"for ({kind} {index}=0; {condition}; {step}) {{ {stop} }}"):
                    return True
                for body in (f"{step};", f"{{ {step}; }}"):
                    if matches(rf"{kind} {index}=0; while ({condition} && {item} != '\n') {body} {item} = '\0';"):
                        return True
    return False


def _safe_line_read(expected: list[str], actual: list[str]) -> bool:
    original = _gets_array(expected)
    if not original or actual.count("fgets") != 1:
        return False
    start, name, capacity = original
    header = ["#", "include", "<", "string", ".", "h", ">"]
    if ("strlen" in actual or "strcspn" in actual) and "string" not in expected:
        for i in range(start):
            if actual[i:i + len(header)] == header:
                actual = actual[:i] + actual[i + len(header):]
                break
    suffix = expected[start + 5:]
    if actual[:start] != expected[:start] or not suffix or actual[-len(suffix):] != suffix:
        return False
    block = actual[start:-len(suffix)]
    for size in (f"sizeof({name})", f"sizeof {name}", capacity):
        call = source_tokens(f"fgets({name}, {size}, stdin);", "c")
        if block[:len(call)] == call:
            return _newline_cleanup(block[len(call):], name, expected)
    return False


def _normalize_c_nonsemantic(tokens: list[str]) -> list[str]:
    """仅规范化确无语义影响的 C 语法风格：int main(void)->int main()，以及单条简单语句外层冗余花括号。"""
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        # int main(void) -> int main()
        if i + 3 < n and tokens[i] == "main" and tokens[i + 1] == "(" and tokens[i + 2] == "void" and tokens[i + 3] == ")":
            out.extend(["main", "(", ")"])
            i += 4
            continue
        out.append(tokens[i])
        i += 1

    # 仅剥离 if(...)/else/for(...)/while(...) 后紧跟的“单条无嵌套简单语句”外层冗余 { ... ; }
    control_heads = {"if", "else", "for", "while"}
    result: list[str] = []
    i = 0
    n = len(out)
    while i < n:
        if out[i] == "{" and result and (result[-1] == ")" or result[-1] == "else"):
            # 找到匹配的 }，确认内部无嵌套控制流、无嵌套花括号且恰好只有 1 条以 ; 结尾的简单语句
            j = i + 1
            semi_count = 0
            nested = False
            while j < n and out[j] != "}":
                if out[j] in ("{", "}") or out[j] in control_heads:
                    nested = True
                    break
                if out[j] == ";":
                    semi_count += 1
                j += 1
            if not nested and j < n and out[j] == "}" and semi_count == 1 and j > i + 1 and out[j - 1] == ";":
                # 确认前面不是 else if 缺少匹配（避免影响嵌套 if-else 悬挂），仅当下一个 token 不是 else 时安全剥离
                if not (j + 1 < n and out[j + 1] == "else"):
                    result.extend(out[i + 1:j])
                    i = j + 1
                    continue
        result.append(out[i])
        i += 1
    return result


def _same_solution(reference: str, code: str, language: Language) -> bool:
    if language == "python":
        reference = reference.rstrip("\r\n") + "\n"
        code = code.rstrip("\r\n") + "\n"
    expected, actual = source_tokens(reference, language), source_tokens(code, language)
    if expected == actual:
        return True
    if language != "c":
        return False
    if _normalize_c_nonsemantic(expected) == _normalize_c_nonsemantic(actual):
        return True
    key = _comparison_key(expected)
    if key is not None and key == _comparison_key(actual):
        return True
    if "define" in expected or "define" in actual:
        return False
    actual = _unwrap_input_checks(actual)
    return (_normalize_input_loops(expected) == _normalize_input_loops(actual)
            or _normalize_c_nonsemantic(_normalize_input_loops(expected)) == _normalize_c_nonsemantic(_normalize_input_loops(actual))
            or _safe_line_read(expected, actual) or (key is not None and key == _comparison_key(actual)))


def _anchor_tokens(text: str, marker: str, language: Language):
    # Keep the slot location visible even though C tokenization removes comments.
    text = text.strip().replace(marker, "__photo_slot__")
    try:
        return source_tokens(text, language)
    except (SyntaxError, tokenize.TokenError):
        # An incomplete Python line may still be compared literally.
        return text


def _anchor_line(text: str, key: str, language: Language) -> str:
    """Normalize notation on one anchor only, preserving its original slot number."""
    text = text.strip()
    label = _END_LABEL.search(text)
    if label:
        if label[1].translate(_CIRCLED) != key:
            return ""
        text = text[:label.start()].rstrip()
    marker = f"/*[{key}]*/" if language == "c" else f"___{key}___"
    if language == "c":
        def numbered(match):
            slot = _SLOT_KEY.fullmatch(match[1].strip().translate(_CIRCLED))
            return f"/*[{slot[1]}]*/" if slot else match[0]

        text = re.sub(r"/\*([^*/\n]*)\*/", numbered, text)
        text = re.sub(r"___([1-9]\d{0,2})___", r"/*[\1]*/", text)
    # A single bare underline on anchor 4 denotes slot 4, not the first slot of a new template.
    if not next(marker_matches(text, language), None) and len(_BARE_UNDERLINE.findall(text)) == 1:
        if not any(pattern.search(text) for pattern in _ALT_BLANK_MARKERS):
            text = _BARE_UNDERLINE.sub(marker, text)
    return _normalize_blank_markers(text, language)


def _anchor_matches(text: str, line: str, marker: str, answer: str, language: Language,
                    *, fragment_ok: bool = False) -> bool:
    """Compare the marker position or the original filled line, never the reference answer."""
    if not text:
        return False
    observed = _anchor_tokens(text, marker, language)
    if observed == _anchor_tokens(line, marker, language):
        return True
    if not answer or line.count(marker) != 1:
        return False
    if fragment_ok and observed == _anchor_tokens(answer, marker, language):
        return True
    # A statement's semicolon can be included in the filled fragment or printed beside the slot.
    if language == "c" and answer.rstrip().endswith(";") and marker in text:
        text = re.sub(re.escape(marker) + r"\s*;", marker, text)
        if _anchor_tokens(text, marker, language) == _anchor_tokens(line, marker, language):
            return True
    if fragment_ok and text == marker:
        return True
    if next(marker_matches(text, language), None):
        return False
    return _anchor_tokens(text, marker, language) == _anchor_tokens(line.replace(marker, answer), marker, language)


def _recover_unmarked(template: str, language: Language, data: dict) -> str:
    """Locate every original answer before changing any source offsets."""
    answers = data.get("answers")
    if not isinstance(answers, dict) or not answers or _END_LABEL.search(template):
        return template
    if len(answers) > MAX_BLANKS:
        raise ValueError("待恢复的空位过多")
    anchors = data.get("anchors") or {}
    if not isinstance(anchors, dict):
        raise ValueError("空位锚点格式无效")
    lines = template.split("\n")
    # Only complete literals can be answers. Comments and preprocessor directives are not code slots.
    blocked = set()
    comments = set()
    for tok in TEMPLATE_TOKEN[language].finditer(template):
        blocked.update(range(tok.start() + 1, tok.end()))
        if tok[0].startswith(("//", "/*", "#")):
            comments.add(tok.start())
    for token in re.finditer(r"\b\d+\.\d+|\+\+|--|==|!=|<=|>=|&&|\|\||<<|>>|->|[-+*/%&|^]=|//|\*\*", template):
        blocked.update(range(token.start() + 1, token.end()))
    edits = []
    for key, value in answers.items():
        if not re.fullmatch(r"[1-9][0-9]{0,2}", key):
            raise ValueError("待恢复的空号无效")
        if type(value) in (int, float):
            value = str(value)
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_SNIPPET_LENGTH or "\n" in value or "\r" in value:
            raise ValueError(f"空位 [{key}] 缺少可定位的单行原答")
        anchor = anchors.get(key, {})
        if not isinstance(anchor, dict):
            raise ValueError(f"空位 [{key}] 锚点格式无效")
        line = anchor.get("line")
        if isinstance(line, str) and line.isdecimal():
            line = int(line)
        if line is not None and (type(line) is not int or not 1 <= line <= len(lines)):
            raise ValueError(f"空位 [{key}] 锚点行号越界")
        text = anchor.get("text")
        marker = f"/*[{key}]*/" if language == "c" else f"___{key}___"
        if text is not None:
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEMPLATE_LENGTH:
                raise ValueError(f"空位 [{key}] 锚点文本无效")
            text = _anchor_line(text, key, language)
            ids = [m[1] or m[2] for m in marker_matches(text, language)]
            if ids and ids != [key]:
                raise ValueError(f"空位 [{key}] 锚点编号不一致")
        answer = value.strip()
        pattern = (r"(?<!\w)" if re.match(r"\w", answer) else "") + re.escape(answer)
        if re.match(r"\w", answer[-1]):
            pattern += r"(?!\w)"
        hits = []
        for match in re.finditer(f"(?=({pattern}))", template):
            start, end = match.span(1)
            if start in blocked or end in blocked or not comments.isdisjoint(range(start, end)):
                continue
            row = template.count("\n", 0, start) + 1
            if line is not None and row != line:
                continue
            code = lines[row - 1]
            if language == "c" and code.lstrip().startswith("#"):
                continue
            offset = start - template.rfind("\n", 0, start) - 1
            # A trailing // number is Python floor division, not evidence of a slot.
            if language == "python" and line is None and text is None and re.search(r"//\s*\d+\s*$", code):
                continue
            if text is not None and text not in (answer, marker):
                candidate = code[:offset] + marker + code[offset + len(answer):]
                if not _anchor_matches(text, candidate, marker, answer, language, fragment_ok=line is not None):
                    continue
            hits.append((start, end, marker))
            if len(hits) > 1:
                break
        if len(hits) != 1:
            raise ValueError(f"空位 [{key}] 原答匹配多处" if hits else f"空位 [{key}] 原答与代码或锚点不匹配")
        edits.append(hits[0])
    limit = len(template)
    for start, end, marker in sorted(edits, reverse=True):
        if end > limit:
            raise ValueError("原答对应的空位范围重叠")
        template = template[:start] + marker + template[end:]
        limit = start
    return template


def skeleton_problem(data: dict, fill: PhotoFill, doubts: set[int], *, recovered: bool = False,
                     labelled: bool = False) -> str | None:
    if data.get("version") == 2:
        raw_ids = data.get("visible_ids")
        ids = ([int(n) if isinstance(n, str) and n.isdecimal() else n for n in raw_ids]
               if isinstance(raw_ids, list) else None)
        if (not isinstance(ids, list) or any(type(number) is not int for number in ids)
                or len(ids) != len(fill.numbers) or set(ids) != fill.numbers):
            difference = set(ids or []) ^ fill.numbers if isinstance(ids, list) and all(type(n) is int for n in ids) else fill.numbers
            return "图中空号与骨架空号不一致，请核对 " + blank_labels(difference or fill.numbers) + "。"
    # Unmarked recovery already checked every supplied anchor against the original line.
    if data.get("version") == 2 and not recovered:
        anchors = data.get("anchors")
        if not isinstance(anchors, dict):
            anchors = {}
        # A numbered line already pins a uniquely matched original answer.
        lines = fill.template.splitlines()
        for blank in template_blanks(fill.template, fill.language):
            anchor = anchors.get(str(blank.id))
            text = anchor.get("text") if isinstance(anchor, dict) else None
            if not isinstance(text, str):
                if labelled and (blank.id in fill.answers or (fill.language == "python" and not fill.answers)):
                    continue
                doubts.add(blank.id)
                continue
            text = _anchor_line(text, str(blank.id), fill.language)
            marker = fill.template[blank.start:blank.end]
            line = lines[blank.line - 1]
            if fill.language == "c" and len(list(marker_matches(line, "c"))) == 2:
                assembled = line
                for num, value in fill.answers.items():
                    assembled = assembled.replace(f"/*[{num}]*/", value)
                if source_tokens(assembled, "c") == source_tokens(text, "c"):
                    continue
            pinned = labelled or (str(anchor.get("line")) == str(blank.line)
                                  and len(list(marker_matches(line, fill.language))) == 1)
            if not _anchor_matches(text, line, marker, fill.answers.get(blank.id, ""), fill.language, fragment_ok=pinned):
                doubts.add(blank.id)
    for blank in template_blanks(fill.template, fill.language):
        prefix = fill.template[:blank.start].rsplit("\n", 1)[-1]
        if fill.language == "c" and re.search(r"^\s*(?:int|long|float|double|char)\s+\w+\s*=[^;]+;\s*$", prefix):
            return f"空位 [{blank.id}] 前已出现完整赋值及分号，需核对是否把参考值插入了骨架。"
    return None


def _restore_c_anchors(template, data):
    """Use complete marked statements to delimit a slot before checking the answer."""
    anchors, answers = data.get("anchors"), data.get("answers")
    if not isinstance(anchors, dict) or not isinstance(answers, dict):
        return template
    rows = template.split("\n")
    # OCR line counts drift when blank lines disappear. Require both an
    # explicit matching label and a unique complete statement in the template.
    if not next(marker_matches(template, "c"), None) and not _END_LABEL.search(template):
        by_tokens = {}
        for i, row in enumerate(rows):
            by_tokens.setdefault(tuple(source_tokens(row, "c")), []).append(i)
        restored = {}
        for key, anchor in anchors.items():
            if not isinstance(anchor, dict) or not isinstance(anchor.get("text"), str):
                continue
            label = _END_LABEL.search(anchor["text"])
            if not label or label[1].translate(_CIRCLED) != key:
                continue
            tokens = tuple(source_tokens(anchor["text"][:label.start()], "c"))
            hits = by_tokens.get(tokens, [])
            if len(tokens) >= 3 and len(hits) == 1 and "//" not in rows[hits[0]]:
                restored[hits[0]] = key
        if len(restored) == len(anchors) and answers.keys() <= set(restored.values()):
            for index, key in restored.items():
                rows[index] += " // 填空题" + key
    for i, row in enumerate(rows):
        slots = list(marker_matches(row, "c"))
        if len(slots) != 2 or not row.lstrip().startswith("printf"):
            continue
        ids = [s[1] or s[2] for s in slots]
        texts = [anchors.get(k) for k in ids]
        if not all(isinstance(a, dict) and isinstance(a.get("text"), str) for a in texts):
            continue
        originals = [a["text"].split("//", 1)[0].strip() for a in texts]
        if originals[0] != originals[1]:
            continue
        pair = re.fullmatch(r'printf\s*\(\s*("(?:\\.|[^"\\])*")\s*,\s*([^,;]+?)\s*\)\s*;', originals[0])
        if not pair or re.search(r"___|/\*", originals[0]) or not pair[2].strip():
            continue
        rows[i] = f"printf(/*[{ids[0]}]*/, /*[{ids[1]}]*/);"
        answers.update(dict(zip(ids, pair.groups())))
    for key, anchor in anchors.items():
        if not key.isdecimal() or not isinstance(anchor, dict) or not isinstance(anchor.get("text"), str):
            continue
        marker = f"/*[{key}]*/"
        positions = [i for i, row in enumerate(rows) if marker in row]
        if len(positions) != 1:
            continue
        i = positions[0]
        row = rows[i]
        raw = _anchor_line(anchor["text"], key, "c")
        # When a label was appended instead of replacing code, its removal
        # must reproduce the independently read statement exactly.
        bare = row.replace(marker, "").strip()
        answer = answers.get(key)
        if (isinstance(answer, str) and answer.strip() and marker not in raw
                and len(list(marker_matches(row, "c"))) == 1
                and source_tokens(raw, "c") == source_tokens(bare, "c")):
            if (bare.startswith("scanf(") and bare.endswith(";")
                    and source_tokens(answer, "c") == source_tokens(bare, "c")):
                rows[i] = marker
                continue
            if answer.strip() in ("<", ">", "=", "==", "!=", "<=", ">=") and bare.startswith("if"):
                ops = list(re.finditer(r"==|!=|<=|>=|[<>=]", bare))
                if len(ops) == 1 and ops[0][0] == answer.strip():
                    rows[i] = bare[:ops[0].start()] + marker + bare[ops[0].end():]
                    continue
        # A marker after a complete if belongs inside its condition.
        condition = re.fullmatch(r"(\s*if\s*\()(.+)(\))\s*" + re.escape(marker) + r"\s*", row)
        if condition and source_tokens(condition[2], "c") == source_tokens(str(answers.get(key, "")), "c"):
            row = rows[i] = condition[1] + marker + condition[3]
        if not raw or marker in raw or not isinstance(answers.get(key), str) or not answers[key].strip():
            continue
        left, right = row.split(marker, 1)
        if not (re.fullmatch(r"\s*if\s*\(", left) and right.strip() == ")"
                or re.fullmatch(r"\s*\w+\s*\[[^\]]+\]\s*=\s*", left) and right.strip() == ";"):
            continue
        prefix, suffix = source_tokens(left, "c"), source_tokens(right, "c")
        tokens = source_tokens(raw, "c")
        if tokens[:len(prefix)] != prefix or tokens[-len(suffix):] != suffix:
            continue
        original = tokens[len(prefix):-len(suffix)]
        ref = (data.get("references") or {}).get(key) if isinstance(data.get("references"), dict) else None
        if not original or not isinstance(ref, str) or answers[key] != ref:
            continue
        if re.fullmatch(r"\s*if\s*\(", left):
            old = source_tokens(ref, "c")
            if len(old) == len(original) and [(x, y) for x, y in zip(old, original) if x != y] in (
                    [(">", "<")], [("<", ">")], [("0", "1")], [("1", "0")]):
                answers[key] = raw[raw.index("(")+1:raw.rindex(")")].strip()
        elif len(original) == 4 and original[0] == prefix[0] and original[1] == "[" and original[3] == "]" and original[2].isidentifier():
            answers[key] = "".join(original)
    return "\n".join(rows)


def _recover_marked_c_lines(template, data):
    """Recover only complete, explicitly labelled student lines, never from references."""
    answers = data.setdefault("answers", {})
    refs = data.setdefault("references", {})
    if not isinstance(answers, dict) or not isinstance(refs, dict):
        return template
    marked = {m[1] or m[2] for m in marker_matches(template, "c")}
    # A skipped output line can shift the next marker. Renumber only when
    # the original anchor independently carries the same trailing label.
    for m in list(marker_matches(template, "c")):
        old = m[1] or m[2]
        label = _END_LABEL.search(template[m.end():].partition("\n")[0])
        anchors = data.get("anchors")
        anchor = anchors.get(old) if isinstance(anchors, dict) else None
        if not label or not isinstance(anchor, dict):
            continue
        new = label[1].translate(_CIRCLED)
        witness = _END_LABEL.search(str(anchor.get("text", "")))
        if (new == old or new in marked or new in answers or new in refs or new in anchors or not witness
                or witness[1].translate(_CIRCLED) != new or not answers.get(old)
                or template.count(m[0]) != 1 or len(new) != len(old)):
            continue
        template = template[:m.start()] + f"/*[{new}]*/" + template[m.end():]
        for name in ("answers", "references", "anchors", "contexts"):
            table = data.get(name)
            if isinstance(table, dict) and old in table:
                table[new] = table.pop(old)
        if isinstance(data.get("visible_ids"), list):
            data["visible_ids"].append(int(new))
        if isinstance(data.get("uncertain"), list):
            data["uncertain"] = [int(new) if str(v) == old else v for v in data["uncertain"]]
        marked.discard(old)
        marked.add(new)
    edits = []
    for token in TEMPLATE_TOKEN["c"].finditer(template):
        if not token[0].startswith("//"):
            continue
        labels = re.split(r"\s*(?:和|、|及|与)\s*", token[0][2:].strip())
        matches = [_END_LABEL.fullmatch("// " + label) for label in labels]
        if len(labels) > 2 or not all(matches):
            continue
        ids = [m[1].translate(_CIRCLED) for m in matches]
        if marked.intersection(ids) or len(set(ids)) != len(ids):
            continue
        start = template.rfind("\n", 0, token.start()) + 1
        line = template[start:token.start()].strip()
        if not line or re.search(r"___|/\*|\?{2,}", line):
            continue
        if len(ids) == 2:
            pair = re.fullmatch(r'printf\s*\(\s*("(?:\\.|[^"\\])*")\s*,\s*([^,;]+?)\s*\)\s*;', line)
            if not pair or not pair[2].strip():
                continue
            if any(str(answers.get(k, "")).strip() and
                   source_tokens(str(answers[k]), "c") != source_tokens(fragment, "c")
                   for k, fragment in zip(ids, pair.groups())):
                continue
            first, second = ids
            answers[first], answers[second] = pair.groups()
            if not str(refs.get(first, "")).strip().startswith('"'):
                refs.pop(first, None)
            edits.append((start, token.end(), f'printf(/*[{first}]*/, /*[{second}]*/);'))
            continue
        key = ids[0]
        # A partial token (e.g. "print" in "printf") isn't a valid C slot.
        # Use the complete line only if the separate anchor confirms it.
        anchor = data.get("anchors")
        witness = anchor.get(key) if isinstance(anchor, dict) else None
        fragment = str(answers.get(key, "")).strip()
        same_format = (fragment == refs.get(key) and
                       re.fullmatch(r'printf\("[^"]*%d[^"]*"\s*,\s*\w+\);', line)
                       and line.count("%") == 1 and fragment in ("%d", line.removeprefix('printf("').removesuffix(");")))
        if (line.startswith("printf(") and line.endswith(");") and isinstance(witness, dict)
                and isinstance(witness.get("text"), str)
                and source_tokens(_anchor_line(witness["text"], key, "c"), "c") == source_tokens(line, "c")
                and (same_format or (fragment in ("print", "printf") and refs.get(key) == "printf"))):
            answers[key] = refs[key] = line
        if str(answers.get(key, "")).strip():
            continue
        condition = re.fullmatch(r"if\s*\((.+)\)", line)
        if condition:
            answers[key] = condition[1]
            ref = re.fullmatch(r"if\s*\((.+)\)", str(refs.get(key, "")).strip())
            if ref:
                refs[key] = ref[1]
        elif (scan := re.fullmatch(r'scanf\s*\(\s*"%d"\s*,\s*(&?\s*\w+\[\w+\])\s*\);', line)):
            answers[key] = scan[1]
            if scan[1].startswith("&") and str(refs.get(key, "")).strip() == scan[1][1:]:
                refs.pop(key, None)
        elif re.fullmatch(r'(?:\w+\s*=\s*[^;]+|(?:printf|scanf)\s*\(.+\)|\w+(?:\+\+|--));', line):
            answers[key] = line
    for start, end, replacement in reversed(edits):
        template = template[:start] + replacement + template[end:]
    return template


_PRINT_VALUE = re.compile(r'printf\s*\(\s*("(?:\\.|[^"\\])*")\s*,\s*([A-Za-z_]\w*)\s*\)\s*;')
_CONVERSION = re.compile(r'%(?:[-+ #0]*\d*(?:\.\d+)?)[diufFeEgG]')


def _print_key(statement):
    match = _PRINT_VALUE.fullmatch(statement.strip())
    if match and match[1].count("%") == 1 and _CONVERSION.search(match[1]):
        return _CONVERSION.sub("%", match[1]), match[2]


def _preserve_print_lines(template, answers, references, anchors):
    # Older replies put only the variable in the slot. A witnessed format
    # difference belongs to the same numbered statement, never to a new slot.
    lines = template.split("\n")
    for blank in template_blanks(template, "c"):
        n = blank.id
        if n not in answers or n not in references:
            continue
        line = lines[blank.line - 1]
        marker = template[blank.start:blank.end]
        original = line.replace(marker, answers[n]).strip()
        key = _print_key(original)
        if not key:
            continue
        anchor = anchors.get(str(n)) if isinstance(anchors, dict) else None
        text = anchor.get("text") if isinstance(anchor, dict) else None
        raw = _anchor_line(text, str(n), "c") if isinstance(text, str) else ""
        if _print_key(raw) == key and source_tokens(raw, "c") != source_tokens(original, "c"):
            corrected = line.replace(marker, references[n]).strip()
            if _print_key(corrected) == key and max(len(raw), len(corrected)) <= MAX_SNIPPET_LENGTH:
                lines[blank.line - 1] = line[:len(line)-len(line.lstrip())] + marker
                answers[n], references[n] = raw, corrected
    return "\n".join(lines)


def _raw_c_slots(data, source):
    """Derive slots only from real numbered line comments, never from the solution."""
    refs = data.get("references") or {}
    anchors = data.get("anchors") or {}
    if not isinstance(refs, dict) or not isinstance(anchors, dict):
        raise ValueError("原码空位资料无效")
    answers, replacements, edits, conflicts = {}, {}, [], []
    # Repair a shifted label only when the independent numbered line and
    # the visible ID inventory agree, with a unique code match.
    visible = data.get("visible_ids")
    inventory = {str(n) for n in visible} if isinstance(visible, list) else set()
    witnessed = {}
    for number, anchor in anchors.items():
        text = anchor.get("text") if isinstance(anchor, dict) else None
        if isinstance(text, str) and (tag := _END_LABEL.search(text)) and tag[1].translate(_CIRCLED) == number:
            witnessed.setdefault(tuple(source_tokens(text[:tag.start()], "c")), []).append(number)
    for token in TEMPLATE_TOKEN["c"].finditer(source):
        label = _END_LABEL.fullmatch(token[0]) if token[0].startswith("//") else None
        if not label:
            continue
        key = label[1].translate(_CIRCLED)
        start = source.rfind("\n", 0, token.start()) + 1
        line = source[start:token.start()].strip()
        matches = witnessed.get(tuple(source_tokens(line, "c")), [])
        if key not in inventory and len(matches) == 1 and matches[0] in inventory:
            key = matches[0]
        if not line or key in answers or len(line) > MAX_SNIPPET_LENGTH or len(answers) >= MAX_BLANKS:
            raise ValueError("原码行尾编号重复或作答范围不明确")
        anchor = anchors.get(key)
        witness = anchor.get("text") if isinstance(anchor, dict) else None
        if isinstance(witness, str) and witness.strip():
            original = _anchor_line(witness, key, "c")
            orig_toks = source_tokens(original, "c")
            line_toks = source_tokens(line, "c")
            # 若 anchor 仅摘录了该行内的清晰子片段，或仅在末尾多补了一个分号，视为与原行一致（保留原行漏分号），不误标冲突。
            is_subseq = bool(orig_toks) and any(
                line_toks[i:i + len(orig_toks)] == orig_toks
                for i in range(len(line_toks) - len(orig_toks) + 1)
            )
            only_trailing_semi = (
                orig_toks[:-1] == line_toks and orig_toks[-1:] == [";"]
            ) or (
                line_toks[:-1] == orig_toks and line_toks[-1:] == [";"]
            )
            if orig_toks != line_toks and not is_subseq and not only_trailing_semi:
                # A separately numbered original format outranks a copy of the solution.
                if (_END_LABEL.search(witness) and _print_key(line)
                        and _print_key(original) == _print_key(line)
                        and isinstance(refs.get(key), str)
                        and source_tokens(refs[key], "c") == line_toks):
                    line = original
                else:
                    conflicts.append(int(key))
        answers[key] = line
        ref = refs.get(key)
        if isinstance(ref, str) and ref.strip():
            ref = _END_LABEL.sub("", ref).strip()
            if re.fullmatch(r"if\s*\((.*)\)", line) and not re.match(r"if\s*\(", ref):
                ref = f"if({ref})"
            elif re.fullmatch(r"else\s+if\s*\((.*)\)", line) and not re.match(r"else\s+if\s*\(", ref):
                ref = f"else if({ref})"
            elif re.fullmatch(r"while\s*\((.*)\)", line) and not re.match(r"while\s*\(", ref):
                ref = f"while({ref})"
            elif (re.fullmatch(r"return\s+(.+);", line) and not re.match(r"return\b", ref)
                  and "\n" not in ref and ";" not in ref.rstrip(";")
                  and not re.match(r"(?:if|else|for|while|switch|\{)\b", ref)):
                ref = f"return {ref.rstrip(';')};"
            elif (assign := re.fullmatch(r"(\{\s*)?([A-Za-z_]\w*(?:\[[^\]]+\])?(?:\.[A-Za-z_]\w*)?)\s*=\s*(.+);", line)) and "=" not in ref:
                ref = f"{assign[1] or ''}{assign[2]} = {ref.rstrip(';')};"
            if source_tokens(line, "c") == source_tokens(ref, "c"):
                ref = line
            replacements[key] = ref
        prefix = source[start:token.start()]
        edits.append((start + len(prefix) - len(prefix.lstrip()), token.end(), f"/*[{key}]*/"))
    # 若 raw_source 漏抄了某个 visible_ids 的行尾标号，但 anchors[key].text 与未占用原行唯一匹配，则自动找回该空位。
    missing_keys = [k for k in sorted(inventory - answers.keys(), key=lambda x: int(x) if x.isdecimal() else 999)
                    if k.isdecimal() and len(answers) < MAX_BLANKS]
    if missing_keys and edits:
        occupied = [(s, e) for s, e, _ in edits]
        line_spans = []
        pos = 0
        for raw_line in source.splitlines(keepends=True):
            body = raw_line.rstrip("\r\n")
            end = pos + len(body)
            if body.strip() and not any(not (end <= os_ or pos >= oe_) for os_, oe_ in occupied):
                line_spans.append((pos, end, body))
            pos += len(raw_line)
        for key in missing_keys:
            anchor = anchors.get(key)
            witness = anchor.get("text") if isinstance(anchor, dict) else None
            if not isinstance(witness, str) or not witness.strip():
                continue
            original = _anchor_line(witness, key, "c")
            orig_toks = source_tokens(original, "c")
            if not orig_toks:
                continue
            hits = [(s, e, b) for s, e, b in line_spans if source_tokens(b, "c") == orig_toks]
            if len(hits) != 1:
                continue
            hs, he, hbody = hits[0]
            line = hbody.strip()
            if not line or len(line) > MAX_SNIPPET_LENGTH:
                continue
            answers[key] = line
            ref = refs.get(key)
            if isinstance(ref, str) and ref.strip():
                ref = _END_LABEL.sub("", ref).strip()
                if re.fullmatch(r"if\s*\((.*)\)", line) and not re.match(r"if\s*\(", ref):
                    ref = f"if({ref})"
                elif re.fullmatch(r"else\s+if\s*\((.*)\)", line) and not re.match(r"else\s+if\s*\(", ref):
                    ref = f"else if({ref})"
                elif re.fullmatch(r"while\s*\((.*)\)", line) and not re.match(r"while\s*\(", ref):
                    ref = f"while({ref})"
                elif (re.fullmatch(r"return\s+(.+);", line) and not re.match(r"return\b", ref)
                      and "\n" not in ref and ";" not in ref.rstrip(";")
                      and not re.match(r"(?:if|else|for|while|switch|\{)\b", ref)):
                    ref = f"return {ref.rstrip(';')};"
                elif (assign := re.fullmatch(r"(\{\s*)?([A-Za-z_]\w*(?:\[[^\]]+\])?(?:\.[A-Za-z_]\w*)?)\s*=\s*(.+);", line)) and "=" not in ref:
                    ref = f"{assign[1] or ''}{assign[2]} = {ref.rstrip(';')};"
                if source_tokens(line, "c") == source_tokens(ref, "c"):
                    ref = line
                replacements[key] = ref
            indent_len = len(hbody) - len(hbody.lstrip())
            edits.append((hs + indent_len, he, f"/*[{key}]*/"))
            line_spans = [item for item in line_spans if item[0] != hs]
    if not edits:
        return source
    edits.sort(key=lambda item: item[0])
    if visible is not None:
        data["version"] = 2
    elif set(anchors) - answers.keys():
        raise ValueError("原码行尾空号与独立标号记录不完整")
    for start, end, marker in reversed(edits):
        source = source[:start] + marker + source[end:]
    data.update(answers=answers, references=replacements)
    if conflicts:
        uncertain = data.get("uncertain") or []
        if not isinstance(uncertain, list):
            raise ValueError("存疑编号与模板不符")
        data["uncertain"] = [*uncertain, *conflicts]
    return source


_PY_FALLBACK_TOKEN = re.compile(
    r"""f?"(?:\\.|[^"\\])*"|f?'(?:\\.|[^'\\])*'|//|==|!=|<=|>=|\+=|-=|\*=|/=|\*\*|[A-Za-z_]\w*|\d+(?:\.\d+)?|[^\s]"""
)
_PY_FULL_STMT_HEAD = re.compile(
    r"^(?:if|elif|else|for|while|def|return|print|break|continue|pass|import|from)\b"
    r"|^[A-Za-z_]\w*(?:\s*\[[^\]]+\])?(?:\s*,\s*[A-Za-z_]\w*(?:\s*\[[^\]]+\])?)*\s*(?:\+=|-=|\*=|/=|//=|%=|=)(?!=)"
)


def _is_python_blank_placeholder(line: str) -> bool:
    """仅将纯下划线或 ___n___ 占位识别为空白未填；合法的 pass 语句绝不视为空白。"""
    stripped = line.strip()
    if not stripped:
        return True
    if stripped == "pass":
        return False
    if re.fullmatch(r"_{2,}", stripped):
        return True
    if re.fullmatch(r"___[1-9]\d{0,2}___", stripped):
        return True
    return False


def _looks_like_python_full_stmt(text: str) -> bool:
    return bool(_PY_FULL_STMT_HEAD.match(text.strip()))


def _python_line_tokens(text: str) -> tuple[str, ...]:
    """用 tokenize 提取 Python 词元；学生代码有语法错（如缺冒号/未闭合引号）时优雅回退正则，不阻断整题。"""
    body = text.strip()
    if not body:
        return ()
    try:
        toks = []
        for tok in tokenize.generate_tokens(StringIO(body).readline):
            if tok.type in (
                tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING,
            ):
                continue
            toks.append(tok.string)
        return tuple(toks)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return tuple(_PY_FALLBACK_TOKEN.findall(body))


def _strip_python_comment_preserving_strings(line: str) -> str:
    """仅剥离字符串外真正的 Python # 注释，保护 // 整除与字符串/f-string 内的 #。"""
    for tok in TEMPLATE_TOKEN["python"].finditer(line):
        if tok[0].startswith("#"):
            return line[:tok.start()].rstrip()
    return line.rstrip()


def _wrap_python_ref(line: str, ref: str) -> str:
    """将片段级 Python 参考答案安全对齐到原行语句粒度，严禁拼出重复关键字或重复缩进。"""
    leading = ref[:len(ref) - len(ref.lstrip(" \t"))]
    cleaned = _strip_python_comment_preserving_strings(_END_LABEL.sub("", ref)).strip()
    if not cleaned:
        return ref
    line_s = line.strip()
    if re.match(r"^if\b", line_s) and not re.match(r"^(?:if|elif|else)\b", cleaned):
        cleaned = f"if {cleaned.rstrip(':')}:"
    elif re.match(r"^elif\b", line_s) and not re.match(r"^(?:if|elif|else)\b", cleaned):
        cleaned = f"elif {cleaned.rstrip(':')}:"
    elif re.match(r"^while\b", line_s) and not re.match(r"^while\b", cleaned):
        cleaned = f"while {cleaned.rstrip(':')}:"
    elif (m_for := re.match(r"^for\s+(.+?)\s+in\s+", line_s)) and not re.match(r"^for\b", cleaned):
        cleaned = f"for {m_for[1]} in {cleaned.rstrip(':')}:"
    elif (re.match(r"^return\b", line_s) and not re.match(r"^return\b", cleaned)
          and "\n" not in cleaned and not re.match(r"^(?:if|elif|else|for|while|def)\b", cleaned)):
        cleaned = f"return {cleaned}"
    elif (m_assign := re.match(r"^([A-Za-z_]\w*(?:\[[^\]]+\])?)\s*=\s*(?!=)", line_s)) and not _looks_like_python_full_stmt(cleaned):
        cleaned = f"{m_assign[1]} = {cleaned}"
    return (leading + cleaned) if leading else cleaned


def _raw_python_slots(data: dict, source: str) -> str:
    """Python 专属原码空位提取：保留前导缩进，仅识别非字符串内的 # 行尾标号，支持已填/部分填/全空白。"""
    refs = data.get("references") or {}
    anchors = data.get("anchors") or {}
    if not isinstance(refs, dict) or not isinstance(anchors, dict):
        raise ValueError("原码空位资料无效")
    answers, replacements, edits, conflicts = {}, {}, [], []
    seen_keys: set[str] = set()
    visible = data.get("visible_ids")
    inventory = {str(n) for n in visible} if isinstance(visible, list) else set()

    witnessed: dict[tuple[str, ...], list[str]] = {}
    for number, anchor in anchors.items():
        text = anchor.get("text") if isinstance(anchor, dict) else None
        if isinstance(text, str) and (tag := _END_LABEL.search(text)) and tag[1].translate(_CIRCLED) == number:
            witnessed.setdefault(_python_line_tokens(text[:tag.start()]), []).append(number)

    for token in TEMPLATE_TOKEN["python"].finditer(source):
        label = _END_LABEL.fullmatch(token[0]) if token[0].startswith("#") else None
        if not label:
            continue
        key = label[1].translate(_CIRCLED)
        start = source.rfind("\n", 0, token.start()) + 1
        prefix = source[start:token.start()]
        indent = prefix[:len(prefix) - len(prefix.lstrip(" \t"))]
        line = prefix.strip()
        matches = witnessed.get(_python_line_tokens(line), [])
        if key not in inventory and len(matches) == 1 and matches[0] in inventory:
            key = matches[0]
        if key in seen_keys or len(line) > MAX_SNIPPET_LENGTH or len(seen_keys) >= MAX_BLANKS:
            raise ValueError("原码行尾编号重复或作答范围不明确")
        seen_keys.add(key)

        ref_raw = refs.get(key)
        ref_str = _wrap_python_ref(line, ref_raw) if isinstance(ref_raw, str) and ref_raw.strip() else ""

        if _is_python_blank_placeholder(line):
            if ref_str:
                replacements[key] = ref_str.strip()
            edits.append((start + len(indent), token.end(), f"___{key}___"))
            continue

        anchor = anchors.get(key)
        witness = anchor.get("text") if isinstance(anchor, dict) else None
        prev_block_indent = None
        for prev_raw in reversed(source[:start].splitlines()):
            prev_clean = _strip_python_comment_preserving_strings(prev_raw)
            if prev_clean.strip():
                if prev_clean.rstrip().endswith(":"):
                    prev_block_indent = prev_raw[:len(prev_raw) - len(prev_raw.lstrip(" \t"))]
                break
        if isinstance(witness, str) and witness.strip():
            # 检查 anchors 中保留的前导缩进是否与 raw_source 不一致（防止模型在 raw_source 擅自补齐缩进）。
            anchor_indent = witness[:len(witness) - len(witness.lstrip(" \t"))]
            original = _anchor_line(witness, key, "python")
            orig_toks = _python_line_tokens(original)
            line_toks = _python_line_tokens(line)
            if (orig_toks == line_toks and anchor_indent != indent
                    and prev_block_indent is not None):
                if len(anchor_indent) <= len(prev_block_indent) < len(indent):
                    # anchors 忠实记录了紧跟块头后的浅/同级错误缩进，优先保留原图错误缩进，绝不以修正版覆盖原答。
                    indent = anchor_indent
                elif len(indent) > len(prev_block_indent) and len(anchor_indent) > len(prev_block_indent):
                    conflicts.append(int(key))
            is_subseq = bool(orig_toks) and any(
                line_toks[i:i + len(orig_toks)] == orig_toks
                for i in range(len(line_toks) - len(orig_toks) + 1)
            )
            only_trailing_colon = (
                orig_toks[:-1] == line_toks and orig_toks[-1:] == (":",)
            ) or (
                line_toks[:-1] == orig_toks and line_toks[-1:] == (":",)
            )
            if orig_toks and orig_toks != line_toks and not is_subseq and not only_trailing_colon:
                conflicts.append(int(key))

        # 若 contexts 明确指出该空存在缩进错误，但原答缩进与参考缩进完全一致，标为待核对而非静默判对。
        contexts_map = data.get("contexts")
        ctx_text = contexts_map.get(key) if isinstance(contexts_map, dict) else None
        ref_indent = ref_str[:len(ref_str) - len(ref_str.lstrip(" \t"))] if ref_str else ""
        if (isinstance(ctx_text, str) and re.search(r"缩进|IndentationError", ctx_text, re.I)
                and not (ref_indent and ref_indent != indent)
                and (prev_block_indent is None or len(indent) > len(prev_block_indent))):
            conflicts.append(int(key))

        # 若参考答案显式带有与原行不同的前导缩进，将缩进纳入原答与参考以真实复现 IndentationError。
        if ref_indent and ref_indent != indent:
            answers[key] = indent + line
            replacements[key] = ref_str
            edits.append((start, token.end(), f"___{key}___"))
        else:
            answers[key] = line
            if ref_str:
                ref_body = ref_str.strip()
                if _python_line_tokens(line) == _python_line_tokens(ref_body):
                    ref_body = line
                replacements[key] = ref_body
            edits.append((start + len(indent), token.end(), f"___{key}___"))

    # 补找 raw_source 中漏抄行尾标号但 anchors 唯一匹配的未占用原行
    missing_keys = [
        k for k in sorted(inventory - seen_keys, key=lambda x: int(x) if x.isdecimal() else 999)
        if k.isdecimal() and len(seen_keys) < MAX_BLANKS
    ]
    if missing_keys and edits:
        occupied = [(s, e) for s, e, _ in edits]
        line_spans = []
        pos = 0
        for raw_line in source.splitlines(keepends=True):
            body = raw_line.rstrip("\r\n")
            end = pos + len(body)
            if body.strip() and not any(not (end <= os_ or pos >= oe_) for os_, oe_ in occupied):
                line_spans.append((pos, end, body))
            pos += len(raw_line)
        for key in missing_keys:
            anchor = anchors.get(key)
            witness = anchor.get("text") if isinstance(anchor, dict) else None
            if not isinstance(witness, str) or not witness.strip():
                continue
            original = _anchor_line(witness, key, "python")
            orig_toks = _python_line_tokens(original)
            if not orig_toks:
                continue
            hits = [(s, e, b) for s, e, b in line_spans if _python_line_tokens(b) == orig_toks]
            if len(hits) != 1:
                continue
            hs, he, hbody = hits[0]
            indent = hbody[:len(hbody) - len(hbody.lstrip(" \t"))]
            line = hbody.strip()
            if not line or len(line) > MAX_SNIPPET_LENGTH:
                continue
            seen_keys.add(key)
            ref_raw = refs.get(key)
            ref_str = _wrap_python_ref(line, ref_raw) if isinstance(ref_raw, str) and ref_raw.strip() else ""
            if _is_python_blank_placeholder(line):
                if ref_str:
                    replacements[key] = ref_str.strip()
                edits.append((hs + len(indent), he, f"___{key}___"))
            else:
                answers[key] = line
                if ref_str:
                    ref_body = ref_str.strip()
                    if _python_line_tokens(line) == _python_line_tokens(ref_body):
                        ref_body = line
                    replacements[key] = ref_body
                edits.append((hs + len(indent), he, f"___{key}___"))
            line_spans = [item for item in line_spans if item[0] != hs]

    if not edits:
        return source
    edits.sort(key=lambda item: item[0])
    if visible is not None:
        data["version"] = 2
    elif set(anchors) - seen_keys:
        raise ValueError("原码行尾空号与独立标号记录不完整")
    for start, end, marker in reversed(edits):
        source = source[:start] + marker + source[end:]
    data.update(answers=answers, references=replacements)
    if conflicts:
        uncertain = data.get("uncertain") or []
        if not isinstance(uncertain, list):
            raise ValueError("存疑编号与模板不符")
        data["uncertain"] = [*uncertain, *conflicts]
    return source


def _restore_video_slots(template, language, data):
    """Recover omitted placeholders only from uniquely located student code."""
    ids = data.get("visible_ids")
    answers = data.get("answers")
    if not isinstance(ids, list) or not isinstance(answers, dict) or not 1 <= len(ids) <= MAX_BLANKS:
        return template
    expected = [str(i) for i in range(1, len(ids) + 1)]
    if [str(i) for i in ids] != expected or set(answers) != set(expected):
        return template
    present = {m[1] or m[2] for m in marker_matches(template, language)}
    if not present or not present < set(expected):
        return template
    missing = {k: answers[k] for k in expected if k not in present}
    # Without anchors, a lone variable or constant is too weak a witness.
    if any(not isinstance(v, str) or not re.search(r"\w", v) or not re.search(r"[^\w\s]", v)
           for v in missing.values()):
        return template
    try:
        candidate = _recover_unmarked(template, language, dict(data, answers=missing))
    except ValueError:
        return template
    order = [m[1] or m[2] for m in marker_matches(candidate, language)]
    return candidate if order == expected else template


def parse_photo_fill(payload: str, *, video=False) -> PhotoFill:
    try:
        data = json.loads(payload, strict=False)
    except json.JSONDecodeError as exc:
        # Only close a missing outer object after a complete nested object.
        # Never complete a string, answer, or missing field.
        if re.match(r",\s*[}\]]", payload[exc.pos:]):
            data = json.loads(payload[:exc.pos] + payload[exc.pos+1:], strict=False)
        elif (exc.pos < len(payload) and payload[exc.pos] in "}]"
                and payload[:exc.pos].rstrip().endswith(",")):
            data = json.loads(payload[:exc.pos].rstrip()[:-1] + payload[exc.pos:], strict=False)
        elif exc.pos == len(payload) and payload.rstrip().endswith("}"):
            data = json.loads(payload + "}", strict=False)
        else:
            raise
    if not isinstance(data, dict):
        raise ValueError("图片填空数据不是对象")
    language = data.get("language").strip().lower() if isinstance(data.get("language"), str) else None
    raw = data.get("raw_source") if language in ("c", "python") else None
    template = raw or data.get("template")
    if language not in ("c", "python") or not isinstance(template, str) or len(template) > MAX_TEMPLATE_LENGTH:
        raise ValueError("图片填空的语言或题目骨架无效")
    template = _normalize_blank_markers(template.replace("\r\n", "\n").replace("\r", "\n"), language)
    _normalize_slot_keys(data)
    if raw:
        template = _raw_c_slots(data, template) if language == "c" else _raw_python_slots(data, template)
    if language == "c":
        template = _restore_c_anchors(template, data)
        template = _recover_marked_c_lines(template, data)
        # A video transcript may append numbered comments to complete lines.
        # Only reinterpret a group when a bare identifier would otherwise
        # become an unterminated statement after an existing statement.
        trailing = []
        for slot in marker_matches(template, language):
            start = template.rfind("\n", 0, slot.start()) + 1
            before = template[start:slot.start()].strip()
            if (before.endswith(";") or re.fullmatch(r"if\s*\(.*\)", before)) and not template[slot.end():].partition("\n")[0].strip():
                trailing.append((slot, before))
        supplied = data.get("answers")
        if isinstance(supplied, dict) and len(trailing) >= 2 and any(
                before.endswith(";") and re.fullmatch(r"[A-Za-z_]\w*", str(supplied.get(m[1] or m[2], "")))
                and not re.match(r"\s*[;,+*/%<>=!&|?-]", template[m.end():])
                for m, before in trailing):
            for m, _ in reversed(trailing):
                template = template[:m.start()] + "// 填空题" + (m[1] or m[2]) + template[m.end():]
    raw_answers = data.get("answers")
    labelled_template = _recover_end_labels(template, language, raw_answers, data) if isinstance(raw_answers, dict) else template
    labelled = labelled_template != template
    template = labelled_template
    template, data = _lift_quoted_blanks(template, language, data)
    if video and not raw:
        template = _restore_video_slots(template, language, data)
    unmarked = not next(marker_matches(template, language), None)
    if unmarked:
        template = _recover_unmarked(template, language, data)
    numbers = frozenset(blank.id for blank in template_blanks(template, language))
    # 当模型误把已作答的 C 行尾题写成带 /*[n]*/ 的 template 且省略了 answers（answers={}），
    # 但 anchors 中明确抄录了带 // 填空题① 等行尾标号的非占位学生原行时，自动从 anchors 恢复原答，避免误判为空白题。
    if language == "c" and not data.get("answers") and isinstance(data.get("anchors"), dict):
        t_lines = template.splitlines()
        blanks_by_id = {b.id: b for b in template_blanks(template, "c")}
        recovered_answers: dict[str, str] = {}
        refs_map = data.get("references") if isinstance(data.get("references"), dict) else {}
        for slot in sorted(numbers):
            key = str(slot)
            anchor = data["anchors"].get(key)
            witness = anchor.get("text") if isinstance(anchor, dict) else None
            if not isinstance(witness, str) or not _END_LABEL.search(witness):
                continue
            cleaned_line = _anchor_line(witness, key, "c").strip()
            if (not cleaned_line or len(cleaned_line) > MAX_SNIPPET_LENGTH
                    or next(marker_matches(cleaned_line, "c"), None) or _BARE_UNDERLINE.search(cleaned_line)):
                continue
            blank = blanks_by_id.get(slot)
            if blank is None or not (1 <= blank.line <= len(t_lines)):
                continue
            marker = f"/*[{slot}]*/"
            # 仅当模板该行是整行占位（或行内占位且原行能唯一覆盖）时恢复，避免拼出双层语法外壳
            if t_lines[blank.line - 1].strip() == marker:
                recovered_answers[key] = cleaned_line
                ref = refs_map.get(key)
                if isinstance(ref, str) and ref.strip():
                    ref = _END_LABEL.sub("", ref).strip()
                    if re.fullmatch(r"if\s*\((.*)\)", cleaned_line) and not re.match(r"if\s*\(", ref):
                        ref = f"if({ref})"
                    elif re.fullmatch(r"else\s+if\s*\((.*)\)", cleaned_line) and not re.match(r"else\s+if\s*\(", ref):
                        ref = f"else if({ref})"
                    elif re.fullmatch(r"while\s*\((.*)\)", cleaned_line) and not re.match(r"while\s*\(", ref):
                        ref = f"while({ref})"
                    elif (re.fullmatch(r"return\s+(.+);", cleaned_line) and not re.match(r"return\b", ref)
                          and "\n" not in ref and ";" not in ref.rstrip(";")
                          and not re.match(r"(?:if|else|for|while|switch|\{)\b", ref)):
                        ref = f"return {ref.rstrip(';')};"
                    refs_map[key] = ref
        if recovered_answers:
            data["answers"] = recovered_answers
            if refs_map:
                data["references"] = refs_map

    raw_uncertain = data.get("uncertain")
    if raw_uncertain is None:
        uncertain = []
    elif isinstance(raw_uncertain, list):
        uncertain = [int(n) if isinstance(n, str) and n.isdecimal() else n for n in raw_uncertain]
    else:
        raise ValueError("存疑编号与模板不符")
    if any(type(number) is not int or number not in numbers for number in uncertain):
        raise ValueError("存疑编号与模板不符")
    doubts = set(uncertain)

    def snippets(key: str) -> dict[int, str]:
        values = data.get(key, {})
        if values is None:
            values = {}
        if not isinstance(values, dict):
            raise ValueError("片段必须按空位编号提供")
        checked = {}
        for raw_key, value in values.items():
            key_text = str(raw_key).strip()
            key_match = _SLOT_KEY.fullmatch(key_text)
            if not key_match:
                raise ValueError("片段编号与模板不符")
            slot = int(key_match[1])
            if slot not in numbers:
                if key == "references":
                    # 忽略模型多给的额外参考编号，避免因多余参考项导致整份填空解析失败。
                    continue
                raise ValueError("片段编号与模板不符")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                value = str(value)
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_SNIPPET_LENGTH or next(marker_matches(value, language), None):
                if key == "answers":
                    doubts.add(slot)
                continue
            checked[slot] = value.replace("\r\n", "\n").replace("\r", "\n")
        return checked

    # A slot marked uncertain stays unconfirmed even if the model also suggested a reading.
    answers = {number: value for number, value in snippets("answers").items() if number not in doubts}
    references = snippets("references")
    if language == "c":
        # 若模型把 /*[N]*/ 当注释贴在原代码后（如 `i++ /*[4]*/` 且 answers[4]=="i++"`），删掉前面重复的原代码避免代入后变成 `i++ i++`。
        dup_edits = []
        for blank in template_blanks(template, language):
            ans_text = (answers.get(blank.id) or "").strip()
            ref = references.get(blank.id, "")
            before_line = template[template.rfind("\n", 0, blank.start) + 1:blank.start]
            if (re.match(r"\s*for\s*\(", ref) and not re.match(r"\s*for\s*\(", ans_text)
                    and (before_line.strip().endswith(("}", "=")) or re.search(r"\[[^\n;]+\]\s*=", ans_text))):
                # A whole loop cannot replace one assignment or follow the existing loop as a second copy.
                references.pop(blank.id)
            if not ans_text:
                continue
            line_start = template.rfind("\n", 0, blank.start) + 1
            before = before_line
            if (ans_text.endswith(";") and source_tokens(before, language) == source_tokens(ans_text, language)
                    and source_tokens(ans_text, language)):
                dup_edits.append((line_start, blank.start, before[:len(before)-len(before.lstrip())]))
                continue
            if before.rstrip().endswith(ans_text):
                prefix_code = before.rstrip()[:-len(ans_text)]
                if not prefix_code.strip():
                    dup_edits.append((line_start, blank.start, prefix_code))
        for s_pos, e_pos, repl in reversed(dup_edits):
            template = template[:s_pos] + repl + template[e_pos:]
        # 若模板占位符后紧跟分号（如 /*[1]*/;），统一剥离原答与参考末尾多余的分号，避免 `lower++` 与 `lower++;` 被误判为不同。
        for blank in template_blanks(template, language):
            if template[blank.end:].lstrip(" \t").startswith(";"):
                for mapping in (answers, references):
                    if blank.id in mapping and mapping[blank.id].rstrip().endswith(";"):
                        stripped = mapping[blank.id].rstrip()[:-1].rstrip()
                        if stripped:
                            mapping[blank.id] = stripped
    anchors = data.get("anchors")
    if language == "c":
        template = _preserve_print_lines(template, answers, references, anchors)
    regions = {int(key): value["region"][:60] for key, value in anchors.items()
               if isinstance(key, str) and key.isdecimal() and int(key) in numbers and isinstance(value, dict)
               and isinstance(value.get("region"), str)} if isinstance(anchors, dict) else {}
    explicit_doubts = set(doubts)
    contexts = data.get("contexts")
    fill = PhotoFill(language, template, answers, frozenset(doubts), references, numbers, regions=regions,
                     contexts=contexts if isinstance(contexts, dict) else {})
    problem = skeleton_problem(data, fill, doubts, recovered=unmarked, labelled=labelled or bool(raw))
    kept_answers = {key: value for key, value in answers.items() if key not in doubts}
    if len(answers) >= 2 and not kept_answers and not (answers.keys() <= explicit_doubts):
        # 多空题锚点格式差异不应把全部清晰原答批量清空成“未取得可运行的原答”，回退保留已读清原答并仅保留显式存疑。
        kept_answers = dict(answers)
        doubts = explicit_doubts
    return replace(fill, answers=kept_answers, uncertain=frozenset(doubts), problem=problem)


UNREADABLE = "未能可靠还原填空题原程序，原答未验证。整题解法和自测继续。"


def canonical_no_input_checklist(reply: str) -> str:
    """Normalize a declared, source-confirmed no-input checklist to its allowed form."""
    marker = TASK_CHECKLIST_LINE.search(reply)
    if not marker:
        return reply
    tail = reply[marker.end():]
    payload = tail.lstrip()
    try:
        fields, end = json.JSONDecoder().raw_decode(payload)
        filename, code = parse_generated_code_or_infer(reply)
    except ValueError:
        return reply
    if not isinstance(fields, dict):
        return reply
    declared = fields.get("输入来源与字段", "")
    structure = fields.get("输入样例结构", "")
    if (not isinstance(declared, str) or not isinstance(structure, str)
            or not re.search(r"无需|无输入|无外部|不需要|固定|内部", declared)
            or not re.search(r"无需|无输入|不需要|固定|不适用", structure)):
        return reply
    language = "c" if filename.endswith(".c") else "python"
    try:
        tokens = source_tokens(code, language)
    except (SyntaxError, tokenize.TokenError):
        return reply
    names = set(tokens if language == "c" else (value for kind, value in tokens if kind == tokenize.NAME))
    if names.intersection({"scanf", "getchar", "fgets", "gets", "stdin", "fopen", "input", "open", "read", "readline", "argv"}):
        return reply
    fields["字段分隔符"], fields["输入样例结构"] = "无", "不适用"
    start = marker.end() + len(tail) - len(payload)
    return reply[:start] + json.dumps(fields, ensure_ascii=False) + payload[end:]


def _strip_photo_fill_segments(text: str, metadata: list[str]) -> str:
    """提取非代码块区域中的 [图片填空] JSON（兼容冒号、换行与多行格式化 JSON）。"""
    decoder = json.JSONDecoder(strict=False)
    out = []
    pos = 0
    while (match := PHOTO_FILL_LINE.search(text, pos)) is not None:
        out.append(text[pos:match.start()])
        after = match.end()
        # 跳过标头后可能出现的换行与空白，尝试用 raw_decode 解析完整 JSON 对象。
        ws_end = after
        while ws_end < len(text) and text[ws_end] in " \t\r\n":
            ws_end += 1
        if ws_end < len(text) and text[ws_end] == "{":
            try:
                _, end = decoder.raw_decode(text, ws_end)
                metadata.append(text[ws_end:end])
                pos = end + (1 if end < len(text) and text[end] == "\n" else 0)
                continue
            except ValueError:
                pass
        line_end = text.find("\n", after)
        end = len(text) if line_end < 0 else line_end + 1
        metadata.append(text[after:end].strip())
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _failure_preview(payload: str) -> str:
    """Bound diagnostic output and avoid dumping unrelated metadata or the full reply."""
    try:
        data = json.loads(payload, strict=False)
    except (ValueError, RecursionError):
        return f"invalid_json length={len(payload)}"
    if not isinstance(data, dict):
        return f"type={type(data).__name__} length={len(payload)}"

    def clip(value, size=64):
        if not isinstance(value, (str, int, float)):
            return f"<{type(value).__name__}>"
        text = str(value)
        if re.search(r"(?i)api[_-]?key|password|secret|bearer\s|access[_-]?token|sk-[\w-]{12,}", text):
            return "[redacted]"
        return text[:size] + ("…" if len(text) > size else "")

    summary = {"keys": [clip(k, 32) for k in list(data)[:16]], "language": clip(data.get("language"))}
    for field in ("answers", "references", "anchors"):
        mapping = data.get(field)
        if isinstance(mapping, dict):
            summary[field] = {
                clip(k, 16): ({"line": clip(v.get("line")), "text": clip(v.get("text"))}
                              if field == "anchors" and isinstance(v, dict) else clip(v))
                for k, v in list(mapping.items())[:MAX_BLANKS]
            }
        else:
            summary[field] = type(mapping).__name__
    template = data.get("template")
    if isinstance(template, str):
        summary["template_length"] = len(template)
        middle = len(template) // 2
        if len(template) > 320:
            summary["template_middle"] = clip(template[middle - 110:middle + 110], 220)
        summary["template_tail"] = clip(template[-320:], 320)
    return json.dumps(summary, ensure_ascii=False)


def _review_labeled_lines(previous, payload):
    """Keep the original numbering. A shorter retry may still supply corroborated C lines."""
    if previous.language != "c":
        return previous
    try:
        data = json.loads(payload, strict=False)
    except (ValueError, RecursionError):
        return previous
    if not isinstance(data, dict) or data.get("language") != "c" or data.get("uncertain"):
        return previous
    anchors, template = data.get("anchors"), data.get("template")
    if not isinstance(anchors, dict) or not isinstance(template, str) or len(template) > MAX_TEMPLATE_LENGTH:
        return previous
    fragments = data.get("answers")
    if not isinstance(fragments, dict) or len(fragments) > MAX_BLANKS or len(anchors) > MAX_BLANKS:
        return previous
    def restore(match):
        value = fragments.get(match[1])
        return value if isinstance(value, str) and len(value) <= MAX_SNIPPET_LENGTH else match[0]

    lines = set()
    for raw in template.splitlines():
        code = _SPACED_C_MARKER.sub(restore, _END_LABEL.sub("", raw))
        lines.add(tuple(source_tokens(code, "c")))
    anchors = {tuple(source_tokens(_END_LABEL.sub("", a["text"]), "c")) for a in anchors.values()
               if isinstance(a, dict) and isinstance(a.get("text"), str)}
    witnessed = anchors & lines
    answers = previous.answers.copy()
    for blank in template_blanks(previous.template, "c"):
        n = blank.id
        if n not in answers or answers[n] != previous.references.get(n):
            continue
        line = previous.template.splitlines()[blank.line-1]
        marker = previous.template[blank.start:blank.end]
        original = source_tokens(line.replace(marker, answers[n]), "c")
        if not original or tuple(original) in witnessed:
            continue
        # Only allow a single reversed comparison or an assignment with identical LHS.
        variants = []
        for tokens in witnessed:
            if (len(tokens) == len(original) and sum(x != y for x, y in zip(tokens, original)) == 1
                    and original[:2] == ["if", "("]):
                old, new = next((x, y) for x, y in zip(original, tokens) if x != y)
                if (old, new) in ((">", "<"), ("<", ">")) and answers[n].count(old) == 1:
                    variants.append(answers[n].replace(old, new))
            if "=" in original and original[-1] == ";" and tokens[-1:] == (";",):
                cut = original.index("=") + 1
                if (list(tokens[:cut]) == original[:cut] and len(tokens) == cut + 5
                        and tokens[cut] == original[0] and tokens[cut+1] == "[" and tokens[cut+3] == "]"
                        and tokens[cut+2].isidentifier() and len(original) == cut + 2
                        and answers[n].endswith(original[cut])):
                    variants.append(answers[n][:-len(original[cut])] + "".join(tokens[cut:-1]))
        if len(variants) == 1:
            answers[n] = variants[0]
    return replace(previous, answers=answers, contexts={} if answers != previous.answers else previous.contexts)


def _remove_extra_read(fill, code, reference_source):
    """Remove an inserted second read only if the whole program then matches the original."""
    if (fill.language != "c" or fill.uncertain or fill.missing or fill.answers != fill.references
            or not fill.answers):
        return None
    pattern = re.compile(r'(?m)^[ \t]*(scanf\("[^"\n]+",\s*&\w+\));[^\n]*\n'
                         r'[ \t]*if\s*\(\s*\1\s*!=\s*1\s*\)\s*return\s+1;[ \t]*(?:\n|$)')
    for m in pattern.finditer(code):
        candidate = code[:m.start()] + m[0].splitlines()[0] + "\n" + code[m.end():]
        if source_tokens(candidate, "c") == source_tokens(reference_source, "c"):
            return candidate
    return None


def _copied_answer_replacement(fill, code, reference_source):
    """Recover only a verbatim student program delivered as the C solution."""
    if fill.language != "c" or fill.uncertain or fill.numbers != fill.answers.keys():
        return None
    if any(not value.strip() or "\n" in value or "#" in value for value in fill.references.values()):
        return None
    original, _ = filled_source(fill.template, template_blanks(fill.template, "c"), fill.answers)
    def without_comments(text):
        return TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], text)
    if (without_comments(original).split() != without_comments(code).split()
            or source_tokens(original, "c") != source_tokens(code, "c")):
        return None
    if source_tokens(original, "c") == source_tokens(reference_source, "c"):
        return None
    return reference_source.rstrip() + "\n"


def _same_c_stmt_kind(a: str, b: str) -> bool:
    """确认两条 C 语句属于同一语法类别，防止从修正版同步参考片段时误绑到其他语句。"""
    sa, sb = a.strip(), b.strip()
    for prefix in ("else if", "if", "while", "for", "return", "printf", "scanf"):
        pa = bool(re.match(rf"^{prefix}\b", sa))
        pb = bool(re.match(rf"^{prefix}\b", sb))
        if pa or pb:
            return pa and pb
    # 赋值/复合赋值语句：要求左值标识符一致
    ma = re.match(r"^([A-Za-z_]\w*(?:\[[^\]]+\])?)\s*(?:[+\-*/%]?=|\+\+|--)", sa)
    mb = re.match(r"^([A-Za-z_]\w*(?:\[[^\]]+\])?)\s*(?:[+\-*/%]?=|\+\+|--)", sb)
    return bool(ma and mb and ma[1] == mb[1])


def _extract_code_ref_for_slot(code: str, template_lines: list[str], blank_line_idx: int, slot_id: int, answer: str) -> str | None:
    """当 references[slot] 误照抄原答、但修正版 code 已修正该空位时，按空号注释或唯一相邻上下文安全提取真正参考语句。"""
    # 1. 优先按修正版中的行尾空号注释（如 // 填空⑤、// 填空题5）唯一匹配
    slot_re = re.compile(
        r"(?://|#)[ \t]*(?:(?:填空题?|空位?|第)[ \t]*)?(?:[\[(（][ \t]*)?"
        r"([1-9][0-9]{0,2}|[①-⑳])(?:[ \t]*[\])）])?(?:[ \t]*空)?(?:[：: \t].*)?$"
    )
    comment_hits = []
    for raw_line in code.splitlines():
        m = slot_re.search(raw_line)
        if m and m[1].translate(_CIRCLED) == str(slot_id):
            stmt = raw_line[:m.start()].strip()
            if stmt:
                comment_hits.append(stmt)
    if len(comment_hits) == 1:
        cand = comment_hits[0]
        if (len(cand) <= MAX_SNIPPET_LENGTH and _same_c_stmt_kind(answer, cand)
                and source_tokens(cand, "c") != source_tokens(answer, "c")):
            return cand

    # 2. 按上下相邻非空代码行在修正版中寻找唯一夹住的语句
    def _clean_lines(raw_lines: list[str]) -> list[str]:
        out = []
        for ln in raw_lines:
            no_cmt = TEMPLATE_TOKEN["c"].sub(lambda t: " " if t[0].startswith(("//", "/*")) else t[0], ln).strip()
            if no_cmt:
                out.append(no_cmt)
        return out

    prev_toks = None
    for idx in range(blank_line_idx - 1, -1, -1):
        cleaned = _clean_lines([template_lines[idx]])
        if cleaned and not next(marker_matches(template_lines[idx], "c"), None):
            prev_toks = source_tokens(cleaned[0], "c")
            break
    next_toks = None
    for idx in range(blank_line_idx + 1, len(template_lines)):
        cleaned = _clean_lines([template_lines[idx]])
        if cleaned and not next(marker_matches(template_lines[idx], "c"), None):
            next_toks = source_tokens(cleaned[0], "c")
            break
    if not prev_toks or not next_toks:
        return None
    code_lines = _clean_lines(code.splitlines())
    code_toks = [source_tokens(ln, "c") for ln in code_lines]
    ctx_hits = [
        code_lines[i] for i in range(1, len(code_lines) - 1)
        if code_toks[i - 1] == prev_toks and code_toks[i + 1] == next_toks
    ]
    if len(ctx_hits) == 1:
        cand = ctx_hits[0]
        if (len(cand) <= MAX_SNIPPET_LENGTH and _same_c_stmt_kind(answer, cand)
                and source_tokens(cand, "c") != source_tokens(answer, "c")):
            return cand
    return None


def _check_python_indent(fill, image_id, settings):
    """Check a single disputed suite body on a light, fixed-pitch code screenshot."""
    from PIL import Image
    from app.services.images import find_image

    rows = fill.template.splitlines()
    if (len(rows) < 7 or any(not row.strip() or "\t" in row for row in rows)
            or any(v.startswith((" ", "\t")) or "\n" in v for v in fill.answers.values())):
        return fill
    found = find_image(image_id, settings)
    if not found:
        return fill
    try:
        with Image.open(found[0]) as image:
            if max(image.size) > 2800:
                return fill
            mask = image.convert("L").point(lambda x: 255 if x < 130 else 0)
    except OSError:
        return fill
    bands = []
    for y in range(mask.height):
        if not mask.crop((0, y, mask.width, y+1)).getbbox():
            continue
        if not bands or y > bands[-1][1]+2:
            bands.append([y, y])
        bands[-1][1] = y
    bands = [(a,b) for a,b in bands if b-a >= 6][-len(rows):]
    if len(bands) != len(rows):
        return fill
    pitch = (bands[-1][0]-bands[0][0])/(len(rows)-1)
    if pitch < 14 or any(abs(a-bands[0][0]-i*pitch)>3 for i,(a,b) in enumerate(bands)):
        return fill
    xs = [mask.crop((0,a,mask.width,b+1)).getbbox()[0] for a,b in bands]
    levels = [len(row)-len(row.lstrip()) for row in rows]
    base = [x for x,level in zip(xs, levels) if not level]
    if len(base)<4 or max(base)-min(base)>3 or min(base)<10:
        return fill
    for blank in template_blanks(fill.template, "python"):
        i = blank.line-1
        if not i or rows[i].strip() != f"___{blank.id}___" or not rows[i-1].rstrip().endswith(":"):
            continue
        parent = levels[i-1]
        if (not parent or levels[i] != 2*parent or abs(xs[i]-xs[i-1])>3
                or not 0.55*pitch < xs[i-1]-min(base) < 2.5*pitch
                or any(abs(x-min(base)-level*(xs[i-1]-min(base))/parent)>4
                       for j,(x,level) in enumerate(zip(xs,levels)) if j!=i)
                or fill.answers[blank.id] != fill.references.get(blank.id)):
            continue
        rows[i] = rows[i].strip()
        return replace(fill, template="\n".join(rows),
                       answers={**fill.answers, blank.id: " "*parent+fill.answers[blank.id]},
                       references={**fill.references, blank.id: " "*levels[i]+fill.references[blank.id]})
    return fill


def check_comment_rows(fill, image_id, settings):
    """Only rebind complete ordered lines; never change the student's program."""
    from app.services.images import numbered_comment_rows
    if fill.language == "python" and not fill.problem and not fill.uncertain and not fill.missing:
        return _check_python_indent(fill, image_id, settings)
    if fill.language != "c" or fill.problem or fill.numbers != fill.answers.keys() or fill.uncertain:
        return fill
    blanks = template_blanks(fill.template, "c")
    lines = fill.template.splitlines()
    if ([b.id for b in blanks] != list(range(1, len(blanks)+1))
            or any(lines[b.line-1].strip() != f"/*[{b.id}]*/" or "\n" in fill.answers[b.id]
                   for b in blanks)):
        return fill
    rows = numbered_comment_rows(image_id, settings, len(blanks), len(lines))
    if not rows or rows == [b.line for b in blanks]:
        return fill
    old = {b.line: b.id for b in blanks}
    if any(abs(a-b) > 1 for a,b in zip(rows, old)) or not set(rows) & old.keys():
        return fill
    if any(fill.references.get(old[i]) != fill.answers[old[i]] for i in old.keys()-set(rows)):
        return replace(fill, problem="图片行尾标记与原答行号冲突，请核对空号。")
    source, _ = filled_source(fill.template, blanks, fill.answers)
    lines = source.splitlines()
    answers, refs, contexts = {}, {}, {}
    for n, row in enumerate(rows, 1):
        line = lines[row-1]
        if not line.strip() or line.lstrip().startswith(("#", "//", "/*")):
            return fill
        answers[n] = line.lstrip()
        refs[n] = fill.references.get(old.get(row), answers[n])
        if str(old.get(row)) in fill.contexts:
            contexts[str(n)] = fill.contexts[str(old[row])]
        lines[row-1] = line[:len(line)-len(line.lstrip())] + f"/*[{n}]*/"
    return replace(fill, template="\n".join(lines), answers=answers, references=refs, contexts=contexts)


def _aligned_c_refs(fill, code):
    """Check whole-line slots against the corrected program, never edit answers."""
    refs = fill.references.copy()
    if (fill.missing or fill.uncertain or fill.numbers != refs.keys()
            or any("\n" in value for value in refs.values())):
        return refs
    blanks = template_blanks(fill.template, "c")
    template = fill.template.splitlines()
    def rows(src):
        clean = TEMPLATE_TOKEN["c"].sub(
            lambda m: "\n"*m[0].count("\n")+" " if m[0].startswith(("//", "/*")) else m[0], src)
        return [(line.strip(), source_tokens(line, "c")) for line in clean.splitlines() if line.strip()]
    fixed = rows(code)
    if not fixed:
        return refs
    for blank in blanks:
        key = blank.id
        ans = fill.answers.get(key, "")
        ref = refs[key]
        if not ans or template[blank.line-1].strip() != f"/*[{key}]*/" or "\n" in ref:
            continue
        src, _ = filled_source(fill.template, blanks, refs)
        pos = len(rows("\n".join(src.splitlines()[:blank.line-1])))
        lines = rows(src)
        if not 0 < pos < len(lines)-1 or lines[pos][1] != source_tokens(ref, "c"):
            continue
        hits = [fixed[j] for j in range(1,len(fixed)-1)
                if fixed[j-1][1] == lines[pos-1][1] and fixed[j+1][1] == lines[pos+1][1]]
        if len(hits) != 1:
            continue
        stmt, tokens = hits[0]
        original = source_tokens(ans, "c")
        if tokens == original and source_tokens(src, "c") != source_tokens(code, "c"):
            # A spurious reference change can consume a scarce comparison run.
            restored, _ = filled_source(fill.template, blanks, {**refs, key: ans})
            if source_tokens(restored, "c") == source_tokens(code, "c"):
                refs[key] = ans
        elif (original and tokens and lines[pos][1] == original and len(stmt) <= MAX_SNIPPET_LENGTH
              and _same_c_stmt_kind(ans, stmt) and tokens[0] == original[0]
              and sum(t == original for _, t in lines) == 1
              and not any(t == original for _, t in fixed)):
            refs[key] = stmt
    return refs


def _align_statements(fill, code):
    """Align reference ranges without rewriting student answers."""
    refs = _aligned_c_refs(fill, code)
    answers = fill.answers.copy()
    lines = fill.template.split("\n")
    original, _ = filled_source(fill.template, template_blanks(fill.template, "c"), fill.answers) if not (
        fill.missing or fill.uncertain) else ("", {})
    compact = re.sub(r"\s+", "", TEMPLATE_TOKEN["c"].sub(lambda m: " ", original))
    for blank in template_blanks(fill.template, "c"):
        key = blank.id
        answer = fill.answers.get(key, "")
        ref = refs.get(key, "")
        if answer.startswith("scanf") and _same_solution("{" + answer + "}", "{" + ref + "}", "c"):
            refs[key] = answer
        line = lines[blank.line - 1]
        marker = f"/*[{key}]*/"
        statement = line.replace(marker, answer).strip()
        if answer and ref == answer and (identity := _print_key(statement)):
            matches = [m[0] for m in _PRINT_VALUE.finditer(TEMPLATE_TOKEN["c"].sub(
                lambda t: " " if t[0].startswith(("//", "/*")) else t[0], code)) if _print_key(m[0]) == identity]
            if (len(matches) == 1 and len(matches[0]) <= MAX_SNIPPET_LENGTH
                    and source_tokens(matches[0], "c") != source_tokens(statement, "c")):
                lines[blank.line - 1] = line[:len(line)-len(line.lstrip())] + marker
                answers[key], refs[key] = statement, matches[0]
                continue
        if (answer and ref and line.strip() == marker
                and source_tokens(answer, "c") == source_tokens(ref, "c")):
            synced = _extract_code_ref_for_slot(code, lines, blank.line - 1, key, answer)
            if synced is not None:
                refs[key] = synced
                continue
        if answer.startswith("printf(") and not ref and answer in code:
            refs[key] = answer
        if re.fullmatch(r"\s*if\s*\(\s*" + re.escape(marker) + r"\s*\)\s*", line):
            wrapped = re.fullmatch(r"if\s*\((.*)\)", ref.strip())
            if wrapped:
                refs[key] = wrapped[1]
        if re.fullmatch(r"\s*printf\s*\(\s*" + re.escape(marker) + r"\s*\)\s*;\s*", line):
            wrapped = re.fullmatch(r"printf\s*\((.*)\)\s*;", ref.strip())
            if wrapped:
                refs[key] = wrapped[1]
        if re.fullmatch(r"avg\s*=\s*sum\s*/\s*n\s*;", answer.strip()):
            matches = re.findall(r"\bavg\s*=\s*(?:\(float\)\s*sum\s*/\s*n|sum\s*/\s*\(float\)\s*n)\s*;", code)
            if len(matches) == 1:
                refs[key] = matches[0]
        if "printf" in line and "平均" in line + answer + "".join(
                fill.answers.get(int(m[1] or m[2]), "") for m in marker_matches(line, "c")):
            if re.fullmatch(r"sum\s*/\s*10", answer.strip()):
                matches = re.findall(r"(?:\(\s*sum\s*\+\s*a\s*\[\s*0\s*\]\s*\)|\bsum)\s*/\s*10\.0\b|"
                                     r"\((?:float|double)\)\s*sum\s*/\s*10\b|\bsum\s*\*\s*1\.0\s*/\s*10\b", code)
                if len(matches) == 1:
                    refs[key] = matches[0]
                    if (all(s in compact for s in ("a[10]", "sum=0;", "for(i=1;i<10;i++)",
                            "sum=sum+a[i];", "max=a[0];", "min=a[0];"))
                            and compact.count("sum=") == 2 and "sum+=" not in compact
                            and "a[0]" not in matches[0]):
                        refs[key] = "(sum + a[0]) / 10.0"
            if answer.startswith('"') and "%.2f" in answer and answer in code:
                refs[key] = answer
    # A formatter may put two successive assignments on one line.
    for n in answers:
        if refs.get(n+1) == "}" and refs.get(n, "").startswith(answers[n]) and answers[n].endswith(";"):
            rest = refs[n][len(answers[n]):].strip()
            target = re.match(r"\w+", answers.get(n+1, ""))
            if (target and re.fullmatch(r"\w+(?:\+\+|--);", rest) and target[0] == rest[:-3] and
                    re.search(rf"/\*\[{n}\]\*/\s*/\*\[{n+1}\]\*/\s*}}", fill.template)):
                trial = {**refs, n: answers[n], n+1: rest}
                if fill.numbers <= trial.keys():
                    rebuilt, _ = filled_source(fill.template, template_blanks(fill.template, "c"), trial)
                    if _same_solution(rebuilt, code, "c"):
                        refs = trial
    return replace(fill, template="\n".join(lines), answers=answers, references=refs)


def _align_python_statements(fill: PhotoFill, code: str) -> PhotoFill:
    """对齐 Python 原答与参考答案粒度（防止片段原答对整行参考），并保留修正版与原答间的缩进层级差异。"""
    lines = fill.template.splitlines()
    answers = dict(fill.answers)
    refs = dict(fill.references)
    code_lines = code.splitlines()
    for blank in template_blanks(fill.template, "python"):
        key = blank.id
        if not (1 <= blank.line <= len(lines)):
            continue
        line = lines[blank.line - 1]
        marker = f"___{key}___"
        if marker not in line or line.count(marker) != 1:
            continue
        other_markers = [m for m in marker_matches(line, "python") if int(m[1] or m[2]) != key]
        if other_markers:
            continue
        indent = line[:len(line) - len(line.lstrip(" \t"))]
        answer = answers.get(key)
        ref = refs.get(key)
        # 1) 行内占位 + 片段原答 vs 整行参考：提升为同粒度的整行占位，原答为代入后的学生完整行（绝不改写学生语义）。
        if (isinstance(answer, str) and isinstance(ref, str)
                and line.strip() != marker and _looks_like_python_full_stmt(ref.strip())):
            rebuilt_answer = line.replace(marker, answer).strip()
            if rebuilt_answer and len(rebuilt_answer) <= MAX_SNIPPET_LENGTH:
                lines[blank.line - 1] = indent + marker
                answers[key] = rebuilt_answer
                refs[key] = _strip_python_comment_preserving_strings(ref).strip()
                line = lines[blank.line - 1]
                answer = answers[key]
                ref = refs[key]
        # 2) 整行占位：若修正版源码中该参考语句的缩进与模板行缩进不同，把缩进纳入原答与参考以在沙箱复现 IndentationError。
        if isinstance(answer, str) and isinstance(ref, str) and line.strip() == marker:
            ref_body = _strip_python_comment_preserving_strings(ref).strip()
            ref_toks = _python_line_tokens(ref_body)
            if ref_toks and not answer.startswith((" ", "\t")):
                matched_indents = {
                    cl[:len(cl) - len(cl.lstrip(" \t"))]
                    for cl in code_lines
                    if _python_line_tokens(_strip_python_comment_preserving_strings(cl)) == ref_toks
                }
                if len(matched_indents) == 1:
                    code_indent = next(iter(matched_indents))
                    if code_indent == indent and indent and ref.startswith(indent):
                        refs[key] = ref_body
                    if code_indent != indent:
                        lines[blank.line - 1] = marker
                        answers[key] = indent + answer
                        refs[key] = code_indent + ref_body
    # Recover several copied whole-line references together. Require identical
    # statement positions, indentation and a full token match after substitution.
    if not fill.uncertain and fill.numbers == refs.keys() == answers.keys():
        fixed = [_strip_python_comment_preserving_strings(row).rstrip() for row in code_lines]
        fixed = [row for row in fixed if row.strip()]
        active = [i for i, row in enumerate(lines) if row.strip() and not row.lstrip().startswith("#")]
        if len(active) == len(fixed):
            proposed = refs.copy()
            for i, row in zip(active, fixed):
                match = re.fullmatch(r"( *)___(\d+)___", lines[i])
                if not match:
                    continue
                key = int(match[2])
                if key not in refs or answers[key] != refs[key] or not row.startswith(match[1]):
                    continue
                candidate = row[len(match[1]):]
                if not candidate or candidate[0].isspace() or len(candidate) > MAX_SNIPPET_LENGTH:
                    continue
                head = re.match(r"(?:for\s+\w+\s+in\b|[a-zA-Z_]\w*\s*=(?!=)|if\b|return\b)", answers[key])
                if head and candidate.startswith(head[0]) and ";" not in candidate:
                    proposed[key] = candidate
            if proposed != refs:
                template = "\n".join(lines)
                trial, _ = filled_source(template, template_blanks(template, "python"), proposed)
                try:
                    if source_tokens(trial.strip(), "python") == source_tokens(code.strip(), "python"):
                        refs = proposed
                except (SyntaxError, tokenize.TokenError):
                    pass
    # A comment alone cannot replace an executable statement.
    for n, ref in list(refs.items()):
        if ref.lstrip().startswith("#") and n in answers and fill.numbers == refs.keys():
            template = "\n".join(lines)
            trial, _ = filled_source(template, template_blanks(template, "python"), {**refs, n: answers[n]})
            try:
                if _same_solution(trial, code, "python"):
                    refs[n] = answers[n]
            except (SyntaxError, tokenize.TokenError):
                continue
    # Recover a copied assignment only if this single change restores the entire solution.
    for n, answer in answers.items():
        lhs = re.match(r"\s*([A-Za-z_]\w*)\s*=(?!=)", answer)
        if not lhs or refs.get(n) != answer or fill.numbers != refs.keys():
            continue
        candidates = [cl for cl in code_lines if re.match(rf"\s*{lhs[1]}\s*=(?!=)", cl)]
        if len(candidates) == 1:
            candidate = _strip_python_comment_preserving_strings(candidates[0]).strip()
            if candidate != answer.strip():
                template = "\n".join(lines)
                trial, _ = filled_source(template, template_blanks(template, "python"), {**refs, n: candidate})
                try:
                    if _same_solution(trial, code, "python"):
                        refs[n] = candidate
                except (SyntaxError, tokenize.TokenError):
                    continue
    return replace(fill, template="\n".join(lines), answers=answers, references=refs)


def _photo_warning(message: str):
    # Windows redirected consoles can use GBK even for Unicode image labels.
    def printable(stream):
        encoding = getattr(stream, "encoding", None) or "utf-8"
        return message.encode(encoding, "backslashreplace").decode(encoding)

    logger.warning("%s", printable(sys.stderr))
    if sys.stdout is not None:
        print("[photo_fill] " + printable(sys.stdout), flush=True)


def annotate_retained_python(reply, checklist):
    """Reuse the retained delivery's own description without touching the original answer."""
    block = next((b for b in FENCE_BLOCK.finditer(reply) if b["language"] in ("py", "python")), None)
    if not block or not checklist:
        return reply
    notes = []
    for field in ("输入来源与字段", "计算与统计口径", "输出格式要求"):
        value = " ".join(checklist.get(field, "").split())
        if value and len(value) <= 160 and not re.search(r"```|coding[:=]|\x00", value):
            notes.append(f"# {field}：{value}\n")
    pos = block.start("code")
    return reply[:pos] + "".join(notes) + reply[pos:]


def _unwrap_repeated_source_header(text: str) -> str:
    """Remove only a redundant opening inside a complete, named source block."""
    for block in FENCE_BLOCK.finditer(text):
        lang = block["language"].lower()
        if lang not in {"c", "py", "python"}:
            continue
        outer = re.search(r"(?m)^[ \t]*\[文件名\s*[:：]\s*([^\]\n]+)\][ \t]*\n\Z",
                          text[:block.start()])
        if not outer:
            continue
        header = re.match(
            r"[ \t\n]*(?:\[语言[ \t]*[:：][ \t]*(?P<label>Python|Py|C语言|C)\][ \t]*\n[ \t]*)?"
            r"(?:\[文件名[ \t]*[:：][ \t]*(?P<name>[^\]\n]+)\][ \t]*\n[ \t]*)?"
            r"(?P<fence>`{3,})(?P<lang>python|py|c)[ \t]*\n", block["code"], re.I)
        if not header or header["fence"] != block["fence"]:
            continue
        name = outer[1].strip()
        if header["name"] and header["name"].strip() != name:
            continue
        aliases = {"c", "c语言"} if lang == "c" else {"py", "python"}
        if (header["lang"].lower() not in aliases or (header["label"] or lang).lower() not in aliases
                or not name.lower().endswith(".c" if lang == "c" else ".py")):
            continue
        body = block["code"][header.end():]
        if body.strip() and not re.search(r"(?m)^[ \t]*`{3,}", body):
            return text[:block.start("code")] + body + text[block.end("code"):]
    return text


def extract_photo_fill(reply: str, previous: PhotoFill | None = None, *, video=False) -> tuple[str, PhotoFill | None, bool]:
    normalized = _unwrap_repeated_source_header(reply.replace("\r\n", "\n"))
    metadata = []

    def _capture_fenced(match: re.Match) -> str:
        metadata.append(match[1].strip())
        return ""

    normalized = _FENCED_PHOTO_FILL.sub(_capture_fenced, normalized)
    start = 0
    prose = []
    for block in FENCE_BLOCK.finditer(normalized):
        prose.extend((_strip_photo_fill_segments(normalized[start:block.start()], metadata), block[0]))
        start = block.end()
    prose.append(_strip_photo_fill_segments(normalized[start:], metadata))
    cleaned = canonical_no_input_checklist("".join(prose)) if metadata else "".join(prose)
    if not metadata:
        return reply, None, False
    cleaned = strip_repeated_checklist(cleaned)
    # A model may abandon malformed JSON and immediately emit its correction.
    if len(metadata) == 2:
        try:
            json.JSONDecoder().raw_decode(metadata[0].lstrip())
        except (ValueError, RecursionError):
            metadata = metadata[1:]

    try:
        if len(metadata) == 1 and '"language"' not in metadata[0]:
            # Infer only when both the raw source and the sole solution agree.
            blocks = [b for b in FENCE_BLOCK.finditer(cleaned) if b["language"] in ("c", "python", "py")]
            data = json.loads(metadata[0], strict=False)
            if isinstance(data, dict) and len(blocks) == 1 and "language" not in data:
                raw = data.get("raw_source")
                if (isinstance(raw, str) and blocks[0]["language"] == "c"
                        and all(re.search(r"(?m)^\s*int\s+main\s*\(", src)
                                for src in (raw, blocks[0]["code"]))):
                    metadata[0] = json.dumps(dict(data, language="c"), ensure_ascii=False)
        fill = parse_photo_fill(metadata[0], video=video) if len(metadata) == 1 else None
        if len(metadata) != 1:
            _photo_warning(f"图片填空解析失败 reason=multiple_blocks count={len(metadata)}")
    except (ValueError, RecursionError) as exc:
        preview = _failure_preview(metadata[0])
        _photo_warning(f"图片填空解析失败 reason={exc} preview={preview}")
        fill = None
    if (previous and not previous.blocked and len(metadata) == 1
            and (fill is None or fill.numbers < previous.numbers)):
        fill = _review_labeled_lines(previous, metadata[0])
    if fill and fill.language == "c" and not fill.problem:
        block = next((b for b in FENCE_BLOCK.finditer(cleaned) if b["language"] == "c"), None)
        if block:
            fill = _align_statements(fill, block["code"])
    elif fill and fill.language == "python" and not fill.problem:
        block = next((b for b in FENCE_BLOCK.finditer(cleaned) if b["language"].lower() in ("py", "python")), None)
        if block:
            fill = _align_python_statements(fill, block["code"])
    is_clear_blank = bool(fill and fill.language == "python" and not fill.answers and not fill.uncertain)
    if fill and not fill.problem and not is_clear_blank and fill.numbers <= fill.references.keys():
        try:
            _, code = parse_generated_code_or_infer(cleaned)
            reference_source, _ = filled_source(fill.template, template_blanks(fill.template, fill.language), fill.references)
            if replacement := (_remove_extra_read(fill, code, reference_source)
                               or _copied_answer_replacement(fill, code, reference_source)):
                block = next((b for b in FENCE_BLOCK.finditer(cleaned) if b["code"] == code), None)
                if block:
                    cleaned = cleaned[:block.start("code")] + replacement + cleaned[block.end("code"):]
                    code = replacement
            problem = None if _same_solution(reference_source, code, fill.language) else "参考片段代入后与修正版的骨架语句不一致。"
        except (ValueError, SyntaxError, tokenize.TokenError):
            problem = "参考片段无法还原为可核对的完整源码。"
        if problem:
            fill = replace(fill, problem=problem)
    notice = fill.notice if fill else UNREADABLE
    return f"{notice}\n\n{cleaned}" if notice else cleaned, fill, True


def pending_review(fill: PhotoFill | None) -> list[tuple[str, str]]:
    if fill is None:
        return [("题面待核对", UNREADABLE)]
    if fill.problem:
        return [("原答转写待核对", fill.notice)]
    if not fill.answers and not fill.uncertain:
        return [("待提供作答", "题面中的空位为空白。提交作答后，可在这里查看原答和错题讲解。")]
    return [("原答未验证", fill.notice or "本轮未取得可用于原答对照的沙箱试跑结果。")]


def trial_summary(label: str, check: PythonCheck, start: float, number: int = 1) -> dict:
    return {**run_summary(label, [], check, round((perf_counter() - start) * 1000)),
            "number": number, "syntax": check.status == "failed" and check.phase == "compile", "diagnostics": []}


def _wasi_line_reader(template: str) -> Callable[[str], str] | None:
    """Adapt one fixed gets statement for WASI only. Keep the original source and line numbers."""
    tokens = source_tokens(template, "c")
    original = _gets_array(tokens)
    if not original or "vs_read_index" in tokens:
        return None
    _, name, _ = original
    statement = re.compile(rf"\bgets[ \t]*\([ \t]*{re.escape(name)}[ \t]*\)[ \t]*;")
    masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), template)
    found = list(statement.finditer(masked))
    if len(found) != 1 or "/*[" in template[found[0].start():found[0].end()]:
        return None
    # Keep this on one line so subsequent compiler diagnostics retain their original line numbers.
    replacement = (f"do {{ if (!fgets({name}, sizeof({name}), stdin)) return 1; "
                   f"for (size_t vs_read_index=0; {name}[vs_read_index]; ++vs_read_index) "
                   rf"if ({name}[vs_read_index]=='\n') {{ {name}[vs_read_index]='\0'; break; }} "
                   "} while (0);")

    def prepare(source: str) -> str:
        masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), source)
        matches = list(statement.finditer(masked))
        if len(matches) != 1:
            return source
        match = matches[0]
        return source[:match.start()] + replacement + source[match.end():]

    return prepare


def unmapped_video_labels(fill: PhotoFill) -> set[int]:
    if fill.language != "c":
        return set()
    labels = {int(match[1].translate(_CIRCLED)) for token in TEMPLATE_TOKEN["c"].finditer(fill.template)
              if token[0].startswith("//") and (match := _END_LABEL.fullmatch(token[0]))}
    return labels.difference(fill.numbers)


def invalid_video_fragment(value: str) -> bool:
    tokens = source_tokens(value, "c")
    return not tokens or any(re.fullmatch(r"__+(?:\d+|[oO])__+", token) or
               (token.isidentifier() and tokens[i+1:i+2] == ["{"] and tokens[i+3:i+4] == ["}"]) or
               (token in ("if", "while") and tokens[i+1:i+4] == ["(", token, "("])
               for i, token in enumerate(tokens))


def same_c_video_program(reference: str, delivered: str, test: PythonTest) -> bool:
    """Only share a passing baseline for matching C or proven redundant input guards."""
    if reference == delivered:
        return True
    if any(re.search(r"\\\r?\n|__LINE__|^\s*#\s*(?!include\b)\w", src, re.M)
           for src in (reference, delivered)):
        return False
    expected, actual = (source_tokens(src, "c") for src in (reference, delivered))
    if _normalize_c_nonsemantic(expected) == _normalize_c_nonsemantic(actual):
        return True
    # A single checked integer read is equivalent only for fully supplied decimal inputs.
    if (test.cases and expected.count("scanf") == actual.count("scanf") == 1
            and expected == _unwrap_input_checks(actual)
            and not set(expected).intersection({"getchar", "fgets", "getc", "fscanf", "stdin"})):
        start = expected.index("scanf")
        fmt = expected[start+2] if start+2 < len(expected) else ""
        main = expected.index("main") if "main" in expected else start
        if (main < start and expected.count("main") == 1 and
                not {"for", "while", "do", "goto"}.intersection(expected[main:start]) and
                re.fullmatch(r'"%d(?: +%d)*"', fmt) and all(
                len(case.stdin.split()) == fmt.count("%d")
                and all(re.fullmatch(r"[+-]?[0-9]{1,9}", v) for v in case.stdin.split())
                for case in test.cases)):
            return True
    # For n followed by exactly n integers, scanf failure and n < 1 cannot
    # fire. Do not extend this equivalence to arbitrary guards or input types.
    if not test.cases or expected.count("scanf") != 2 or actual.count("scanf") != 2:
        return False
    for case in test.cases:
        fields = case.stdin.split()
        if (not fields or not all(re.fullmatch(r"[+-]?[0-9]{1,9}", x) for x in fields)
                or not 0 < int(fields[0]) == len(fields) - 1):
            return False
    start = expected.index("scanf")
    read = expected[start:start+8]
    if len(read) != 8 or read != ["scanf", "(", '"%d"', ",", "&", read[5], ")", ";"]:
        return False
    n = read[5]
    loop = _normalize_input_loops(expected)[start+8:start+32]
    if len(loop) != 24:
        return False
    i = loop[2]
    if loop != ["for", "(", i, "=", "0", ";", i, "<", n, ";", i, "++", ")",
                "scanf", "(", '"%d"', ",", "&", loop[18], "[", i, "]", ")", ";"]:
        return False
    for condition in ([n, "<", "1"], [n, "<=", "0"]):
        guard = ["if", "(", *read[:-1], "!=", "1", "||", *condition, ")", "return", "1", ";"]
        if actual[start:start+len(guard)] == guard:
            actual = actual[:start] + read + actual[start+len(guard):]
            break
    return _normalize_c_nonsemantic(expected) == _normalize_c_nonsemantic(_unwrap_input_checks(actual))


def _video_reference_matches(reference, delivered, test):
    """Accept only unchanged C or input guards that cannot fire on these cases."""
    expected, actual = source_tokens(reference, "c"), source_tokens(delivered, "c")
    if "#" in reference.replace("#include", ""):
        return False
    if expected == actual:
        return True
    actual = _unwrap_input_checks(actual)
    if expected == actual:
        return True
    # Only accept a range check immediately after the first decimal size read.
    if "scanf" not in actual or not test.cases:
        return False
    i = actual.index("scanf")
    read = actual[i:i+8]
    if len(read) != 8 or read != ["scanf", "(", '"%d"', ",", "&", read[5], ")", ";"]:
        return False
    n = read[5]
    guard = actual[i+8:i+21]
    if (len(guard) != 13 or not n.isidentifier() or not re.fullmatch(r"[1-9][0-9]{0,8}", guard[8])
            or guard != ["if", "(", n, "<=", "0", "||", n, ">", guard[8], ")", "return", "1", ";"]):
        return False
    for case in test.cases:
        values = case.stdin.split()
        if not values or not re.fullmatch(r"[0-9]{1,9}", values[0]) or not 0 < int(values[0]) <= int(guard[8]):
            return False
    return expected == actual[:i+8] + actual[i+21:]


def _video_limit_probes(settings, fill, test, reply, report):
    """Keep one original slot at a time, reserving the final run for the corrected program."""
    if not reply or report["status"] != "limit" or fill.language != "c" or fill.blocked:
        return {}
    if fill.numbers != fill.references.keys() or fill.numbers != fill.answers.keys() or fill.uncertain:
        return {}
    blanks = template_blanks(fill.template, "c")
    reference, _ = filled_source(fill.template, blanks, fill.references)
    try:
        _, delivered = parse_generated_code_or_infer(reply)
    except ValueError:
        return {}
    if not _video_reference_matches(reference, delivered, test):
        return {}
    runs = report["runs"]
    probes = {}
    for n in sorted(fill.numbers):
        if len(runs) >= MAX_RUNS - 1:
            break
        if source_tokens(fill.answers[n], "c") == source_tokens(fill.references[n], "c"):
            continue
        code, _ = filled_source(fill.template, blanks, {**fill.references, n: fill.answers[n]})
        start = perf_counter()
        check = run_c_sandbox(settings, code, "c", test)
        probe = trial_summary(f"仅保留第 [{n}] 空原答", check, start, len(runs) + 1)
        probe["compared"] = [n]
        probes[n] = len(runs)
        runs.append(probe)
    return probes


def _slot_context(fill, card, source):
    """Optional teaching text can never change a sandbox verdict or trigger a retry."""
    n = card["id"]
    why = fill.contexts.get(str(n))
    if (card["classification"] != "located" or n in fill.uncertain
            or not card.get("replacement") or card["answer"] == card["replacement"]):
        return ""
    if fill.answers.get(n) != card["answer"] or fill.references.get(n) != card["replacement"]:
        return ""
    if isinstance(why, dict):
        if why.get("old") != card["answer"] or why.get("new") != card["replacement"]:
            return ""
        why = why.get("why")
    if not isinstance(why, str) or not 12 <= len(why) <= 220 or not re.search(r"[\u4e00-\u9fff]", why):
        return ""
    if re.search(r"[\x00-\x1f]|沙箱|实测|试跑|用例|退出码|判错|错空|第.{0,5}空|运行结果|实际输出|输出(?:为|是|了|[:：])|通过测试|修改建议", why):
        return ""
    if re.search(r"你(?:之前|过去|曾经|上次)|历史错题|反复犯|跨题重复|累计.{0,6}次|\d+\s*道题", why):
        return ""
    lines = source.splitlines()
    line = card["line"] - 1
    if not 0 <= line < len(lines):
        return ""
    local = "\n".join(lines[max(0, line-2):line+3]) + " " + card["replacement"]
    names = set(re.findall(r"[a-zA-Z_]\w*", local, re.ASCII))
    linked = names.intersection(re.findall(r"[a-zA-Z_]\w*", why, re.ASCII))
    if not linked.difference({"if", "else", "for", "while", "return", "int", "void", "def", "print", "printf"}):
        return ""
    if re.search(r"检查这一行用到了哪些值|检查何时进入分支|把当前值分别代入|运行超限|资源上限|运行时已", why):
        return ""
    return why.strip().replace(chr(96), "")


def _classify_expectation_conflicts(corrected: PythonCheck, test: PythonTest) -> tuple[list[dict], list[dict]]:
    """区分未核实模型预期冲突（自测预期待核对）与题面标准样例核算冲突。"""
    unverified_conflicts: list[dict] = []
    sample_conflicts: list[dict] = []
    case_results = corrected.case_results or []
    specs = test.cases or []
    for idx, row in enumerate(case_results):
        spec = specs[idx] if idx < len(specs) else None
        source = row.expected_source or (spec.expected_source if spec else None)
        conflict = row.conflict_status or (spec.conflict_status if spec else None)
        if conflict == "sample_conflict":
            sample_conflicts.append({
                "index": idx, "name": row.name, "source": source or "problem_sample",
                "expected": row.expected, "verified_expected": row.verified_expected,
                "verify_basis": row.verify_basis,
            })
        if row.status == "mismatch" and source == "model":
            unverified_conflicts.append({
                "index": idx, "name": row.name, "source": source,
                "expected": row.expected, "actual": row.stdout,
            })
    return unverified_conflicts, sample_conflicts


def _apply_expectation_conflict_guard(report: dict, corrected: PythonCheck, test: PythonTest,
                                      verifier_meta: dict | None = None) -> None:
    """修正版与未核实模型预期冲突时，只暂停依赖冲突用例的归因与收录，保留编译报错与可信用例证据。"""
    unverified_conflicts, sample_conflicts = _classify_expectation_conflicts(corrected, test)
    if verifier_meta:
        report["verifier_meta"] = verifier_meta
    if sample_conflicts:
        report["sample_conflicts"] = sample_conflicts
    if not unverified_conflicts:
        return
    report["expectation_conflicts"] = unverified_conflicts
    conflict_indices = {item["index"] for item in unverified_conflicts}
    runs = report.get("runs") or []
    for row in report.get("blanks") or []:
        if row.get("classification") != "located":
            continue
        # 编译报错与超限探测不依赖输出预期，保留独立证据。
        if row.get("status") == "suspect" and runs and runs[0].get("syntax"):
            continue
        probe_idx = row.get("supporting_run")
        if isinstance(probe_idx, int) and 0 <= probe_idx < len(runs):
            probe = runs[probe_idx]
            if probe.get("label") == "单空编译对照" or "超限对照" in (probe.get("label") or ""):
                continue
        # 若该空位仅由冲突用例的恢复/对比支撑（无任何非冲突用例支撑），降级为 candidate。
        recovered = set(row.get("recovered_cases") or [])
        if recovered and recovered <= conflict_indices:
            row["classification"] = "candidate"
            row["attribution"] = "candidate"
            row["analysis"] = (row.get("analysis") or "") + "（所依赖用例的自测预期待核对，暂不自动定错。）"
        elif row.get("counterfactual") and conflict_indices:
            # 反事实回退依赖全部用例；若修正版在未核实用例上冲突，无法把回退失败唯一归因。
            row["classification"] = "candidate"
            row["attribution"] = "candidate"
            row["analysis"] = (row.get("analysis") or "") + "（同组存在未核实的模型预期冲突，暂保留待核对。）"


def _equivalent_parentheses(fill):
    """Keep the student's redundant parentheses out of the limited reversion budget."""
    import ast

    refs = fill.references.copy()
    blanks = template_blanks(fill.template, "python")
    def tree(values):
        source, _ = filled_source(fill.template, blanks, values)
        return ast.dump(ast.parse(source))

    for n, old in fill.answers.items():
        new = refs[n]
        if old == new or old.replace("(", "").replace(")", "") != new.replace("(", "").replace(")", ""):
            continue
        try:
            if tree(refs) == tree({**refs, n: old}):
                refs[n] = old
        except (SyntaxError, ValueError, RecursionError):
            continue
    return refs


def verify_photo_fill(settings: Settings, fill: PhotoFill, test: PythonTest,
                      run_corrected: Callable[[PythonTest], PythonCheck], task: str, *, video_reply="",
                      budget_used: int = 0, verifier_meta: dict | None = None, delivered_reply=""
                      ) -> tuple[PythonCheck, list[tuple[str, str]]]:
    if fill.blocked or (not fill.answers and not fill.uncertain):
        return run_corrected(test), pending_review(fill)

    prepare = _wasi_line_reader(fill.template) if fill.language == "c" else None
    note = "本机 WASI 不支持 gets，原答与对照试跑统一用 fgets 限长读取并去除换行，保留原填内容。" if prepare else ""
    # An unbound label has no reliable reference. Keep the corrected self-test
    # available, but don't attribute compiler errors to a partial transcription.
    if video_reply and (missing := unmapped_video_labels(fill)):
        start = perf_counter()
        corrected = run_corrected(test)
        note = f"录屏中空位 {blank_labels(missing)} 未能对应代码位置，原答未验证。"
        result = trial_summary("修正版", corrected, start)
        return corrected, [("原答待核对", note), ("实测试跑证据", evidence_text([result]))]
    incomplete = fill.missing | fill.uncertain
    template, references = fill.template, fill.references
    provisional = None
    intro = "原答按题面及用户确认的作答组装。结论以本轮用例为限。"
    if incomplete:
        facts = [f"请核对题面里的空位 {blank_labels(fill.uncertain)}。整题解法和自测继续。"] if fill.uncertain else []
        if fill.missing:
            facts.append(f"题面未填写空位 {blank_labels(fill.missing)}。")
        if not fill.answers or not incomplete <= fill.references.keys():
            facts.append("未取得可运行的原答，原答未验证。")
            start = perf_counter()
            corrected = run_corrected(test)
            result = trial_summary("修正版", corrected, start)
            return corrected, [("原答待补齐或核对", "\n".join(facts)), ("实测试跑证据", evidence_text([result]))]

        # Freeze only the unknown fragments. They must never enter the set of graded answers.
        blanks = template_blanks(template, fill.language)
        fixed = {b.id: references[b.id] if b.id in incomplete else template[b.start:b.end] for b in blanks}
        template, _ = filled_source(template, blanks, fixed)
        references = {k: v for k, v in references.items() if k not in incomplete}
        intro = f"第 {blank_labels(incomplete)} 空暂用参考补齐，仅分析已确认的作答。"

        def provisional(source):
            return (run_c_sandbox(settings, source, "c", test) if fill.language == "c"
                    else run_python_sandbox(settings, source, test))

    analysis_budget = max(1, MAX_RUNS - 1 - max(0, budget_used))
    precomputed_corrected = None
    corrected = None
    result = None
    # Two or three C reversions fit when the verified delivery is also
    # the reference baseline. Never assume the assembled code was executed.
    c_multi = ((video_reply or delivered_reply) and fill.language == "c" and not prepare and analysis_budget >= 4
               and 2 <= sum(fill.answers.get(n) != ref for n, ref in references.items()) <= 3)
    if (((fill.language == "python" and not fill.problem) or c_multi) and not incomplete
            and fill.numbers <= references.keys()):
        if fill.language == "python":
            references = _equivalent_parentheses(fill)
        corrected_start = perf_counter()
        corrected = run_corrected(test)
        result = trial_summary("修正版（同一组用例）", corrected, corrected_start, 0)
        try:
            if c_multi:
                _, ref_src = parse_generated_code_or_infer(video_reply or delivered_reply)
            else:
                ref_src, _ = filled_source(template, template_blanks(template, "python"), references)
            precomputed_corrected = (ref_src, corrected)
        except ValueError:
            precomputed_corrected = None
    analysis = analyze_fill(settings, fill.language, template, fill.answers, references, test, task,
                            max_runs=analysis_budget, prepare_c=prepare, provisional_run=provisional, photo_lines=True,
                            video_lines=bool(video_reply) and fill.language == "c",
                            precomputed_corrected=precomputed_corrected)
    probes = _video_limit_probes(settings, fill, test, video_reply, analysis.report) if not prepare else {}
    if corrected is None:
        corrected_start = perf_counter()
        corrected = run_corrected(test)
        result = trial_summary("修正版（同一组用例）", corrected, corrected_start, len(analysis.report["runs"]) + 1)
    else:
        result["number"] = len(analysis.report["runs"]) + 1
    _apply_expectation_conflict_guard(analysis.report, corrected, test, verifier_meta=verifier_meta)
    if incomplete and analysis.original.status not in {"failed", "mismatch"}:
        facts.append("使用可确认作答进行暂定试跑，原答整体未验证。暂定结果不用于判定未确认空位。")
        if note:
            facts.append(note)
        return corrected, [("原答待补齐或核对", "\n".join(facts)),
                           ("实测试跑证据", evidence_text([*analysis.report["runs"], result]))]
    review = analysis.review.copy()
    if probes:
        runs = analysis.report["runs"]
        for row in analysis.report["blanks"]:
            index = probes.get(row["id"])
            if index is None:
                continue
            row.update(comparison_runs=[index], evidence_runs=[0, index, len(runs)])
            failure = {"limit": "运行达到资源上限", "mismatch": "输出与预期不符"}.get(runs[index]["status"])
            if corrected.status == "passed" and failure:
                reason = f"其他空采用修正版，仅保留这一空的原答时，{failure}。改回参考写法后同组用例通过。"
                row.update(classification="located", status="suspect", supporting_run=index,
                           attribution="isolated", analysis=reason, hint=reason)
        review = wrong_explanation(analysis.report, analysis.source, fill.answers, references)
    heading, evidence = review[0]
    header_parts = [part for part in (intro if incomplete else "", note) if part]
    prefix = ("\n\n".join(header_parts) + "\n\n") if header_parts else ""
    review[0] = (heading, prefix + evidence + "\n\n" + evidence_text([result]))
    if result["status"] == "passed" and any(row["attribution"] == "single" for row in analysis.report["blanks"]):
        title, advice = review[-1]
        review[-1] = (title, advice + f'\n\n修正版复验（试跑 {result["number"]}）：全部 {len(result["cases"])} 组用例通过。')
    view = compact_review(analysis.report, analysis.source, references, corrected=result, provisional_ids=sorted(incomplete))
    if not incomplete and analysis.original.status == "passed" and corrected.status != "passed":
        view["summary"] = "原答已通过当前样例，建议保留原答。修正版未通过，不建议替换。\n" + view["summary"]
    elif analysis.report.get("expectation_conflicts"):
        view["summary"] += "\n修正版与模型预期不一致，相关结果待核对，请查看样例推演。"
    if not incomplete and analysis.original.status == corrected.status == "passed":
        differing = [n for n, value in references.items() if fill.answers.get(n, "").strip() != value.strip()]
        if differing:
            view["summary"] += (f"\n{blank_labels(differing)} 的写法与参考不同，两版均通过当前样例。"
                                "可能是等价写法，也可能需要补充边界输入才能区分。")
    for index, case in enumerate(test.cases, 1):
        if (case.verify_basis or "").startswith("主副对角线要求冲突"):
            view["summary"] += f"\n样例 {index}：{case.verify_basis}"
    if fill.language == "c":
        _flag_reverse_copy(view, analysis.source)
    for card in view["cards"]:
        if context := _slot_context(fill, card, analysis.source):
            card["ai_context"] = context
    from app.services.mistake_stats import apply_history
    apply_history(settings, view)
    if incomplete:
        view["summary"] = intro + "\n" + view["summary"]
        view["details"] = intro + "\n" + view["details"]
    if note:
        view["details"] = note + "\n\n" + view["details"]
    return corrected, ReviewSections(review, view)


def _flag_reverse_copy(view, source):
    """Explain a destructive swap separately from any measured single-line repair."""
    pattern = (r"for\((\w+)=0;\1<(\w+);\1\+\+\)\{(\w+)=(\w+)\[\1\];"
               r"\4\[\1\]=\4\[\2-1-\1\];\4\[\2-1-\1\]=\4\[\1\];\}")
    match = re.search(pattern, "".join(source_tokens(source, "c")))
    if not match:
        return
    i, n, temp, arr = match.groups()
    for card in view["cards"]:
        if card["classification"] != "unverified":
            continue
        line = "".join(source_tokens(source.splitlines()[card["line"]-1], "c"))
        if line == f"{arr}[{n}-1-{i}]={arr}[{i}];":
            card["reason"] = (f"代码检查发现 {arr}[{i}] 已被覆盖，应写回 {temp}。"
                              f"空外循环也要改为 {i} < {n}/2，否则交换两次又会还原。未单独试跑此空。")


def _readable_run_trace(runs: list[dict]) -> str:
    """将沙箱试跑记录整理为清晰易读的分行格式，通过用例不重复打印预期与实际。"""
    blocks = []
    for run in runs:
        label = run.get("label") or "试跑"
        status_map = {"passed": "通过", "mismatch": "输出不符", "failed": "失败"}
        if run.get("syntax"):
            header = f"【{label}】编译未通过"
            diag = (run.get("diagnostic") or "").strip().splitlines()
            first_err = next((line.strip() for line in diag if "error:" in line or "Error:" in line), diag[0].strip() if diag else "编译失败")
            blocks.append(f"{header}\n  报错：{first_err}")
            continue
        status_text = status_map.get(run.get("status", ""), run.get("status", ""))
        lines = [f"【{label}】{status_text}"]
        cases = run.get("cases") or []
        for idx, case in enumerate(cases, 1):
            name = case.get("name") or f"用例 {idx}"
            c_status = status_map.get(case.get("status", ""), case.get("status", ""))
            stdin = (case.get("stdin") or "").strip().replace("\n", " / ") or "（无输入）"
            actual = (case.get("actual") or "").strip().replace("\n", " / ") or "（无输出）"
            expected = (case.get("expected") or "").strip().replace("\n", " / ")
            lines.append(f"  {idx}. {name}（{c_status}）")
            lines.append(f"     输入 {stdin}")
            if case.get("status") == "passed" or not expected or actual == expected:
                lines.append(f"     输出 {actual}")
            else:
                lines.append(f"     预期 {expected}")
                lines.append(f"     实际 {actual}")
        if not cases and run.get("diagnostic"):
            lines.append(f"  诊断：{run['diagnostic'].strip().splitlines()[0]}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def grounded_photo_reply(reply: str, review, check: PythonCheck | None) -> str:
    """Render result claims solely from the run record, including saved history."""
    from app.services.photo_verifier import strip_verifier_blocks

    reply = strip_verifier_blocks(reply)
    try:
        filename, code = parse_generated_code_or_infer(reply)
    except ValueError:
        return "本轮未取得完整源码，原答和修正版的运行状态请查看沙箱记录。"
    blocks = list(FENCE_BLOCK.finditer(reply.replace("\r\n", "\n")))
    cases = next((block[0] for block in blocks if block["language"] == "visionsoul-cases"), "")
    metadata = "\n".join(line for line in FENCE_BLOCK.sub("", reply).splitlines()
                         if re.match(r"^\[(?:题意核对|需要数据文件|输出文件|逐行验收)(?:\]|[ :：])", line))
    language = "c" if filename.endswith(".c") else "python"
    view = getattr(review, "view", None)
    if view:
        facts = view["summary"]
        runs = view["evidence"]["runs"]
        picked = [runs[0], runs[-1]] if len(runs) > 1 else runs[:1]
        evidence = _readable_run_trace(picked)
        pitfalls = "\n".join(f'空位 [{card["id"]}]：{card["reason"]} 修改建议 `{card["answer"]}` → `{card["replacement"]}`。'
                              if card["replacement"] is not None else f'空位 [{card["id"]}]：{card["reason"]}' for card in view["cards"])
    else:
        facts = "\n".join(title + "。" + body for title, body in review) or "运行状态以本轮沙箱记录为准。"
        evidence = (_readable_run_trace([trial_summary("修正版", check, perf_counter())]) if check else
                    "历史记录保留验证状态，本机输入与运行详情请查看当前沙箱窗口。")
        pitfalls = "先核对输入读取、循环范围与结果输出，存疑作答确认后再做逐空判断。"
    flow = whole_outline("", code)[1][1]
    notice = (review[0][1].splitlines()[0] + "\n\n") if review and not view else ""
    return (f'{notice}{metadata}\n[文件名: {filename}]\n```{language}\n{code.rstrip()}\n```\n{cases}\n'
            f'一、题意与整体思路\n本轮按下面的代码流程读取、处理并输出数据。\n{facts}\n\n'
            f'二、分代码块逐段精讲\n{flow}\n\n'
            f'三、样例执行过程推演\n以下为沙箱实测记录。\n{evidence}\n\n'
            f'四、初学者易错点拆解\n{pitfalls}')


def restored_photo_reply(reply: str, result: dict) -> str:
    review = result.get("fill_review")
    if not review:
        return reply
    if view := result.get("fill_review_view"):
        review = ReviewSections(review, view)
    check = PythonCheck.model_validate(result["python_check"]) if result.get("python_check") else None
    return grounded_photo_reply(reply, review, check)
