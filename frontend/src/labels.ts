// Readable text for the snake_case values the API uses.

const SPECIAL: Record<string, string> = {
  high_freq_high_perf: "Frequent, strong engagement",
  low_freq_high_perf: "Rare, strong engagement",
  high_freq_low_perf: "Frequent, weak engagement",
  low_freq_low_perf: "Rare, weak engagement",
  industry_4_0: "Industry 4.0",
  mock: "Sample data",
  import: "Imported files",
  apify: "Apify (live)",
  // pipeline stages
  collect: "Collecting posts",
  classify: "Classifying",
  score: "Scoring",
  analyze: "Analysing",
  map: "Mapping strategy",
  strategy: "Writing strategy",
  loop: "Comparing runs",
};

const ACRONYMS = new Set(["ai", "cta", "roi", "saas", "seo", "it", "hr", "ml", "api", "b2b", "llm"]);

export function label(value: string | null | undefined): string {
  if (!value) return "—";
  if (SPECIAL[value]) return SPECIAL[value];
  const words = value.replace(/_/g, " ").trim().split(/\s+/);
  const text = words.map((w) => (ACRONYMS.has(w) ? w.toUpperCase() : w)).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
