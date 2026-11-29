import { analyseSpeech } from "../shared/captions";
import type { Mark } from "../shared/marks";
import { charWeight, estimateWordTimes, markTimes, splitWords, type WordSpan } from "../shared/word-times";
import { applyPronunciations } from "./narration";

// Word times for a line made by npm run narrate (see shared/word-times.ts for how they are estimated). The weight of a
// word is the number of its phonemes, from the same espeak phonemizer the kokoro voice uses.

let phonemizer: Promise<(text: string, language: string) => Promise<string[]>> | null = null;
const cache = new Map<string, number>();

export async function phonemeWeight(spokenWord: string): Promise<number> {
  const cached = cache.get(spokenWord);
  if (cached !== undefined) return cached;
  let weight = charWeight(spokenWord);
  try {
    phonemizer ??= import("phonemizer").then((module) => module.phonemize);
    const ipa = (await (await phonemizer)(spokenWord, "en-us")).join(" ");
    // Stress marks and spaces are not sounds; a length mark makes the vowel longer
    const sounds = [...ipa.replace(/[ˈˌ\s]/g, "")];
    const count = sounds.reduce((sum, sound) => sum + (sound === "ː" ? 0.5 : 1), 0);
    if (count > 0) weight = count;
  } catch {
    // The characters will do
  }
  cache.set(spokenWord, weight);
  return weight;
}

export async function voiceWordTimes(
  text: string,
  marks: Mark[],
  wav: Uint8Array,
  spoken?: string,
): Promise<{ words: WordSpan[]; marks: WordSpan[] }> {
  const words = splitWords(text);
  // A line with its own spoken form has other words than the text: only the characters can be shared out
  const weights = await Promise.all(
    words.map((word) => (spoken ? Promise.resolve(charWeight(word.text)) : phonemeWeight(applyPronunciations(word.text.replace(/[^\p{L}\p{N}.'’-]/gu, ""))))),
  );
  const shape = analyseSpeech(wav);
  const spans = estimateWordTimes(
    words.map((word, index) => ({ text: word.text, weight: weights[index] })),
    shape,
  );
  return { words: spans.map((span) => ({ startMs: Math.round(span.startMs), endMs: Math.round(span.endMs) })), marks: markTimes(words, spans, marks).map((span) => ({ startMs: Math.round(span.startMs), endMs: Math.round(span.endMs) })) };
}
