"""将已保存的单份图片或视频解题回复交给本机 IDE。"""
import ast
from io import StringIO
import json
from collections.abc import Callable
from importlib.util import find_spec
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import tokenize
from tempfile import TemporaryFile
from threading import Event, Thread
from uuid import NAMESPACE_URL, uuid4, uuid5
from xml.sax.saxutils import escape

from app.core.config import Settings
from app.services.deepseek import CodeOutputTruncated, check_code_output
from app.services.c_sandbox import c_literal_input
from app.services.python_sandbox import PythonCheck, PythonTest, python_literal_input
from app.services.file_row_check import FileRowCheck, requests_row_check
from app.services.code_reruns import remember_source
from app.services.source_files import (
    CODE_REQUEST, FENCE_BLOCK, FILE_DECLARATION, parse_generated_code, parse_generated_code_or_infer, parse_task_checklist,
    save_dated_source, source_directory, UnsupportedDeliveryLanguage, validate_task_checklist, write_source,
)

logger = logging.getLogger(__name__)
REQUIRES_DATA_FILE = re.compile(r"^\s*\[需要数据文件\]\s*$", re.MULTILINE)
CLARIFICATION_REQUIRED = re.compile(r"^[ \t]*\[需确认题意\][ \t]*$", re.MULTILINE)
CHINESE_COMMENT = re.compile(r"[\u3400-\u9fff]")
C_LEXICAL_NOISE = re.compile(
    r"/\*[\s\S]*?(?:\*/|\Z)|//(?:\\\r?\n|[^\r\n])*"
    r"""|"(?:\\[^\r\n]|[^"\\\r\n])*"|'(?:\\[^\r\n]|[^'\\\r\n])*'""",
)
C_MAIN = re.compile(r"\bmain\s*\([^)]*\)\s*\{")
C_LEGACY_LINE_INPUT = re.compile(r"\bgets\s*\(")
CODE_PROCEED_CONFIRMATION = re.compile(
    r"请(?:你|您)?(?:在)?\s*(?:下一轮|下轮|现在|先)?\s*确认\s*(?:后|即可|就)?(?:再|我再)?"
    r"(?:生成|编写|补全|交付)(?:完整)?(?:代码|源码|程序)?[。！？?!]?"
    r"|(?:是否需要我|需要我|要不要我|要我)(?:现在|继续)?(?:生成|编写|补全|交付)"
    r"(?:完整)?(?:代码|源码|程序)(?:吗)?[？?]?"
)
VIDEO_PROGRAMMING_TASK = re.compile(
    r"编程(?:题|作业|练习)|程序设计题|(?:C(?:\+\+)?(?:语言)?|Python)\s*(?:题|填空)|代码填空",
    re.IGNORECASE,
)


def needs_task_clarification(reply: str) -> bool:
    prose = FENCE_BLOCK.sub("", reply.replace("\r\n", "\n"))
    return CLARIFICATION_REQUIRED.search(prose) is not None


CODE_DELIVERY_TASK = (Path(__file__).resolve().parents[1] / "prompts" / "code_delivery.md").read_text(encoding="utf-8").strip()
CODE_EXPLANATION_TASK = (Path(__file__).resolve().parents[1] / "prompts" / "code_explanation.md").read_text(encoding="utf-8").strip()
EXPLANATION_TITLES = ("题意与整体思路", "分代码块逐段精讲", "样例执行过程推演", "初学者易错点拆解")
LEGACY_EXPLANATION_TITLES = ("整体解题思路", "关键代码模块与变量分工", "初学者易错点")
EXPLANATION_SECTION = re.compile(
    r"(?:^[ \t#*>+①②③④一二三四1234.、()（）-]*|[ \t]*[①②③④][ \t]*)"
    rf"(?P<title>{'|'.join((*EXPLANATION_TITLES, *LEGACY_EXPLANATION_TITLES))})[ \t*:：]*",
    re.MULTILINE,
)


