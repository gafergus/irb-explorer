// Slide renderers for the non-browser segments of the demo video.
// Each function returns a full self-contained HTML document sized for a
// 1280x800 capture. Styling is inlined so the slides render identically
// whether loaded via page.setContent() or a file:// URL.

const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");

const BASE_CSS = `
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 1280px; height: 800px; overflow: hidden; }
  body {
    font-family: -apple-system, "SF Pro Text", "Segoe UI", system-ui, sans-serif;
    background: #0d1117;
    color: #e6edf3;
    display: flex;
    flex-direction: column;
  }
  .topbar {
    height: 56px; flex: 0 0 56px;
    display: flex; align-items: center; gap: 12px;
    padding: 0 28px;
    background: #131a23;
    border-bottom: 1px solid #21262d;
    font-size: 15px; color: #8b949e;
  }
  .topbar .dot { width: 12px; height: 12px; border-radius: 50%; }
  .topbar .crumb { color: #c9d1d9; font-weight: 600; }
  .topbar .spacer { flex: 1; }
  .topbar .badge {
    font-size: 12px; padding: 3px 10px; border-radius: 999px;
    background: #1f6feb22; color: #58a6ff; border: 1px solid #1f6feb55;
  }
  .stage { flex: 1; min-height: 0; display: flex; }
`;

function doc(body, extraCss = "") {
  return `<!doctype html><html><head><meta charset="utf-8">
<style>${BASE_CSS}${extraCss}</style></head><body>${body}</body></html>`;
}

function topbar(crumb, badge) {
  return `<div class="topbar">
    <span class="dot" style="background:#ff5f56"></span>
    <span class="dot" style="background:#ffbd2e"></span>
    <span class="dot" style="background:#27c93f"></span>
    <span class="crumb">${esc(crumb)}</span>
    <span class="spacer"></span>
    ${badge ? `<span class="badge">${esc(badge)}</span>` : ""}
  </div>`;
}

// --- Title / closing slide -------------------------------------------------

export function renderTitleSlide({ kicker, title, subtitle, bullets = [] }) {
  const css = `
    .title-stage {
      flex-direction: column; align-items: flex-start; justify-content: center;
      padding: 0 96px; gap: 18px;
      background:
        radial-gradient(1200px 500px at 15% -10%, #1f6feb22, transparent),
        #0d1117;
    }
    .kicker { color: #58a6ff; font-size: 18px; letter-spacing: .14em; text-transform: uppercase; font-weight: 700; }
    .big { font-size: 56px; font-weight: 800; line-height: 1.08; letter-spacing: -.02em; max-width: 980px; }
    .sub { font-size: 22px; color: #9aa7b4; max-width: 900px; line-height: 1.5; }
    .bullets { margin-top: 12px; display: flex; flex-direction: column; gap: 12px; }
    .bullets div { font-size: 21px; color: #c9d1d9; display: flex; gap: 14px; align-items: baseline; }
    .bullets b { color: #58a6ff; font-weight: 800; }
  `;
  const body = `<div class="stage title-stage">
    ${kicker ? `<div class="kicker">${esc(kicker)}</div>` : ""}
    <div class="big">${esc(title)}</div>
    ${subtitle ? `<div class="sub">${esc(subtitle)}</div>` : ""}
    ${
      bullets.length
        ? `<div class="bullets">${bullets
            .map(
              (b, i) =>
                `<div><b>${String(i + 1).padStart(2, "0")}</b><span>${esc(b)}</span></div>`,
            )
            .join("")}</div>`
        : ""
    }
  </div>`;
  return doc(body, css);
}

// --- Image slide (workflow diagram) ----------------------------------------

export function renderImageSlide({ crumb, title, imageDataUri, caption }) {
  const css = `
    .img-stage { flex-direction: column; align-items: center; justify-content: center; gap: 22px; padding: 28px 48px; }
    .img-title { font-size: 26px; font-weight: 700; color: #e6edf3; }
    .img-wrap { background: #fff; border-radius: 12px; padding: 18px; box-shadow: 0 18px 60px #0008; max-height: 560px; }
    .img-wrap img { max-width: 1080px; max-height: 520px; display: block; }
    .caption { font-size: 18px; color: #9aa7b4; }
  `;
  const body =
    topbar(crumb || "IRB Explorer", "demo") +
    `<div class="stage img-stage">
      ${title ? `<div class="img-title">${esc(title)}</div>` : ""}
      <div class="img-wrap"><img src="${imageDataUri}"></div>
      ${caption ? `<div class="caption">${esc(caption)}</div>` : ""}
    </div>`;
  return doc(body, css);
}

// --- Editor slide (source / yaml / markdown) -------------------------------

