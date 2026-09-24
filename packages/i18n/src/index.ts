import { en, type MessageKey } from "./en.ts";
import { hi } from "./hi.ts";

export type Lang = "en" | "hi";
export type { MessageKey };

const catalogs: Record<Lang, Record<MessageKey, string>> = { en, hi };

export function t(lang: Lang, key: MessageKey): string {
  return catalogs[lang][key] ?? en[key];
}

export function translator(lang: Lang): (key: MessageKey) => string {
  return (key) => t(lang, key);
}

export function isLang(x: unknown): x is Lang {
  return x === "en" || x === "hi";
}
