import { useMemo, useRef, useState } from 'react';
import { getBlanks } from './fill-template.mjs';
import WrongReview from './WrongReview.jsx';

const labels = {
  matches: '符合预期', suspect: '疑似有误', coupled: '耦合待定',
  not_compared: '未做对照', unresolved: '未能定位',
  passed: '通过', mismatch: '输出不符', failed: '失败', limit: '达到资源上限',
  busy: '沙箱忙', unavailable: '沙箱不可用', awaiting_input: '缺输入', ran: '仅试跑',
  awaiting_file: '缺数据文件', file_unused: '未读取数据文件',
};
const phases = { compile: '编译阶段', run: '运行阶段' };
const verdictLabels = { located: '已定位', candidate: '候选', unverified: '未验证', matches: '符合预期' };
const emptyCase = { stdin: '', expected: '', assertOutput: true };

async function post(route, payload) {
  const response = await fetch('/api/fill-analysis/' + route, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === 'string' ? detail : '输入格式有误。请核对编号、作答和用例长度。');
  }
  return body;
}

function RunEvidence({ run, id, evidenceRef }) {
  return <details className="fill-evidence" id={id} ref={evidenceRef}>
    <summary>试跑 {run.number} · {run.label} · {labels[run.status] || run.status} · {run.elapsed_ms} ms</summary>
    <p>{run.detail}</p>
    {run.diagnostic && <pre>{run.diagnostic}</pre>}
    {run.cases.map((trial, i) => <div key={i} className="fill-trial">
      <strong>{[trial.name, labels[trial.status] || trial.status, phases[trial.phase],
        trial.exit_code != null && trial.exit_code !== 0 ? `退出码 ${trial.exit_code}` : null].filter(Boolean).join(' · ')}</strong>
      <pre>输入 {trial.stdin || '（空）'}</pre>
      <pre>实际 {trial.actual || '（空）'}</pre>
      <pre>预期 {trial.expected === null ? '（未提供）' : trial.expected || '（空）'}</pre>
      {trial.difference && <>
        <strong>首个差异（第 {trial.difference.line} 行第 {trial.difference.column} 列）</strong>
        <pre>预期片段 {trial.difference.expected}{'\n'}实际片段 {trial.difference.actual}</pre>
      </>}
      {!run.diagnostic && trial.diagnostic && <pre>{trial.diagnostic}</pre>}
    </div>)}
  </details>;
}

function FillResults({ result }) {
  const evidence = useRef([]);
  const evidenceId = index => `fill-run-${result.submission.id}-${result.runs[index].number}`;

  function showEvidence(index) {
    const details = evidence.current[index];
    if (!details) return;
    details.open = true;
    details.firstElementChild.focus({ preventScroll: true });
    details.scrollIntoView({ block: 'nearest' });
  }

  if (result.review_view) return <>
    {result.desktop?.opened && <p className="fill-note">已发送到桌面「错题讲解」。</p>}
    {result.desktop?.opened === false && <p className="fill-note" role="status">桌面窗口未启动，可在这里查看错题讲解。</p>}
    <WrongReview view={result.review_view} />
  </>;

  return <>
    <p role="status">原作答 · {labels[result.status] || result.status} · {result.elapsed_ms} ms</p>
    {result.desktop?.opened && <p className="fill-note">已发送到桌面「错题讲解」。</p>}
    {result.desktop?.opened === false && <p className="fill-note" role="status">桌面窗口未启动，错题讲解已在网页展开。</p>}
    {result.wrong_explanation?.length > 0 && <details className="fill-evidence" open={!result.desktop?.opened}>
      <summary>错题讲解全文</summary>
      {result.wrong_explanation.map(([heading, body]) => <section key={heading}>
        <h3>{heading}</h3>
        <pre>{body}</pre>
      </section>)}
    </details>}
    {result.blanks.map(blank => <article className="fill-result-card" key={blank.id}>
      <h3>空位 {blank.id} <span className={`fill-verdict ${blank.classification}`}>{verdictLabels[blank.classification]}</span>
        {blank.status !== 'suspect' && blank.status !== 'matches' && <span className="fill-verdict-detail">{labels[blank.status]}</span>}
      </h3>
      <p className="fill-hint">{blank.hint}</p>
      <div className="fill-evidence-refs">
        {blank.evidence_runs.map(index => <button className="fill-evidence-link" type="button" key={index}
          aria-controls={evidenceId(index)} onClick={() => showEvidence(index)}>试跑 {result.runs[index].number}</button>)}
      </div>
    </article>)}
    <section className="fill-evidence-list" aria-labelledby="fill-runs">
      <h3 id="fill-runs">试跑证据</h3>
      {result.runs.map((run, index) => <RunEvidence key={run.number} run={run} id={evidenceId(index)}
        evidenceRef={node => { evidence.current[index] = node; }} />)}
    </section>
  </>;
}

