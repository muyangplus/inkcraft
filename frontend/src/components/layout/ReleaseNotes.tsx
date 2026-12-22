import React from 'react';

/** Bold, code and links. Built as elements, so markup in the notes is never interpreted as HTML. */
function inline(text: string): React.ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https:\/\/[^)\s]+\))/).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={i}>{inline(part.slice(2, -2))}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    const link = /^\[([^\]]+)\]\((https:\/\/[^)\s]+)\)$/.exec(part);
    if (link) {
      return (
        <a key={i} href={link[2]} target="_blank" rel="noreferrer">
          {link[1]}
        </a>
      );
    }
    return part;
  });
}

/** Release notes: the headings, lists, quotes and paragraphs that the changelog uses. */
export const ReleaseNotes: React.FC<{ markdown: string }> = ({ markdown }) => {
  const blocks: React.ReactNode[] = [];
  let items: string[] = [];
  const flushItems = () => {
    if (items.length === 0) return;
    blocks.push(
      <ul key={blocks.length}>
        {items.map((item, i) => (
          <li key={i}>{inline(item)}</li>
        ))}
      </ul>,
    );
    items = [];
  };

  for (const raw of markdown.split('\n')) {
    const line = raw.trim();
    const item = /^(?:[-*+]|\d+\.)\s+(.*)$/.exec(line);
    if (item) {
      items.push(item[1]);
      continue;
    }
    if (line && items.length > 0 && /^\s/.test(raw)) {
      items[items.length - 1] += ` ${line}`; // wrapped list item
      continue;
    }
    if (!line) continue;
    flushItems();
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    const key = blocks.length;
    if (heading) blocks.push(<h4 key={key}>{inline(heading[1])}</h4>);
    else if (line.startsWith('>')) {
      const quote = line.replace(/^>\s*/, '');
      if (quote) blocks.push(<blockquote key={key}>{inline(quote)}</blockquote>);
    } else blocks.push(<p key={key}>{inline(line)}</p>);
  }
  flushItems();

  return <div className="release-notes">{blocks.length > 0 ? blocks : <p>这个版本没有填写更新内容。</p>}</div>;
};
