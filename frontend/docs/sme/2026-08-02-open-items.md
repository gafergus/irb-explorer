# IRB Explorer — open SME items

**Date:** 2 August 2026
**From:** Glen Ferguson
**Re:** Stipulation language (received, thank you) + the remaining open questions

---

Thank you for the stipulation language guidance — that was exactly what we
needed, and the examples did more work than the description could have. I've
started encoding it.

Separately: thank you for catching the .111 risk criteria problem. You were
right, and it was worse than one issue — we found three. Section 0 below
describes what we found and fixed; the rest of the note is the consolidated
list of what's still open.

Nothing here needs to be answered in one sitting. Sections 0 and 1 touch work
in flight; section 2 is a set of yes/no confirmations that should take a few
minutes; sections 3 and 4 can wait.

---

## 0. The .111 risk criteria — what we found (please confirm)

Your note said the risk approval criteria were "left out or incorrect." We
audited § 46.111 against what we'd built and found three separate defects. All
three are now fixed; I'm describing each so you can confirm we fixed the right
things — and tell us if there's a fourth we missed.

**1. The risk/benefit criterion was materially incomplete.** This is the one I
think you meant, and it was a real error on our part.

Our check stated § 46.111(a)(2) as only its first sentence — "risks are
reasonable in relation to anticipated benefits…" — and dropped both limiting
clauses the regulation attaches to it: that the IRB considers **only risks and
benefits resulting from the research**, as distinguished from therapies a
subject would receive anyway; and that **long-range effects** of applying the
knowledge gained are outside the IRB's purview.

Both are now restored verbatim. The practical consequence of the omission is
worth naming: with those clauses missing, the system had no instruction to
exclude standard-of-care risk, so it would flag therapy risks a subject faces
regardless of participation as though they were research risks. That is
precisely the kind of false positive that wastes an analyst's time, and it
connects to the open ask in section 3 below.

**2. The "risks are minimized" check cited the wrong criterion.** It claimed
both (a)(1) and (a)(2), but (a)(2) is the risk/benefit criterion — it belongs
to the other check. It now cites (a)(1) only, stated with both of its prongs.

**3. § 46.111(a)(8) — limited IRB review — appeared nowhere in the system.**
Our exempt-eligibility check said it covered "any required limited IRB review
elements" but cited only § 46.104. (a)(8) is the one place in .111 where the
criteria set is *substituted* rather than added to — for § 46.104(d)(7) broad
consent the IRB doesn't make the (a)(1)–(7) determinations at all, and makes
three specific ones instead. It's now cited and stated.

**What I'd like from you:**

- **Q0a.** Confirm these are the right corrections — particularly #1.
- **Q0b.** Was there a **fourth** problem we didn't find? Your note was brief
  and I'd rather ask than assume we've closed it.
- **Q0c.** On #3 — should limited IRB review be its own separate check rather
  than a clause inside exempt eligibility? It's the only criteria set in .111
  that gets substituted wholesale, so it may warrant standing on its own. That's
  a build decision we haven't made and would follow your view on.

---

## 0b. The blood pressure cuff — also fixed, also needs confirming

You flagged that a test protocol had a blood pressure cuff treated as a
device. You're right, and the cause is the same shape as the risk problem:
we had inclusion rules and no exclusions.

The drug/device policy you gave us in June covered four cases —
combination products, IND-exempt trials, off-label cleared devices, and
software as a medical device. All four say when something **is** the device
or drug pathway. Nothing said when something **isn't**. So our classifier
keyed on whether a device was *present* in the study rather than whether it
was *under study*, and a cleared, ordinary blood pressure cuff satisfied that.

Worth knowing how far it propagates: a device classification requires an
IFU/user manual and an FDA clearance order in our document matrix. So the
misclassification doesn't just mislabel the study — it generates
missing-document findings asking the investigator for a 510(k) clearance
order for a blood pressure cuff, and a missing required document is one of
the things that pushes our suggested outcome toward contingent. One wrong
label can drag an approvable minimal-risk study toward contingent approval.

The classifier now asks whether the device is **under study or used as an
intervention**, rather than whether it's present, and carries an explicit
exclusion list: blood pressure cuffs, thermometers, pulse oximeters, scales,
ordinary MRI/CT/ultrasound use, standard lab analyzers, commercial
wearables. Plus the drug equivalent — background medications recorded as
covariates, unaltered standard of care, saline flushes.

