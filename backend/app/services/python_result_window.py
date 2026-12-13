"""Display sandbox results and submit input to the local sandbox service."""
import ctypes
from ctypes import wintypes as w
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, font, ttk
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def arrange(root, source, language, attempts=0):
    user = ctypes.WinDLL("user32")
    user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    user.MoveWindow.argtypes = [w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.BOOL]
    editor = None
    callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    @callback
    def find_editor(window, _):
        nonlocal editor
        if not user.IsWindowVisible(window):
            return True
        title = ctypes.create_unicode_buffer(4096)
        user.GetWindowTextW(window, title, len(title))
        caption = title.value.casefold()
        if language == "Python":
            matches = source.casefold() in caption and "(3." in caption
        else:
            matches = Path(source).name.casefold() in caption and "visual studio" in caption
        if matches:
            editor = window
            return False
        return True

    user.EnumWindows(find_editor, 0)
    if not editor and attempts < 80:
        root.after(100, lambda: arrange(root, source, language, attempts + 1))
        if attempts:
            return

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

    user.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    user.MonitorFromWindow.restype = w.HANDLE
    user.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.POINTER(MonitorInfo)]
    info = MonitorInfo(ctypes.sizeof(MonitorInfo))
    monitor = user.MonitorFromWindow(editor, 1)
    if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
        area = info.work
        width, height = area.right - area.left, area.bottom - area.top
        left = round(width * 0.53)
        if editor:
            user.ShowWindow(editor, 9)  # Restore a maximized editor before moving it.
            user.MoveWindow(editor, area.left, area.top, left, height, True)
        # Native positioning uses absolute monitor coordinates, including monitors left of the primary.
        root.update_idletasks()
        user.GetParent.argtypes = [w.HWND]
        user.GetParent.restype = w.HWND
        window = user.GetParent(root.winfo_id()) or root.winfo_id()
        user.MoveWindow(window, area.left + left, area.top, width - left, height, True)
    root.deiconify()
    root.lift()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def submit_input(origin, run_id, stdin, approved_file=None, expected=None):
    local = urlsplit(origin)
    if (local.scheme not in {"http", "https"} or local.hostname not in {"127.0.0.1", "localhost", "::1"}
            or local.username is not None or local.path or local.query or local.fragment):
        raise ValueError("只能连接本机 VisionSoul 服务。")
    payload = {"run_id": run_id, "stdin": stdin, "open_result_window": False}
    if approved_file is not None:
        payload["approved_file"] = approved_file
    if expected is not None:
        payload["expected"] = expected
    body = json.dumps(payload).encode("utf-8")
    request = Request(origin + "/api/chat/sandbox-runs", body, {
        "Origin": origin, "Content-Type": "application/json",
    })
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=90) as response:
            return json.load(response)
    except HTTPError as exc:
        with exc:
            try:
                detail = json.load(exc).get("detail")
            except (ValueError, AttributeError):
                detail = None
        if isinstance(detail, list) and any("approved_file" in error.get("loc", []) for error in detail):
            raise ValueError("文件名不符合本机试跑要求，请用字母、数字、中文、空格或连接号命名后重新选择。") from exc
        raise ValueError(detail if isinstance(detail, str) else "试跑请求无效，请检查输入。") from exc
    except (URLError, TimeoutError) as exc:
        raise ValueError("无法连接本机试跑服务，请确认工作台仍在运行。") from exc


def output_panel(parent, mono):
    panel = ttk.Frame(parent)
    panel.pack(fill="both", expand=True)
    text = tk.Text(panel, background="#ffffff", foreground="#0000b3", font=(mono, 12),
                   wrap="word", padx=12, pady=8, relief="flat", undo=False)
    bar = ttk.Scrollbar(panel, command=text.yview)
    bar.pack(side="right", fill="y")
    text.configure(yscrollcommand=bar.set)
    text.pack(side="left", fill="both", expand=True)
    text.tag_configure("label", foreground="#4d4d4d")
    text.tag_configure("error", foreground="#a32222")
    text.configure(state="disabled")
    return text


STATUS_LABELS = {"awaiting_input": "等待输入", "failed": "运行错误", "limit": "运行错误",
                 "mismatch": "运行完成（与预期不符）", "passed": "运行完成（通过）",
                 "ran": "运行完成（未核对预期）"}


