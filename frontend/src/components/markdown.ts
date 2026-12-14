import DOMPurify, { type DOMPurify as DOMPurifyInstance } from "dompurify";
import MarkdownIt from "markdown-it";

const markdown = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: false,
});

// Require explicit URL schemes (http://, https://, mailto:) so bare filenames
// like hello.md, report.py, or run.sh are never misparsed as ccTLD domains.
markdown.linkify.set({ fuzzyLink: false, fuzzyEmail: false });

const SAFE_LINK_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

let cachedWindow: Window | null = null;
let cachedPurifier: DOMPurifyInstance | null = null;

function isSafeLinkHref(href: string): boolean {
  try {
    const parsed = new URL(href, "https://mera.invalid");
    return SAFE_LINK_PROTOCOLS.has(parsed.protocol.toLowerCase());
  } catch {
    return false;
  }
}

function getPurifier(): DOMPurifyInstance | null {
  if (typeof window === "undefined") {
    return null;
  }
  if (cachedPurifier !== null && cachedWindow === window) {
    return cachedPurifier;
  }
  const purifier = DOMPurify(window);
  purifier.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A") {
      const href = node.getAttribute("href");
      if (href !== null && isSafeLinkHref(href)) {
        node.setAttribute("target", "_blank");
        node.setAttribute("rel", "noopener noreferrer");
      } else {
        node.removeAttribute("href");
        node.removeAttribute("target");
        node.removeAttribute("rel");
      }
    }
  });
  cachedWindow = window;
  cachedPurifier = purifier;
  return purifier;
}

export function renderSafeMarkdown(source: string): string {
  const rendered = wrapTablesForOverflow(
    addSafeExternalLinkAttributes(markdown.render(source)),
  );
  const purifier = getPurifier();
  if (purifier === null) {
    return rendered;
  }
  return purifier.sanitize(rendered, {
    ADD_ATTR: ["target"],
    FORBID_TAGS: ["script", "style", "iframe", "object", "embed", "form"],
    FORBID_ATTR: ["style"],
  });
}

function addSafeExternalLinkAttributes(rendered: string): string {
  return rendered.replace(
    /<a href=/gu,
    '<a target="_blank" rel="noopener noreferrer" href=',
  );
}

function wrapTablesForOverflow(rendered: string): string {
  return rendered
    .replace(/<table>/gu, '<div class="app-markdown__table-wrap"><table>')
    .replace(/<\/table>/gu, "</table></div>");
}