**Q0d.** Is "standard equipment, used within its cleared labeling, not
itself under study" the right boundary as your office draws it?

**Q0e.** Any examples **missing** from that list that misfire in practice?
This is the cheapest possible place to add them — it's one line each.

**Q0f.** One boundary case we decided without you, and I'd like it checked:
a cleared device operated in a **research mode** — the MRI example from your
own stipulation guidance, in fact. We route that to the device pathway on
the theory that it's outside the cleared labeling. Right call?

Looking back at the June packet, our question 5 asked whether there were
"institutional carve-out rules for specific product categories" and it
didn't get answered. That's on us for not chasing it rather than on you —
but it's the exact gap that produced this, so it's worth closing properly.

---

## 1. Stipulation language — two follow-ups (E2)

Your guidance answers the tone question, and I want to confirm I've read it
correctly before it goes into the prompt.

**My reading:** stipulations come in two forms, and the choice between them is
substantive rather than stylistic.

- **Imperative** — used when we know what's deficient. Names the document and
  section, states one action. ("Please revise the 'Risks' section of the
  protocol to include the risks of the investigational device.")
- **Open-ended** — used when it's genuinely unclear whether the .111 criteria
  are met, so we're asking rather than directing. ("It is unclear whether the
  MRI utilized in this study will be operated in accordance with its
  labeling. Please clarify…")

**Q1. Is that the right distinction** — that the open-ended form signals real
uncertainty about .111 compliance, not just a softer way of asking for a
revision?

We plan to derive the form from the analyst's own Stage 4 disposition: a
finding the analyst marked "needs PI clarification" produces an open-ended
stipulation; an accepted finding produces an imperative one. The analyst can
override per item.

**Q2. Specificity — how precise should the location reference be?** Every
example you gave names a document and a section ("the 'Risks' section of the
protocol", "the consent form") but no page or line numbers. Should we:

- (a) name document + section only, matching your examples; or
- (b) add a page reference when we can locate the passage reliably?

We can do (b) safely — we'd resolve the page from the parsed document rather
than letting the model produce one — but we'd rather match your house style
than add precision nobody wants. If page references would read as fussy or
create arguments about pagination across document versions, say so and we'll
drop them.

**Q3. Deadlines.** Our contingent letter currently states a single response
deadline for the whole set of stipulations rather than a deadline per
stipulation. Is that right, and is 30 days the correct default window at
NYSPI — or is the response window institutional policy we should be reading
from somewhere else?

---

## 2. Quick confirmations on behavior we've already built

These are all yes/no. In each case the system already behaves this way; we're
asking you to ratify it rather than design something new. A "no" on any of
them is a change we can make — none is baked in.

**Q4. Severity rubric (A5).** Confirm all three:

- **Major** = any finding that fails a .111(a)(1)–(7) or (b) criterion. Yes/no?
- **Minor** = a deficiency that doesn't affect a .111 criterion, and moves
  forward to the convened meeting. Yes/no?
- No third "informational" tier. Yes/no?
- Any criterion your office handles differently from this rule?

One correction to my own question: the "(a)(1)–(7) or (b)" phrasing above
omits (a)(8), which we'd overlooked entirely until your note (section 0, item
3). Should a failure of the (a)(8) limited-IRB-review determinations carry the
same major/minor semantics as the rest?

**Q5. Missing required documents (D4).** When a submission is missing a
document our matrix marks as required, the system *surfaces* that to the
analyst but does **not** block the review stage from completing — the analyst
decides at determination whether the gap warrants a contingency or a deferral.

Confirm that's right. The alternative is a hard stop at review, which we can
build, but it would mean a submission can't move forward at all until the
document arrives.

**Q6. Review-type taxonomy (C4).** We have seven review types: `exempt`,
`expedited_other`, `expedited_drug`, `expedited_device`, `convened_other`,
`convened_drug`, `convened_device`. Is that the right shape? Should
`convened_other` split further (behavioral / biospecimens / other), or should
anything merge or be renamed?

**Q7. Overrides (B3).** Three parts:

- Confirm that "the analyst overrides a short-circuit decision to send the
  submission to full board for a second opinion" is the right escape hatch.
- When an analyst overrides or rejects something the system proposed, we want
  to record *why* as a structured code rather than free text. Proposed codes:
  `false_positive` (the suggestion was simply wrong), `evidence_insufficient`
  (right question, wrong evidence), `local_policy` (our SOP dictates
  otherwise), `duplicate` (already covered elsewhere), `analyst_judgment`
  (professional judgment, none of the above). Right set? Anything to split,
  merge, or rename? Renames are cheap now and expensive later.
- Should a reason code be *required* on every override, or only when reversing
  a jurisdictional short-circuit?

---

## 3. Would improve quality, but nothing is waiting on it

**Q8. False positives per check (D1 Q4).** For the eight .111 checks, we have
your "where to look" guidance and it's in the prompts. The other half of that
question is still open and is the single highest-value thing you could give
us: **for each criterion, where does it commonly *look* like the criterion is
failing when it actually isn't?**

That's the input that stops the system from generating findings analysts have
to spend time rejecting. Even two or three examples for the checks that
misfire most in your experience would help. No need to cover all eight.

**Q9. FDA citations (D3).** For drug and device studies, should the .111
checks cite 21 CFR Parts 50/56/312/812 alongside 45 CFR 46 — or does the
system stay 45 CFR 46-only for every review type? If FDA citations are wanted,
which sections, so we can add them to the pinned corpus.

**Q10. Document requirements matrix (D2).** The matrix of which document kinds
each review type requires shipped in an earlier version, but the partner
application form surfaced some candidate rows we haven't had signed off. Worth
a pass when you have time — it drives the missing-document check in Q5 above.

---

## 4. Needed before we deploy to a pilot site

Not urgent today, but each of these blocks going live, and two of them need
people outside the IRB office — so flagging early.

**Q11. Retention windows (G4).** The headline answer ("retain three years
after the study closes") is built and working. What's still open is the
detail, and it likely needs Records Management rather than you:

- Per-document-kind windows in days (protocol, consent, HIPAA authorization,
  investigator's brochure, and so on) — or confirmation that one uniform
  window covers all kinds.
- A separate window for stored LLM call records.
- Should a submission's documents be retained longer once a determination has
  been issued — through an appeal window, the full IRB record-retention
  period, or indefinitely?
- Should de-identified copies be retained longer than originals? We currently
  treat them as one tier.
- Sweep cadence — nightly, weekly, or only when someone triggers it?

**Q12. Cross-institutional signal consent language (G7).** The system records
content-free operational data — which suggestions it made, how analysts
dispositioned them, as ID codes and counts. No protocol text, no determination
text, no PHI; that's enforced in code and testable, not a promise. Nothing
leaves the instance unless an operator explicitly exports it, and the export
refuses to run without a recorded consent.

We need the consent language itself, which is a counsel question more than an
SME one: what wording should appear in the admin panel? Also — who owns
revising it, and does a revision require re-consent before the next export?

**Q13. Branding extraction (G1).** To match the app to institutional branding,
we screenshot the institution's public homepage and send it to Claude's vision
model to extract colors and fonts. Public page only — no protocols, consents,
or PHI ever go through that path. Confirm Privacy is comfortable with it.
Separately: we currently refuse any brand color that fails WCAG-AA contrast.
Is a strict refusal right, or do you need an override for an institution whose
official color happens to fail?

**Q14. Admin access (G3).** Who should hold admin rights — IRB Director, IT
Security, both? And should all admins see all settings, or do we need
finer-grained roles (someone who manages authentication but not retention
policy, for instance)?

**Q15. Privacy sign-off on de-identification (H2).** Privacy has confirmed the
architecture (Presidio plus LLM verification). What's outstanding is whether
they want compensating controls before it runs in production — an audit-log
review cadence, automated leak detection, anything else. The related question
of which vendor account the call runs under is waiting on the hosting
decision, so no need to address that one yet.

---

## Where to start, if time is short

If you only get to one thing: **Q0a–Q0c** — confirming we fixed the right risk
criteria, and whether there's a fourth problem we missed. That one is a
correctness issue in shipped behavior, so it outranks everything else here.

Second: **Q1–Q3** (stipulations), since that's what's being built right now.

Third: **Q4–Q7**, which are yes/no confirmations of live behavior and take a
few minutes.

**Q8** (false positives) is the highest-value item on the list for output
quality, but it's real work and nothing is blocked on it — take it when you
have a proper block of time.

Happy to walk through any of this on a call if that's faster than writing.
