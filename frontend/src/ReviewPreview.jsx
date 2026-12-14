import { useEffect, useState } from 'react';
import './review-preview.css';

function point(card) {
  const from = card.answer.replace(/\s/g, '');
  const to = (card.replacement || '').replace(/\s/g, '');
  if (from.includes('%') && to.includes('%')) return '取余条件写错';
  const step = from.match(/^(\w+)(\+\+|--);?$/);
  if (step && to.startsWith(step[1] + (step[2] === '--' ? '++' : '--')))
    return step[1] + (step[2] === '--' ? ' 应递增，却写成递减' : ' 应递减，却写成递增');
  if (from + ';' === to) return '缺少行末分号';
  if (from.includes('-=') && from.replace('-=', '+=') === to) return '应累加，却写成了累减';
  if (/[<>]|[!=]=/.test(from) && /[<>]|[!=]=/.test(to)) return '比较条件写错';
  if (/^\w+=(?!=)/.test(from) && from.split('=')[0] === to.split('=')[0]) return '赋值表达式写错';
  return card.verdict || '需修改';
}

function Change({card}) {
  return <span className="rp-change"><code>{card.answer}</code>
    {card.replacement && <><span aria-label="改为">→</span><code>{card.replacement}</code></>}
  </span>;
}

function HighlightedCode({code, blanks, cards, source}) {
  const original = source.split('\n');
  const lines = code.split('\n');
  const normalize = line => line.replace(/\s+/g, '').replace(/\{$/, '');
  const keys = lines.map(normalize);
  const marked = new Map();
  for (const blank of blanks) {
    const index = blank.source_line - 1;
    if (!cards) {
      const end = (blank.source_end_line ?? blank.source_line) - 1;
      for (let i = index; i <= end && i < lines.length; i++)
        marked.set(i, [...(marked.get(i) || []), blank.id]);
      continue;
    }
    const line = original[index];
    if (!line) continue;
    const replacement = cards.find(c => c.id === blank.id)?.replacement ?? blank.answer;
    const expected = normalize(line.replace(blank.answer, () => replacement));
    if (!expected) continue;
    const matches = keys.flatMap((key, i) => key === expected ? [i] : []);
    const target = matches.length === 1 ? matches[0] : matches.includes(index) ? index : null;
    if (target !== null) marked.set(target, [...(marked.get(target) || []), blank.id]);
  }
  return <pre>{lines.map((line, i) => <span key={i}>{marked.has(i)
    ? <strong data-slot={'空 ' + marked.get(i).join('、')}>{line}</strong>
    : line}{i < lines.length-1 ? '\n' : ''}</span>)}</pre>;
}

function titleOf(text) {
  return (text || '代码填空练习').split(/[；;]/).slice(0, 2).join('、');
}

function when(date) {
  return new Date(date).toLocaleString('zh-CN', {
    year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hour12:false,
  });
}

function useRecord(path) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch(path, {cache:'no-store', signal:controller.signal}).then(response => {
      if (!response.ok) throw Error();
      return response.json();
    }).then(data => setResult({path, data})).catch(() => {
      if (!controller.signal.aborted) setResult({path, error:true});
    });
    return () => controller.abort();
  }, [path]);
  return result?.path === path ? result : {};
}

function Attempt({id}) {
  const {data, error} = useRecord('/api/chat/mistakes/' + encodeURIComponent(id));
  if (!data) return <p role="status">{error ? '读取失败，请重新展开详情。' : '正在读取本次作答…'}</p>;
  const {cards, task, evidence, corrected} = data;
  const {runs, blanks, source} = evidence;
  const title = titleOf(typeof task === 'string' ? task : task?.['计算与统计口径']);
  return <>
      <details><summary>题目要求与原始作答</summary>
        <p>本题要求{title.replace(/[。.]$/, '')}。</p>
        <HighlightedCode code={source} blanks={blanks} source={source}/>
      </details>
      <details className="rp-analysis">
      <summary>错题解析 · {cards.length} 处</summary>
      {cards.map(c => <section key={c.id}>
        <h3>空 {c.id}　{point(c)} <small>第 {c.line} 行</small></h3>
        <Change card={c}/>
        {c.context && <><h4>上下文联系</h4><p>{c.context}</p></>}
        <h4>实测结果</h4><p>{c.result}</p>
        {c.reminder && <p className="rp-tip">避坑提醒　{c.reminder}</p>}
      </section>)}
      </details>
      {corrected && <details><summary>修正后的完整代码</summary>
        <HighlightedCode code={corrected} blanks={blanks} cards={cards} source={source}/>
      </details>}
      <details><summary>沙箱验证详情 · {runs.length} 次试跑</summary><pre>{data.details}</pre></details>
  </>;
}

function Exercise({data}) {
  const {cards, attempts, question} = data;
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(attempts[0].id);
  const latest = attempts[0].created_at;
  const detailId = 'rp-detail-' + question;
  return <article className="rp-paper">
    <div className="rp-core">
      <div className="rp-meta">
        <span className="rp-lang">{data.language === 'c' ? 'C 语言' : 'Python'}</span>
        <span>填空题</span><time dateTime={latest}>最近出错 {when(latest)}</time>
        <span className="rp-pass">✓ 修正版通过</span>
      </div>
      <h2>{titleOf(data.title)}</h2>
      <div className="rp-count">共 {data.blanks} 空 · 累计做错 <strong>{attempts.length} 次</strong> · 涉及 {cards.length} 个空位</div>
      <ul>{cards.map(c => <li key={c.id}>
        <span className="rp-index">空 {c.id}</span><b>{point(c)}</b>
        <span className="rp-times">{c.occurrences} 次</span><Change card={c}/>
      </li>)}</ul>
    </div>
    <button type="button" className="rp-toggle" aria-expanded={open} aria-controls={detailId}
      onClick={() => setOpen(!open)}>
      {open ? '收起详情' : '查看错题详情'}<span aria-hidden="true">⌄</span>
    </button>
    <div id={detailId} className="rp-detail" hidden={!open}>
      {open && <>
        {attempts.length > 1 && <label className="rp-history">查看作答
          <select value={attempt} onChange={e => setAttempt(e.target.value)}>
            {attempts.map((a, i) => <option key={a.id} value={a.id}>
              {i === 0 ? '最近一次' : '第 ' + (attempts.length - i) + ' 次'} · {when(a.created_at)}
            </option>)}
          </select>
        </label>}
        <Attempt key={attempt} id={attempt}/>
      </>}
    </div>
  </article>;
}

export default function ReviewPreview({logo}) {
  const {data, error} = useRecord('/api/chat/mistakes');
  useEffect(() => { document.title = '错题卡片 · VisionSoul'; }, []);
  return <div className="rp-page">
    <header className="topbar">
      <a className="brand" href="/app/"><span className="brand-mark">{logo}</span>VisionSoul</a>
      <a href="/app/" className="review-entry">← 工作台</a>
    </header>
    <main>
      <h1>错题卡片 {data && <small>{data.profile === 'test' ? '测试库' : '个人错题库'}</small>}</h1>
      {data && <p className="rp-intro">共 {data.items.length} 道错题 · 按最近出错时间排序</p>}
      {data?.items.length ? data.items.map(item => <Exercise key={item.question} data={item}/>)
        : <div className="rp-paper rp-core" role="status">
          {error ? '读取失败，请刷新页面重试。' : data ? '还没有错题。沙箱确认的填空错误会自动收录到这里。' : '正在读取本机记录…'}
        </div>}
    </main>
  </div>;
}
