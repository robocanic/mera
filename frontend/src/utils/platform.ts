export function isApplePlatform(): boolean {
  if (typeof navigator === "undefined") {
    return true;
  }
  const nav = navigator as Navigator & {
    userAgentData?: { platform?: string };
  };
  const platform =
    nav.userAgentData?.platform ?? navigator.platform ?? navigator.userAgent ?? "";
  return /mac|iphone|ipad|ipod/iu.test(platform);
}

export function getModKeyLabel(): string {
  return isApplePlatform() ? "⌘" : "Ctrl";
}

export function formatModShortcut(key: string): string {
  return isApplePlatform() ? `⌘${key}` : `Ctrl+${key}`;
}