def status_text(result):
    label = "自测预期待核对" if result.get("expectation_pending") else STATUS_LABELS.get(result["status"])
    return f"{label} · {result['detail']}" if label else result["detail"]


def show_result(text, result):
    text.configure(state="normal")
    text.delete("1.0", "end")
    if result.get("output_path"):
        text.insert("end", f"结果文件已保存\n{result['output_path']}\n\n", "label")
    if result.get("error_line"):
        text.insert("end", f"源码第 {result['error_line']} 行\n{result['source_line']}\n\n", "error")
    if sample := result.get("sample_file"):
        text.insert("end", f"AI 自测文件 · {sample['filename']}\n{sample['content'].rstrip()}\n\n", "label")
    if result["status"] in {"awaiting_file", "file_unused"}:
        text.insert("end", result["detail"], "label")
        text.configure(state="disabled")
        return
    cases = result["case_results"] or []
    rows = cases or [result]
    for index, row in enumerate(rows):
        if row is not result:
            state = STATUS_LABELS.get(row["status"], row["status"])
            text.insert("end", f"{row['name']} · {state}\n", "label")
        stdin = row.get("stdin")
        if row["status"] == "awaiting_input":
            text.insert("end", "等待输入，请填写本次试跑的标准输入。\n", "label")
        if stdin is not None and row.get("phase") != "compile" and (stdin or row["status"] != "awaiting_input"):
            text.insert("end", "标准输入\n", "label")
            text.insert("end", stdin or "（空输入）", "label")
            if not stdin.endswith("\n"):
                text.insert("end", "\n")
        if row.get("expected") is not None:
            text.insert("end", f"预期输出\n{row['expected'] or '（空输出）'}\n", "label")
        text.insert("end", "实际输出\n", "label")
        text.insert("end", row["stdout"] or "（无输出）", "error" if row["status"] == "mismatch" else ())
        if row["stderr"] and row["status"] != "awaiting_input":
            text.insert("end", "\n" + row["stderr"], "error")
        if index < len(rows) - 1:
            text.insert("end", "\n\n")
    text.configure(state="disabled")


