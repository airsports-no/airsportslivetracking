import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { OUT_DIR } from "./config";
import { showPdfInPage } from "./pdf-viewer";

// npm run pdf-pages -- <file.pdf> [scale]
//
// Writes each page of a PDF as a clean image (no grid), out/<file>-page-<n>.png, drawn by pdf.js at [scale] times the 800 px
// wide default (2 by default): for a still or a push-in in an advertisement that must show a real document.

const file = process.argv[2];
const scale = Number(process.argv[3] ?? 2);
if (!file) {
  console.error("Usage: npm run pdf-pages -- <file.pdf> [scale]");
  process.exit(1);
}
mkdirSync(OUT_DIR, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 900, height: 1200 }, deviceScaleFactor: scale });
await showPdfInPage(page, readFileSync(file), { width: 0.9 });
for (const box of await page.locator("[data-pdf-page]").all()) {
  const number = await box.getAttribute("data-pdf-page");
  const output = path.join(OUT_DIR, `${path.parse(file).name}-page-${number}.png`);
  await box.screenshot({ path: output });
  console.log(`Wrote ${output}`);
}
await browser.close();
