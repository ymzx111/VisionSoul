const marker = /\/\*\[([1-9]\d{0,2})\]\*\/|___([1-9]\d{0,2})___/;
const quoted = /"(?:\\[\s\S]|[^"\\\r\n])*"?|'(?:\\[\s\S]|[^'\\\r\n])*'?/;
const tripleQuoted = /("{3}|'{3})(?:\\[\s\S]|(?!\3|\\)[\s\S])*(?:\3|\\?$)/;
const cComment = /\/\*[\s\S]*?(?:\*\/|$)|\/\/(?:\\\r?\n|[^\r\n])*/;
const pythonComment = /#[^\r\n]*/;

// Match the numbered block comment before ordinary comments and skip whole literal tokens.
const tokens = {
  c: new RegExp([marker.source, quoted.source, cComment.source].join('|'), 'g'),
  python: new RegExp([marker.source, tripleQuoted.source, quoted.source, pythonComment.source].join('|'), 'g'),
};

export function getBlanks(template, language) {
  const ids = [];
  for (const match of template.matchAll(tokens[language])) {
    const id = match[1] || match[2];
    if (id) ids.push(Number(id));
  }
  return ids;
}
