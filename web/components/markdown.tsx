/** A small, safe markdown renderer for assistant answers. It builds React elements only (never raw HTML), so nothing
 *  the model or a document says can inject markup. Supported: headings, paragraphs, bold, italic, inline code, bullet and
 *  numbered lists, GitHub tables, block quotes, rules and http(s) links. `[S1]` style citations become small buttons. */
import { Fragment, ReactNode } from "react";

type Block =
  | { kind: "h"; level: number; text: string }
  | { kind: "p"; text: string }
  | { kind: "ul" | "ol"; items: string[]; start?: number }
  | { kind: "quote"; text: string }
  | { kind: "hr" }
  | { kind: "table"; head: string[]; align: string[]; rows: string[][] };

const CITE = /\[(S\d+)\]/;
const INLINE = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`|(?<!\w)_[^_\n]+_(?!\w)|\[[^\]]+\]\((?:https?:\/\/|\/)[^)\s]+\)|\[S\d+\]|\[[^\[\]\n]{2,160}\](?!\())/g;
/** Table cells this short (dates, amounts, codes) never wrap; the table scrolls sideways instead. */
const SHORT_CELL = 28;
const SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

export interface MarkdownProps { text: string; onCite?: (id: string) => void; citeNumber?: (id: string) => number | null;
  /** Reader-facing citation label ("bid_B.pdf p.2") to source id, for answers that cite by label. */
  labels?: Record<string, string>;
  /** Show only the first `limit` blocks (an answer being revealed block by block); all blocks when left out. */
  limit?: number }

const cells = (line: string): string[] => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const isRow = (l: string | undefined): l is string => !!l && l.includes("|");

function alignOf(sep: string): string {
  const t = sep.trim();
  return t.startsWith(":") && t.endsWith(":") ? "center" : t.endsWith(":") ? "right" : "left";
}

function readTable(lines: string[], at: number): { block: Block; next: number } | null {
  if (!isRow(lines[at]) || !lines[at + 1] || !SEP.test(lines[at + 1])) return null;
  const rows: string[][] = [];
  let i = at + 2;
  while (i < lines.length && isRow(lines[i])) rows.push(cells(lines[i++]));
  return { block: { kind: "table", head: cells(lines[at]), align: cells(lines[at + 1]).map(alignOf), rows }, next: i };
}

function readList(lines: string[], at: number): { block: Block; next: number } | null {
  const bullet = /^\s*[-*•]\s+(.*)$/;
  const number = /^\s*\d+[.)]\s+(.*)$/;
  const re = bullet.test(lines[at]) ? bullet : number.test(lines[at]) ? number : null;
  if (!re) return null;
  const items: string[] = [];
  let i = at;
  while (i < lines.length) {
    if (re.test(lines[i])) { items.push(lines[i].replace(re, "$1")); i++; continue; }
    let j = i;                                   // a "loose" list: blank lines between items keep it one list
    while (j < lines.length && !lines[j].trim()) j++;
    if (j === i || j >= lines.length || !re.test(lines[j])) break;
    i = j;
  }
  const start = re === number ? Number(/^\s*(\d+)/.exec(lines[at])?.[1] ?? 1) : 1;
  return { block: { kind: re === bullet ? "ul" : "ol", items, start }, next: i };
}

const startsBlock = (l: string): boolean => /^(#{1,4}\s|>|\s*[-*•]\s|\s*\d+[.)]\s|-{3,}\s*$)/.test(l) || l.includes("|");

function readOne(lines: string[], at: number): { block: Block; next: number } {
  const line = lines[at];
  const h = /^(#{1,4})\s+(.*)$/.exec(line);
  if (h) return { block: { kind: "h", level: h[1].length, text: h[2] }, next: at + 1 };
  if (/^-{3,}\s*$/.test(line)) return { block: { kind: "hr" }, next: at + 1 };
  if (line.startsWith(">")) return { block: { kind: "quote", text: line.replace(/^>\s?/, "") }, next: at + 1 };
  const found = readTable(lines, at) || readList(lines, at);
  if (found) return found;
  const para = [line];
  let i = at + 1;
  while (i < lines.length && lines[i].trim() && !startsBlock(lines[i])) para.push(lines[i++]);
  return { block: { kind: "p", text: para.join(" ") }, next: i };
}

/** Splits markdown text into blocks. Exported for tests. */
export function parseBlocks(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    if (!lines[i].trim()) { i++; continue; }
    const { block, next } = readOne(lines, i);
    out.push(block);
    i = next;
  }
  return out;
}

/** The source id a `[S1]` or `[label]` token points to, if any. */
function citeId(tok: string, labels?: Record<string, string>): string | null {
  const m = CITE.exec(tok);
  if (m && tok === m[0]) return m[1];
  return tok.startsWith("[") && tok.endsWith("]") ? labels?.[tok.slice(1, -1)] ?? null : null;
}

function Inline({ text, onCite, citeNumber, labels }: MarkdownProps) {
  const parts = text.split(INLINE);
  return (
    <>{parts.map((p, i) => {
      if (!p) return null;
      if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return <strong key={i}>{p.slice(2, -2)}</strong>;
      if (p.startsWith("`") && p.endsWith("`") && p.length > 2) return <code key={i}>{p.slice(1, -1)}</code>;
      if ((p.startsWith("*") || p.startsWith("_")) && (p.endsWith("*") || p.endsWith("_")) && p.length > 2) return <em key={i}>{p.slice(1, -1)}</em>;
      const id = citeId(p, labels);
      if (id) return <Cite key={i} id={id} onCite={onCite} citeNumber={citeNumber} />;
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(p);
      if (link) return <a key={i} href={link[2]} target="_blank" rel="noopener noreferrer">{link[1]}</a>;
      return <Fragment key={i}>{p}</Fragment>;
    })}</>
  );
}

function Cite({ id, onCite, citeNumber }: { id: string; onCite?: (id: string) => void; citeNumber?: (id: string) => number | null }) {
  const n = citeNumber ? citeNumber(id) : Number(id.slice(1));
  if (n == null) return null;
  return <button type="button" className="cite" aria-label={`Source ${n}`} onClick={() => onCite?.(id)}>{n}</button>;
}

function Table({ b, ...rest }: { b: Extract<Block, { kind: "table" }> } & MarkdownProps) {
  return (
    <div className="md-table" role="region" tabIndex={0} aria-label="Table">
      <table>
        <thead><tr>{b.head.map((h, i) => <th key={i} scope="col" style={{ textAlign: b.align[i] as "left" }}><Inline {...rest} text={h} /></th>)}</tr></thead>
        <tbody>{b.rows.map((r, ri) => (
          <tr key={ri}>{b.head.map((_, ci) => <td key={ci} className={(r[ci] ?? "").length <= SHORT_CELL ? "nw" : undefined} style={{ textAlign: b.align[ci] as "left" }}><Inline {...rest} text={r[ci] ?? ""} /></td>)}</tr>))}</tbody>
      </table>
    </div>
  );
}

function BlockView({ b, ...rest }: { b: Block } & MarkdownProps) {
  switch (b.kind) {
    case "h": return b.level <= 2 ? <h4 className="md-h"><Inline {...rest} text={b.text} /></h4> : <h5 className="md-h"><Inline {...rest} text={b.text} /></h5>;
    case "p": return <p><Inline {...rest} text={b.text} /></p>;
    case "quote": return <blockquote><Inline {...rest} text={b.text} /></blockquote>;
    case "hr": return <hr />;
    case "table": return <Table b={b} {...rest} />;
    case "ul": return <ul>{b.items.map((x, i) => <li key={i}><Inline {...rest} text={x} /></li>)}</ul>;
    case "ol": return <ol start={b.start && b.start !== 1 ? b.start : undefined}>{b.items.map((x, i) => <li key={i}><Inline {...rest} text={x} /></li>)}</ol>;
  }
}

export function Markdown(props: MarkdownProps): ReactNode {
  const all = parseBlocks(props.text);
  const blocks = props.limit == null ? all : all.slice(0, props.limit);
  return <div className="md">{blocks.map((b, i) => <BlockView key={i} b={b} text={props.text} onCite={props.onCite} citeNumber={props.citeNumber} labels={props.labels} />)}</div>;
}
