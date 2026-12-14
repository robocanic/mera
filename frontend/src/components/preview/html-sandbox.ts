export const HTML_SANDBOX_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;";

const CSP_META_TAG = `<meta http-equiv="Content-Security-Policy" content="${HTML_SANDBOX_CSP}">`;

const HEAD_OPEN_RE = /<head\b[^>]*>/iu;
const HTML_OPEN_RE = /<html\b[^>]*>/iu;
const DOCTYPE_RE = /^\s*<!doctype\b[^>]*>/iu;

export function injectSandboxCsp(htmlText: string): string {
  if (HEAD_OPEN_RE.test(htmlText)) {
    return htmlText.replace(HEAD_OPEN_RE, (match) => `${match}${CSP_META_TAG}`);
  }
  if (HTML_OPEN_RE.test(htmlText)) {
    return htmlText.replace(
      HTML_OPEN_RE,
      (match) => `${match}<head>${CSP_META_TAG}</head>`,
    );
  }
  if (DOCTYPE_RE.test(htmlText)) {
    return htmlText.replace(
      DOCTYPE_RE,
      (match) => `${match}<head>${CSP_META_TAG}</head>`,
    );
  }
  return `${CSP_META_TAG}${htmlText}`;
}