export default function FillAnalysisPanel({ media = {}, mediaBusy = false, localOnly = false }) {
  const [language, setLanguage] = useState('c');
  const [template, setTemplate] = useState('');
  const [answers, setAnswers] = useState({});
  const [references, setReferences] = useState({});
  const [cases, setCases] = useState([emptyCase]);
  const [taskNote, setTaskNote] = useState('');
  const [busy, setBusy] = useState('');
  const [result, setResult] = useState(null);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const blanks = useMemo(() => getBlanks(template, language), [template, language]);
  const duplicate = new Set(blanks).size !== blanks.length;
  const invalid = duplicate || !blanks.length || blanks.length > 10;
  const canRun = !busy && !mediaBusy && !invalid && blanks.every(id => answers[id]?.trim());
  const canImport = !localOnly && !busy && !mediaBusy && Boolean(media.video_id || media.image_ids?.length);

  function changeTemplate(value) {
    setTemplate(value);
    setAnswers({});
    setReferences({});
    setResult(null);
    setNote('');
    setError('');
  }

  function changeCase(index, update) {
    setCases(items => items.map((item, i) => i === index ? { ...item, ...update } : item));
    setResult(null);
  }

  async function importTemplate() {
    if (!canImport) return;
    setBusy('template');
    setError('');
    setNote('');
    try {
      const draft = await post('template', { language, ...media });
      if (draft.template) {
        changeTemplate(draft.template);
      }
      setNote([draft.note, draft.template && '请核对识别的骨架和编号后再作答。',
        draft.usage && `本次转录 ${draft.usage.total_tokens} token`].filter(Boolean).join(' · '));
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy('');
    }
  }

  async function analyze(event) {
    event.preventDefault();
    if (!canRun) return;
    setBusy('run');
    setResult(null);
    setError('');
    try {
      setResult(await post('run', {
        language, template, task_note: taskNote,
        answers: Object.fromEntries(blanks.map(id => [id, answers[id]])),
        references: Object.fromEntries(blanks.filter(id => references[id]?.trim()).map(id => [id, references[id]])),
        cases: cases.map((item, i) => ({ name: `用例 ${i + 1}`, stdin: item.stdin,
          expected: item.assertOutput ? item.expected : null })),
      }));
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy('');
    }
  }

  return <div className="fill-grid" aria-busy={Boolean(busy)}>
    <section className="panel fill-panel" aria-labelledby="fill-input">
      <h2 id="fill-input">模板与作答</h2>
      <form onSubmit={analyze}>
        <fieldset disabled={Boolean(busy) || mediaBusy}>
          <div className="fill-controls">
            <label>语言 <select value={language} onChange={event => { setLanguage(event.target.value); changeTemplate(template); }}>
              <option value="c">C</option><option value="python">Python</option>
            </select></label>
            {!localOnly && <button type="button" className="button button-secondary" disabled={!canImport} onClick={importTemplate}>转录已上传题面</button>}
          </div>
          <p className="fill-note">{localOnly ? '粘贴模板与作答后直接在本机验证，不调用模型。' : '可粘贴模板，或转录做题页已上传的素材。转录调用一次模型，本机验证不消耗模型额度。'}</p>
          <label className="fill-field">带编号的模板代码
            <textarea className="fill-template" spellCheck={false} maxLength={16000} value={template}
              onChange={event => changeTemplate(event.target.value)} placeholder="C：/*[1]*/　Python：___1___" />
          </label>
          {duplicate && <p className="fill-note" role="alert">模板里有重复编号，请给每一空独立编号。</p>}
          {blanks.length > 10 && <p className="fill-note" role="alert">一次最多解析 10 个空位。</p>}
          {!invalid && <div className="fill-answers">{blanks.map(id =>
            <label key={id} className="fill-field">空位 {id} 的作答
              <textarea spellCheck={false} maxLength={2048} value={answers[id] || ''}
                onChange={event => { setAnswers({ ...answers, [id]: event.target.value }); setResult(null); }} />
            </label>)}</div>}
          <label className="fill-field">题目规则（可选）
            <input value={taskNote} maxLength={600} onChange={event => { setTaskNote(event.target.value); setResult(null); }}
              placeholder="例如指针访问、循环边界、输出顺序" />
          </label>
          {!invalid && <details className="fill-evidence">
            <summary>添加可信的单空参考（可选）</summary>
            <p className="fill-note">用于单空对照试跑。请填写你已核对的参考片段，原作答会保留。</p>
            {blanks.map(id => <label key={id} className="fill-field">空位 {id} 的参考
              <textarea spellCheck={false} maxLength={2048} value={references[id] || ''}
                onChange={event => { setReferences({ ...references, [id]: event.target.value }); setResult(null); }} />
            </label>)}
          </details>}
          <div className="fill-cases">
            {cases.map((item, index) => <section key={index} className="fill-case" aria-label={`用例 ${index + 1}`}>
              <div className="fill-controls">
                <strong>用例 {index + 1}</strong>
                {cases.length > 1 && <button type="button" className="text-button"
                  onClick={() => { setCases(cases.filter((_, i) => i !== index)); setResult(null); }}>移除此用例</button>}
              </div>
              <label className="fill-field">标准输入<textarea maxLength={4096} value={item.stdin}
                onChange={event => changeCase(index, { stdin: event.target.value })} /></label>
              <label className="fill-toggle"><input type="checkbox" checked={item.assertOutput}
                onChange={event => changeCase(index, { assertOutput: event.target.checked })} /> 核对独立预期输出</label>
              {item.assertOutput && <label className="fill-field">预期输出<textarea maxLength={4096} value={item.expected}
                onChange={event => changeCase(index, { expected: event.target.value })} placeholder="留空表示预期无输出" /></label>}
            </section>)}
          </div>
          <div className="fill-controls">
            {cases.length < 3 && <button type="button" className="button button-secondary"
              onClick={() => { setCases([...cases, emptyCase]); setResult(null); }}>添加用例</button>}
            <button type="submit" className="button button-primary" disabled={!canRun}>本机验证</button>
          </div>
        </fieldset>
      </form>
      {note && <p className="fill-note" role="status">{note}</p>}
      {error && <p className="notice notice-error" role="alert">{error}</p>}
    </section>
    <section className="panel fill-panel" aria-labelledby="fill-result">
      <h2 id="fill-result">逐空解析结果</h2>
      {busy && <p role="status">{busy === 'template' ? '正在转录题面…' : '正在本机隔离沙箱验证…'}</p>}
      {!busy && !result && <p className="fill-note">验证后可查看每个空位的判定、证据和最小提示。</p>}
      {result && <FillResults key={result.submission.id} result={result} />}
    </section>
  </div>;
}
