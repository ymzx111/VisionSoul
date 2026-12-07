export default function WrongReview({ view }) {
  return <div className="wrong-review">
    <p role="status">{view.summary}</p>
    {view.cards.map(card => <article className="fill-result-card" key={card.id}>
      <h3>空位 [{card.id}] · 第 {card.line} 行 · {card.verdict || { located: '需修改', candidate: '待核对', unverified: '未验证' }[card.classification]}</h3>
      <p>原答 <code>{card.answer}</code></p>
      <p>{card.reason}</p>
      <p>修改建议 {card.replacement == null ? '待补充可核对的参考片段后复验。'
        : <><code>{card.answer}</code> → <code>{card.replacement}</code></>}</p>
      {card.reminder && <p>避坑提醒 {card.reminder}</p>}
    </article>)}
    <details className="fill-evidence">
      <summary>查看沙箱对照与试跑详情</summary>
      <pre>{view.details}</pre>
    </details>
  </div>;
}
