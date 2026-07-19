// Full-flow driver for the packaged IRB Explorer desktop app.
// Drives the real UI end-to-end (setup gate → 6 stages → admin → branding →
// docs), recording video and logging every step with timing so errors surface.
//
//   PORT   app port (default: read /tmp/demo_port.txt)
//   RECORD "1" to record video into out/video (default on)
//   HEADLESS "0" to show the browser
//   ANTHROPIC_KEY  used only if the app is on a fresh (no-admin) data dir
//
// Emits out/steps.json (per-step {name, start, dur, ok}) for later narration.

import { chromium } from "playwright";
import { readFileSync, writeFileSync, mkdirSync, existsSync, rmSync, renameSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { homedir } from "node:os";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "out");
const VIDDIR = join(OUT, "video");
const SHOTS = join(OUT, "shots");
mkdirSync(VIDDIR, { recursive: true });
mkdirSync(SHOTS, { recursive: true });

const PORT = process.env.PORT || readFileSync("/tmp/demo_port.txt", "utf8").trim();
const APP = `http://127.0.0.1:${PORT}`;
const RECORD = process.env.RECORD !== "0";
const HEADLESS = process.env.HEADLESS !== "0";
const ADMIN_USER = process.env.DEMO_USER || "melissa";
const ADMIN_PASS = process.env.DEMO_PASS || "IRBdemo!2026";

const DOCSET = join(homedir(), "Desktop/IRB_Test_Documents/4_Deficient_-_Findings_Demo");
const UPLOADS = [
  ["complete_application.pdf", "Complete Application"],
  ["protocol.pdf", "Protocol"],
  ["consent.pdf", "Consent"],
  ["recruitment_announcement.pdf", "Recruitment Material"],
];

const log = (...a) => console.log(...a);
const steps = [];
const t0 = Date.now();

// Per-step narration lengths (seconds), written by tts.mjs. Each content screen
// is held for at least its narration length AND a shared minimum, so the tempo
// is even and no screen flashes by. During the hold the page slowly auto-scrolls
// top→bottom so anything below the fold is revealed at a readable pace.
const PAD = 1.2;
const MIN_SCREEN = 9; // seconds — floor for any content screen
const NARR = existsSync(join(OUT, "durations.json"))
  ? JSON.parse(readFileSync(join(OUT, "durations.json"), "utf8"))
  : {};

// Smoothly scroll the current page from top to bottom over `ms`, pausing at the
// top and bottom, so long panels (gates, findings, letters, admin tabs) reveal
// their full content instead of sitting static at the fold.
async function dwell(ms) {
  if (ms < 400) { if (ms > 0) await page.waitForTimeout(ms).catch(() => {}); return; }
  await page
    .evaluate(async (dur) => {
      const sleep = (t) => new Promise((r) => setTimeout(r, t));
      const scroller = document.scrollingElement || document.documentElement;
      scroller.scrollTo({ top: 0 });
      const max = Math.max(0, scroller.scrollHeight - window.innerHeight);
      if (max < 40) { await sleep(dur); return; } // fits on screen — just linger
      const topHold = dur * 0.16, scrollDur = dur * 0.62, botHold = dur * 0.22;
      await sleep(topHold);
      const t0 = performance.now();
      await new Promise((resolve) => {
        function frame(now) {
          const t = Math.min(1, (now - t0) / scrollDur);
          const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
          scroller.scrollTo({ top: eased * max });
          if (t < 1) requestAnimationFrame(frame);
          else resolve();
        }
        requestAnimationFrame(frame);
      });
      await sleep(botHold);
    }, ms)
    .catch(() => {});
}

async function hold(name, sinceMs, { scroll = true } = {}) {
  const target = Math.max((NARR[name] ?? 0) + PAD, MIN_SCREEN) * 1000;
  const remain = target - (Date.now() - sinceMs);
  if (remain <= 300) return;
  if (scroll) await dwell(remain);
  else await page.waitForTimeout(remain).catch(() => {});
}

