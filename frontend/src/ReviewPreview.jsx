import { useEffect, useState } from 'react';
import './review-preview.css';

function point(card) {
  const from = card.answer.replace(/\s/g, '');
  const to = (card.replacement || '').replace(/\s/g, '');
  if (from.includes('%') && to.includes('%')) return '取余条件写错';
  const step = from.match(/^(\w+)(\+\+|--);?$/);
  if (step && to.startsWith(step[1] + (step[2] === '--' ? '++' : '--')))
    return step[1] + (step[2] === '--' ? ' 应递增，却写成递减' : ' 应递减，却写成递增');
  if (/[<>!=]=?/.test(from) && /[<>!=]=?/.test(to)) return '比较条件写错';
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

function Exercise({data}) {
  const {cards, task, evidence, corrected} = data;
  const {runs, blanks, source, submission} = evidence;
  const [open, setOpen] = useState(false);
  const date = new Date(data.created_at).toLocaleDateString('zh-CN',{year:'numeric',month:'long',day:'numeric'});
  const title = (task['计算与统计口径'] || '代码填空练习').split(/[；;]/).slice(0,2).join('、');
  return <article className="rp-paper">
    <div className="rp-core">
      <div className="rp-meta">
        <span className="rp-lang">{submission.language === 'c' ? 'C 语言' : 'Python'}</span>
        <span>填空题</span><span>·</span><time>{date}</time>
        <span className="rp-pass">✓ 修正版通过</span>
      </div>
      <h2>{title}</h2>
      <div className="rp-count">共 {blanks.length} 空，<strong>{cards.length} 处需修改</strong></div>
      <ul>{cards.map(c => <li key={c.id}>
        <span className="rp-index">空 {c.id}</span><b>{point(c)}</b><Change card={c}/>
      </li>)}</ul>
    </div>
    <button type="button" className="rp-toggle" aria-expanded={open} aria-controls="rp-detail" onClick={event=>{
      const button = event.currentTarget;
      setOpen(!open);
      if (!open) requestAnimationFrame(()=>button.scrollIntoView({block:'start'}));
    }}>
      {open ? '收起详情' : '查看错题详情'}<span aria-hidden="true">⌄</span>
    </button>
    <div id="rp-detail" hidden={!open}>
      <details><summary>题目要求与原始作答</summary>
        <p>本题要求{title.replace('、','，然后').replace('首尾对调逆序','将数组首尾对调，实现逆序').replace(/[。.]$/, '')}。</p>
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
    </div>
  </article>;
}

export default function ReviewPreview({logo}) {
  const [data, setData] = useState();
  const [error, setError] = useState(false);
  useEffect(()=>{
    document.title = '错题卡片 · VisionSoul';
    fetch('/api/chat/review-preview',{cache:'no-store'}).then(r=>{
      if (!r.ok) throw Error();
      return r.json();
    }).then(setData).catch(()=>setError(true));
  },[]);
  return <div className="rp-page">
    <header className="topbar">
      <a className="brand" href="/app/"><span className="brand-mark">{logo}</span>VisionSoul</a>
      <a href="/app/" className="review-entry">← 工作台</a>
    </header>
    <main>
      <h1>错题卡片 <small>预览</small></h1>
      <p className="rp-intro">最近一道错题 · 来自本机讲解记录</p>
      {data ? <Exercise data={data}/> : <div className="rp-paper rp-core" role="status">
        {error ? '读取失败，请刷新页面重试。' : data === null ? '暂无符合条件的记录。完成一次填空题讲解后，可以在这里回看。' : '正在读取本机记录…'}
      </div>}
    </main>
  </div>;
}
