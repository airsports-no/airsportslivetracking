import type { Pause, SpeechShape } from "./captions";
import type { Mark } from "./marks";

// When each word of a narration line is spoken, in ms from the start of its voice file. None of the voices gives word
// times (kokoro's model returns only the waveform, OpenAI's speech endpoint only audio; ElevenLabs can give character
// times from another endpoint that is not used here), so they are estimated:
//  - each word has a weight, the number of its phonemes (the characters of a word when its phonemes are not known),
//  - a comma or a full stop after a word is a pause of a few weights,
//  - the speech runs from where it starts to where it ends in the file (silence at both ends excluded), shared out
//    over the weights, and
//  - pauses found in the audio (captions.ts findPauses) are matched to the punctuation they belong to and fix the
//    words after them exactly, so the estimate is only free between two pauses.
// docs: README "How narration and picture are kept in step" gives the accuracy that was measured.

export type TextWord = { text: string; from: number; to: number };
export type WordSpan = { startMs: number; endMs: number };

export const splitWords = (text: string): TextWord[] =>
  [...text.matchAll(/\S+/g)].map((match) => ({ text: match[0], from: match.index!, to: match.index! + match[0].length }));

// Pause after a word, in weights (one weight is about one phoneme, 60 to 80 ms of speech)
const PAUSE_WEIGHT = { sentence: 5, clause: 2.5 };
const pauseAfter = (word: string) =>
  /[.!?…]+["')\]]*$/.test(word) ? PAUSE_WEIGHT.sentence : /[,;:–—]["')\]]*$/.test(word) ? PAUSE_WEIGHT.clause : 0;

// How many characters of a word count when nothing better is known: letters and digits
export const charWeight = (word: string) => Math.max(1, word.replace(/[^\p{L}\p{N}]/gu, "").length);

export function estimateWordTimes(
  words: { text: string; weight: number }[],
  shape: { startMs: number; endMs: number; pauses: Pause[] },
): WordSpan[] {
  if (words.length === 0) return [];
  const pauseWeights = words.map((word, index) => (index < words.length - 1 ? pauseAfter(word.text) : 0));
  const spans: WordSpan[] = new Array(words.length);
  // Words first..last (inclusive) over [from, to]; each pause after a word except the last one takes its weight
  const spread = (first: number, last: number, from: number, to: number) => {
    let total = 0;
    for (let index = first; index <= last; index++) total += words[index].weight + (index < last ? pauseWeights[index] : 0);
    let at = from;
    for (let index = first; index <= last; index++) {
      const length = ((to - from) * words[index].weight) / total;
      spans[index] = { startMs: at, endMs: at + length };
      at += length + (index < last ? ((to - from) * pauseWeights[index]) / total : 0);
    }
  };
  // The estimate with no help from the audio, to see which punctuation the audio's pauses belong to
  const speechStart = shape.startMs;
  const speechEnd = Math.max(shape.endMs, speechStart + 1);
  spread(0, words.length - 1, speechStart, speechEnd);
  const modelled = spans.map((span) => ({ ...span }));
  const anchors: { word: number; start: number; end: number }[] = [];
  let next = 0;
  for (const pause of shape.pauses) {
    let best = -1;
    let bestDistance = Math.max(400, 0.15 * (speechEnd - speechStart));
    for (let index = next; index < words.length - 1; index++) {
      if (pauseWeights[index] === 0) continue;
      const distance = Math.abs(modelled[index].endMs - pause.start);
      if (distance < bestDistance) {
        bestDistance = distance;
        best = index;
      }
    }
    if (best < 0) continue;
    anchors.push({ word: best, start: pause.start, end: pause.end });
    next = best + 1;
  }
  let first = 0;
  let from = speechStart;
  for (const anchor of anchors) {
    spread(first, anchor.word, from, anchor.start);
    first = anchor.word + 1;
    from = anchor.end;
  }
  spread(first, words.length - 1, from, speechEnd);
  return spans;
}

// The times of the marked phrases: from the start of the first word of each to the end of its last
export function markTimes(words: TextWord[], spans: WordSpan[], marks: Mark[]): WordSpan[] {
  return marks.flatMap((mark) => {
    const inside = words.flatMap((word, index) => (word.to > mark.from && word.from < mark.to ? [index] : []));
    return inside.length ? [{ startMs: spans[inside[0]].startMs, endMs: spans[inside[inside.length - 1]].endMs }] : [];
  });
}

// Without a voice made yet or its pauses: the characters decide
export function estimateMarkTimes(text: string, marks: Mark[], durationMs: number): WordSpan[] {
  const words = splitWords(text);
  const spans = estimateWordTimes(
    words.map((word) => ({ text: word.text, weight: charWeight(word.text) })),
    { startMs: 0, endMs: durationMs, pauses: [] },
  );
  return markTimes(words, spans, marks);
}

export type { SpeechShape };
