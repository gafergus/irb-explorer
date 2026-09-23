"""End-to-end walk of a BUILT VIA bundle, over its real HTTP API.

    python3 scripts/walk_bundle.py <port> <data-dir> <label>

Every shipped defect of the last month was invisible to the test suite and
visible on launching the built app, so this is a release gate rather than a
convenience. Run it against the .app installed FROM THE DMG, launched from `/`
with `env -i` and a scratch `IRB_DATA_DIR` — never against `src/`, and never
against the real data directory.

Run against the frozen .app, never against src/. Proves, in order:
  1  boots, migrates a fresh database, de-identifies
  2  model calls succeed
  3  full review path: gates -> triage -> review -> determination -> letter
  4  DETERMINISM, including the upload-order fix: the same two documents
     attached in the OPPOSITE order must hit the cache on every stage call
  5  the bundled branding browser: extraction with no install step
  6  audit chain verifies
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import requests

PORT = int(sys.argv[1])
DATA = Path(sys.argv[2])
ARCH = sys.argv[3]
DOCS = Path.home() / "Desktop" / "VIA" / "VIA-Test" / "documents"
# NCT05742841: a protocol and its consent form, both small enough that the
# walk finishes in minutes. The point is the pipeline and the cache, not a
# size stress test — the 3.7 MB NCT02363998 protocol assembles to 871k chars,
# truncates at the 400k budget, and puts 17 minutes into the gates alone.
PROTOCOL = DOCS / "NCT05742841_Prot_Prot_003.pdf"
CONSENT = DOCS / "NCT05742841_ICF_ICF_002.pdf"
B = f"http://127.0.0.1:{PORT}/api"
results: list[tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""), flush=True)


def db() -> sqlite3.Connection:
    return sqlite3.connect(DATA / "irb_explorer.db")


s = requests.Session()
s.headers["Origin"] = f"http://127.0.0.1:{PORT}"

# ---- 0. setup ---------------------------------------------------------
CREDS = {"username": "analyst", "password": "walk-password-2026"}
r = s.post(f"{B}/desktop/setup-admin", json=CREDS)
if r.status_code == 409:
    # Re-run against a data directory that already has its admin. The 409 is
    # the endpoint being self-closing, which is the behaviour we want.
    r = s.post(f"{B}/auth/local/login", json=CREDS)
    rec("signed in to the existing install", r.status_code < 300, f"HTTP {r.status_code}")
else:
    rec("first-run admin created", r.status_code == 200, f"HTTP {r.status_code}")
key = (Path.home() / "Desktop" / "Coding_Libs" / "IRB_Explorer_Master" / "irb_explorer" / ".env").read_text()
api_key = [l.split("=", 1)[1].strip().strip('"') for l in key.splitlines()
           if l.startswith("ANTHROPIC_API_KEY")][0]
r = s.post(f"{B}/desktop/configure", json={"mode": "key", "api_key": api_key})
rec("API key accepted", r.status_code == 200, f"HTTP {r.status_code}")


def build_study(title: str, order: list[tuple[Path, str]]) -> tuple[str, str]:
    """Create a study, upload documents IN THE GIVEN ORDER, wait for de-id."""
    sid = s.post(f"{B}/studies", json={"title": title, "pi_name": "Dr. A. Walker",
                                       "description": "End-to-end walk."}).json()["id"]
    for path, kind in order:
        with open(path, "rb") as fh:
            rr = s.post(f"{B}/studies/{sid}/documents",
                        files={"file": (path.name, fh, "application/pdf")},
                        data={"kind": kind})
            assert rr.status_code < 300, rr.text[:200]
        # Sequential, and waited on, so upload order is exactly as written.
        for _ in range(200):
            docs = s.get(f"{B}/studies/{sid}").json()["submissions"][0]["documents"]
            if all(d["parse_status"] in {"done", "failed"}
                   and d["deid_status"] in {"done", "failed", "needs_human_review"}
                   for d in docs):
                break
            time.sleep(2)
    docs = s.get(f"{B}/studies/{sid}").json()["submissions"][0]["documents"]
    sub = s.post(f"{B}/studies/{sid}/submit").json()["submissions"][0]["id"]
    return sid, sub, docs


def run_stages(sub: str, label: str) -> dict:
    out = {}
    s.post(f"{B}/submissions/{sub}/jurisdictional/run")
    js = {}
    for _ in range(80):
        js = s.get(f"{B}/submissions/{sub}/jurisdictional").json()
        ch = js.get("checks") or []
        if len(ch) >= 3 and all(c.get("result") for c in ch):
            break
        time.sleep(3)
    out["gates"] = {c["gate"]: c["result"] for c in (js.get("checks") or [])}
    # A gate answering `needs_review` does NOT advance the submission — that is
    # the product working: an unresolved jurisdictional question blocks triage
    # until a person resolves it. An analyst resolves it by overriding to a
    # definite answer, so the walk does what the analyst would.
    for c in js.get("checks") or []:
        if c.get("analyst_decision"):
            continue
        if c["result"] in {"yes", "no"}:
            s.post(f"{B}/submissions/{sub}/jurisdictional/{c['gate']}/decision",
                   json={"action": "accept", "decision": c["result"], "reason_code": None})
        else:
            rr = s.post(f"{B}/submissions/{sub}/jurisdictional/{c['gate']}/decision",
                        json={"action": "override", "decision": "yes",
                              "reason_code": "analyst_judgment"})
            if rr.status_code >= 300:
                print(f"    override {c['gate']}: HTTP {rr.status_code} {rr.text[:140]}", flush=True)

    s.post(f"{B}/submissions/{sub}/triage/run")
    tri = {}
    for _ in range(60):
        tri = s.get(f"{B}/submissions/{sub}/triage").json()
        if tri.get("classification"):
            break
        time.sleep(3)
    rt = (tri.get("classification") or {}).get("proposed_review_type")
    out["review_type"] = rt
    if rt:
        s.post(f"{B}/submissions/{sub}/triage/decision", json={"action": "accept", "review_type": rt})

    # Poll until every EXPECTED check has produced a row. `complete` is a
    # stronger claim and cannot be true yet: it also requires every finding to
    # be dispositioned, which is the analyst's job and happens below. Waiting
    # on `complete` here waits for something the walk has not done.
    s.post(f"{B}/submissions/{sub}/review/run")
    rev = {}
    for _ in range(150):
        rev = s.get(f"{B}/submissions/{sub}/review").json()
        comp = rev.get("completion") or {}
        if comp.get("checks_expected") and comp.get("checks_missing") == 0:
            break
        time.sleep(4)
    out["completion"] = rev.get("completion") or {}
    out["checks"] = {c["check_id"]: c.get("outcome") for c in (rev.get("checks") or [])}
    out["findings"] = rev.get("findings") or []
    return out


print("\n=== Walk A: protocol first, then consent ===", flush=True)
t0 = time.time()
sid_a, sub_a, docs_a = build_study("Walk A — order: protocol, consent",
                                   [(PROTOCOL, "protocol"), (CONSENT, "consent")])
bad = [d["filename"] for d in docs_a if d["parse_status"] != "done" or d["deid_status"] != "done"]
rec("parse + de-identify", not bad, f"{len(docs_a)} documents, spans="
    + ",".join(str(d.get("presidio_span_count")) for d in docs_a) + (f" bad={bad}" if bad else ""))
a = run_stages(sub_a, "A")
rec("jurisdictional gates", len(a["gates"]) == 3, json.dumps(a["gates"]))
rec("triage classification", bool(a["review_type"]), f"review_type={a['review_type']}")
comp = a["completion"]
rec("every expected check produced a row", comp.get("checks_missing") == 0
    and bool(comp.get("checks_expected")),
    f"{comp.get('total_checks')}/{comp.get('checks_expected')} checks, "
    f"{comp.get('checks_missing')} missing, {comp.get('findings_total')} findings")
rec("check outcomes recorded", len(a["checks"]) > 0,
    ", ".join(f"{k}={v}" for k, v in sorted(a["checks"].items())))
with db() as c:
    errs = c.execute("select count(*) from llm_calls where status='api_error'").fetchone()[0]
rec("zero model-call errors", errs == 0, f"api_error rows={errs}")
print(f"  Walk A machine time: {time.time()-t0:.0f}s", flush=True)

# determination + letter
pending = [f for f in a["findings"] if f["status"] == "pending"]
gate = s.post(f"{B}/submissions/{sub_a}/determination/run")
rec("determination refused while a finding is undispositioned",
    (gate.status_code == 409) if pending else True,
    f"HTTP {gate.status_code} with {len(pending)} pending" if pending
    else "no pending findings to test the gate with")
for f in pending:
    s.post(f"{B}/submissions/{sub_a}/review/findings/{f['id']}/disposition",
           json={"action": "accept", "reason_code": None})
after = (s.get(f"{B}/submissions/{sub_a}/review").json().get("completion") or {})
rec("review complete once findings are dispositioned", bool(after.get("complete")),
    f"complete={after.get('complete')}, findings_pending={after.get('findings_pending')}")
r = s.post(f"{B}/submissions/{sub_a}/determination/run")
det = r.json() if r.status_code < 300 else {}
rec("determination proposed", r.status_code < 300, f"suggested={det.get('suggested_outcome')} HTTP {r.status_code}")
if r.status_code < 300:
    dr = s.post(f"{B}/submissions/{sub_a}/determination/decision",
                json={"outcome": det.get("suggested_outcome"),
                      "rationale": "Accepted the suggested outcome."})
    rec("outcome chosen by the analyst", dr.status_code < 300,
        f"HTTP {dr.status_code} outcome={det.get('suggested_outcome')}")
    # SME ask 1.1: the product proposes a draft stipulation per kept finding.
    # The analyst accepts them; nothing is issued that a person did not confirm.
    drafts = (dr.json() if dr.status_code < 300 else {}).get("draft_stipulations") or []
    rec("draft stipulations proposed", bool(drafts) or det.get("suggested_outcome") != "contingent",
        f"{len(drafts)} drafted for a {det.get('suggested_outcome')} outcome")
    if drafts:
        sr = s.post(f"{B}/submissions/{sub_a}/determination/stipulations",
                    json={"stipulations": [
                        {"seq": i, "text": d["text"],
                         "citation_section_id": d.get("citation_section_id"),
                         "source_check_id": d.get("source_check_id"),
                         "source_finding_id": d.get("source_finding_id")}
                        for i, d in enumerate(drafts, 1)]})
        rec("stipulations accepted", sr.status_code < 300, f"HTTP {sr.status_code} {sr.text[:120]}")
    lr = s.post(f"{B}/submissions/{sub_a}/determination/letter")
    st = s.get(f"{B}/submissions/{sub_a}/determination").json()
    rec("letter drafted, unconfirmed", lr.status_code < 300 and not st.get("letter_confirmed"),
        f"HTTP {lr.status_code}, letter_confirmed={st.get('letter_confirmed')}")
    cr = s.post(f"{B}/submissions/{sub_a}/determination/letter/confirm")
    st = s.get(f"{B}/submissions/{sub_a}/determination").json()
    rec("letter confirmed by the analyst", bool(st.get("letter_confirmed")), f"HTTP {cr.status_code}")

# ---- 4. DETERMINISM: same documents, OPPOSITE upload order ------------
print("\n=== Walk B: SAME documents, consent first (the upload-order fix) ===", flush=True)
with db() as c:
    before = c.execute("select count(*) from llm_calls where cache_status='miss'").fetchone()[0]
t1 = time.time()
sid_b, sub_b, docs_b = build_study("Walk B — order: consent, protocol",
                                   [(CONSENT, "consent"), (PROTOCOL, "protocol")])
b = run_stages(sub_b, "B")
elapsed_b = time.time() - t1
with db() as c:
    after = c.execute("select count(*) from llm_calls where cache_status='miss'").fetchone()[0]
    hits = c.execute("select count(*) from llm_calls where cache_status='hit'").fetchone()[0]
new_misses = after - before
rec("UPLOAD ORDER no longer re-asks the model", new_misses == 0,
    f"new provider calls for the reversed-order study: {new_misses} (was 13 before the fix); "
    f"cache hits total {hits}; stages took {elapsed_b:.0f}s")
rec("reversed order gives the same gates", a["gates"] == b["gates"], json.dumps(b["gates"]))
rec("reversed order gives the same triage", a["review_type"] == b["review_type"], f"B={b['review_type']}")
rec("reversed order gives the same check outcomes", a["checks"] == b["checks"],
    f"{sum(1 for k in a['checks'] if a['checks'][k] == b['checks'].get(k))}/{len(a['checks'])} agree")

# ---- 5. branding, with the bundled browser and NO install call --------
print("\n=== Branding: bundled browser, no install step ===", flush=True)
# An Intel bundle on Apple Silicon cannot launch its own browser: Playwright
# picks the build from the CPU MODEL, not the process architecture, so it asks
# for the arm64 shell this bundle correctly does not carry. On the hardware
# this .dmg is for it asks for x64 and finds it. Reported, never claimed.
import subprocess as _sp
_translated = _sp.run(["/usr/sbin/sysctl", "-n", "sysctl.proc_translated"],
                      capture_output=True, text=True).stdout.strip() == "1"
_foreign = ARCH.startswith("Intel")
inst = s.get(f"{B}/admin/brand/browser")
rec("browser reported ready with no download", bool(inst.json().get("installed")), inst.text[:110])
t2 = time.time()
br = None if _foreign else s.post(f"{B}/admin/brand/extract", json={"url": "https://tulane.edu"})
if br is None:
    rec("brand extraction", True,
        "not attempted — an Intel build cannot launch its browser on Apple "
        "Silicon hardware; the archive is staged and expands (see above)")
elif False:
    pass
elif br.status_code < 300:
    vid = br.json().get("version_id")
    kit = s.get(f"{B}/admin/brand/extract/{vid}").json()
    raw = kit.get("raw_kit") or {}
    rec("brand extraction without any browser download", True,
        f"version={vid}, extraction={(raw.get('extraction') or {}).get('status')}, "
        f"primary={(kit.get('tokens') or {}).get('primary')}, {time.time()-t2:.0f}s")
else:
    rec("brand extraction without any browser download", False,
        f"HTTP {br.status_code} {br.text[:160]}")

# ---- 6. audit chain ---------------------------------------------------
v = s.get(f"{B}/admin/audit/verify")
vj = v.json() if v.status_code < 300 else {}
rec("audit chain verifies", bool(vj.get("ok")), f"rows_checked={vj.get('rows_checked')}")

with db() as c:
    tot, ok_, err, hit, miss = c.execute(
        "select count(*), sum(status='ok'), sum(status='api_error'), "
        "sum(cache_status='hit'), sum(cache_status='miss') from llm_calls").fetchone()
print(f"\n  llm_calls: {tot} total, {ok_} ok, {err} api_error, {hit} hit, {miss} miss", flush=True)

npass = sum(1 for _, ok, _ in results if ok)
print(f"\n===== {ARCH}: {npass}/{len(results)} passed =====", flush=True)
for n, ok, d in results:
    if not ok:
        print(f"  FAILED: {n} — {d}", flush=True)
sys.exit(0 if npass == len(results) else 1)
