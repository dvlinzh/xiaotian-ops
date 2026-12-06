import type { ReactNode } from "react";

export function renderInline(text: string, keyPrefix = "i"): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .filter(Boolean)
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={`${keyPrefix}-${index}`}>{part.slice(2, -2)}</strong>;
      }
      return <span key={`${keyPrefix}-${index}`}>{part}</span>;
    });
}

type ListState = { ordered: boolean; start: number; items: string[] };

const IMAGE_LINE = /^!\[[^\]]*\]\(([^)]+)\)$/;

/** 极简 Markdown：标题、列表、表格、加粗、图片——制度正文够用，不引第三方渲染器。 */
export function renderMarkdown(source: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let paragraph: string[] = [];
  let list: ListState | null = null;
  let table: string[][] = [];

  const flushParagraph = () => {
    if (!paragraph.length) return;
    nodes.push(<p key={`p-${nodes.length}`}>{renderInline(paragraph.join(""))}</p>);
    paragraph = [];
  };
  const flushList = () => {
    if (!list) return;
    const items = list.items.map((item, index) => (
      <li key={index}>{renderInline(item, `l${nodes.length}-${index}`)}</li>
    ));
    nodes.push(
      list.ordered ? (
        <ol key={`list-${nodes.length}`} start={list.start}>
          {items}
        </ol>
      ) : (
        <ul key={`list-${nodes.length}`}>{items}</ul>
      ),
    );
    list = null;
  };
  const flushTable = () => {
    if (!table.length) return;
    const [head, ...rest] = table;
    const body = rest.slice(1);
    nodes.push(
      <table className="kb-table" key={`table-${nodes.length}`}>
        <thead>
          <tr>
            {head.map((cell, index) => (
              <th key={index}>{renderInline(cell, `th${index}`)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {row.map((cell, cellIndex) => (
                <td key={cellIndex}>{renderInline(cell, `td${rowIndex}-${cellIndex}`)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>,
    );
    table = [];
  };
  const flushAll = () => {
    flushParagraph();
    flushList();
    flushTable();
  };

  for (const raw of source.split("\n")) {
    const line = raw.trim();
    if (!line) {
      flushAll();
      continue;
    }
    const image = line.match(IMAGE_LINE);
    if (image) {
      flushAll();
      nodes.push(
        <figure className="kb-figure" key={`img-${nodes.length}`}>
          <img src={image[1]} alt="制度配图" loading="lazy" />
        </figure>,
      );
      continue;
    }
    if (line.startsWith("### ")) {
      flushAll();
      nodes.push(<h3 key={`h3-${nodes.length}`}>{line.slice(4)}</h3>);
      continue;
    }
    if (line.startsWith("## ")) {
      flushAll();
      nodes.push(<h2 key={`h2-${nodes.length}`}>{line.slice(3)}</h2>);
      continue;
    }
    if (line.startsWith("# ")) {
      flushAll();
      continue;
    }
    if (line.startsWith("|")) {
      flushParagraph();
      flushList();
      table.push(
        line
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((cell) => cell.trim()),
      );
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      flushParagraph();
      flushTable();
      if (!list || list.ordered) {
        flushList();
        list = { ordered: false, start: 1, items: [] };
      }
      list.items.push(line.replace(/^[-*]\s+/, ""));
      continue;
    }
    if (/^\d+\.\s+/.test(line)) {
      flushParagraph();
      flushTable();
      const start = Number.parseInt(line, 10) || 1;
      if (!list || !list.ordered) {
        flushList();
        list = { ordered: true, start, items: [] };
      }
      list.items.push(line.replace(/^\d+\.\s+/, ""));
      continue;
    }
    flushList();
    flushTable();
    paragraph.push(line);
  }
  flushAll();
  return nodes;
}
