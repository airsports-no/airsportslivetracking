// Phrases marked in a narration line with {braces}: "Press {Connect segments}, then click {on the segment}." says
// "Press Connect segments, then click on the segment." and marks two phrases, each the moment an action of the line's
// block is seen (narrate() in tutorial.ts). A marked phrase is a character range of the plain text.

export type Mark = { from: number; to: number };

export function parseMarks(text: string): { text: string; marks: Mark[] } {
  let plain = "";
  const marks: Mark[] = [];
  let open: number | null = null;
  for (const character of text) {
    if (character === "{") {
      if (open !== null) throw new Error(`A { inside a marked phrase in: ${text}`);
      open = plain.length;
    } else if (character === "}") {
      if (open === null) throw new Error(`A } without a { in: ${text}`);
      if (plain.length > open) marks.push({ from: open, to: plain.length });
      open = null;
    } else plain += character;
  }
  if (open !== null) throw new Error(`A { without a } in: ${text}`);
  return { text: plain, marks };
}