async function step(name, fn, opts = {}) {
  const start = (Date.now() - t0) / 1000;
  process.stdout.write(`▶ ${name} … `);
  const s = Date.now();
  try {
    await fn();
    await hold(name, s, opts);
    const dur = (Date.now() - s) / 1000;
    steps.push({ name, start, dur, ok: true });
    log(`ok (${dur.toFixed(1)}s)`);
  } catch (e) {
    const dur = (Date.now() - s) / 1000;
    steps.push({ name, start, dur, ok: false, err: e.message });
    log(`FAIL (${dur.toFixed(1)}s): ${e.message}`);
    try { await page.screenshot({ path: join(SHOTS, `FAIL_${name}.png`), fullPage: true }); } catch {}
    throw e;
  }
}

const TITLE_CSS = `body{margin:0;height:100vh;display:grid;place-items:center;background:#0d1117;
  color:#e6edf3;font:400 15px/1.5 -apple-system,system-ui,sans-serif}
  .w{text-align:center;max-width:900px;padding:0 40px}
  h1{font-size:52px;margin:0 0 18px;letter-spacing:-1px}
  p{font-size:22px;color:#9aa7b4;margin:0}
  .k{display:inline-block;margin-bottom:24px;padding:6px 16px;border:1px solid #1f6feb55;
     border-radius:999px;color:#58a6ff;font-size:14px;background:#1f6feb18}`;
async function titleCard(name, kicker, title, subtitle) {
  const s = Date.now();
  process.stdout.write(`▶ ${name} … `);
  const start = (Date.now() - t0) / 1000;
  await page.setContent(
    `<!doctype html><meta charset=utf-8><style>${TITLE_CSS}</style>` +
    `<div class=w><div class=k>${kicker}</div><h1>${title}</h1><p>${subtitle}</p></div>`,
    { waitUntil: "load" }
  );
  await hold(name, s, { scroll: false });
  steps.push({ name, start, dur: (Date.now() - s) / 1000, ok: true });
  log("ok");
}

async function clickIfPresent(name, exact = false) {
  const b = page.getByRole("button", { name, exact });
  if ((await b.count()) && (await b.first().isEnabled().catch(() => false))) {
    await b.first().click();
    return true;
  }
  return false;
}
async function seen(re) {
  return (await page.getByText(re).count()) > 0;
}
// Re-open the current study via a fresh dashboard→study navigation. A freshly
// mounted panel fetches all current server state at once — the reliable way to
// surface staggered LLM results that a long-lived, poll-throttled page misses.
async function reopenStudy(id) {
  await page.goto(`${APP}/`, { waitUntil: "networkidle" });
  await page.locator(`a[href="/studies/${id}"]`).first().click();
  await page.waitForURL(`**/studies/${id}`, { timeout: 10000 });
  await page.waitForTimeout(1500);
}
// Poll (through the browser, cookies carry) until every jurisdictional gate has
// an LLM result, so all three Accept buttons render together after a reopen.
async function waitAllGateResults(id) {
  for (let i = 0; i < 45; i++) {
    const ok = await page.evaluate(async (sid) => {
      const s = await (await fetch(`/api/studies/${sid}`)).json();
      const sub = s.submissions[0].id;
      const j = await (await fetch(`/api/submissions/${sub}/jurisdictional`)).json();
      return j.checks.length >= 3 && j.checks.every((c) => c.result);
    }, id);
    if (ok) return;
    await page.waitForTimeout(2000);
  }
}
// Review runs many checks that finish over ~60-90s. Wait until the check count
// stops growing (all checks ran) before reopening so every finding renders.
async function waitReviewChecksStable(id) {
  let prev = -1, stable = 0;
  for (let i = 0; i < 70; i++) {
    const n = await page.evaluate(async (sid) => {
      const s = await (await fetch(`/api/studies/${sid}`)).json();
      const sub = s.submissions[0].id;
      const r = await (await fetch(`/api/submissions/${sub}/review`)).json();
      return (r.checks || []).length;
    }, id);
    if (n > 0 && n === prev) { if (++stable >= 3) return; } else stable = 0;
    prev = n;
    await page.waitForTimeout(2500);
  }
}
// Keep clicking any enabled button matching `name` until `done` text appears
// (or, if no `done`, until none remain). Tolerates the transient disable that
// each mutation's isPending causes on sibling buttons.
// Click the first enabled matching button each round until the `done` banner
// appears. Crucially, do NOT stop when zero buttons are present — the gates
// (and review checks) finish their LLM calls at DIFFERENT times, so more
// Accept buttons keep appearing; we keep waiting for them until the stage
// completes or we hit the timeout.
async function clickAllUntil({ name, exact = true, done = null, timeout = 90000, waitMs = 2500 }) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (done && (await seen(done))) return true;
    const btns = page.getByRole("button", { name, exact });
    const n = await btns.count();
    if (n === 0) {
      if (!done) return true;          // nothing to click and no completion gate
      await page.waitForTimeout(1500); // more may appear as LLM calls finish
      continue;
    }
    let clicked = false;
    for (let j = 0; j < n; j++) {
      const b = btns.nth(j);
      if ((await b.isVisible().catch(() => false)) && (await b.isEnabled().catch(() => false))) {
        await b.scrollIntoViewIfNeeded().catch(() => {});
        await b.click().catch(() => {});
        clicked = true;
        break;
      }
    }
    await page.waitForTimeout(clicked ? waitMs : 1000);
  }
  if (done) { await page.getByText(done).waitFor({ timeout: 10000 }).catch(() => {}); return await seen(done); }
  return true;
}

