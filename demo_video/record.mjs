// Drives one continuous browser session that is the demo video track.
// Slide segments are rendered HTML (page.setContent); browser segments are
// real flows against the running app. Each segment is held at least as long
// as its narration clip, and its start offset is written to timeline.json so
// assemble.mjs can lay the narration onto the video.

import { chromium } from "playwright";
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync, mkdirSync, renameSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { segments } from "./segments.mjs";
import * as S from "./slides.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const OUT = join(HERE, "out");
const VIDDIR = join(OUT, "video");
mkdirSync(VIDDIR, { recursive: true });

const APP = process.env.DEMO_APP || "http://127.0.0.1:5173";
const FIXTURE = join(ROOT, "tests/fixtures/protocols/NCT04650555_BIO300.pdf");
const PAD = 0.6;

const durations = JSON.parse(readFileSync(join(OUT, "durations.json"), "utf8"));

// ---------- slide content builders ----------------------------------------

function readSlice(file, lines) {
  const all = readFileSync(join(ROOT, file), "utf8").split("\n");
  const [a, b] = lines ?? [1, Math.min(all.length, 60)];
  return all.slice(a - 1, b).join("\n");
}

function sh(cmd, args, opts = {}) {
  try {
    return execFileSync(cmd, args, { cwd: ROOT, encoding: "utf8", ...opts }).trimEnd();
  } catch (e) {
    return (e.stdout?.toString() || "") + (e.stderr?.toString() || `\n[error: ${e.message}]`);
  }
}

function sqlite(query) {
  return sh("sqlite3", ["-header", "-column", join(ROOT, "irb_explorer.db"), query]);
}

const LATEST_SUB = "(SELECT id FROM submissions ORDER BY created_at DESC LIMIT 1)";

function liveBlocks(kind) {
  if (kind === "validator") {
    const out = sh(".venv/bin/python", ["-m", "corpus.check_mapping", "validate"], {
      env: { ...process.env, PYTHONPATH: "src" },
    });
    return [{ cmd: "python -m corpus.check_mapping validate", out }];
  }
  if (kind === "sqlite_stages") {
    return [
      {
        cmd: "SELECT id, title, pi_name, status FROM studies ORDER BY created_at DESC LIMIT 1;",
        out: sqlite("SELECT substr(id,1,8) AS id, title, pi_name, status FROM studies ORDER BY created_at DESC LIMIT 1;"),
      },
      {
        cmd: "SELECT stage_name, applicability, completed_at FROM submission_stages …;",
        out: sqlite(
          `SELECT stage_name, applicability, CASE WHEN completed_at IS NULL THEN '' ELSE 'done' END AS completed FROM submission_stages WHERE submission_id = ${LATEST_SUB} ORDER BY id;`,
        ),
      },
    ];
  }
  if (kind === "sqlite_audit") {
    return [
      {
        cmd: "SELECT timestamp, event_type FROM audit_events ORDER BY timestamp DESC LIMIT 12;",
        out: sqlite("SELECT substr(timestamp,1,19) AS timestamp, event_type FROM audit_events ORDER BY timestamp DESC LIMIT 12;"),
      },
    ];
  }
  if (kind === "sqlite_llm") {
    return [
      {
        cmd: "SELECT prompt_id, prompt_version, provider, input_hash, tokens, status FROM llm_calls …;",
        out: sqlite(
          "SELECT prompt_id, prompt_version AS ver, provider, substr(input_hash,1,10) AS input_hash, input_tokens AS in_tok, output_tokens AS out_tok, status FROM llm_calls ORDER BY timestamp DESC LIMIT 8;",
        ),
      },
    ];
  }
  return [{ cmd: "", out: "" }];
}

function buildSlideHtml(seg) {
  if (seg.type === "title") return S.renderTitleSlide(seg.title);
  if (seg.type === "image") {
    const buf = readFileSync(join(ROOT, seg.image.path));
    const uri = "data:image/png;base64," + buf.toString("base64");
    return S.renderImageSlide({ crumb: seg.image.crumb, title: seg.image.title, imageDataUri: uri, caption: seg.image.caption });
  }
  if (seg.type === "editor") {
    const code = readSlice(seg.editor.file, seg.editor.lines);
    return S.renderEditorSlide({ filename: seg.editor.file, code, lang: seg.editor.lang, note: seg.editor.note });
  }
  if (seg.type === "terminal") {
    const blocks = seg.terminal.live ? liveBlocks(seg.terminal.live) : seg.terminal.blocks;
    return S.renderTerminalSlide({ crumb: seg.terminal.crumb, title: seg.terminal.title, blocks });
  }
  throw new Error("unknown slide type " + seg.type);
}

// ---------- browser action handlers ---------------------------------------

const log = (...a) => console.log("   ", ...a);

async function clickByText(page, role, name) {
  const byRole = page.getByRole(role, { name });
  if (await byRole.count()) { await byRole.first().click(); return true; }
  const byText = page.getByText(name, { exact: false });
  if (await byText.count()) { await byText.first().click(); return true; }
  return false;
}