def explanation_sections(reply: str) -> list[str]:
    prose = FENCE_BLOCK.sub("", reply.replace("\r\n", "\n")).partition("\n\n时间依据（")[0]
    sections = {}
    headings = list(EXPLANATION_SECTION.finditer(prose))
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(prose)
        body = prose[heading.end():end].strip(" \t\n*")
        if body:
            sections.setdefault(heading["title"], body)
    if not sections:
        return []
    titles = EXPLANATION_TITLES if any(title in sections for title in EXPLANATION_TITLES) else LEGACY_EXPLANATION_TITLES
    return [sections.get(title, "") for title in titles]


def visual_studio_solution(source: Path, folder: Path) -> Path:
    """为单文件 C/C++ 源码创建可运行的 Win32 控制台项目。"""
    project = folder / "VisionSoulCode.vcxproj"
    guid = "{" + str(uuid5(NAMESPACE_URL, str(folder))).upper() + "}"
    write_source(project, f'''<?xml version="1.0" encoding="utf-8"?>
<Project DefaultTargets="Build" ToolsVersion="4.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <ItemGroup Label="ProjectConfigurations">
    <ProjectConfiguration Include="Debug|Win32">
      <Configuration>Debug</Configuration><Platform>Win32</Platform>
    </ProjectConfiguration>
  </ItemGroup>
  <PropertyGroup Label="Globals"><ProjectGuid>{guid}</ProjectGuid><Keyword>Win32Proj</Keyword></PropertyGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.Default.props" />
  <PropertyGroup Label="Configuration">
    <ConfigurationType>Application</ConfigurationType><UseDebugLibraries>true</UseDebugLibraries>
  </PropertyGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.props" />
  <ItemDefinitionGroup><Link><SubSystem>Console</SubSystem></Link></ItemDefinitionGroup>
  <ItemGroup><ClCompile Include="{escape(str(source))}" /></ItemGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.targets" />
</Project>
''')
    solution = folder / f"{source.name}.sln"
    write_source(solution, f'''Microsoft Visual Studio Solution File, Format Version 11.00
# Visual Studio 2010
Project("{{BC8A1FFA-BEE3-4634-8014-F334798102B3}}") = "VisionSoulCode", "{project.name}", "{guid}"
EndProject
Global
    GlobalSection(SolutionConfigurationPlatforms) = preSolution
        Debug|Win32 = Debug|Win32
    EndGlobalSection
    GlobalSection(ProjectConfigurationPlatforms) = postSolution
        {guid}.Debug|Win32.ActiveCfg = Debug|Win32
        {guid}.Debug|Win32.Build.0 = Debug|Win32
    EndGlobalSection
EndGlobal
''')
    return solution


def launch_ide(args: list[str], folder: Path) -> None:
    """用 Windows ShellExecute 打开 IDE 的正常窗口，单独传递路径参数。"""
    if os.name != "nt":
        raise OSError("本机 IDE 自动打开仅支持 Windows。")
    env = {key: value for key, value in os.environ.items() if key.upper() != "DEEPSEEK_API_KEY"}
    launch = 'import os, sys; os.startfile(sys.argv[1], "open", sys.argv[2], sys.argv[3], 1)'
    subprocess.run(
        [sys.executable, "-c", launch, args[0], subprocess.list2cmdline(args[1:]), str(folder)],
        cwd=folder, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=10,
    )


def viewer_started(viewer: subprocess.Popen, timeout: float = 5.0) -> bool:
    ready = Event()
    acknowledged = False

    def receive():
        nonlocal acknowledged
        try:
            with viewer.stdout as stream:
                acknowledged = stream.readline(32) == b"visionsoul-ready\n"
        except OSError:
            logger.warning("读取桌面窗口启动确认失败", exc_info=True)
        finally:
            ready.set()

    Thread(target=receive, daemon=True).start()
    if ready.wait(timeout) and acknowledged and viewer.poll() is None:
        return True
    if viewer.poll() is None:
        viewer.terminate()
    return False


