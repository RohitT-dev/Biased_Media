/** Domain vocabularies + display helpers. Neutral wording is a product rule: no "good/bad" labels on parties. */

export type Verdict = "true" | "mostly_true" | "misleading" | "false" | "unverifiable";
export type Lang = "en" | "hi";
export type Comparison = "better" | "worse" | "similar" | "n/a";
export type RoutingMode = "quality" | "balanced" | "save_quota" | "local_only";

export const VERDICTS: Record<Verdict, { en: string; hi: string; icon: string; tone: "pos" | "warn" | "neg" | "muted" }> = {
  true: { en: "True", hi: "सही", icon: "✓", tone: "pos" },
  mostly_true: { en: "Mostly true", hi: "अधिकतर सही", icon: "≈", tone: "pos" },
  misleading: { en: "Misleading", hi: "भ्रामक", icon: "!", tone: "warn" },
  false: { en: "False", hi: "गलत", icon: "✕", tone: "neg" },
  unverifiable: { en: "Unverifiable", hi: "पुष्टि नहीं हो सकी", icon: "?", tone: "muted" },
};

/** Stance score −2..+2 toward a party, as shown to readers (always with the reasoning one tap away). */
export function stanceLabel(score: number, lang: Lang = "en"): string {
  const en = ["Very critical", "Critical", "Neutral", "Favourable", "Very favourable"];
  const hi = ["बहुत आलोचनात्मक", "आलोचनात्मक", "तटस्थ", "अनुकूल", "बहुत अनुकूल"];
  const idx = Math.max(0, Math.min(4, Math.round(score) + 2));
  return (lang === "hi" ? hi : en)[idx] ?? "";
}

export const PROPAGANDA_TECHNIQUES: Record<string, { en: string; hi: string; description: string }> = {
  loaded_language: { en: "Loaded language", hi: "भावनात्मक शब्द", description: "Words chosen to trigger emotion rather than inform." },
  name_calling: { en: "Name-calling", hi: "नाम-पुकार", description: "Labels that attach a negative (or positive) identity." },
  repetition: { en: "Repetition", hi: "दोहराव", description: "Repeating a message so it sticks." },
  exaggeration_minimisation: { en: "Exaggeration / minimisation", hi: "अतिशयोक्ति / न्यूनीकरण", description: "Blowing up or playing down facts." },
  doubt: { en: "Casting doubt", hi: "संदेह पैदा करना", description: "Questioning credibility without evidence." },
  appeal_to_fear: { en: "Appeal to fear", hi: "डर का सहारा", description: "Using fear or prejudice to win support." },
  flag_waving: { en: "Flag-waving", hi: "राष्ट्रवाद का सहारा", description: "Appealing to national or group identity to justify a position." },
  causal_oversimplification: { en: "Causal oversimplification", hi: "कारण का सरलीकरण", description: "One cause for a complex issue." },
  slogans: { en: "Slogans", hi: "नारे", description: "Short catchy phrases instead of argument." },
  appeal_to_authority: { en: "Appeal to authority", hi: "प्राधिकार का सहारा", description: "It's true because an authority said so." },
  black_and_white_fallacy: { en: "Black-and-white fallacy", hi: "काला-सफ़ेद भ्रम", description: "Only two options when more exist." },
  thought_terminating_cliche: { en: "Thought-terminating cliché", hi: "विचार रोकने वाला वाक्य", description: "Phrases that shut down discussion." },
  whataboutism: { en: "Whataboutism", hi: "और उनका क्या?", description: "Deflecting criticism by pointing elsewhere." },
  straw_man: { en: "Straw man", hi: "पुतला तर्क", description: "Attacking a distorted version of a position." },
  red_herring: { en: "Red herring", hi: "ध्यान भटकाना", description: "Irrelevant material to distract." },
  bandwagon: { en: "Bandwagon", hi: "भेड़चाल", description: "Everyone agrees, so should you." },
  reductio_ad_hitlerum: { en: "Reductio ad Hitlerum", hi: "घृणित तुलना", description: "Discrediting by association with a hated group." },
  obfuscation: { en: "Obfuscation", hi: "अस्पष्टता", description: "Deliberately vague language." },
};

export function comparisonLabel(c: Comparison, lang: Lang = "en"): string {
  const m: Record<Comparison, [string, string]> = {
    better: ["Better than state average", "राज्य औसत से बेहतर"],
    worse: ["Worse than state average", "राज्य औसत से खराब"],
    similar: ["Close to state average", "राज्य औसत के करीब"],
    "n/a": ["No comparison available", "तुलना उपलब्ध नहीं"],
  };
  return m[c][lang === "hi" ? 1 : 0];
}

export const ROUTING_MODES: Record<RoutingMode, { label: string; help: string }> = {
  quality: { label: "Quality", help: "Best-scoring model for every item; uses more quota." },
  balanced: { label: "Balanced", help: "Hard items get strong models, easy ones go local/fast." },
  save_quota: { label: "Save quota", help: "Prefer local models and Ollama Cloud; free tiers only when needed." },
  local_only: { label: "Local only", help: "Only Ollama on your own machines (offline / quotas spent)." },
};
