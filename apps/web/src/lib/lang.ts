import { cookies } from "next/headers";

import { isLang, translator, type Lang } from "@nazariya/i18n";

export const LANG_COOKIE = "nz_lang";

export async function getLang(): Promise<Lang> {
  const v = (await cookies()).get(LANG_COOKIE)?.value;
  return isLang(v) ? v : "en";
}

export async function getT() {
  const lang = await getLang();
  return { lang, t: translator(lang) };
}
