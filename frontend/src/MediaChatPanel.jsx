import { useEffect, useId, useRef, useState } from 'react';
import { IMAGE_ACCEPT, mediaBubbleText } from './media-workflow.mjs';
import { MAX_CHAT_IMAGES } from './workflow.mjs';
import WrongReview from './WrongReview.jsx';

const topicDateFormat = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric' });
const SHORT_VIDEO_SECONDS = 12;

async function readApprovedFile(file) {
  if (!/\.(txt|csv|json)$/i.test(file.name)) throw new Error('请选择 TXT、CSV 或 JSON 文件。');
  if (file.size > 8192) throw new Error('数据文件超过 8 KiB，请选择较小的文件。');
  let bytes;
  try { bytes = await file.arrayBuffer(); } catch { throw new Error('本机文件读取失败，请确认文件仍在原位置。'); }
  let content;
  try { content = new TextDecoder('utf-8', { fatal: true }).decode(bytes); }
  catch { throw new Error('文件不是 UTF-8 编码，请另存为 UTF-8 后再选择。'); }
  return { filename: file.name, content };
}

function withoutDeliveredSource(content, delivered) {
  if (delivered) content = content.replace(/^[ \t]*\[(?:需要数据文件|输出文件\s*[:：][^\]\r\n]+)\][ \t]*\r?\n?/gm, '').trim();
  const text = content.replace(/\r\n/g, '\n');
  const source = /^(?:[ \t]*\[语言\s*[:：][^\n]+\][ \t]*\n)?[ \t]*\[文件名\s*[:：][^\n\]]+\.(?:py|c|cpp|cc|cxx)[ \t]*\][ \t]*\n(?:[ \t]*\n)*[ \t]*(`{3,})[ \t]*(?:python|py|c|cpp|c\+\+|cc)[ \t]*\n[\s\S]*?^[ \t]*\1[ \t]*(?:\n|$)/gim;
  const fallback = /^[ \t]*(`{3,})[ \t]*(?:python|py|c|cpp|c\+\+|cc)[ \t]*\n[\s\S]*?^[ \t]*\1[ \t]*(?:\n|$)/gim;
  const stripped = text.replace(source, '');
  const hidden = delivered && stripped === text ? stripped.replace(fallback, '') : stripped;
  if (hidden === text) return content;
  return hidden.replace(/^[ \t]*(`{3,})[ \t]*visionsoul-cases[ \t]*\n[\s\S]*?^[ \t]*\1[ \t]*(?:\n|$)/gim, '').trim();
}

function splitExplanation(content) {
  const text = content.replace(/\r\n/g, '\n');
  const proseOnly = /^\s*\[讲解(?:追问|不适用)\][ \t]*\n/.exec(text);
  if (proseOnly) return { text: text.slice(proseOnly[0].length).trim(), code: '' };
  const source = /^[ \t]*(`{3,})[ \t]*(?:c|py(?:thon)?)[ \t]*\n([\s\S]*?)^[ \t]*\1`*[ \t]*(?:\n|$)/im.exec(text);
  if (!source) return { text: content, code: '' };
  const prose = (text.slice(0, source.index) + text.slice(source.index + source[0].length))
    .replace(/^[ \t]*(`{3,})[ \t]*visionsoul-cases[ \t]*\n[\s\S]*?^[ \t]*\1`*[ \t]*(?:\n|$)/gim, '')
    .replace(/^[ \t]*\[(?:题意核对|语言\s*[:：]|文件名\s*[:：]|需要数据文件|逐行验收|输出文件\s*[:：])[^\n]*\n?/gm, '');
  return { text: prose.trim(), code: source[2].trimEnd() };
}

function runOutputSummary(check) {
  const firstCase = check.case_results?.find(item => item.phase !== 'compile');
  const output = firstCase?.stdout || check.stdout;
  if (!output?.trim()) return '';
  const compact = output.trim().replace(/\s+/g, ' ');
  return compact.length > 100 ? `${compact.slice(0, 100)}…` : compact;
}

function SandboxRun({ initial, runId, disabled, explain = false }) {
  const [latest, setLatest] = useState(null);
  const [input, setInput] = useState('');
  const [expected, setExpected] = useState('');
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [fileSelected, setFileSelected] = useState(false);
  const filePicker = useRef(null);
  const result = latest || initial;
  if (result.desktop_result_opened && !explain) {
    return <div className="python-check python-run"><p role="status">试跑结果已经发送到桌面</p></div>;
  }
  const waitingForFile = ['awaiting_file', 'file_unused'].includes(result.status);
  const mode = result.input_mode || initial.input_mode;
  const needsFile = mode ? ['file', 'both'].includes(mode)
    : waitingForFile || initial.status === 'awaiting_file' || Boolean(result.data_file);
  const showFailure = !result.expectation_pending && ['failed', 'mismatch', 'limit'].includes(result.status);
  const outputSummary = explain && runOutputSummary(result);
  const labels = {
    awaiting_input: '等待输入', failed: '运行错误', limit: '运行错误',
    mismatch: '运行完成（与预期不符）', passed: '运行完成（通过）', ran: '运行完成（未核对预期）',
  };

  function clearFile() {
    if (filePicker.current) filePicker.current.value = '';
    setFileSelected(false);
  }

  async function rerun(event) {
    event.preventDefault();
    if (running || disabled) return;
    setRunning(true);
    setError('');
    try {
      const file = filePicker.current?.files[0];
      if (needsFile && !file) {
        setError('请先选择本轮要读取的数据文件。');
        return;
      }
      const body = { run_id: runId, stdin: mode === 'file' || (mode === 'stdin' && file) ? '' : input };
      if (explain) body.open_result_window = false;
      if (expected) body.expected = expected;
      if (file) {
        try { body.approved_file = await readApprovedFile(file); }
        catch (error) {
          setError(error.message);
          return;
        }
      }
      const response = await fetch('/api/chat/sandbox-runs', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) {
        const fileRejected = Array.isArray(data.detail) && data.detail.some(item => item.loc?.includes('approved_file'));
        throw new Error(fileRejected ? '文件名不符合本机试跑要求，请用字母、数字、中文、空格或连接号命名后重新选择。'
          : typeof data.detail === 'string' ? data.detail : '试跑请求无效，请检查输入。');
      }
      setLatest(data);
    } catch (error) {
      setError(error instanceof TypeError ? '连接中断，请重新试跑。' : error.message);
    } finally {
      clearFile();
      setRunning(false);
    }
  }

  return <div className="python-check python-run">
    <p role="status">{running ? '正在本机沙箱试跑…' : [result.expectation_pending ? '自测预期待核对' : labels[result.status], result.detail].filter(Boolean).join(' · ')}</p>
    {outputSummary && <p>实跑输出 <code>{outputSummary}</code></p>}
    {result.output_path && <p>结果文件已保存 <code>{result.output_path}</code></p>}
    {(!waitingForFile || (explain && result.case_source === 'model')) && <details open={showFailure || result.expectation_pending || undefined}>
      <summary>{showFailure ? '查看失败详情' : '查看运行输出'}</summary>
      {result.error_line && <div className="notice notice-error">
        <strong>源码第 {result.error_line} 行</strong><pre>{result.source_line}</pre>
      </div>}
      {result.sample_file && <pre>AI 自测文件 · {result.sample_file.filename}{'\n'}{result.sample_file.content}</pre>}
      {!!result.case_results?.length ? result.case_results.map((row, index) =>
        <div key={index}><strong>{[row.name, labels[row.status]].filter(Boolean).join(' · ')}</strong>
          {row.phase !== 'compile' && <pre>标准输入：{row.stdin || '（空输入）'}</pre>}
          {row.expected != null && <pre>预期输出：{'\n'}{row.expected || '（空输出）'}</pre>}
          <pre>实际输出：{'\n'}{row.stdout || '（无输出）'}</pre>
          {row.stderr && <pre>{row.stderr}</pre>}</div>) : <>
        {result.stdin != null && <pre>标准输入：{result.stdin || '（空输入）'}</pre>}
        {result.expected != null && <pre>预期输出：{'\n'}{result.expected || '（空输出）'}</pre>}
        <pre>实际输出：{'\n'}{result.stdout || '（无输出）'}</pre>
        {result.stderr && result.status !== 'awaiting_input' && <pre>{result.stderr}</pre>}
      </>}
    </details>}
    {initial.repair_usage && <p>修复模型用量 {initial.repair_usage.total_tokens} token</p>}
    {error && <p className="notice notice-error" role="alert">{error}</p>}
    <details open={waitingForFile || (!explain && result.status === 'awaiting_input') || undefined}>
      <summary>{needsFile ? '提供数据文件' : '补充输入并试跑'}</summary>
      <form onSubmit={rerun} className="python-test">
        <label>{mode === 'stdin' ? '选择数据文件作为标准输入（可选）' : '选择只读数据文件'}
          <input type="file" accept=".txt,.csv,.json" ref={filePicker} disabled={running || disabled}
            onChange={event => setFileSelected(Boolean(event.target.files?.length))}/>
        </label>
        {fileSelected && <button className="text-button" type="button" disabled={running || disabled} onClick={clearFile}>清除所选文件</button>}
        {mode !== 'file' && <label>标准输入
          <textarea rows={3} maxLength={4096} value={input} disabled={running || disabled || (mode === 'stdin' && fileSelected)}
            onChange={event => setInput(event.target.value)} placeholder="按题目格式一次填完所有输入"/>
        </label>}
        <label>参考屏幕输出（可选）
          <textarea rows={2} maxLength={4096} value={expected} disabled={running || disabled}
            onChange={event => setExpected(event.target.value)}/>
        </label>
        <button className="button button-secondary" type="submit" disabled={running || disabled}>{needsFile ? '授权并试跑' : '本机试跑'}</button>
      </form>
    </details>
  </div>;
}

export default function MediaChatPanel({ workflow, state, draft, setDraft, active = true }) {
  const scroll = useRef(null);
  const latestReply = useRef(null);
  const id = useId();
  const chat = state.chat;
  const companion = state.space === 'companion';
  const explain = state.space === 'explain';
  const [legacyId, setLegacyId] = useState('');
  const [cases, setCases] = useState([{ name: '', stdin: '', expected: '' }]);
  const [approvedFile, setApprovedFile] = useState(null);
  const [testError, setTestError] = useState('');
  const [readingFile, setReadingFile] = useState(false);
  const fileInput = useRef(null);
  const photoInput = useRef(null);
  const busy = readingFile || workflow.busy();
  const workMedia = !companion && (explain || state.kind || state.draftImages.length
    || chat.messages.some(item => item.image_ids?.length || item.image_id));
  const shortVideo = state.video.video?.duration_seconds <= SHORT_VIDEO_SECONDS;
  const ready = !state.kind || (state.kind === 'image' ? state.image.upload?.image_id || state.restoredImageId : state.video.video?.video_id);
  const canSend = chat.persona.configured && !busy && !state.error && ready
    && (draft.trim() || state.draftImages.length || (state.kind && !chat.conversationId));
  const messages = chat.pending ? [...chat.messages, { ...chat.pending, id: 'pending' }] : chat.messages;
  useEffect(() => {
    const stream = scroll.current;
    if (!active || !stream) return;
    const reply = explain && !chat.pending && latestReply.current;
    if (reply) stream.scrollTop += reply.getBoundingClientRect().top - stream.getBoundingClientRect().top - 12;
    else stream.scrollTop = stream.scrollHeight;
  }, [active, chat.messages, chat.pending, explain]);
  function clearTest() {
    setCases([{ name: '', stdin: '', expected: '' }]);
    setApprovedFile(null); setTestError('');
    if (fileInput.current) fileInput.current.value = '';
  }
  useEffect(clearTest, [state.kind, state.image.upload?.image_id, state.restoredImageId, state.video.video?.video_id]);
  const send = async () => {
    if (busy) return;
    let pythonTest = null;
    const filled = cases.filter(row => row.stdin.trim() || row.expected.trim());
    if (workMedia && (filled.length || approvedFile)) {
      pythonTest = {};
      if (filled.length) {
        pythonTest.cases = filled.slice(0, 8).map((row, index) => ({
          name: row.name.trim() || `用例${index + 1}`,
          stdin: row.stdin,
          expected: row.expected,
        }));
      }
      if (approvedFile) {
        setReadingFile(true);
        try {
          pythonTest.approved_file = await readApprovedFile(approvedFile);
        } catch (error) {
          setTestError(error.message);
          return;
        } finally {
          setReadingFile(false);
        }
      }
    }
    const sent = await workflow.send(draft, { pythonTest });
    if (sent) {
      setDraft(value => value === draft ? '' : value);
      clearTest();
    }
  };
  return <section className="panel chat-panel video-chat-panel" aria-labelledby={`${id}-heading`}>
    <div className="panel-heading"><div className="section-heading"><span className="step">02</span><h2 id={`${id}-heading`}>{explain ? '编程题讲解' : companion ? `${chat.persona.name}的对话` : '分析与对话'}</h2></div>
      <button className="text-button" disabled={busy} onClick={() => { if (workflow.clear()) setDraft(''); }}>新话题 ＋</button></div>
    <div className="chat-topic-bar"><label className="sr-only" htmlFor={`${id}-history`}>切换历史话题</label>
      <select id={`${id}-history`} value={chat.conversationId || ''} disabled={busy} onChange={event => {
        setDraft(''); if (event.target.value) void workflow.loadConversation(event.target.value); else workflow.clear();
      }}><option value="">新话题 · 图片、视频或文字</option>
        {chat.conversationId && !chat.recent.some(row => row.id === chat.conversationId) && <option value={chat.conversationId}>当前话题</option>}
        {chat.recent.map(row => {
          const date = Date.parse(row.created_at);
          const prefix = Number.isFinite(date) ? `${topicDateFormat.format(date)} · ` : '';
          return <option key={row.id} value={row.id}>{prefix}{row.video_id ? '视频' : row.image_id ? '图片' : '文字'} · {row.title}</option>;
        })}
      </select><span>{state.kind === 'video' ? '视频' : state.kind === 'image' ? '单张图片' : '也可以直接聊文字'}</span></div>
    {!!chat.legacy?.length && <details className="legacy-topics"><summary>未分类旧话题（{chat.legacy.length}）</summary>
      <p>旧记录保持原样。选择后归入当前空间；归入工作解析后，旧角色口吻仍保留，新回复采用客观分析。归类后不支持跨区移动。</p>
      <div><label className="sr-only" htmlFor={`${id}-legacy`}>选择未分类旧话题</label><select id={`${id}-legacy`} value={legacyId} disabled={busy} onChange={event => setLegacyId(event.target.value)}>
        <option value="">选择旧话题…</option>{chat.legacy.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}
      </select><button className="button button-secondary" disabled={busy || !legacyId || !chat.legacy.some(row => row.id === legacyId)} onClick={async () => {
        if (await workflow.chat.classifyLegacy(legacyId)) { setLegacyId(''); setDraft(''); }
      }}>归入{companion ? '角色对话' : '工作解析'}</button></div>
    </details>}
    <div className="chat-stream" ref={scroll} role="log" aria-label="分析与对话记录" aria-live="polite" aria-busy={chat.sending || chat.loading}>
      {chat.loading ? <p className="chat-loading">正在恢复本机话题…</p> : messages.length ? <>
        {chat.hasOlder && <p className="chat-history-note">显示最近200条，完整记录保存在本机。</p>}
        {messages.map(item => {
          const current = item.id === chat.messages.at(-1)?.id;
          const source = (current ? chat.localSource : null) || (explain ? item.local_source : null);
          const check = source?.python_check;
          const runId = source?.sandbox_run_id || source?.python_run_id;
          const savedOutput = explain && check && !runId && runOutputSummary(check);
          const delivered = current && Boolean(source?.path);
          const clarification = item.role === 'assistant'
            && /^[ \t]*\[需确认题意\][ \t]*\r?$/m.test(item.content);
          const teaching = explain && item.role === 'assistant' && !clarification ? splitExplanation(item.content) : null;
          const content = clarification
            ? item.content.replace(/^[ \t]*\[需确认题意\][ \t]*\r?\n?/m, '')
              .split(/\r?\n[ \t]*(?:\[(?:语言|文件名|需要数据文件|输出文件)|`{3,})/)[0].trim()
            : teaching?.text ?? (!companion && item.role === 'assistant' && (workMedia || delivered) && (!source || delivered)
              ? withoutDeliveredSource(item.content, delivered) : companion ? item.content : mediaBubbleText(item));
          return <article key={item.id} ref={current && item.role === 'assistant' ? latestReply : null}
            className={`chat-message ${item.role === 'user' ? 'from-user' : 'from-companion'}`}>
          <span className="chat-author">{item.role === 'user' ? '你' : chat.persona.name}{item.id === 'pending' ? ' · 正在发送' : ''}</span>
          {item.video_id && <span className="shared-video-chip">▷ 已分享视频</span>}
          {(item.image_ids?.length || item.image_id) && <div className="chat-image-list">
            {(item.image_ids?.length ? item.image_ids : [item.image_id]).map((id, index) =>
              <a key={`${id}-${index}`} href={`/api/images/${id}`} target="_blank" rel="noreferrer" className="chat-image-link">
                <img src={`/api/images/${id}`} alt={`本轮第 ${index + 1} 张图片`}/>
              </a>)}
          </div>}
          {content && <p data-testid={item.role === 'assistant' ? 'media-analysis-message' : undefined}>{content}</p>}
          {teaching?.code && <details className="python-check explanation-code">
            <summary>查看带中文注释的代码</summary><pre><code>{teaching.code}</code></pre>
          </details>}
          {!!source?.fill_review?.length && <details className="python-check" open={current && !source.desktop_result_opened}>
            <summary>错题讲解 · 本轮沙箱证据</summary>
            {source.fill_review_view ? <WrongReview view={source.fill_review_view} />
              : source.fill_review.map(([title, body]) => <section key={title}><h4>{title}</h4><pre>{body}</pre></section>)}
          </details>}
          {!companion && item.role === 'assistant' && Array.isArray(item.experience_hits) && item.experience_hits.length > 0 &&
            <details className="chat-history-note">
              <summary>历史经验复用 · {item.experience_hits.length} 条</summary>
              <ul>{item.experience_hits.map(({ id, category }) => <li key={id}>{category} · {id}</li>)}</ul>
            </details>}
          {check && runId &&
            <SandboxRun key={runId} initial={{ ...check, desktop_result_opened: source.desktop_result_opened }}
              runId={runId} disabled={busy} explain={explain}/>}
          {explain && source?.status === 'error' && !check && (!current || !chat.localSource) &&
            <p className="notice notice-error">{source.detail}</p>}
          {savedOutput && <p>实跑输出 <code>{savedOutput}</code></p>}
          {check && !runId && <details className="python-check">
            <summary>沙箱验收 · {check.detail}</summary>
            {check.exit_code != null && <p>退出码 {check.exit_code} · 试跑 {check.attempts} 次</p>}
            {!!check.case_results?.length && <ul className="python-case-results">
              {check.case_results.map((row, index) => <li key={index}>
                {row.status === 'passed' ? '通过' : row.status === 'ran' ? '已试跑' : '未通过'} · {row.name}
                {' '}输入「{row.stdin.trim() || '空'}」预期「{row.expected}」实际「{row.stdout.trim()}」
              </li>)}
            </ul>}
            {check.stdout && (!explain || !check.case_results?.length) && <><strong>运行输出</strong><pre>{check.stdout}</pre></>}
            {check.stderr && <><strong>错误输出</strong><pre>{check.stderr}</pre></>}
            {check.repaired_code && <><strong>修复版源码</strong><pre>{check.repaired_code}</pre></>}
            {check.repair_usage && <p>修复模型用量 {check.repair_usage.total_tokens} token</p>}
          </details>}
        </article>;
        })}
        {chat.sending && <div className="companion-thinking"><span className="thinking-dot"/><span className="thinking-dot"/><span className="thinking-dot"/>{explain ? '正在处理题目，生成的源码会自动试跑…' : '正在分析与回复…'}</div>}
      </> : <div className="chat-welcome"><span className="welcome-mark">▷</span><h3>{explain ? '从一道完整编程题开始' : companion ? `和${chat.persona.name}聊聊吧。` : `最多 ${MAX_CHAT_IMAGES} 张图片，或一段视频。`}</h3>
        {explain ? <p>输入题目或上传题面，获取带中文注释的 C 或 Python 代码与分步讲解。</p>
          : <><p>上传后点击“开始分析”，也可以配上你想问的问题。</p><span>换素材会开启新话题，旧记录仍可恢复。</span></>}
      </div>}
    </div>
    <div className="chat-composer">
      {chat.persona.configured === false && <p className="notice notice-warning">模型尚未配置。</p>}
      {chat.error && <div className="notice notice-error" role="alert">{chat.error}</div>}
      {chat.localSource && (chat.localSource.status === 'error'
        ? <p className="notice notice-error" role="alert">{chat.localSource.detail}</p>
        : <p className="chat-image-note" role="status">
            {chat.localSource.detail}{chat.localSource.path && <> <code>{chat.localSource.path}</code></>}
          </p>)}
      {chat.truncated && <p className="chat-image-note">上一条回复达到长度上限，可以继续追问。</p>}
      {state.kind === 'video' && <p className="chat-image-note">{explain
        ? '支持静态或缓慢滚动的单题录屏。先用低细节画面识读，关键位置看不清时再高清复核。'
        : shortVideo
        ? '每秒一张清晰图（长边最高 1280 像素）。缺少关键条件时会请你补充。'
        : '先按每秒一帧分析，关键画面看不清时自动在相关片段每半秒补抽，挑最多 4 张高清图复核。'}</p>}
      {workMedia && state.kind === 'image' && <div className="python-test">
        <label htmlFor={`${id}-test-file`}>选择本轮数据文件（TXT、CSV 或 JSON，最多 8 KiB）</label>
        <input id={`${id}-test-file`} ref={fileInput} type="file" accept=".txt,.csv,.json" disabled={busy}
          onChange={event => { setApprovedFile(event.target.files?.[0] || null); setTestError(''); }}/>
        <p className="chat-image-note">{approvedFile ? '将按选中的文件名读取，文件内容仅在本机试跑使用。'
          : '需要读取本机文件时，请先选择文件，再开始分析。'}</p>
        {testError && <p className="notice notice-error" role="alert">{testError}</p>}
      </div>}
      {workMedia && <details className="python-test">
        <summary>验收样例（Python / C，可选）</summary>
        <p className="chat-image-note">{explain ? '手填样例仅在本机使用。留空时可运行 AI 自测，在对话中查看 WASI 输出。'
          : '每组用例独立运行、逐组判定，可覆盖正常、空值、边界。Python 在 WASI 沙箱里跑，C 在独立环境中编译，再在 WASI 里运行。手填样例仅在本机使用，失败时最多自动修复 3 次。留空时可运行 AI 自测；其预期输出由模型生成，自测失败不会自动修复。'}</p>
        {cases.map((row, index) => <div className="python-case" key={index}>
          <label className="sr-only" htmlFor={`${id}-case-name-${index}`}>用例名称</label>
          <input id={`${id}-case-name-${index}`} placeholder={`用例${index + 1}`} maxLength={40} disabled={busy}
            value={row.name} onChange={event => setCases(rows => rows.map((item, i) => i === index ? { ...item, name: event.target.value } : item))}/>
          <label className="sr-only" htmlFor={`${id}-stdin-${index}`}>样例输入</label>
          <textarea id={`${id}-stdin-${index}`} placeholder="样例输入" maxLength={4096} disabled={busy}
            value={row.stdin} onChange={event => setCases(rows => rows.map((item, i) => i === index ? { ...item, stdin: event.target.value } : item))}/>
          <label className="sr-only" htmlFor={`${id}-expected-${index}`}>预期输出</label>
          <textarea id={`${id}-expected-${index}`} placeholder="预期输出" maxLength={4096} disabled={busy}
            value={row.expected} onChange={event => setCases(rows => rows.map((item, i) => i === index ? { ...item, expected: event.target.value } : item))}/>
          {cases.length > 1 && <button type="button" className="text-button" disabled={busy}
            onClick={() => setCases(rows => rows.filter((_, i) => i !== index))}>删除本组</button>}
        </div>)}
        <button type="button" className="text-button" disabled={busy || cases.length >= 8}
          onClick={() => setCases(rows => [...rows, { name: '', stdin: '', expected: '' }])}>＋ 添加用例</button>
      </details>}
      <label className="sr-only" htmlFor={`${id}-message`}>问题或补充说明</label>
      <textarea id={`${id}-message`} maxLength={2000} disabled={busy} value={draft} onChange={event => setDraft(event.target.value)}
        placeholder={state.kind === 'video' && state.draftImages.length ? '可注明截图位置，例如「视频第 8 秒的表格」。'
          : chat.conversationId ? '继续追问，或补充你的说明…'
          : explain ? '输入完整的 C 或 Python 编程题，或上传题面。'
          : state.kind === 'video' ? '输入你的要求，或留空，让助手从视频里判断。'
          : state.kind === 'image' && workMedia ? '例如：请按照片里的题目写完整的程序，语言按题面。'
          : '可选：你想了解什么？不填写也可以开始分析。'}/>
      <input ref={photoInput} className="sr-only" type="file" accept={IMAGE_ACCEPT} multiple tabIndex={-1}
        aria-label="选择补充图片" disabled={busy} onChange={event => {
          const files = Array.from(event.target.files || []);
          event.target.value = '';
          if (files.length) void workflow.selectAttachments(files);
        }}/>
      {state.draftImages.length > 0 && <div className="chat-image-list" aria-label="待发送图片">
        {state.draftImages.map(photo => <div className="chat-attachment" key={photo.image_id}>
          <img src={photo.url} alt={photo.name}/>
          <button className="text-button" disabled={busy} aria-label={`移除 ${photo.name}`}
            onClick={() => workflow.removeAttachment(photo.image_id)}>×</button>
        </div>)}
      </div>}
      {state.attachmentError && <p className="notice notice-error" role="alert">{state.attachmentError}</p>}
      <div className="question-actions media-chat-actions"><span className="cost-note">点击后才调用模型{workMedia && state.kind === 'video' ? explain ? ' · 高清复核或交付重试可能增加用量' : ` · ${shortVideo ? '' : '画面复核或'}交付异常时可能追加一次调用` : ''}{chat.usage ? chat.replayed ? ' · 已恢复原回复' : ` · 本次${chat.usage.total_tokens} token` : ''}</span>
        <button type="button" className="button button-secondary" disabled={busy || state.draftImages.length >= MAX_CHAT_IMAGES}
          onClick={() => photoInput.current?.click()}>{state.attaching ? '正在上传图片…' : `添加图片 ${state.draftImages.length}/${MAX_CHAT_IMAGES}`}</button>
        <button className="button button-primary" disabled={!canSend} onClick={() => void send()}>{chat.sending ? '正在回复…' : explain && !chat.conversationId ? '开始讲解 →' : chat.conversationId || !state.kind ? '发送消息 →' : '开始分析 →'}</button>
      </div>
    </div>
    <div className="analysis-footer"><span className="subtle-dot"/><span>{explain ? '讲解话题独立保存' : companion ? '角色话题独立保存 · 记忆需在角色设置中整理和确认' : '工作话题独立保存 · 不进入角色记忆'}</span></div>
  </section>;
}
