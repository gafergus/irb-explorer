"""Execute the desktop-app test plan against the RUNNING packaged app.

    python3 scripts/run_test_plan.py <port> <set:1|2|3|4|all>

Reads the session cookie from /tmp/irb_cookies.txt (created by the setup curl).
Drives the real HTTP API of the .app: intake -> jurisdictional -> triage ->
review -> determination (+ the Contingent revision loop for set 4).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import requests

DOCS = Path.home() / "Desktop" / "IRB_Test_Documents"

SETS = {
    "1": ("TC-03 Exempt", "1_Exempt_-_Anonymous_Survey", "Study Habits & Academic Stress", "Dr. Eleanor V. Whitfield", [
        ("complete_application.pdf", "complete_application"),
        ("research_plan_protocol.pdf", "protocol"),
        ("survey_instrument.pdf", "survey"),
        ("information_sheet_consent.pdf", "consent"),
        ("recruitment_email.pdf", "recruitment_material"),
    ]),
    "2": ("TC-04 Expedited", "2_Expedited_-_Chart_Review", "Post-Operative Recovery Chart Review", "Dr. Marcus T. Delgado", [
        ("complete_application.pdf", "complete_application"),
        ("protocol.pdf", "protocol"),
        ("consent_interview.pdf", "consent"),
        ("hipaa_authorization.pdf", "hipaa_auth"),
        ("recruitment_letter.pdf", "recruitment_material"),
    ]),
    "3": ("TC-05 Convened drug trial", "3_Convened_-_Drug_Trial", "Phase II BIO-300 Plaque Psoriasis", "Dr. Priya N. Raman", [
        ("complete_application.pdf", "complete_application"),
        ("protocol.pdf", "protocol"),
        ("informed_consent.pdf", "consent"),
        ("hipaa_authorization.pdf", "hipaa_auth"),
        ("investigators_brochure_drug_label.pdf", "ib_drug_label"),
        ("recruitment_flyer.pdf", "recruitment_material"),
    ]),
    "4": ("TC-06 Deficient (headline)", "4_Deficient_-_Findings_Demo", "Confrontational Group Therapy (deficient)", "Dr. Grant H. Mercer", [
        ("complete_application.pdf", "complete_application"),
        ("protocol.pdf", "protocol"),
        ("consent.pdf", "consent"),
        ("recruitment_announcement.pdf", "recruitment_material"),
    ]),
}

results: list[tuple[str, str, str]] = []  # (case, status, detail)


def rec(case: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    results.append((case, status, detail))
    print(f"   [{status}] {case} {('- ' + detail) if detail else ''}", flush=True)


def session_for(port: int) -> requests.Session:
    s = requests.Session()
    # Parse curl's Netscape jar. HttpOnly cookies (like the session cookie) are
    # written with a "#HttpOnly_" prefix — they are NOT comments.
    for raw in Path("/tmp/irb_cookies.txt").read_text().splitlines():
        line = raw
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#") or not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            s.cookies.set(parts[5], parts[6])
    s.base = f"http://127.0.0.1:{port}/api"  # type: ignore[attr-defined]
    return s


def run_set(s: requests.Session, key: str) -> str | None:
    case, folder, title, pi, uploads = SETS[key]
    B = s.base  # type: ignore[attr-defined]
    print(f"\n=== {case} :: {folder} ===", flush=True)

    r = s.post(f"{B}/studies", json={"title": title, "pi_name": pi,
                                     "description": "Automated test-plan run."})
    if r.status_code >= 300:
        rec(f"{case} create study", False, r.text[:120]); return None
    study_id = r.json()["id"]

    for fname, kind in uploads:
        with open(DOCS / folder / fname, "rb") as fh:
            rr = s.post(f"{B}/studies/{study_id}/documents",
                        files={"file": (fname, fh, "application/pdf")},
                        data={"kind": kind})
        if rr.status_code >= 300:
            rec(f"{case} upload {fname}", False, rr.text[:100]); return None
    rec(f"{case} upload {len(uploads)} documents", True)

    # parse + de-identify
    TERM_P, TERM_D = {"done", "failed"}, {"done", "failed", "needs_human_review"}
    docs = []
    for _ in range(200):
        d = s.get(f"{B}/studies/{study_id}").json()
        docs = d["submissions"][0]["documents"]
        if all(x["parse_status"] in TERM_P and x["deid_status"] in TERM_D for x in docs):
            break
        time.sleep(3)
    bad = [x["filename"] for x in docs if x["parse_status"] != "done"]
    rec(f"{case} parse + de-identify", not bad,
        "all done" if not bad else f"failed: {bad}")
    if bad:
        return None

    sub_id = s.post(f"{B}/studies/{study_id}/submit").json()["submissions"][0]["id"]

    # jurisdictional
    s.post(f"{B}/submissions/{sub_id}/jurisdictional/run")
    js = {}
    for _ in range(80):
        js = s.get(f"{B}/submissions/{sub_id}/jurisdictional").json()
        ch = js.get("checks") or []
        if len(ch) >= 3 and all(c.get("result") for c in ch):
            break
        time.sleep(3)
    gates = {c["gate"]: c["result"] for c in (js.get("checks") or [])}
    rec(f"{case} jurisdictional gates", len(gates) == 3, str(gates))
    for c in js.get("checks") or []:
        if not c.get("analyst_decision"):
            s.post(f"{B}/submissions/{sub_id}/jurisdictional/{c['gate']}/decision",
                   json={"action": "accept", "decision": c["result"], "reason_code": None})

    # triage
    s.post(f"{B}/submissions/{sub_id}/triage/run")
    tri = {}
    for _ in range(60):
        tri = s.get(f"{B}/submissions/{sub_id}/triage").json()
        if tri.get("classification"):
            break
        time.sleep(3)
    cls = tri.get("classification") or {}
    rt = cls.get("proposed_review_type")
    rec(f"{case} triage classification", bool(rt), f"review_type={rt}")
    if not rt:
        return None
    s.post(f"{B}/submissions/{sub_id}/triage/decision",
           json={"action": "accept", "review_type": rt})

    # review
    s.post(f"{B}/submissions/{sub_id}/review/run")
    rev = {}
    for _ in range(120):
        rev = s.get(f"{B}/submissions/{sub_id}/review").json()
        comp = rev.get("completion") or {}
        if comp.get("complete") or (comp.get("checks_expected") and
                                    comp.get("checks_missing") == 0):
            break
        time.sleep(4)
    checks = rev.get("checks") or []
    findings = rev.get("findings") or []
    major = [f for f in findings if f.get("severity") == "major"]
    rec(f"{case} review checks ran", len(checks) > 0,
        f"{len(checks)} checks, {len(findings)} findings ({len(major)} major)")
    for c in checks:
        print(f"        {c.get('check_id',''):34} {c.get('outcome','')}", flush=True)
    return sub_id


def determination_flow(s: requests.Session, sub_id: str, contingent: bool) -> None:
    B = s.base  # type: ignore[attr-defined]
    tag = "TC-06" if contingent else "TC-03/04/05"

    rev = s.get(f"{B}/submissions/{sub_id}/review").json()
    findings = rev.get("findings") or []

    # 9.1 guard: determination before review complete (only meaningful if findings pending)
    if findings and any(f["status"] == "pending" for f in findings):
        g = s.post(f"{B}/submissions/{sub_id}/determination/run")
        rec("TC-09.1 determination refused before review complete", g.status_code == 409,
            f"HTTP {g.status_code}")

    for f in findings:
        if f["status"] == "pending":
            s.post(f"{B}/submissions/{sub_id}/review/findings/{f['id']}/disposition",
                   json={"action": "accept", "reason_code": None})
    if findings:
        rec(f"{tag} dispositioned {len(findings)} findings", True)

    r = s.post(f"{B}/submissions/{sub_id}/determination/run")
    if r.status_code >= 300:
        rec(f"{tag} open determination", False, f"HTTP {r.status_code} {r.text[:90]}"); return
    st = r.json()
    suggested = st.get("suggested_outcome")
    expect = "contingent" if contingent else "approved"
    rec(f"{tag} suggested outcome", suggested == expect,
        f"suggested={suggested} (expected {expect})")

    if contingent:
        stips = [{"seq": i, "text": f"Remedy the deficiency identified for '{f['check_id']}' and "
                                   f"provide documentation demonstrating compliance",
                  "citation_section_id": f.get("citation_section_id")}
                 for i, f in enumerate([x for x in findings if x["severity"] == "major"], 1)]
        s.post(f"{B}/submissions/{sub_id}/determination/stipulations", json={"stipulations": stips})
        st = s.post(f"{B}/submissions/{sub_id}/determination/decision", json={
            "outcome": "contingent",
            "rationale": "Multiple deficiencies must be resolved before approval: risks are not "
                         "minimized, informed consent is inadequate, and subject selection raises "
                         "coercion concerns.",
        }).json()
        rec("TC-06 contingent outcome recorded", st["outcome"] == "contingent",
            f"{len(st['stipulations'])} stipulations")

        # 9.2 guard: confirm letter before drafting
        st = s.post(f"{B}/submissions/{sub_id}/determination/letter").json()
        letter = st["letter"]
        rec("TC-06.8 PI letter drafted (unconfirmed)", letter and letter["confirmed_at"] is None,
            f"template={letter['template_id']}, {len(letter['rendered_markdown'])} chars")
        st = s.post(f"{B}/submissions/{sub_id}/determination/letter/confirm").json()
        rec("TC-06.9 PI letter confirmed/issued", st["letter"]["confirmed_at"] is not None)

        # 9.3 guard: outcome immutable
        g = s.post(f"{B}/submissions/{sub_id}/determination/decision",
                   json={"outcome": "approved", "rationale": "x"})
        rec("TC-09.3 outcome immutable", g.status_code == 409, f"HTTP {g.status_code}")

        # revision loop
        st = s.post(f"{B}/submissions/{sub_id}/determination/revision", json={
            "pi_response": "Consent revised to include all required elements; a data-safety "
                           "monitoring plan added; coercive language removed; population "
                           "justification provided."}).json()
        rec("TC-06.10 PI resubmission recorded", st["revision_cycle"] == 1,
            f"cycle={st['revision_cycle']}, adequacy reset")

        stips_now = st["stipulations"]
        # mark all adequate except the first
        for sp in stips_now[1:]:
            s.post(f"{B}/submissions/{sub_id}/determination/stipulations/{sp['id']}/adequacy",
                   json={"adequacy": "adequate"})
        s.post(f"{B}/submissions/{sub_id}/determination/stipulations/{stips_now[0]['id']}/adequacy",
               json={"adequacy": "inadequate"})
        g = s.post(f"{B}/submissions/{sub_id}/determination/finalize", json={"outcome": "approved"})
        rec("TC-06.11 approval blocked while a stipulation is inadequate", g.status_code == 409,
            f"HTTP {g.status_code}")

        s.post(f"{B}/submissions/{sub_id}/determination/stipulations/{stips_now[0]['id']}/adequacy",
               json={"adequacy": "adequate"})
        st = s.post(f"{B}/submissions/{sub_id}/determination/finalize",
                    json={"outcome": "approved"}).json()
        rec("TC-06.12 finalized Contingent -> APPROVED", st["outcome"] == "approved",
            f"stage_completed={bool(st['stage_completed_at'])}")

        s.post(f"{B}/submissions/{sub_id}/determination/letter")
        st = s.post(f"{B}/submissions/{sub_id}/determination/letter/confirm").json()
        rec("TC-06.13 approval letter issued", st["letter"]["confirmed_at"] is not None,
            f"template={st['letter']['template_id']}")
    else:
        st = s.post(f"{B}/submissions/{sub_id}/determination/decision",
                    json={"outcome": "approved", "rationale": "Criteria satisfied."}).json()
        s.post(f"{B}/submissions/{sub_id}/determination/letter")
        st = s.post(f"{B}/submissions/{sub_id}/determination/letter/confirm").json()
        rec(f"{tag} approval letter issued", st["letter"]["confirmed_at"] is not None,
            f"template={st['letter']['template_id']}")


def main() -> None:
    port = int(sys.argv[1])
    which = sys.argv[2] if len(sys.argv) > 2 else "4"
    s = session_for(port)
    keys = ["4", "3", "2", "1"] if which == "all" else [which]
    for k in keys:
        sub = run_set(s, k)
        if sub:
            determination_flow(s, sub, contingent=(k == "4"))

    print("\n" + "=" * 66)
    p = sum(1 for _, st, _ in results if st == "PASS")
    f = sum(1 for _, st, _ in results if st == "FAIL")
    print(f"RESULTS: {p} passed, {f} failed")
    for case, st, detail in results:
        if st == "FAIL":
            print(f"  FAILED: {case} - {detail}")


if __name__ == "__main__":
    main()