const acts = {
  async brandEnterUrl(page, hold) {
    await page.goto(`${APP}/admin/brand`, { waitUntil: "networkidle" });
    await page.fill("#brand-url", "https://www.mit.edu");
    await page.getByRole("button", { name: "Extract" }).click();
    await hold();
  },
  async brandWaitExtract(page, hold) {
    await page
      .getByRole("button", { name: /Continue to preview|Resolve failing tokens/ })
      .waitFor({ state: "visible", timeout: 150000 })
      .catch(() => log("extraction wait timed out — proceeding"));
    await hold();
  },
  async brandConfirmTokens(page, hold) {
    const cont = page.getByRole("button", { name: /Continue to preview|Resolve failing tokens/ });
    // If any token fails AA, click the suggested auto-fix links to unblock.
    if ((await cont.count()) && (await cont.isDisabled().catch(() => false))) {
      const fixes = page.getByRole("button", { name: /^use #/ });
      const n = await fixes.count();
      for (let i = 0; i < n; i++) await fixes.nth(0).click().catch(() => {});
      log(`applied ${n} contrast auto-fix(es)`);
    }
    await page.getByText(/Contrast report/i).scrollIntoViewIfNeeded().catch(() => {});
    await hold();
    await page.getByRole("button", { name: "Continue to preview" }).click().catch(() => {});
  },
  async brandPreview(page, hold) {
    await page.getByText(/Live preview/i).waitFor({ timeout: 15000 }).catch(() => {});
    await hold();
    await page.getByRole("button", { name: /Confirm & activate/ }).click().catch(() => {});
  },
  async brandActivate(page, hold) {
    await page.getByText(/Activated/i).waitFor({ timeout: 30000 }).catch(() => log("no activation confirmation text"));
    await hold();
  },
  async adminLlm(page, hold) {
    await page.goto(`${APP}/admin`, { waitUntil: "networkidle" });
    await clickByText(page, "tab", "LLM Provider");
    await hold();
  },
  async adminRetention(page, hold) {
    await clickByText(page, "tab", "Retention");
    await hold();
  },
  async dashboard(page, hold) {
    await page.goto(`${APP}/`, { waitUntil: "networkidle" });
    await hold();
  },
  async newStudy(page, hold) {
    await page.getByRole("link", { name: "New Study" }).click();
    await page.waitForURL("**/studies/new");
    const inputs = page.locator("form input");
    await inputs.nth(0).fill("BIO-300 — Phase II safety & efficacy");
    await inputs.nth(1).fill("Dr. A. Investigator");
    await page.locator("form textarea").fill("Demonstration study for the SME walkthrough.");
    await page.getByRole("button", { name: "Create study" }).click();
    await page.waitForURL(/\/studies\/[0-9a-f-]+$/);
    await hold();
  },
  async uploadDoc(page, hold) {
    await page.locator('input[type="file"]').setInputFiles(FIXTURE);
    await page.getByRole("button", { name: "Attach document" }).click();
    await page.getByText("NCT04650555_BIO300.pdf").waitFor({ timeout: 30000 }).catch(() => {});
    await hold();
  },
  async waitParse(page, hold) {
    await page
      .waitForFunction(
        () => {
          const b = [...document.querySelectorAll("button")].find((x) => /Submit for review/i.test(x.textContent || ""));
          return b && !b.disabled;
        },
        { timeout: 180000 },
      )
      .catch(() => log("parse/de-id wait timed out — proceeding"));
    await page.getByRole("button", { name: /Submit for review/ }).scrollIntoViewIfNeeded().catch(() => {});
    await hold();
  },
  async submitReview(page, hold) {
    await page.getByRole("button", { name: /Submit for review/ }).click().catch(() => {});
    await page
      .waitForFunction(() => /active/i.test(document.body.textContent || "") && !!document.querySelector("ol,nav"), { timeout: 20000 })
      .catch(() => {});
    await page.evaluate(() => window.scrollTo(0, 0));
    await hold();
  },
};

// ---------- main ----------------------------------------------------------

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  deviceScaleFactor: 1,
  recordVideo: { dir: VIDDIR, size: { width: 1280, height: 800 } },
});
const page = await context.newPage();

const t0 = Date.now();
const timeline = [];

for (const seg of segments) {
  const dur = durations[seg.id] ?? 4;
  const segStart = Date.now();
  const hold = async () => {
    const need = (dur + PAD) * 1000;
    const elapsed = Date.now() - segStart;
    if (elapsed < need) await page.waitForTimeout(need - elapsed);
  };

  console.log(`▶ ${seg.id}  (${dur.toFixed(1)}s)`);
  try {
    if (seg.type === "browser") {
      await acts[seg.act](page, hold);
    } else {
      await page.setContent(buildSlideHtml(seg), { waitUntil: "load" });
      await hold();
    }
  } catch (e) {
    console.log("   ! segment error:", e.message);
    await hold().catch(() => {});
  }
  timeline.push({ id: seg.id, start: (segStart - t0) / 1000, dur });
}

await page.waitForTimeout(500);
const videoPath = await page.video().path();
await context.close();
await browser.close();

const finalWebm = join(OUT, "demo.webm");
renameSync(videoPath, finalWebm);
try { rmSync(VIDDIR, { recursive: true, force: true }); } catch {}

writeFileSync(join(OUT, "timeline.json"), JSON.stringify(timeline, null, 2));
const totalV = (Date.now() - t0) / 1000;
console.log(`\n✓ video: ${finalWebm}`);
console.log(`✓ timeline.json (${timeline.length} segments, ~${(totalV / 60).toFixed(1)} min)`);
