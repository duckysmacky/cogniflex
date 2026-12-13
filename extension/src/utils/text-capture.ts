// Content that is not prose: it neither splits a text block nor adds to it
const IGNORED_TAGS = new Set(
  'script style noscript iframe svg canvas img picture video audio math input select textarea'.split(
    ' ',
  ),
);
const INLINE_TAGS = new Set(
  'a abbr b bdi bdo big br button cite code data del dfn em font i ins kbd label mark q ruby rp rt s samp small span strong sub sup time tt u var wbr'.split(
    ' ',
  ),
);
const HEADINGS = ':is(h1, h2, h3, h4, h5, h6)';

// True when the element holds only inline content (or list items), so it reads as one piece of text
function isCapturable(element: Element): boolean {
  const tag = element.localName;
  if (IGNORED_TAGS.has(tag)) return false;

  return Array.from(element.children).every((child) => {
    const childTag = child.localName;
    if (IGNORED_TAGS.has(childTag)) return true;

    const isList = childTag === 'ul' || childTag === 'ol';
    const allowed =
      tag === 'ul' || tag === 'ol'
        ? childTag === 'li'
        : INLINE_TAGS.has(childTag) || (tag === 'li' && (isList || childTag === 'p'));

    return allowed && isCapturable(child);
  });
}

export function findTextBlock(element: Element) {
  let block = element;
  while (block.parentElement && isCapturable(block.parentElement)) {
    block = block.parentElement;
  }
  return block;
}

export function isTextBlock(element: Element) {
  return !element.closest('nav') && isCapturable(element) && findTextBlock(element) === element;
}

function serializeChildren(element: Element) {
  return Array.from(element.childNodes, serialize).join('');
}

function serialize(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) {
    return (node.textContent ?? '').replace(/\s+/g, ' ');
  }

  if (!(node instanceof Element) || IGNORED_TAGS.has(node.localName)) return '';
  if (getComputedStyle(node).display === 'none') return '';

  const tag = node.localName;
  if (tag === 'br') return '\n';
  if (tag === 'pre') return node.textContent ?? '';

  if (tag === 'ul' || tag === 'ol') {
    const items = Array.from(node.children)
      .map((item) => serialize(item).trim())
      .filter(Boolean)
      .map((text, index) => {
        const marker = tag === 'ol' ? `${index + 1}.` : '-';
        return `${marker} ${text.replace(/\n\s*/g, '\n  ')}`;
      });
    return `\n${items.join('\n')}\n`;
  }

  const inner = serializeChildren(node);
  const content = inner.trim();
  if (!content) return inner;

  if (tag === 'b' || tag === 'strong') return inner.replace(content, () => `**${content}**`);
  if (/^h[1-6]$/.test(tag)) return `\n${'#'.repeat(Number(tag[1]))} ${content}\n`;
  if (tag === 'p') return `\n${content}\n`;

  return inner;
}

// Markdown for a text block, led by the heading right above it, if any
export function toMarkdown(element: Element) {
  let previous = element.previousElementSibling;
  // skip empty anchors between a heading and its text
  while (previous && !previous.textContent?.trim()) {
    previous = previous.previousElementSibling;
  }

  const heading = previous?.matches(HEADINGS)
    ? previous
    : previous?.querySelector(`:scope > ${HEADINGS}`);

  return [heading, element]
    .map((part) => (part ? serialize(part) : ''))
    .join('\n')
    .replace(/^ (?! )/gm, '')
    .replace(/ +$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}