// ---- launch ----
// Disable Chromium's background-timer throttling: headless pages are treated as
// backgrounded, which throttles setTimeout/setInterval — and that stalls the
// app's React Query `refetchInterval` polls, so a long-lived page never picks up
// gates/review-checks that finish AFTER the first one. (A fresh navigation
// refetches immediately, which is why probe/resume worked but the continuous run
// didn't.) These flags keep timers running at full rate.
const browser = await chromium.launch({
  headless: HEADLESS,
  args: [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
  ],
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
  ...(RECORD ? { recordVideo: { dir: VIDDIR, size: { width: 1440, height: 900 } } } : {}),
});
const page = await context.newPage();
page.setDefaultTimeout(20000);

let studyUrl = process.env.RESUME || null;
const RESUME = !!process.env.RESUME;

try {
  // ============ INTRO TITLE CARD ============
  await titleCard(
    "intro",
    "Desktop application · live walkthrough",
    "IRB Explorer",
    "Automated IRB review — confirmed by a human at every step"
  );

  // ============ SETUP GATE ============
  await step("setup_gate", async () => {
    await page.goto(`${APP}/setup`, { waitUntil: "networkidle" });
    const status = await (await fetch(`${APP}/api/desktop/status`)).json();
    if (!status.admin_exists) {
      await page.waitForTimeout(2500); // linger on the empty create-admin screen
      await page.locator("#username").fill(ADMIN_USER);
      await page.waitForTimeout(600);
      await page.locator("#password").fill(ADMIN_PASS);
      await page.waitForTimeout(600);
      await page.locator("#password2").fill(ADMIN_PASS);
      await page.waitForTimeout(1800); // show the filled form before submitting
      await page.locator("#save-admin").click();
      await page.locator("#step-key.active, #step-login.active").first().waitFor({ timeout: 10000 }).catch(() => {});
    }
    // If the key step shows, connect the key.
    if (await page.locator("#step-key.active").count()) {
      await page.waitForTimeout(2500); // linger on the connect-LLM screen
      const key = process.env.ANTHROPIC_KEY || "";
      if (key) {
        await page.locator("#key").fill(key);
        await page.waitForTimeout(1500);
        await page.locator("#save-key").click();
      }
    }
    // If the login step shows (returning/configured), sign in.
    if (await page.locator("#step-login.active").count()) {
      await page.locator("#login-username").fill(ADMIN_USER);
      await page.locator("#login-password").fill(ADMIN_PASS);
      await page.locator("#do-login").click();
    }
    await page.waitForURL(`${APP}/`, { timeout: 15000 }).catch(() => {});
  }, { scroll: false });

  // ============ DASHBOARD ============
  await step("dashboard", async () => {
    await page.goto(`${APP}/`, { waitUntil: "networkidle" });
    await page.getByRole("link", { name: "New Study" }).waitFor();
  });

  if (RESUME) {
    // Navigate via the dashboard link (a hard goto to /studies/:id 404s — the
    // packaged app has no SPA fallback for deep links).
    await step("resume_open_study", async () => {
      const wantId = studyUrl.split("/").pop();
      await page.goto(`${APP}/`, { waitUntil: "networkidle" });
      await page.locator(`a[href="/studies/${wantId}"]`).first().click();
      await page.waitForURL(`**/studies/${wantId}`, { timeout: 10000 });
      await page.waitForTimeout(1500);
    });
  } else {
    // ============ NEW STUDY ============
    await step("new_study", async () => {
      await page.getByRole("link", { name: "New Study" }).click();
      await page.waitForURL("**/studies/new");
      const inputs = page.locator("form input");
      await inputs.nth(0).fill("Confrontational Group Therapy — high-intensity intervention");
      await inputs.nth(1).fill("Dr. Grant H. Mercer");
      const ta = page.locator("form textarea");
      if (await ta.count()) await ta.first().fill("Deficient submission — findings demonstration.");
      await page.getByRole("button", { name: "Create study" }).click();
      await page.waitForURL(/\/studies\/[0-9a-f-]+$/);
      studyUrl = page.url();
    });

    // ============ UPLOAD DOCS ============
    await step("upload_docs", async () => {
      for (const [file, kind] of UPLOADS) {
        await page.locator('input[type="file"]').setInputFiles(join(DOCSET, file));
        await page.getByLabel("Document kind").selectOption({ label: kind });
        await page.getByRole("button", { name: "Attach document" }).click();
        await page.getByText(file).first().waitFor({ timeout: 30000 });
      }
    });

    // ============ PARSE + DE-ID (poll via the browser so cookies carry) ============
    await step("parse_deid", async () => {
      const sid = studyUrl.split("/").pop();
      const deadline = Date.now() + 240000;
      while (Date.now() < deadline) {
        const docs = await page.evaluate(async (id) => {
          const r = await fetch(`/api/studies/${id}`);
          const st = await r.json();
          return (st.submissions && st.submissions[0] && st.submissions[0].documents) || [];
        }, sid);
        const ready = docs.length >= UPLOADS.length && docs.every(
          (d) => d.parse_status === "done" && ["done", "needs_human_review"].includes(d.deid_status)
        );
        if (ready) return;
        await page.waitForTimeout(3000);
      }
      throw new Error("parse/de-id did not complete in 240s");
    });

    // ============ SUBMIT ============
    await step("submit_review", async () => {
      const btn = page.getByRole("button", { name: "Submit for review" });
      await btn.waitFor();
      await btn.click();
      await page.getByRole("heading", { name: "Stage 2 — Jurisdictional Review" }).waitFor({ timeout: 20000 });
    });
  }

  // ============ STAGE 2 JURISDICTIONAL ============
  await step("jurisdictional", async () => {
    if (!(await seen(/proceeds to Triage/i))) {
      await clickIfPresent("Run jurisdictional gates");
      const sid = (studyUrl || page.url()).split("/").pop();
      // Gates finish their LLM calls at different times; wait for ALL three
      // results, then reopen the study so every Accept button is present at once.
      await waitAllGateResults(sid);
      await reopenStudy(sid);
      await clickAllUntil({ name: "Accept", exact: true, done: /proceeds to Triage/i, timeout: 60000 });
    }
    await page.getByText(/proceeds to Triage/i).waitFor({ timeout: 30000 });
  });

  // ============ STAGE 3 TRIAGE ============
  await step("triage", async () => {
    if (!(await seen(/Triage confirmed/i))) {
      await clickIfPresent("Run triage");
      await page.getByRole("button", { name: "Accept proposed classification" }).waitFor({ timeout: 90000 });
      await page.getByRole("button", { name: "Accept proposed classification" }).click();
    }
    await page.getByText(/Triage confirmed/i).waitFor({ timeout: 30000 });
  });

  // ============ STAGE 4 REVIEW ============
  await step("review", async () => {
    if (!(await seen(/proceeds to Determination/i)) && !(await page.getByRole("button", { name: "Accept finding" }).count())) {
      await clickIfPresent("Run review");
      const sid = (studyUrl || page.url()).split("/").pop();
      // Wait for all checks to finish, then reopen so every finding renders.
      await waitReviewChecksStable(sid);
      await reopenStudy(sid);
      await page.getByRole("button", { name: "Accept finding" }).first().waitFor({ timeout: 30000 }).catch(() => {});
    }
  });

  // Dwell through the completed findings (the hold's slow scroll reveals all 8,
  // each with its citation + evidence excerpt) before the analyst dispositions.
  await step("review_findings", async () => {
    await page.evaluate(() => (document.scrollingElement || document.documentElement).scrollTo({ top: 0 }));
    await page.getByRole("button", { name: "Accept finding" }).first().waitFor({ timeout: 30000 }).catch(() => {});
  });

  await step("disposition_findings", async () => {
    await clickAllUntil({ name: "Accept finding", exact: false, done: /proceeds to Determination/i, timeout: 120000 });
    await page.getByText(/proceeds to Determination/i).waitFor({ timeout: 30000 });
  });

  // ============ STAGE 5 DETERMINATION ============
  await step("determination", async () => {
    const sid = (studyUrl || page.url()).split("/").pop();
    const detState = () => page.evaluate(async (id) => {
      const s = await (await fetch(`/api/studies/${id}`)).json();
      const sub = s.submissions[0].id;
      const d = await (await fetch(`/api/submissions/${sub}/determination`)).json();
      return { sub, suggested: d.suggested_outcome, decided: d.decided_at };
    }, sid);

    let ds = await detState();
    if (ds.decided) return; // already recorded

    // Ensure the Determination draft exists (else POST /stipulations 404s).
    // Prefer the real "Open determination" button; fall back to its endpoint.
    if (!ds.suggested) {
      const openBtn = page.getByRole("button", { name: "Open determination" });
      if ((await openBtn.count()) && (await openBtn.isEnabled().catch(() => false))) {
        await openBtn.click();
      } else {
        // No button (stage already applicable) — hit the same endpoint it would.
        // Do NOT page.reload(): a hard load of /studies/:id 404s (no SPA
        // fallback). The panel's 3s poll picks up the new draft on its own.
        await page.evaluate(async (sub) => { await fetch(`/api/submissions/${sub}/determination/run`, { method: "POST" }); }, ds.sub);
      }
      for (let i = 0; i < 20 && !(await detState()).suggested; i++) await page.waitForTimeout(1000);
      await page.waitForTimeout(3500); // let the panel poll re-render the form
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    }

    const outcome = page.getByLabel("Determination outcome");
    await outcome.waitFor({ timeout: 20000 });
    await outcome.selectOption("contingent");

    // Add stipulations until there are three (idempotent across re-runs).
    const stips = [
      ["Revise the consent form to include all required elements of §46.116 (risks, voluntariness, right to withdraw, confidentiality, and a research contact).", "45_CFR_46.116"],
      ["Add a data and safety monitoring plan proportionate to the greater-than-minimal risk of the intervention.", "45_CFR_46.111"],
      ["Revise recruitment so that participation is voluntary and non-coercive for the vulnerable population.", "45_CFR_46.111"],
    ];
    const rowSel = 'textarea[placeholder="Required modification…"]';
    while ((await page.locator(rowSel).count()) < stips.length) {
      await page.getByRole("button", { name: "Add stipulation" }).click();
      await page.waitForTimeout(300);
    }
    for (let i = 0; i < stips.length; i++) {
      await page.locator(rowSel).nth(i).fill(stips[i][0]);
      await page.getByLabel(`Citation for stipulation ${i + 1}`).fill(stips[i][1]).catch(() => {});
    }
    await page.locator('label:has-text("Rationale") textarea').fill(
      "Multiple deficiencies must be resolved before approval: risks are not minimized, informed consent is inadequate, and subject selection raises coercion concerns."
    ).catch(() => {});
    await page.getByRole("button", { name: "Confirm outcome" }).click();
    await page.getByRole("button", { name: /Generate PI letter/ }).waitFor({ timeout: 20000 }).catch(() => {});
  });

  // ============ PI LETTER (draft → confirm) ============
  await step("pi_letter", async () => {
    // Skip if a letter is already issued (Issued badge, no Confirm button).
    if ((await seen(/Issued/i)) && !(await page.getByRole("button", { name: "Confirm & issue letter" }).count())) return;
    const gen = page.getByRole("button", { name: /Generate PI letter|Regenerate draft/ });
    if (await gen.count()) await gen.first().click();
    const confirm = page.getByRole("button", { name: "Confirm & issue letter" });
    await confirm.waitFor({ timeout: 60000 });
    await confirm.click();
    await page.getByText(/Issued/i).first().waitFor({ timeout: 20000 });
  });

  // ============ REVISION LOOP → APPROVED ============
  await step("revision_loop", async () => {
    // Skip if already finalized to Approved (no resubmission box present).
    if ((await seen(/Final approval issued|Outcome: Approved/i)) &&
        !(await page.locator('textarea[placeholder="Summarize the PI\'s resubmission / response…"]').count())) return;
    await page.locator('textarea[placeholder="Summarize the PI\'s resubmission / response…"]').fill(
      "The PI revised the consent form to include all §46.116 elements, added a data and safety monitoring plan, and revised recruitment to remove coercive language."
    );
    await page.getByRole("button", { name: /Record PI resubmission/ }).click();
    // Mark every stipulation adequate. Unlike the gate Accept buttons, the
    // "adequate" buttons stay in the DOM (they just highlight), and judgeM is
    // shared across rows (one click disables ALL until its poll settles) — so
    // click each row's button BY INDEX, waiting out the shared pending.
    const adequateBtns = page.getByRole("button", { name: "adequate", exact: true });
    await adequateBtns.first().waitFor({ timeout: 20000 });
    const count = await adequateBtns.count();
    for (let i = 0; i < count; i++) {
      const b = adequateBtns.nth(i);
      for (let w = 0; w < 12 && !(await b.isEnabled().catch(() => false)); w++) await page.waitForTimeout(500);
      await b.scrollIntoViewIfNeeded().catch(() => {});
      await b.click().catch(() => {});
      await page.waitForTimeout(2800); // mutate + 3s poll before the next row
    }
    const finalBtn = page.getByRole("button", { name: "Issue final approval" });
    for (let w = 0; w < 20 && !(await finalBtn.isEnabled().catch(() => false)); w++) await page.waitForTimeout(1000);
    await finalBtn.click();
    await page.getByText(/Final approval issued/i).waitFor({ timeout: 20000 }).catch(() => {});
  });

  await step("approval_letter", async () => {
    await page.getByRole("button", { name: /Generate PI letter|Regenerate draft/ }).click();
    await page.getByRole("button", { name: "Confirm & issue letter" }).waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: "Confirm & issue letter" }).click();
    await page.waitForTimeout(1500);
  });

  // ============ ADMIN CONSOLE (one segment per tab, walked slowly) ============
  // NOTE: hard page.goto to /admin 404s in older builds (SPA fallback added in
  // this release); navigate via client-side links to be safe either way.
  await step("admin_users", async () => {
    await page.getByRole("link", { name: "← Dashboard" }).first().click().catch(() => {});
    await page.waitForURL(`${APP}/`, { timeout: 10000 }).catch(() => {});
    await page.getByRole("link", { name: "Admin", exact: true }).click();
    await page.getByRole("heading", { name: "Admin Settings" }).waitFor({ timeout: 15000 });
    await page.getByRole("tab", { name: "Users" }).click();
    await page.waitForTimeout(800);
  });

  const adminTab = (name, label) =>
    step(name, async () => {
      await page.getByRole("tab", { name: label }).click();
      await page.waitForTimeout(800);
    });

  await adminTab("admin_llm", "LLM Provider");
  await adminTab("admin_retention", "Retention");
  await adminTab("admin_signal", "Signal");
  await adminTab("admin_components", "Components"); // the ML-pack tab
  await adminTab("admin_environment", "Environment");

  // ============ BRANDING (with a visible branded example) ============
  await step("branding", async () => {
    // Make sure the wizard flag is on (Environment tab is active from the prev step).
    const flag = page.getByLabel("Institution branding wizard");
    if ((await flag.count()) && !(await flag.isChecked().catch(() => false))) {
      await flag.check().catch(() => {});
      await page.getByRole("button", { name: "Save" }).first().click().catch(() => {});
      await page.waitForTimeout(1000);
    }
    // Show the brand wizard. The app is already themed to the injected demo brand
    // kit, so the active-brand example is visible throughout; here we show where
    // it's configured. (Live extraction is disabled — the bundled Playwright
    // driver can't launch in the frozen app; it now fails gracefully.)
    await page.getByRole("link", { name: "Branding setup" }).click();
    await page.locator("#brand-url").waitFor({ timeout: 10000 });
    await page.locator("#brand-url").fill("https://www.lakeside-health.example.edu");
    await page.waitForTimeout(2000);
  });

  // ============ DOCS ============
  await step("docs", async () => {
    // Get back to the dashboard via a client-side link, then open Docs.
    await page.getByRole("link", { name: /Back to dashboard|← Dashboard/ }).first().click().catch(async () => {
      await page.goto(`${APP}/`, { waitUntil: "networkidle" });
    });
    await page.waitForURL(`${APP}/`, { timeout: 10000 }).catch(() => {});
    await page.getByRole("link", { name: "Docs", exact: true }).click();
    await page.getByRole("heading", { name: "Documentation" }).waitFor({ timeout: 15000 });
    await page.waitForTimeout(1500);
  });

  // ============ OUTRO TITLE CARD ============
  await titleCard(
    "outro",
    "Six stages · pinned regulation · full audit trail",
    "IRB Explorer",
    "A human analyst confirms every determination"
  );

  log(`\n✓ full flow complete in ${((Date.now() - t0) / 1000 / 60).toFixed(1)} min`);
} catch (e) {
  log(`\n✗ flow aborted: ${e.message}`);
} finally {
  writeFileSync(join(OUT, "steps.json"), JSON.stringify(steps, null, 2));
  const okN = steps.filter((s) => s.ok).length;
  log(`steps: ${okN}/${steps.length} ok`);
  if (RECORD) {
    await page.waitForTimeout(500);
    const vp = await page.video()?.path().catch(() => null);
    await context.close();
    if (vp) { const dst = join(OUT, "flow.webm"); renameSync(vp, dst); log(`video: ${dst}`); }
    try { rmSync(VIDDIR, { recursive: true, force: true }); } catch {}
  } else {
    await context.close();
  }
  await browser.close();
}
