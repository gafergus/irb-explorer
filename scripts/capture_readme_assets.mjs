// Regenerate the README's screenshots and walkthrough GIF (docs/readme/).
//
// Needs a running app on a FRESH demo database: the walkthrough accepts the
// seeded finding, so a database it has already run against has nothing
// pending to show. Use a throwaway database, never the dev one:
//
//   export DATABASE_URL=sqlite:////tmp/via_readme_demo.db STORAGE_DIR=/tmp/via_readme_data
//   export SETTINGS_ENCRYPTION_KEY=$(.venv/bin/python -c \
//     "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
//   rm -f /tmp/via_readme_demo.db && make db-upgrade
//   PYTHONPATH=src .venv/bin/python scripts/seed_demo.py
//   make dev                               # terminal 1 (same exports)
//   cd frontend && npm run dev             # terminal 2
//   node scripts/capture_readme_assets.mjs # terminal 3
//
// SETTINGS_ENCRYPTION_KEY is set only so the audit panel renders without its
// "redacted export unavailable" notice. Playwright comes from
// demo_video/node_modules (cd demo_video && npm install); ffmpeg must be on
// PATH. If Playwright's own browser is not installed, point CHROME_EXE at any
// Chromium binary. APP overrides the frontend URL.
//
// banner.svg and pipeline.svg are hand-written and are not touched.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(join(REPO, "demo_video/"));
const { chromium } = require("playwright");

const OUT = join(REPO, "docs/readme");
const WORK = mkdtempSync(join(tmpdir(), "via-readme-"));
const FRAMES = join(WORK, "frames");
mkdirSync(FRAMES, { recursive: true });
mkdirSync(OUT, { recursive: true });
const APP = process.env.APP || "http://127.0.0.1:5173";
const browser = await chromium.launch(
  process.env.CHROME_EXE ? { executablePath: process.env.CHROME_EXE } : {},
);

// ---------- stills (2x) ----------
{
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 850 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const still = (name) => page.screenshot({ path: `${WORK}/${name}.png` });
  const toHeading = async (text, offset = 90) => {
    await page.evaluate(([t, o]) => {
      const el = [...document.querySelectorAll("h1,h2,h3")].find((h) => h.innerText.includes(t));
      window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - o);
    }, [text, offset]);
    await page.waitForTimeout(500);
  };

  await page.goto(APP + "/studies", { waitUntil: "load" });
  await page.getByText("Sleep Quality and Mood").first().click();
  await page.waitForTimeout(2500);
  await still("study-overview");

  await toHeading("Stage 4 — Review");
  await still("findings");

  await page.getByRole("button", { name: "What was this check given?" }).first().click();
  await page.waitForTimeout(1200);
  await page.evaluate(() => {
    const el = [...document.querySelectorAll("*")].find((e) => e.childElementCount === 0 && e.textContent.trim() === "What this check was given");
    window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 110);
  });
  await page.waitForTimeout(500);
  await still("check-context");
  await page.getByRole("button", { name: "Hide" }).first().click();

  await page.evaluate(() => {
    const el = [...document.querySelectorAll("*")].find((e) => e.childElementCount === 0 && e.textContent.trim() === "Audit trail");
    window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 100);
  });
  await page.waitForTimeout(600);
  await still("audit-trail");

  await page.getByRole("button", { name: "Dark" }).click();
  await page.waitForTimeout(600);
  await toHeading("Stage 4 — Review");
  await still("findings-dark");
  await ctx.close();
}