def add_report_tab(tabs, label, sections, empty, *, outline=()):
    page = ttk.Frame(tabs, padding=8)
    tabs.add(page, text=label)
    if not sections:
        ttk.Label(page, text=empty, padding=(8, 6), wraplength=260).pack(anchor="w")
        return page

    def copy_explanation():
        text.clipboard_clear()
        text.clipboard_append(text.get("1.0", "end-1c"))

    controls = ttk.Frame(page)
    controls.pack(fill="x", pady=(0, 6))
    ttk.Button(controls, text="复制讲解", command=copy_explanation).pack(side="right")
    family = font.nametofont("TkDefaultFont").actual("family")
    text = output_panel(page, family)
    text.configure(state="normal", font=(family, 11), foreground="#25332d", padx=16, pady=10, spacing2=4)
    text.tag_configure("section", font=(family, 12, "bold"), foreground="#214e3a", spacing3=6)
    text.tag_configure("block", font=(family, 11, "bold"), foreground="#334e40", spacing1=6)
    def append_sections(items):
        for heading, body in items:
            if text.index("end-1c") != "1.0":
                text.insert("end", "\n\n")
            text.insert("end", heading + "\n", "section")
            body = re.sub(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*", lambda m: m[1] or m[2], body or "本轮讲解未包含这一部分。")
            for line in body.splitlines(keepends=True):
                tag = "block" if re.match(r"^\s*(?:块\s*\d+\s*[｜|]|第\s*[12一二]\s*步|\[\d+\]\s*$)", line) else ()
                text.insert("end", line, tag)

    append_sections(sections)
    text.configure(state="disabled")
    if outline:
        outline_start = text.index("end-1c")
        expanded = tk.BooleanVar(value=False)

        def toggle_outline():
            text.configure(state="normal")
            if expanded.get():
                append_sections(outline)
                text.yview(f"{outline_start} +2c")
            else:
                text.delete(outline_start, "end-1c")
            text.configure(state="disabled")

        ttk.Checkbutton(controls, text="整题脉络", variable=expanded, command=toggle_outline).pack(side="left")
    return page


def card_context(card, lines):
    """Explain the relationship to the surrounding statements without changing the verdict."""
    index = card["line"] - 1
    if not 0 <= index < len(lines):
        return ""
    def condition(value):
        value = re.sub(r"\s+", "", value or "")
        match = re.fullmatch(r"if\((.*)\):?", value)
        return match[1] if match else value

    old, new = condition(card["answer"]), condition(card.get("replacement"))
    current = lines[index].strip()
    tail = re.sub(r"\s+", "", "\n".join(lines[index:index+8]))
    if card["classification"] == "located" and new:
        divisible = re.fullmatch(r"(\w+(?:\[\w+\])?)%([1-9]\d*)==0", new)
        if divisible:
            value, divisor = divisible.groups()
            remainder = re.fullmatch(re.escape(value + "%" + divisor) + r"==(-?[1-9]\d*)", old)
            counter = re.match(r"if\(" + re.escape(old) + r"\)\{?(\w+)(?:\+\+|\+=1);", tail)
            if remainder and counter:
                return (f"每次循环检查当前元素 {value}，只有条件成立才会给 {counter[1]} 加 1。"
                        f"原答统计的是除以 {divisor} 余 {remainder[1]} 的数，会漏掉能整除的数。"
                        f"要统计 {divisor} 的倍数，余数必须等于 0。")
        reversal = _reverse_step(card, lines)
        if reversal:
            var, left, fix, lo, hi, size, array, _ = reversal
            side, start, move, wrong = ("左", "0", "右", "左") if left else ("右", f"{size} - 1", "左", "右")
            return (f"{var} 从 {start} 开始，标记待逆序区间的{side}端。"
                    f"上面已交换 {array}[{lo}] 和 {array}[{hi}]，下一轮要处理里面的一对。"
                    f"{old} 会向{wrong}移出区间，应使用 {fix} 向{move}移到下一个待交换的元素。"
                    f"当 {lo} 和 {hi} 相遇或交错时，{lo} < {hi} 不再成立，循环结束。")
        pair = re.fullmatch(r"(\w+)\[(\w+)\]([<>])\1\[\2\+1\]", new)
        if pair:
            arr, pos, op = pair.groups()
            left, right = f"{arr}[{pos}]", f"{arr}[{pos}+1]"
            if f"{left}={right};" in tail or f"{left},{right}={right},{left}" in tail:
                order, relation = ("升序", "大于") if op == ">" else ("降序", "小于")
                why = (f"原答把 {arr}[0] 固定在首位，{pos} 往后走时，比较的就不再是准备交换的那一对。"
                       if f"{arr}[0]" in old else
                       "原答会把顺序已经正确的两个数交换。" if old == left + ("<" if op == ">" else ">") + right
                       else f"原条件 {old} 和下方交换所需的条件不同。")
                return (f"随着 {pos} 递增，下方交换的是相邻的 {left} 和 {right}。"
                        f"要按{order}排列，只有左边的数{relation}右边时才应交换。{why}")
        count = re.search(r"(\w+)(?:\+\+|\+=1)", tail.split("}", 1)[0])
        if count and old.endswith(">=0") and new == old[:-3] + ">0":
            return (f"条件成立时，下面的 {count[1]} 就加 1。统计正数时，0 不应计入。"
                    f"原答让 0 也通过了判断，改成 {new} 才只统计大于 0 的值。")
        parity = re.fullmatch(r"(.+)%2(==0|!=0|==1)", new)
        if parity and old.startswith(parity[1] + "%2"):
            value, test = parity.groups()
            kind = "偶数" if test == "==0" else "奇数"
            branch = tail.split("else", 1)[0]
            if "printf(" in branch and kind in branch:
                return (f"条件成立时，下方会输出“{kind}”。{value} % 2 是除以 2 的余数，"
                        f"余数{'为 0' if kind == '偶数' else '不为 0'} 才是{kind}。"
                        f"原条件 {old} 让程序走错了分支，所以要用 {new}。")
            if count and kind == "偶数":
                return f"下方的 {count[1]} 只应在遇到偶数时加 1。{value} 除以 2 余数为 0 才是偶数，原条件 {old} 会漏掉它们。"
        extreme = re.fullmatch(r"(\w+\[\w+\])([<>])(\w+)", new)
        if extreme and f"{extreme[3]}={extreme[1]};" in tail:
            item, op, best = extreme.groups()
            direction = "大" if op == ">" else "小"
            return f"{best} 保存到目前为止的最{direction}值。下方赋值会覆盖它，所以只有当前元素 {item} 更{direction}时才应更新。"
    # For unfamiliar constructs show the actual dependency rather than invent a diagnosis.
    def neighbor(rows):
        return next((s.strip() for s in rows if s.strip() not in ("", "{", "}")
                     and not s.strip().startswith(("//", "#"))), "")
    before = neighbor(reversed(lines[max(0, index-4):index]))
    after = neighbor(lines[index+1:index+5])
    if re.fullmatch(r"if\s*\(.*\)\s*[:{]?", current) and after and not after.startswith("else"):
        note = f"这一行决定是否执行下方的「{after[:90]}」。"
        if new:
            note += "把当前值分别代入原条件和参考条件，检查何时进入分支。"
        return note
    if before and after:
        return f"对照上文「{before[:70]}」和下文「{after[:70]}」，检查这一行用到了哪些值，又把什么结果传给了下一步。"
    return ""


def _reverse_step(card, lines):
    """Recognize the index update following a two-ended swap."""
    index = card["line"] - 1
    if not 0 <= index < len(lines):
        return ""
    step = re.fullmatch(r"(\w+)(\+\+|--)", re.sub(r"\s+", "", card["answer"]))
    if not step:
        return ""
    var, op = step.groups()
    left = op == "--"
    fix = var + ("++" if left else "--")
    if re.sub(r"\s+", "", card.get("replacement") or "") != fix:
        return ""
    code = re.sub(r"//[^\n]*|\s+", "", "\n".join(lines[:index]))
    loop = re.search(r"(\w+)=0;(\w+)=(\w+)-1;while\(\1<\2\)\{([^{}]*)$", code)
    if not loop:
        return ""
    lo, hi, size, body = loop.groups()
    swap = re.search(r"(\w+)\[" + lo + r"\]=\1\[" + hi + r"\];", body)
    if var != (lo if left else hi) or not swap:
        return ""
    return var, left, fix, lo, hi, size, swap[1], code


def reverse_loop_reason(card, lines, stdin):
    """Infer the first index update from a recognizable two-ended reversal."""
    reversal = _reverse_step(card, lines)
    if not reversal:
        return ""
    var, left, fix, _, _, size, _, code = reversal
    values = stdin.split()
    if (not values or str(len(values) - 1) != values[0] or len(values) < 3
            or not re.search(r'scanf\("%d",&' + size + r'\);', code)):
        return ""
    last = len(values) - 2
    start, end, direction = (0, -1, "右") if left else (last, last + 1, "左")
    op = "--" if left else "++"
    return (f"原答 {var}{op} 使下标 {var} 第一次就从 {start} 变为 {end}，"
            f"超出本组数据的下标范围 0～{last}。两端无法靠拢，试跑超限。"
            f"改为 {fix} 后，{var} 向{direction}移动，两个下标逐步靠拢。")


def card_result(card, runs, lines=()):
    """Compare a single retained answer with the same case in the corrected run."""
    fallback = card["reason"]
    if card.get("attribution") != "isolated" or not runs or runs[-1]["status"] != "passed":
        return fallback
    probe = next((r for r in runs if r.get("compared") == [card["id"]]), None)
    if not probe:
        return fallback
    for old, new in zip(probe["cases"], runs[-1]["cases"]):
        if (old["status"] not in ("limit", "mismatch") or new["status"] != "passed"
                or any(old.get(k) != new.get(k) for k in ("name", "stdin", "expected"))):
            continue
        before, after = old["actual"].splitlines(), new["actual"].splitlines()
        prefix = f'只改这一空后，用例「{old["name"]}」'
        for i, line in enumerate(after):
            if i < len(before) and before[i] == line:
                continue
            if not line.strip() or len(line) > 100:
                break
            if old["status"] == "limit" and i == len(before):
                cause = reverse_loop_reason(card, lines, old.get("stdin", ""))
                if cause:
                    return f'用例「{old["name"]}」中，{cause}正常输出「{line.rstrip()}」，与预期一致。'
                return (f'原先运行超限，未输出第 {i+1} 行。{prefix}第 {i+1} 行'
                        f'正常输出「{line.rstrip()}」，与预期一致。')
            if old["status"] == "mismatch" and i < len(before) and len(before[i]) <= 100:
                return f'{prefix}第 {i+1} 行从「{before[i]}」变为「{line}」，与预期一致。'
            break
    return fallback


def add_compact_review(tabs, view, *, outline=()):
    page = ttk.Frame(tabs, padding=8)
    tabs.add(page, text="错题讲解")
    controls = ttk.Frame(page)
    controls.pack(fill="x", pady=(0, 6))
    footer = ttk.Frame(page)
    footer.pack(side="bottom", fill="x", pady=(6, 0))
    family = font.nametofont("TkDefaultFont").actual("family")
    text = output_panel(page, family)
    text.configure(state="normal", font=(family, 11), foreground="#25332d", padx=16, pady=12, spacing2=5)
    text.tag_configure("heading", font=(family, 12, "bold"), foreground="#214e3a", spacing1=12, spacing3=8)
    text.tag_configure("operator", font=(family, 11, "bold"))
    text.tag_configure("detail", elide=True)
    text.insert("end", view["summary"] + "\n", "heading")
    lines = view.get("evidence", {}).get("source", "").splitlines()
    for card in view["cards"]:
        status = card.get("verdict") or {"located": "需修改", "candidate": "待核对", "unverified": "未验证"}[card["classification"]]
        text.insert("end", f'\n空位 [{card["id"]}] · 第 {card["line"]} 行 · {status}\n', "heading")
        shown_answer = card.get("display_answer") or card["answer"]
        text.insert("end", f'原答  {shown_answer}\n\n')
        context = card.get("ai_context") or card_context(card, lines)
        if context:
            text.insert("end", f"上下文联系  {context}\n\n")
        text.insert("end", card_result(card, view.get("evidence", {}).get("runs", []), lines) + "\n")
        suggestion = (card.get("display_change") or f'{card["answer"]} → {card["replacement"]}'
                      if card["replacement"] is not None
                      else "待补充可核对的参考片段后复验。")
        change = re.fullmatch(r"([^\w\s→]+)(\s*→\s*)([^\w\s→]+)", suggestion)
        if change:
            text.insert("end", "\n修改建议：  ", (), change[1], "operator", "    改为    ", (), change[3], "operator", "\n", ())
        else:
            text.insert("end", "\n修改建议：  " + suggestion + "\n")
        if card["reminder"]:
            text.insert("end", "\n避坑提醒  " + card["reminder"] + "\n")
    details = view["details"]
    if outline:
        details += "\n\n整题脉络\n" + "\n\n".join(title + "\n" + body for title, body in outline)
    text.insert("end", "\n\n沙箱对照与试跑详情\n" + details, "detail")
    text.configure(state="disabled")
    expanded = tk.BooleanVar(value=False)

    def toggle():
        text.tag_configure("detail", elide=not expanded.get())

    def copy_review():
        text.clipboard_clear()
        text.clipboard_append(text.get("1.0", "end-1c"))

    ttk.Checkbutton(footer, text="查看沙箱对照与试跑详情", variable=expanded, command=toggle).pack(side="left")
    ttk.Button(controls, text="复制讲解", command=copy_review).pack(side="right")
    return page


def add_explanation_tab(tabs, sections):
    if len(sections) == 3:
        headings = ("一、整体思路", "二、逐段代码解析", "三、易错提醒")
        bodies = [(heading, body) for heading, body in zip(headings, sections) if body]
    else:
        headings = ("一、题意与整体思路", "二、分代码块逐段精讲", "三、初学者易错点拆解")
        bodies = list(zip(headings, sections[:2] + sections[3:]))
    return add_report_tab(tabs, "整题讲解", bodies, "本次运行没有整题讲解。")


def add_manual_run(root, tabs, initial, mono):
    page = ttk.Frame(tabs, padding=8)
    tabs.add(page, text="手动试跑")
    mode = initial.get("input_mode")
    stdin_group = ttk.Frame(page)
    if mode != "file":
        stdin_group.pack(fill="x")
    ttk.Label(stdin_group, text="标准输入（按题目格式填写，可分多行）").pack(anchor="w")
    entry = tk.Text(stdin_group, height=4, wrap="word", font=(mono, 11), undo=True)
    entry.pack(fill="x", pady=(4, 6))
    reference = ttk.Frame(page)
    reference.pack(fill="x", pady=(0, 6))
    ttk.Label(reference, text="参考屏幕输出（可选）").pack(anchor="w")
    expected_entry = tk.Text(reference, height=2, wrap="word", font=(mono, 11))
    expected_entry.pack(fill="x")
    controls = ttk.Frame(page)
    controls.pack(fill="x", pady=(0, 6))
    selected_file = None
    needs_file = mode in {"file", "both"} if mode else (
        initial["status"] in {"awaiting_file", "file_unused"} or bool(initial.get("data_file")))
    status = tk.StringVar(value="请为本轮选择只读数据文件。" if needs_file else "可填写标准输入，或选择文件导入。")
    file_hint = "未选择文件。所选文件内容会作为标准输入。" if mode == "stdin" else "未选择本轮只读数据文件。"
    file_label = tk.StringVar(value=file_hint)

    def clear_file():
        nonlocal selected_file
        selected_file = None
        file_label.set(file_hint)
        clear_button.configure(state="disabled")
        entry.configure(state="normal")

    def choose_file():
        nonlocal selected_file
        picked = filedialog.askopenfilename(parent=root, title="选择本轮只读数据文件",
                                             filetypes=[("数据文件", "*.txt *.csv *.json")])
        if not picked:
            return
        path = Path(picked)
        try:
            if path.suffix.lower() not in {".txt", ".csv", ".json"}:
                raise ValueError("请选择 TXT、CSV 或 JSON 文件。")
            with path.open("rb") as file:
                data = file.read(8193)
            if len(data) > 8192:
                raise ValueError("数据文件超过 8 KiB，请选择较小的文件。")
            selected_file = {"filename": path.name, "content": data.decode("utf-8-sig")}
        except (ValueError, OSError) as exc:
            clear_file()
            if isinstance(exc, UnicodeDecodeError):
                file_label.set("文件不是 UTF-8 编码，请另存为 UTF-8 后再选择。")
            elif isinstance(exc, OSError):
                file_label.set("本机文件读取失败，请确认文件仍在原位置。")
            else:
                file_label.set(str(exc))
            return
        file_label.set(f"标准输入来自：{path.name}" if mode == "stdin" else f"本轮只读文件：{path.name}")
        clear_button.configure(state="normal")
        if mode == "stdin":
            entry.configure(state="disabled")

    file_button = ttk.Button(controls, text="选择数据文件", command=choose_file)
    file_button.pack(side="left", padx=(0, 6))
    clear_button = ttk.Button(controls, text="清除", command=clear_file, state="disabled")
    clear_button.pack(side="left", padx=(0, 6))
    ttk.Label(page, textvariable=file_label, wraplength=450).pack(anchor="w")
    ttk.Label(controls, textvariable=status, wraplength=380).pack(side="left", fill="x", expand=True)
    output = output_panel(page, mono)
    responses = SimpleQueue()

    def receive():
        nonlocal needs_file
        try:
            result, error = responses.get_nowait()
        except Empty:
            root.after(80, receive)
            return
        entry.configure(state="normal")
        expected_entry.configure(state="normal")
        button.configure(state="normal")
        file_button.configure(state="normal")
        if error is not None:
            status.set(error)
            return
        filename = result.get("data_file")
        returned_mode = result.get("input_mode")
        if returned_mode:
            needs_file = returned_mode in {"file", "both"}
        else:
            needs_file = needs_file or bool(filename) or result["status"] in {"awaiting_file", "file_unused"}
        button.configure(text="授权并试跑" if needs_file else "运行")
        status.set(f"实际读取：{filename} · {status_text(result)}" if filename else status_text(result))
        show_result(output, result)

    def run():
        nonlocal selected_file
        if needs_file and selected_file is None:
            status.set("请先从数据所在目录选择本轮要读取的文件。")
            return
        stdin = "" if mode == "file" or (mode == "stdin" and selected_file) else entry.get("1.0", "end-1c")
        expected = expected_entry.get("1.0", "end-1c")
        if stdin and not stdin.endswith("\n"):
            stdin += "\n"
        if len(stdin) > 4096:
            status.set("标准输入最多 4096 个字符。")
            return
        if len(expected) > 4096:
            status.set("参考屏幕输出最多 4096 个字符。")
            return
        approved_file, selected_file = selected_file, None
        file_label.set(file_hint)
        entry.configure(state="disabled")
        expected_entry.configure(state="disabled")
        button.configure(state="disabled")
        file_button.configure(state="disabled")
        clear_button.configure(state="disabled")
        status.set("正在沙箱试跑…")

        def worker():
            try:
                responses.put((submit_input(initial["origin"], initial["run_id"], stdin, approved_file, expected or None), None))
            except (ValueError, OSError) as exc:
                responses.put((None, str(exc)))

        Thread(target=worker, daemon=True).start()
        root.after(80, receive)

    button = ttk.Button(controls, text="授权并试跑" if needs_file else "运行", command=run)
    button.pack(side="right")
    if initial["status"] in {"awaiting_input", "awaiting_file", "file_unused"}:
        status.set(initial["detail"])
        show_result(output, {**initial, "case_results": []} if initial.get("case_source") == "model" else initial)
        if initial.get("case_source") != "model" and not initial.get("wrong_explanation"):
            tabs.select(page)
            root.after_idle(file_button.focus_set if needs_file else entry.focus_set)


def main():
    with sys.stdin.buffer as stream:
        result = json.load(stream)
    root = tk.Tk()
    root.withdraw()
    root.title(f"VisionSoul 沙箱输出 — {result['name']}")
    root.geometry("560x530")
    root.minsize(320, 260)
    language = result.get("language", "Python")
    ttk.Label(root, text=f"{language} 沙箱输出", padding=(12, 8)).pack(anchor="w")
    mono = "Consolas" if "Consolas" in font.families(root) else "Courier New"
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=6, pady=(0, 6))
    automatic = ttk.Frame(tabs)
    review = result.get("wrong_explanation") or []
    sections = result.get("explanation") or []
    automatic_label = "AI 自测" if review or result.get("case_source") == "model" else "我的数据" if result.get("data_file") else "首次运行"
    tabs.add(automatic, text=automatic_label)
    if review:
        description = "修正版 · 沙箱验收" if sections else "原始作答 · 使用本轮提供的用例"
        ttk.Label(automatic, text=description, padding=(8, 6)).pack(anchor="w")
    if result.get("data_file"):
        ttk.Label(automatic, text=f"实际读取：{result['data_file']}", padding=(8, 6)).pack(anchor="w")
    ttk.Label(automatic, text=status_text(result), padding=(8, 6), wraplength=475).pack(anchor="w")
    show_result(output_panel(automatic, mono), result)
    if result.get("origin") and result.get("run_id"):
        add_manual_run(root, tabs, result, mono)
    explanation = (add_explanation_tab(tabs, sections) if sections else
                   add_report_tab(tabs, "整题讲解", result.get("fill_outline") or [], "本次运行没有整题讲解。"))
    view = result.get("review_view")
    # 优先以极简卡片模式（add_compact_review）展示错题摘要与逐空修改建议。
    wrong = (add_compact_review(tabs, view) if view and view.get("summary") and "cards" in view and "details" in view else
             add_report_tab(tabs, "错题讲解", review, "提交填空或局部作答后，可在这里查看错题讲解。"))
    if len(sections) == 4:
        add_report_tab(tabs, "样例推演", [("样例执行过程推演", sections[2])], "本次运行没有样例推演。")
    if review and review[0][0] != "待提供作答":
        tabs.select(wrong)
    elif sections and result["status"] in {"passed", "ran"} and not result.get("expectation_pending"):
        tabs.select(explanation)
    arrange(root, result["editor_path"], language)
    if sys.stdout:
        sys.stdout.buffer.write(b"visionsoul-ready\n")
        sys.stdout.buffer.flush()
    root.mainloop()


if __name__ == "__main__":
    main()