def show_sandbox_result(source: Path, check: PythonCheck, *, run_id: str | None = None,
                        origin: str | None = None, explanation: list[str] | None = None,
                        wrong_explanation: list[tuple[str, str]] | None = None,
                        fill_outline: list[tuple[str, str]] | None = None) -> bool:
    """Send rendered data over stdin to the trusted desktop viewer."""
    launcher = Path(sys.executable).with_name("pythonw.exe")
    if os.name != "nt" or not launcher.is_file() or not find_spec("tkinter"):
        return False
    fields = {"detail", "status", "stdin", "stdout", "stderr", "phase", "case_source", "data_file", "output_path",
              "expected", "error_line", "source_line", "sample_file", "input_mode", "stdin_file", "expectation_pending"}
    result = check.model_dump(include=fields)
    result["case_results"] = [row.model_dump(include={"name", "status", "stdin", "stdout", "stderr", "phase", "expected"})
                              for row in check.case_results or []]
    label = {".py": "Python", ".c": "C"}.get(source.suffix.lower(), "C++")
    result.update(name=source.name, editor_path=str(source), language=label)
    if origin and run_id:
        result.update(origin=origin, run_id=run_id)
    if explanation:
        result["explanation"] = explanation
    if wrong_explanation:
        result["wrong_explanation"] = wrong_explanation
        if view := getattr(wrong_explanation, "view", None):
            result["review_view"] = view
    if fill_outline:
        result["fill_outline"] = fill_outline
    script = Path(__file__).with_name("python_result_window.py")
    env = {key: value for key, value in os.environ.items() if key.upper() != "DEEPSEEK_API_KEY"}
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 1  # SW_SHOWNORMAL，避免从后台服务拉起时继承隐藏状态
        with TemporaryFile(mode="w+b") as payload:
            payload.write(json.dumps(result).encode("ascii"))
            payload.seek(0)
            viewer = subprocess.Popen([str(launcher), "-I", "-B", str(script)], stdin=payload,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             cwd=script.parent, env=env, startupinfo=startupinfo,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        Thread(target=viewer.wait, daemon=True).start()
        return viewer_started(viewer)
    except (OSError, subprocess.SubprocessError):
        logger.warning("桌面结果窗口启动失败", exc_info=True)
        return False


def editor_for(settings: Settings, language: str) -> tuple[Path | None, str]:
    if language == "c":
        return settings.local_visual_studio, "Visual Studio"
    return (settings.local_pycharm, "PyCharm") if settings.local_pycharm else (Path(sys.executable).with_name("pythonw.exe"), "Python IDLE")


def open_source_editor(settings: Settings, target: Path, launcher: Path | None, ide: str, project_id: str) -> tuple[str, str]:
    if (not launcher or not launcher.is_absolute() or launcher.suffix.lower() != ".exe" or not launcher.is_file()
            or (ide == "Python IDLE" and not (find_spec("idlelib") and find_spec("tkinter")))):
        return "saved", f"已保存源码，未找到已配置的 {ide}。"
    try:
        if ide == "Visual Studio":
            projects = source_directory(settings.chat_database_path.parent.resolve(), "ide_projects")
            folder = source_directory(projects, project_id)
            entry = visual_studio_solution(target, folder)
            file_argument = f'"{target}"' if any(char.isspace() for char in str(target)) else str(target)
            args = [str(launcher), str(entry), "/Command", f"File.OpenFile {file_argument}"]
        elif ide == "Python IDLE":
            args = [str(launcher), "-m", "idlelib", "-e", str(target)]
        else:
            args = [str(launcher), str(target)]
        launch_ide(args, target.parent)
    except (OSError, ValueError, subprocess.SubprocessError):
        logger.warning("本机 IDE 启动失败", exc_info=True)
        return "saved", f"已保存源码，{ide} 打开失败，可手动打开文件。"
    return "opened", f"已发送到 {ide}。"


def open_fill_source(settings: Settings, language: str, source: str, check: PythonCheck, *, origin: str,
                     outline: list[tuple[str, str]], review: list[tuple[str, str]]) -> dict:
    """Deliver the original answer and existing WASI evidence to the local reader."""
    root = settings.local_source_workspace
    workspace = source_directory(root.parent.resolve(), root.name)
    launcher, ide = editor_for(settings, language)
    extension = "c" if language == "c" else "py"
    target = save_dated_source(workspace, f"fill-answer.{extension}", source,
                               encoding="utf-8-sig" if language == "c" else "utf-8")
    mode = sandbox_input_mode(source, language)
    run_id = remember_source(source, target, language, mode in {"file", "both"})
    open_source_editor(settings, target, launcher, ide, f"fill-{uuid4().hex}")
    opened = show_sandbox_result(target, check.model_copy(update={"input_mode": mode}), run_id=run_id, origin=origin,
                                 wrong_explanation=review, fill_outline=outline)
    return {"opened": opened, "source_path": str(target)}


def model_case_block(reply: str) -> tuple[str, str | None]:
    # 只接受源码围栏之后独立出现的约定样例块；先剥离可选的 visionsoul-verifier 专用块。
    from app.services.photo_verifier import strip_verifier_blocks

    cleaned = strip_verifier_blocks(reply.replace("\r\n", "\n"))
    blocks = list(FENCE_BLOCK.finditer(cleaned))
    if len(blocks) != 2 or blocks[1]["language"].lower() != "visionsoul-cases":
        return cleaned, None
    block = blocks[1]
    source_reply = cleaned[:block.start()] + cleaned[block.end():]
    return source_reply, block["code"]


def split_model_cases(reply: str) -> tuple[str, PythonTest]:
    source_reply, block = model_case_block(reply)
    if block is None:
        return source_reply, PythonTest()
    try:
        data = json.loads(block)
        if isinstance(data, list):
            data = [{key: value for key, value in item.items() if key != "checks"} if isinstance(item, dict) else item for item in data]
        if isinstance(data, dict):
            data.pop("checks", None)
        if isinstance(data, dict) and set(data) <= {"sample_file", "stdin", "expected", "row_check"} and "sample_file" in data:
            sample = PythonTest.model_validate({
                "approved_file": data["sample_file"], "stdin": data.get("stdin", ""), "expected": data.get("expected"),
            })
            if sample.approved_file and sample.approved_file.content.strip():
                return source_reply, sample
        if isinstance(data, dict) and set(data) == {"cases"} and isinstance(data.get("cases"), list):
            data = [
                {key: value for key, value in item.items() if key != "checks"} if isinstance(item, dict) else item
                for item in data["cases"]
            ]
        if not isinstance(data, list) or not 1 <= len(data) <= 3:
            return source_reply, PythonTest()
        test = PythonTest.model_validate({"cases": data})
    except ValueError:
        return source_reply, PythonTest()
    # A prose disclaimer supplied by the model is not a stdout assertion.
    cases = [case for case in test.cases if not re.fullmatch(
        r"(?:输出(?:内容)?(?:随|因).{1,50}(?:变化|不同)[，,：:]?\s*)?"
        r"(?:无法|不能|无法预先)(?:给出|确定|预测)(?:固定的?|确切的?)?(?:预期(?:输出)?|输出)[。！!]?",
        (case.expected or "").strip(),
    )]
    test = test.model_copy(update={"cases": cases})
    unique = {case.stdin for case in test.cases}
    if len(unique) != len(test.cases):
        return source_reply, PythonTest()
    return source_reply, test


def reuses_model_expectations(previous_reply: str, reply: str) -> bool:
    """Recognize reused input/output pairs even when the case name or trace changes."""
    _, old = split_model_cases(previous_reply)
    _, new = split_model_cases(reply)
    if old.approved_file and new.approved_file:
        return (old.approved_file.content, old.stdin, old.expected) == (
            new.approved_file.content, new.stdin, new.expected)
    old_cases = {(case.stdin, case.expected) for case in old.cases}
    new_cases = {(case.stdin, case.expected) for case in new.cases}
    return bool(new_cases and new_cases <= old_cases)


def row_acceptance(reply: str, test: PythonTest, *, required: bool = False) -> tuple[FileRowCheck | None, str | None]:
    _, block = model_case_block(reply)
    data = None
    try:
        data = json.loads(block) if block is not None else None
        if isinstance(data, dict) and "row_check" in data:
            schema = FileRowCheck.model_validate(data["row_check"])
            if required and requests_row_check(reply) and schema.bad_row is None:
                return None, "缺少逐行坏记录位置和后续结果。"
            if test.approved_file is not None:
                problem = schema.contract_problem(parse_task_checklist(reply) or {}) or schema.sample_problem(test.approved_file.content, test.expected)
                return (schema, None) if problem is None else (None, problem)
            return None, "缺少用于核对逐行读取的文件样例。"
    except ValueError:
        if required or isinstance(data, dict):
            return None, "逐行文件自测格式不完整，请核对分隔符、字段数、坏行位置和预期输出。"
    return (None, "缺少逐行验收样例及输入格式说明。") if required else (None, None)


def incomplete_code_reply(reply: str, caption: str = "", *, video_evidence: str = "") -> bool:
    """Detect delivery promises that did not include a usable source block."""
    if re.search(r"(?:只|仅)(?:需|要)?(?:讲解|分析|概括)|(?:不要|不用|无需|不需要)(?:生成|提供|编写|写)?(?:代码|源码|程序)", caption):
        return False
    prose = CODE_PROCEED_CONFIRMATION.sub("", FENCE_BLOCK.sub("", reply))
    if needs_task_clarification(reply) or re.search(
            r"请(?:你|先)?(?:补充|确认|提供|重新拍摄)|(?:还需|需要)(?:先)?确认|无法(?:确定|辨认)|"
            r"题面.{0,8}(?:缺少|看不清)|缺少(?:关键|输入|输出|计算|排序)|[？?]", prose):
        return False
    committed = (FILE_DECLARATION.search(reply)
                 or (video_evidence and VIDEO_PROGRAMMING_TASK.search(video_evidence + "\n" + prose))
                 or re.search(r"(?:以下|下面|接下来|现)[^。\n]{0,16}(?:源码|完整代码|完整程序)"
                              r"|(?:题目|题面)要求[^。\n]{0,28}(?:编写|实现|写出)[^。\n]{0,24}(?:程序|代码|源码)", reply)
                 or re.search(r"(?:编写|生成|写出|补全)[^。\n]{0,16}(?:代码|源码|程序)", caption))
    if not committed:
        return False
    source_reply, _ = split_model_cases(reply)
    try:
        parser = parse_generated_code if FILE_DECLARATION.search(source_reply) else parse_generated_code_or_infer
        parser(source_reply)
    except UnsupportedDeliveryLanguage:
        return False
    except ValueError:
        return True
    return False


def reads_standard_input(code: str, suffix: str) -> bool:
    if suffix == ".py":
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "input":
                return True
            if isinstance(node, ast.Attribute) and node.attr == "stdin" and isinstance(node.value, ast.Name) and node.value.id == "sys":
                return True
        return False
    return bool(re.search(r"\b(?:scanf|getchar|gets|cin|stdin)\b", C_LEXICAL_NOISE.sub(" ", code)))


def sandbox_input_mode(code: str, language: str, *, requires_file: bool = False) -> str:
    python = language == "python"
    reads_stdin = reads_standard_input(code, ".py" if python else ".c")
    literal = python_literal_input(code) if python else c_literal_input(code)
    if requires_file or "VISIONSOUL_DATA_FILE" in code:
        return "both" if reads_stdin else "file"
    if literal:
        return "stdin_optional_file" if reads_stdin else "file"
    return "stdin" if reads_stdin else "none"


def has_legacy_c_input(reply: str) -> bool:
    source_reply, _ = split_model_cases(reply)
    try:
        filename, code = parse_generated_code_or_infer(source_reply)
    except ValueError:
        return False
    return Path(filename).suffix == ".c" and bool(
        C_LEGACY_LINE_INPUT.search(C_LEXICAL_NOISE.sub(" ", code)))


def missing_input_sample(reply: str, task: str = "", *, row_required: bool = False) -> bool:
    if needs_task_clarification(reply):
        return False
    source_reply, test = split_model_cases(reply)
    try:
        filename, code = parse_generated_code_or_infer(source_reply)
    except ValueError:
        return False
    mode = sandbox_input_mode(code, "c" if filename.endswith(".c") else "python",
                              requires_file=bool(REQUIRES_DATA_FILE.search(source_reply)))
    if row_required or mode in {"file", "both"} or (mode != "stdin" and REQUIRES_DATA_FILE.search(source_reply)):
        schema, problem = row_acceptance(reply, test, required=True)
        needs_bad = row_required or requests_row_check(source_reply, task)
        return bool(not test.approved_file or problem or (needs_bad and schema and schema.bad_row is None))
    return reads_standard_input(code, Path(filename).suffix) and not any(case.stdin.strip() for case in test.cases)


def explanation_reply_only(reply: str, *, allow_followup: bool = False) -> bool:
    marker = reply.lstrip().split("\n", 1)[0].strip()
    return needs_task_clarification(reply) or marker == "[讲解不适用]" or (allow_followup and marker == "[讲解追问]")


def explanation_delivery_problem(reply: str, task: str = "", *, allow_followup: bool = False,
                                 check_samples: bool = True, row_required: bool = False,
                                 allow_missing_comment: bool = False) -> str | None:
    """Check the explanation contract independently of regular code delivery."""
    if explanation_reply_only(reply, allow_followup=allow_followup):
        return None
    source_reply, _ = split_model_cases(reply)
    try:
        filename, code = parse_generated_code_or_infer(source_reply)
    except ValueError:
        return "缺少可提取的完整 C 或 Python 源码。"
    try:
        validate_task_checklist(source_reply)
    except ValueError as exc:
        return f"题意核对清单未通过：{exc}"
    if filename.endswith(".c"):
        if not C_MAIN.search(C_LEXICAL_NOISE.sub(" ", code)):
            return "C 源码缺少完整的 main 函数。"
        annotated = any(match[0].startswith(("//", "/*")) and CHINESE_COMMENT.search(match[0])
                        for match in C_LEXICAL_NOISE.finditer(code))
    else:
        try:
            tokens = list(tokenize.generate_tokens(StringIO(code).readline))
            annotated = any(token.type == tokenize.COMMENT and CHINESE_COMMENT.search(token.string) for token in tokens)
        except (tokenize.TokenError, SyntaxError):
            return "Python 源码的语法或缩进不完整。"
    if not annotated and not allow_missing_comment:
        return "源码缺少中文代码注释。"
    if not explanation_sections(reply):
        return "缺少可展示的代码讲解。"
    if check_samples and missing_input_sample(reply, task, row_required=row_required):
        return "缺少可运行的输入自测样例。"
    return None


def explanation_retry(problem: str) -> str:
    extra = (
        " 源码块之后必须另起一个 ```visionsoul-cases 代码块，内含严格 JSON 数组（1～3 组），"
        "每项仅含 name、stdin、expected 三个字符串字段，stdin 非空且换行写 \\n。"
        if "输入自测样例" in problem else ""
    )
    return (f"上一版讲解交付未通过：{problem}{extra} 重新交付同题的完整源码、可用自测和四部分讲解。"
            "用户选择了讲解模式并提交完整题目，本轮直接交付，不要询问是否需要代码。")


INPUT_SAMPLE_RETRY = (
    "程序需要输入，但本轮交付缺少有效的非空自测输入。请重新交付同题完整源码，并在源码之后提供 "
    "visionsoul-cases。标准输入题在 JSON 数组中至少给一组能走到主要计算分支的非空 stdin，"
    "授权文件题必须用单个 JSON 对象同时交付 sample_file、expected、row_check。只核对本版清单的列数和外层分隔符。题目要求跳过坏行时，用[逐行验收]和 row_check，样例按题面真实的分隔符与字段数，"
    "中间放一条缺列坏行，并在 expected 中同时验证对应警告和后续合法记录产生的结果。"
    "先独立逐步推演 expected，逐项应用主排序和每级并列规则，同优先级与同时间戳也要核对，"
    "再复算时刻、汇总和输出顺序。不使用真实用户数据，不向用户索要样例。"
)

LEGACY_C_INPUT_RETRY = (
    "题面骨架的 gets 已被现代 C 标准移除。保留题面注释、变量名、算法及每行一个字符串的输入约定，"
    "重新交付完整源码，只将该输入语句改为带缓冲区上限的 fgets，并检查读取结果、去除末尾换行。"
    "逐行输出时显式换行。附至少一组完整非空 stdin 及对应预期输出，最后一行不附换行符，题目允许时含行内空格。"
)


def has_source_and_sample(reply: str, task: str = "", *, row_required: bool = False) -> bool:
    source_reply, test = split_model_cases(reply)
    if needs_task_clarification(reply) or not (test.approved_file or test.cases) or missing_input_sample(reply, task, row_required=row_required):
        return False
    try:
        parse_generated_code_or_infer(source_reply)
    except ValueError:
        return False
    return True


def open_generated_source(settings: Settings, turn: dict,
                          verify_python: Callable[[str], PythonCheck] | None = None,
                          verify_c: Callable[[str, str], PythonCheck] | None = None, *,
                          origin: str | None = None, requires_file: bool = False,
                          output_name: str | None = None, row_check: FileRowCheck | None = None,
                          require_row_acceptance: bool = False,
                          output_layout: tuple[str | None, str | None] = (None, None),
                          fill_review: Callable[[], list[tuple[str, str]]] | None = None) -> dict | None:
    reply = turn["assistant_message"]["content"]
    try:
        check_code_output(reply, truncated=turn.get("truncated", False))
    except CodeOutputTruncated as exc:
        return {"status": "error", "detail": str(exc)}
    if needs_task_clarification(reply):
        return None
    caption = (turn.get("user_message") or {}).get("content", "")
    video_evidence = (turn.get("video_context") or {}).get("summary", "") if caption == "分析这段视频" else ""
    requested = bool(CODE_REQUEST.search(caption) or incomplete_code_reply(reply, caption, video_evidence=video_evidence))
    declared = bool(FILE_DECLARATION.search(reply))
    if declared:
        parser, required = parse_generated_code, True
    elif FENCE_BLOCK.search(reply):
        # 只有代码块没有文件名：按语言推断；用户没要代码时解析失败就安静跳过。
        parser, required = parse_generated_code_or_infer, requested
    else:
        if not requested:
            return None
        return {"status": "error", "detail": (
            "本次回复没有给出完整源码（需要 [文件名: main.py] 加一个完整代码块），未保存也未打开编辑器；"
            "可回复“按题目生成并试跑程序”重试。")}
    try:
        source_reply, _ = split_model_cases(reply)
        filename, code = parser(source_reply)
        extension = Path(filename).suffix
        if extension == ".py":
            if verify_python is None:
                try:
                    ast.parse(code)
                except SyntaxError as exc:
                    raise ValueError("Python 代码语法不完整，未生成源文件。") from exc
        elif extension == ".c":
            if not C_MAIN.search(C_LEXICAL_NOISE.sub(" ", code)):
                raise ValueError("C 代码缺少完整的 main 函数，未生成源文件。")
        else:
            raise ValueError("自动打开支持 Python 和 C。")
        language = "python" if extension == ".py" else "c"
        launcher, ide = editor_for(settings, language)

        def verify():
            if language == "python":
                checked = verify_python(code) if verify_python else None
            else:
                checked = verify_c(code, language) if verify_c else None
            if fill_review:
                from app.services.photo_fill import grounded_photo_reply
                turn["assistant_message"]["content"] = grounded_photo_reply(reply, fill_review(), checked)
            return checked

        preflight = require_row_acceptance or (language == "c" and verify_c is not None)
        check = verify() if preflight else None
        if check and check.phase == "compile" and check.status == "failed":
            return {"status": "error", "detail": check.detail, "python_check": check}
        if require_row_acceptance and (check is None or (check.case_source == "model" and check.status != "awaiting_file" and not check.expectation_pending)):
            detail = check.detail if check is not None else "相应语言的本机沙箱未启用，逐行验收无法运行。"
            return {"status": "error", "detail": detail, "python_check": check}
        root = settings.local_source_workspace
        workspace = source_directory(root.parent.resolve(), root.name)
        if preflight and check and check.repaired_code:
            code = check.repaired_code
        target = save_dated_source(workspace, filename, code,
                                   encoding="utf-8-sig" if ide == "Visual Studio" else "utf-8")
    except UnsupportedDeliveryLanguage as exc:
        return {"status": "error", "detail": str(exc)}
    except ValueError as exc:
        if not required:
            return None
        # 明确告诉用户为什么没有跳到编辑器，并给出可以直接重试的说法。
        return {"status": "error",
                "detail": f"{exc} 本轮未保存也未打开编辑器，可回复“按题目生成并试跑程序”重试。"}
    except OSError:
        logger.warning("本机源码写入失败", exc_info=True)
        return {"status": "error", "detail": "源码写入失败，请检查 workspace 写入权限。"}

    if not preflight:
        check = verify()
    if not preflight and check and check.repaired_code:
        try:
            target = save_dated_source(workspace, filename, check.repaired_code,
                                       encoding="utf-8-sig" if ide == "Visual Studio" else "utf-8")
            code = check.repaired_code
        except (OSError, ValueError):
            logger.warning("修复版源码保存失败", exc_info=True)
            check = check.model_copy(update={"detail": "修复版在沙箱试跑成功，但写入失败。当前打开的是原始源码。"})
    result = {"path": str(target), "ide": ide, "python_check": check}
    if check is not None:
        run_id = remember_source(code, target, language,
                                 requires_file or check.input_mode in {"file", "both"} or check.status == "awaiting_file",
                                 output_name, row_check, output_layout)
        result["sandbox_run_id"] = run_id
        if language == "python":
            result["python_run_id"] = run_id

    def finish(status: str, detail: str) -> dict:
        if check is not None:
            window_context = {"run_id": run_id, "origin": origin}
            if turn.get("space") == "explain":
                window_context["explanation"] = explanation_sections(turn["assistant_message"]["content"])
                if fill_review:
                    window_context["wrong_explanation"] = fill_review()
            result["desktop_result_opened"] = show_sandbox_result(target, check, **window_context)
        return {**result, "status": status, "detail": detail}

    if ide == "Visual Studio" and launcher:
        project_id = f'{turn.get("conversation_id", "local")}-{turn["assistant_message"].get("id", uuid4().hex)}'
    else:
        project_id = ""
    return finish(*open_source_editor(settings, target, launcher, ide, project_id))