function colorLine(line, lang) {
  const e = esc(line);
  if (lang === "py") {
    if (/^\s*#/.test(line)) return `<span class="c-com">${e}</span>`;
    if (/^\s*(""")/.test(line) || /"""\s*$/.test(line))
      return `<span class="c-str">${e}</span>`;
    return e
      .replace(/\b(from|import|def|class|return|None|True|False)\b/g, '<span class="c-kw">$1</span>')
      .replace(/([A-Z_][A-Z0-9_]{2,})/g, '<span class="c-const">$1</span>');
  }
  if (lang === "yaml") {
    if (/^\s*#/.test(line)) return `<span class="c-com">${e}</span>`;
    return e.replace(/^(\s*)([\w().\-]+)(:)/, '$1<span class="c-key">$2</span>$3');
  }
  if (lang === "md") {
    if (/^\s*#/.test(line)) return `<span class="c-key">${e}</span>`;
    if (/^---\s*$/.test(line)) return `<span class="c-com">${e}</span>`;
    return e.replace(/(\{\{[^}]+\}\}|§\s*[\d.]+|45 CFR [\d.()l]+)/g, '<span class="c-const">$1</span>');
  }
  return e;
}

export function renderEditorSlide({ filename, code, lang = "txt", note }) {
  const css = `
    .editor { flex-direction: column; }
    .tabbar { height: 38px; flex: 0 0 38px; display: flex; align-items: stretch; background:#0d1117; border-bottom:1px solid #21262d; }
    .tab { display:flex; align-items:center; gap:8px; padding:0 18px; font-size:13px; color:#c9d1d9; background:#161b22; border-right:1px solid #21262d; }
    .tab .fdot { width:8px; height:8px; border-radius:50%; background:#58a6ff; }
    .code { flex:1; overflow:hidden; display:flex; font: 15px/1.55 "SF Mono","JetBrains Mono",Menlo,monospace; padding: 14px 0; }
    .gutter { color:#484f58; text-align:right; padding: 0 14px 0 22px; user-select:none; white-space:pre; }
    .lines { white-space:pre; color:#c9d1d9; padding-right: 28px; }
    .c-com { color:#7d8590; font-style: italic; }
    .c-str { color:#a5d6ff; }
    .c-kw  { color:#ff7b72; }
    .c-key { color:#7ee787; }
    .c-const { color:#ffa657; }
    .note { flex:0 0 auto; padding:10px 24px; font-size:14px; color:#8b949e; background:#0b0f14; border-top:1px solid #21262d; }
  `;
  const rows = code.replace(/\s+$/g, "").split("\n");
  const gutter = rows.map((_, i) => i + 1).join("\n");
  const lines = rows.map((l) => colorLine(l, lang)).join("\n");
  const body =
    topbar("EDITOR", "source") +
    `<div class="stage editor">
      <div class="tabbar"><div class="tab"><span class="fdot"></span>${esc(filename)}</div></div>
      <div class="code"><div class="gutter">${gutter}</div><div class="lines">${lines}</div></div>
      ${note ? `<div class="note">${esc(note)}</div>` : ""}
    </div>`;
  return doc(body, css);
}

// --- Terminal slide --------------------------------------------------------

// blocks: [{ cmd: "make ...", out: "...." }, ...]
export function renderTerminalSlide({ crumb = "TERMINAL", title, blocks }) {
  const css = `
    .term { flex-direction: column; background:#06080b; }
    .term-head { padding: 12px 26px; font-size:14px; color:#8b949e; border-bottom:1px solid #161b22; }
    .term-body { flex:1; overflow:hidden; padding: 18px 26px; font: 15px/1.6 "SF Mono","JetBrains Mono",Menlo,monospace; }
    .prompt { color:#7ee787; }
    .path { color:#58a6ff; }
    .cmd { color:#e6edf3; }
    .out { color:#adbac7; white-space:pre-wrap; margin: 4px 0 20px; }
    .ok { color:#7ee787; font-weight:600; }
    .blk { margin-bottom: 8px; }
  `;
  const body =
    topbar(crumb, "live") +
    `<div class="stage term">
      ${title ? `<div class="term-head">${esc(title)}</div>` : ""}
      <div class="term-body">
        ${blocks
          .map((b) => {
            const out = esc(b.out).replace(
              /^(OK[^\n]*)/m,
              '<span class="ok">$1</span>',
            );
            return `<div class="blk">
              <div><span class="prompt">➜</span> <span class="path">irb_explorer</span> <span class="cmd">${esc(b.cmd)}</span></div>
              <div class="out">${out}</div>
            </div>`;
          })
          .join("")}
      </div>
    </div>`;
  return doc(body, css);
}