// ---------- GIF frames (1x) ----------
{
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 750 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const FPS = 12;
  let n = 0;
  const frame = async () => page.screenshot({ path: `${FRAMES}/f${String(n++).padStart(4, "0")}.png` });
  const hold = async (sec) => { for (let i = 0; i < Math.round(sec * FPS); i++) await frame(); };

  // A drawn cursor: headless screenshots carry no pointer.
  const installCursor = () => page.evaluate(() => {
    if (document.getElementById("__cur")) return;
    const c = document.createElement("div");
    c.id = "__cur";
    c.style.cssText = "position:fixed;left:0;top:0;width:22px;height:22px;z-index:99999;pointer-events:none;" +
      "transform:translate(600px,380px);";
    c.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2l14 8-6.2 1.6L8 18z" fill="#10151C" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    document.body.appendChild(c);
  });
  let cur = { x: 600, y: 380 };
  const moveTo = async (x, y, steps = 10) => {
    const from = { ...cur };
    for (let i = 1; i <= steps; i++) {
      const t = i / steps, e = t * t * (3 - 2 * t);
      cur = { x: from.x + (x - from.x) * e, y: from.y + (y - from.y) * e };
      await page.mouse.move(cur.x, cur.y);
      await page.evaluate(([cx, cy]) => { document.getElementById("__cur").style.transform = `translate(${cx - 3}px,${cy - 2}px)`; }, [cur.x, cur.y]);
      await frame();
    }
  };
  const pointAt = async (locator) => {
    const b = await locator.boundingBox();
    await moveTo(b.x + Math.min(b.width / 2, 60), b.y + b.height / 2);
  };
  const scrollToY = async (target, steps = 22) => {
    const from = await page.evaluate(() => window.scrollY);
    for (let i = 1; i <= steps; i++) {
      const t = i / steps, e = t * t * (3 - 2 * t);
      await page.evaluate((y) => window.scrollTo(0, y), from + (target - from) * e);
      await frame();
    }
  };
  const yOf = (text, offset) => page.evaluate(([t, o]) => {
    const el = [...document.querySelectorAll("h1,h2,h3,div,p,span")].find((e) => e.childElementCount === 0 && e.textContent.trim().startsWith(t));
    return Math.max(0, el.getBoundingClientRect().top + window.scrollY - o);
  }, [text, offset]);

  // 1. Dashboard → open the study.
  await page.goto(APP + "/studies", { waitUntil: "load" });
  await page.waitForTimeout(2000);
  await installCursor();
  await hold(1.2);
  const row = page.getByText("Sleep Quality and Mood").first();
  await pointAt(row);
  await hold(0.4);
  await row.click();
  await page.waitForTimeout(2200);
  await installCursor();
  await hold(1.8);

  // 2. Down the stages to the Stage 4 finding.
  await scrollToY(await yOf("Stage 2 — Jurisdictional Review", 80), 18);
  await hold(1.4);
  await scrollToY(await yOf("Stage 4 — Review", 80), 22);
  await hold(2.4);

  // 3. What was the model given for this check?
  const given = page.getByRole("button", { name: "What was this check given?" }).first();
  await scrollToY((await page.evaluate(() => window.scrollY)) + ((await given.boundingBox()).y - 300), 14);
  await pointAt(given);
  await hold(0.3);
  await given.click();
  await page.waitForTimeout(1000);
  await hold(0.6);
  await scrollToY(await yOf("What this check was given", 90), 14);
  await hold(2.6);
  const hide = page.getByRole("button", { name: "Hide" }).first();
  await pointAt(hide);
  await hide.click();
  await page.waitForTimeout(400);

  // 4. The analyst disposes the finding.
  const accept = page.getByRole("button", { name: "Accept finding" }).first();
  await scrollToY((await page.evaluate(() => window.scrollY)) + ((await accept.boundingBox()).y - 420), 14);
  await pointAt(accept);
  await hold(0.5);
  await accept.click();
  await page.waitForTimeout(1500);
  await hold(2.2);

  // 5. Everything landed in the audit trail.
  await scrollToY(await yOf("Audit trail", 80), 26);
  await hold(2.2);

  // 6. Dark mode, back at the top.
  await scrollToY(0, 24);
  const dark = page.getByRole("button", { name: "Dark" });
  await pointAt(dark);
  await hold(0.3);
  await dark.click();
  await page.waitForTimeout(500);
  await hold(2.2);
  await ctx.close();
}
await browser.close();

// ---------- assemble ----------
const ffmpeg = (...args) => execFileSync("ffmpeg", ["-loglevel", "error", "-y", ...args]);
for (const name of ["study-overview", "findings", "check-context", "audit-trail", "findings-dark"]) {
  ffmpeg("-i", join(WORK, `${name}.png`), "-vf", "scale=1800:-1:flags=lanczos", "-compression_level", "9", join(OUT, `${name}.png`));
}
ffmpeg(
  "-framerate", "12", "-i", join(FRAMES, "f%04d.png"),
  "-vf", "fps=10,scale=820:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
  join(OUT, "demo.gif"),
);
rmSync(WORK, { recursive: true, force: true });
console.log(`wrote 5 screenshots and demo.gif to ${OUT}`);
