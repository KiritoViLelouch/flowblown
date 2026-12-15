// Pure text handling. No property traversal, scripts, HTML, paths or network.
const variable = /^[\p{L}_][\p{L}\p{M}\p{N}_-]{0,47}$/u;
const badText = /[\u0000\uD800-\uDFFF]/u;
const tooMany = 24;

export function parseTemplate(source) {
  if (!source.trim()) return { error: 'empty' };
  if (badText.test(source) || source.length > 8000) return { error: 'size' };
  const names = new Set();
  const parts = [];
  let at = 0;
  while (at < source.length) {
    const open = source.indexOf('{{', at);
    if (open < 0) {
      parts.push(source.slice(at));
      break;
    }
    // A literal double brace can occur in a code or template example.
    if (open > at && source[open - 1] === '\\') {
      parts.push(source.slice(at, open - 1) + '{{');
      at = open + 2;
      continue;
    }
    const end = source.indexOf('}}', open + 2);
    if (end < 0) return { error: 'syntax' };
    const name = source.slice(open + 2, end).trim();
    if (!variable.test(name)) return { error: 'syntax' };
    names.add(name);
    if (names.size > tooMany) return { error: 'count' };
    parts.push(source.slice(at, open), { name });
    at = end + 2;
  }
  return { names: [...names], parts };
}

export function fillTemplate(parsed, values) {
  if (parsed.error) return { error: parsed.error };
  const missing = parsed.names.filter(key => !values.get(key)?.trim());
  if (missing.length) return { missing };
  let preview = '';
  for (const piece of parsed.parts) {
    const value = typeof piece === 'string' ? piece : values.get(piece.name);
    if (value.length + preview.length > 12000 || badText.test(value)) return { error: 'preview' };
    preview += value;
  }
  return { preview };
}

// Portable, explicitly pasted data. Definitions have no variable bindings or local IDs.
// Review cases never include stored templates, reports, profiles, paths or history.
const formats = {
  template: { name: 100, description: 1000, body: 8000 },
  comparison: { original: 8000, a: 8000, b: 8000, checks: 2000 },
};

export function writeTextAsset(kind, form) {
  const data = { format: 'flowblown.' + kind, version: 1 };
  for (const key of Object.keys(formats[kind])) data[key] = form[key];
  return JSON.stringify(data, null, 2);
}

export function readTextAsset(text, kind) {
  if (!Object.hasOwn(formats, kind) || text.length > 160000) return null;
  let data;
  try { data = JSON.parse(text); } catch { return null; }
  if (!data || Array.isArray(data) || data.format !== 'flowblown.' + kind || data.version !== 1) return null;
  const fields = Object.entries(formats[kind]);
  if (Object.keys(data).length !== fields.length + 2) return null;
  // JSON.parse keeps only the last occurrence of repeated names. In these flat
  // records every value except version is a string. Count complete JSON string
  // tokens, including the keys, so escaped duplicates cannot be silently lost.
  const strings = text.match(/"(?:[^"\\]|\\.)*"/g);
  if (strings?.length !== 2 * (fields.length + 2) - 1) return null;
  const output = {};
  for (const [key, max] of fields) {
    const value = data[key];
    if (!Object.hasOwn(data, key) || typeof value !== 'string' || value.length > max || badText.test(value)) return null;
    output[key] = value;
  }
  if (kind === 'template') {
    if (!output.name.trim() || /[\r\n]/.test(output.name + output.description) || parseTemplate(output.body).error) return null;
  } else if (!output.original.trim() || !output.a.trim()) return null;
  return output;
}

export function literalChecks(checks, a, b) {
  return [...new Set(checks.split(/\r?\n/).map(line => line.trim()).filter(Boolean))].map(line => {
    const avoid = line.startsWith('!') && line.length > 1;
    const text = avoid ? line.slice(1).trim() : line;
    return { text, avoid, a: a.includes(text) !== avoid, b: b.includes(text) !== avoid };
  });
}

// Same case-sensitive substrings as literalChecks. Keep offsets only, so even
// a one-character search in an 8,000-character prompt renders one excerpt.
export function literalContext(text, term) {
  const offsets = [];
  if (term && !badText.test(term)) {
    for (let start = text.indexOf(term); start >= 0; start = text.indexOf(term, start + 1)) {
      offsets.push(start);
    }
  }
  return {
    count:offsets.length,
    at(index) {
      const start = offsets[index];
      if (start === undefined) return null;
      // Slice by code point around the exact match, including line breaks.
      const left = Array.from(text.slice(0, start));
      const right = Array.from(text.slice(start + term.length));
      const span = 46;
      return {
        before:(left.length > span ? '…' : '') + left.slice(-span).join(''),
        match:term,
        after:right.slice(0, span).join('') + (right.length > span ? '…' : ''),
      };
    },
  };
}
