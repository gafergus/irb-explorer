"""Build the SME question packet as a Word document.

    PYTHONPATH=src .venv/bin/python scripts/build_sme_packet.py
    PYTHONPATH=src .venv/bin/python scripts/build_sme_packet.py -o ~/Desktop/packet.docx

**Why this exists rather than converting SME_ASKS.md.** SME_ASKS.md is an
engineering document: it carries resolved asks for traceability, file paths,
prompt version numbers, and table names. Converting it produces a 78-page file
in which the reader has to work out which questions are still live and translate
the vocabulary. This script holds a *separate*, SME-facing rendering — only open
asks, no engineering identifiers, every question phrased so an IRB professional
can answer it without reading any code.

The content lives here as structured data rather than in a markdown file so that
each ask is forced to carry the same four things: what we need, why we are
asking, what the software does in the meantime, and a place to write the answer.
A prose file lets an ask quietly ship without the "what we do today" line, which
is the one that tells a reviewer what happens if they say nothing.

Word rather than PDF because these come back annotated: reviewers write in the
answer boxes and turn on track changes.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

REPO_ROOT = Path(__file__).resolve().parents[1]
UI = REPO_ROOT / "docs" / "ui"

INK = RGBColor(0x10, 0x15, 0x1C)
NAVY = RGBColor(0x17, 0x32, 0x4F)
MUTED = RGBColor(0x5A, 0x66, 0x73)
BRASS = RGBColor(0x8A, 0x6A, 0x21)

HEADING_FONT = "Cambria"
BODY_FONT = "Calibri"


# --- content ------------------------------------------------------------------


@dataclass
class Ask:
    ref: str
    title: str
    need: str
    why: str
    questions: list[str]
    today: str = ""
    background: str = ""
    priority: bool = False
    images: list[tuple[str, str]] = field(default_factory=list)
    answer_lines: int = 5
    #: Identifier in the internal working document. Never shown beside the ask —
    #: it means nothing to a reviewer — but collected into a closing table so an
    #: answer can be filed back against the right item.
    origin: str = ""


@dataclass
class Part:
    title: str
    blurb: str
    asks: list[Ask]


PARTS: list[Part] = [
    Part(
        "Part 1 — Confirm or reverse",
        "We have already changed these in the software, because leaving a known "
        "regulatory error in place while waiting for an answer seemed worse than "
        "correcting it and asking. Each one is reversible. These should be the "
        "quickest for you: read what we did and tell us whether we read the "
        "regulation the way you do.",
        [
            Ask(
                ref="1.1",
                origin="A1.4",
                title="Three corrections to the §46.111 approval criteria",
                priority=True,
                need="Confirm all three corrections, or tell us which to reverse.",
                why=(
                    "You reported that the risk approval criteria were left out or "
                    "incorrect. We audited every check against §46.111 and found three "
                    "separate problems. All three are now fixed, and marked provisional "
                    "until you sign off — the citation registry is yours, not ours."
                ),
                background=(
                    "1. Risks reasonable in relation to benefits — §46.111(a)(2). The check "
                    "quoted only the first sentence. Both limiting clauses were missing: that "
                    "the IRB should consider only those risks and benefits that may result "
                    "from the research, as distinguished from those of therapies subjects "
                    "would receive anyway; and that the IRB should not consider possible "
                    "long-range effects of applying the knowledge gained. Both are now "
                    "restored word for word. This is the most consequential of the three — "
                    "without them the check had no instruction to exclude standard-of-care "
                    "risk.\n"
                    "2. Risks minimized — §46.111(a)(1). This check also cited (a)(2), which "
                    "belongs to the risk/benefit check. It now cites (a)(1) alone, with both "
                    "prongs stated in full.\n"
                    "3. Limited IRB review — §46.111(a)(8). This was cited nowhere in the "
                    "system. It is the one criteria set that replaces the (a)(1)–(7) "
                    "determinations rather than adding to them: for broad-consent research "
                    "under §46.104(d)(7), the IRB instead makes three specific "
                    "determinations. It is now cited and stated."
                ),
                questions=[
                    "Are all three corrections right — particularly the first? Is restoring "
                    "those two limiting clauses what you meant by the risk criteria being "
                    "left out?",
                    "Was there a fourth problem we did not find? The original report was "
                    "brief and we would rather ask than assume.",
                    "Should limited IRB review (§46.111(a)(8)) be its own separate check "
                    "with its own routing, rather than a clause inside the exempt "
                    "eligibility check? It is the only place in §46.111 where the criteria "
                    "set is substituted wholesale, so it may deserve to stand alone.",
                    "Our severity rule says a finding is major when it fails a criterion in "
                    "(a)(1)–(7) or (b) — which leaves out (a)(8). Should a limited IRB "
                    "review failure carry the same severity meaning?",
                ],
                today="All three corrections are live and marked pending your ratification.",
                answer_lines=8,
            ),
            Ask(
                ref="1.2",
                origin="C2.4",
                title="A blood pressure cuff is not a device study",
                priority=True,
                need="Ratify the list of things that do NOT make a study a device study.",
                why=(
                    "You reported a test protocol using a blood pressure cuff as a "
                    "measurement tool being classified as a device study — \"not a device, "
                    "as it is a normal device.\" You were right, and the consequence was "
                    "worse than a wrong label."
                ),
                background=(
                    "Device pathways require an instructions-for-use manual and a 510(k) or "
                    "PMA order. So a misclassified blood-pressure-cuff study generated two "
                    "spurious missing-document findings — the analyst was asked to produce "
                    "510(k) clearance for a blood pressure cuff — and missing required "
                    "documents then push the suggested outcome toward contingent. One "
                    "triage mistake could move an approvable minimal-risk study toward "
                    "contingent approval.\n\n"
                    "The cause: the guidance we were given supplied four rules for what "
                    "counts as a device study and none for what does not. We asked for "
                    "carve-outs at the time and did not get them, so the software keyed on "
                    "the study merely involving a device.\n\n"
                    "It now keys on the device being under study or used as an "
                    "intervention, and carries an explicit exclusion list: standard "
                    "commercially-available equipment used as a tool, within its cleared "
                    "labeling, not itself under study — blood pressure cuff, thermometer, "
                    "pulse oximeter, scale, stethoscope, commercial MRI/CT/ultrasound in "
                    "ordinary clinical mode, standard lab analyzers, commercial wearables "
                    "collecting data. There is a parallel drug carve-out for background "
                    "medications recorded as covariates, unaltered standard of care, and "
                    "routine adjuncts such as a saline flush. The off-label inclusion rule "
                    "is preserved."
                ),
                questions=[
                    "Is \"standard equipment, within its cleared labeling, not itself "
                    "under study\" the right boundary as your office draws it?",
                    "Are the named examples right, and which ones are missing? This is the "
                    "cheapest possible place to add them.",
                    "Is the drug carve-out correct? Specifically: does a study that merely "
                    "records subjects' existing medications as covariates ever belong in "
                    "the drug pathway at your institution?",
                    "We test it by asking whether the item could be swapped for any "
                    "equivalent commercial product without changing the research question. "
                    "That is our phrasing, not yours. Does it match how you actually "
                    "decide?",
                    "One case we could not resolve: a cleared device operated in a research "
                    "or non-clinical mode — the MRI research-mode example from your own "
                    "stipulation guidance. We route that to the device pathway under the "
                    "off-label rule. Correct?",
                ],
                today="The exclusions are live. Genuine ambiguity lowers confidence rather "
                "than defaulting to the device pathway.",
                answer_lines=8,
            ),
            Ask(
                ref="1.3",
                origin="D4",
                title="A missing required document does not stop the review",
                need="Confirm this policy, or tell us to make it a hard stop.",
                why=(
                    "Every review now checks the attached documents against your "
                    "requirements matrix. We had to decide what happens when something "
                    "required is missing, and we chose to surface it rather than block."
                ),
                background=(
                    "A missing required or conditional document is shown to the analyst but "
                    "does not stop the review stage from completing. Our reasoning: the gap "
                    "is information for the determination, and the determination is already "
                    "the point where a person decides. So the review can finish with a "
                    "known gap, and the analyst decides at determination whether it warrants "
                    "a contingency, a deferral, or a request to the investigator."
                ),
                questions=[
                    "Confirm that a missing required document should be surfaced but should "
                    "not, by itself, stop the review from completing — with the decision "
                    "landing at the determination.",
                    "If you would rather it were a hard stop at the review stage, say so. "
                    "It is a contained change.",
                ],
                today="Advisory. The gap is shown; the review still completes.",
            ),
            Ask(
                ref="1.4",
                origin="A5",
                title="Major and minor — closing out the severity rule",
                need="Four yes/no confirmations.",
                why=(
                    "We have your guidance that severity maps back to the approval criteria "
                    "— major if a criterion fails, minor otherwise, and no informational "
                    "tier. We shipped that. These four questions close it out formally."
                ),
                questions=[
                    "Major means any finding that fails a §46.111(a)(1)–(7) or (b) "
                    "criterion. Yes or no?",
                    "Minor means a deficiency that does not affect a §46.111 criterion, and "
                    "moves forward to the convened meeting. Yes or no?",
                    "There is no third informational tier. Yes or no?",
                    "Are there per-criterion exceptions? For example, is equitable selection "
                    "handled differently from risks minimized in your office's practice?",
                ],
                today="Two tiers, major and minor. No informational tier.",
            ),
        ],
    ),
    Part(
        "Part 2 — Regulatory questions still open",
        "These are unanswered. Where we had to ship something to keep working, the "
        "current behavior is stated so you know what happens if you say nothing.",
        [
            Ask(
                ref="2.1",
                origin="E2",
                title="What a stipulation actually looks like",
                priority=True,
                need="Three to five real stipulations, de-identified. Plus four answers below.",
                why=(
                    "This is the single most valuable outstanding item. The determination "
                    "and letter machinery is built and working, but the wording conventions "
                    "for stipulations are a placeholder written by engineers. Every "
                    "contingent letter your office would send passes through it."
                ),
                questions=[
                    "Send 3–5 historical stipulations, de-identified. Free text or an "
                    "attached document — whatever is least work.",
                    "Tone: directive (\"Revise the consent form to add X\") or interrogative "
                    "(\"Clarify whether X is intended\")?",
                    "Specificity: do your stipulations cite line numbers or page numbers? "
                    "Do they name the specific section of the consent form or protocol?",
                    "Do stipulations carry a deadline — \"respond within 30 days\"? If so, "
                    "should the software track and display that deadline, or is it "
                    "institutional policy handled elsewhere?",
                ],
                today="A placeholder written by engineering, clearly marked as such.",
                answer_lines=9,
            ),
            Ask(
                ref="2.2",
                origin="D1 Q4 / LL3",
                title="Common false positives, per criterion",
                priority=True,
                need="For each criterion: where does it LOOK like it is failing when it is not?",
                why=(
                    "You have already told us where to look for each of the eight approval "
                    "criteria, and that guidance is in the software and working well. The "
                    "other half was never answered: the places a criterion appears to fail "
                    "but does not. That is the difference between a system an analyst "
                    "trusts and one they learn to skim past."
                ),
                background=(
                    "One example we can already name, from the risk/benefit correction in "
                    "Part 1: the check had no instruction to exclude standard-of-care risk, "
                    "which is the dominant false-positive mode for that criterion. There "
                    "will be an equivalent for each of the others.\n\n"
                    "Please answer this generally, for any IRB, rather than only for NYSPI. "
                    "This guidance ships to every institution that uses the software, so a "
                    "general answer improves the product for everyone; a purely local answer "
                    "belongs in your own settings instead. If your false-positive patterns "
                    "genuinely are institution-specific, tell us that and we will stop "
                    "tracking this as a general question."
                ),
                questions=[
                    "Risks minimized — where does this look like it fails but does not?",
                    "Risks reasonable to benefits — same question. (Standard-of-care risk "
                    "is one; are there others?)",
                    "Equitable selection — same question.",
                    "Informed consent — same question.",
                    "Documentation of consent — same question.",
                    "Data and safety monitoring — same question.",
                    "Privacy and confidentiality — same question.",
                    "Vulnerable populations — same question.",
                ],
                today="No false-positive guidance in any check. They flag on the criterion alone.",
                answer_lines=10,
            ),
            Ask(
                ref="2.3",
                origin="D3",
                title="Do drug and device reviews need FDA citations?",
                need="Yes or no. If yes, which sections.",
                why=(
                    "The system cites 45 CFR 46 only. For drug and device studies, the "
                    "question is whether the checks should also cite 21 CFR Parts 50, 56, "
                    "312 and 812. We will not add regulation to the citation registry "
                    "without you asking for it."
                ),
                questions=[
                    "For drug and device review types, do the approval-criteria checks need "
                    "to cite 21 CFR Parts 50, 56, 312 or 812? Yes or no.",
                    "If yes: which subset of sections? We will add them to the pinned "
                    "regulatory corpus.",
                    "If no: confirm FDA regulation stays out of scope and the system cites "
                    "only 45 CFR 46 for drug and device studies.",
                ],
                today="45 CFR 46 only.",
            ),
            Ask(
                ref="2.4",
                origin="B3",
                title="Overriding a gate decision, and why",
                need="Confirm the escape hatch, and sign off on the five reason codes.",
                why=(
                    "When the system concludes an activity is not research, not human "
                    "subjects, or that the institution is not engaged, the analyst can "
                    "override that. We need to know what the override should require."
                ),
                background=(
                    "We record why an analyst disagreed using a fixed list of reasons rather "
                    "than free text, because a fixed list can be counted across "
                    "institutions without any protocol content ever leaving your building. "
                    "Free text can also be written and kept locally — it simply never "
                    "travels.\n\n"
                    "The five reasons currently offered: the suggestion was simply wrong; "
                    "right question but the cited evidence does not support it; "
                    "institutional policy dictates different handling; already covered by "
                    "another finding; professional judgment, none of the above.\n\n"
                    "The five actions an analyst can take: accept, modify, reject, override "
                    "(reversing a gate or classification), and needs clarification (sending "
                    "for more information without reversing anything)."
                ),
                questions=[
                    "Is \"the analyst overrides a short-circuit decision to send it to the "
                    "convened board for a second opinion\" the right escape hatch?",
                    "Should an override trigger a notification — to the IRB Chair, say — "
                    "beyond being recorded in the audit trail?",
                    "Should a written rationale be required on every override, or only when "
                    "reversing a gate decision?",
                    "Are those five reasons the right set? Should any be split, merged or "
                    "renamed? Renaming is cheap now and expensive after pilot data exists.",
                    "Are those five actions the right verbs for an analyst?",
                ],
                today="Reason codes are available but not required. Overrides are audit-logged "
                "with no additional notification.",
                answer_lines=7,
            ),
            Ask(
                ref="2.5",
                origin="E3",
                title="How investigators send revisions back",
                need="Describe the actual intake as it works today at NYSPI.",
                why=(
                    "When a study is approved contingent on stipulations, the investigator "
                    "responds. We have built the loop that records the response, checks each "
                    "stipulation is satisfied, and finalises the approval — but we guessed "
                    "at the shape of what arrives."
                ),
                questions=[
                    "When an investigator responds to stipulations today, how does it "
                    "arrive? Email to the IRB office, a portal upload, a revised smart form, "
                    "something else?",
                    "Does the response map one-to-one against each stipulation, or does it "
                    "arrive bundled as a single document?",
                    "What would an analyst expect to attach — one document per stipulation, "
                    "one document covering everything, or both?",
                ],
                today="The loop accepts a response per stipulation and marks each adequate or "
                "not. Final approval is refused until every stipulation is marked adequate.",
            ),
        ],
    ),
    Part(
        "Part 3 — How the system writes",
        "The brief we were given was blunt and correct: it should sound like an IRB "
        "analyst, not like a technology company. That is a question about register, "
        "and register cannot be fixed afterwards — it has to be specified where the "
        "words are produced. What is in the software now was assembled by engineers "
        "from your vocabulary rules and the voice of your six letter templates. No "
        "practising IRB analyst has read it.",
        [
            Ask(
                ref="3.1",
                origin="HV2",
                title="Send us prose that reads exactly right",
                priority=True,
                need="5–10 short passages that read right, and 3–5 that read wrong.",
                why=(
                    "This is the cheapest high-value item in this document. A style rule "
                    "describes; an example demonstrates. With examples we can measure "
                    "whether generated prose reads correctly instead of arguing about it — "
                    "\"sounds like an IRB analyst\" becomes a number that moves."
                ),
                questions=[
                    "5–10 passages that read exactly right, de-identified. Any mix of a "
                    "deficiency paragraph, a stipulation, a determination rationale, or a "
                    "paragraph from a real letter. One paragraph each is plenty.",
                    "3–5 that read wrong, with one line on why each is wrong. These are "
                    "worth as much as the good ones, because they name the failure modes.",
                    "For each: is it how YOUR office writes, or how any IRB would write? "
                    "That decides whether it belongs in the shipped product or only in your "
                    "own settings.",
                ],
                today="Register is engineering's best guess from your letter templates.",
                answer_lines=6,
            ),
            Ask(
                ref="3.2",
                origin="HV1",
                title="Read the house style block",
                priority=True,
                need="Read roughly 40 lines of plain English and mark what is wrong.",
                why=(
                    "It is written as an onboarding memo for a new analyst. The right way to "
                    "read it: is this what you would actually tell them? It will be sent "
                    "separately as a two-page attachment — it is prose, not code."
                ),
                questions=[
                    "Line by line, is anything wrong — not merely different from your "
                    "preference, but wrong for an IRB office? Those are the priority.",
                    "What is missing? What would you tell a new analyst about writing a "
                    "finding that is not in there?",
                    "Is anything over-specified? A rule that is really one person's "
                    "preference would make every institution's output sound like this "
                    "office. Say so and we will move it into your local settings instead.",
                    "It says to address the investigator directly and state what must "
                    "happen — \"Revise the consent form to describe X\" rather than \"It is "
                    "recommended that consideration be given to…\". Is that your register, "
                    "or is your office more deferential?",
                    "It says a deficiency is neutral and factual — not a failure on the "
                    "investigator's part, and not softened. Right?",
                ],
                answer_lines=7,
            ),
            Ask(
                ref="3.3",
                origin="HV3",
                title="\"Adverse event\" versus RNI — a live contradiction",
                need="Tell us which way to go. You overrule us here.",
                why=(
                    "Your vocabulary rules ban \"adverse event\" in favour of Reportable New "
                    "Information. But the approval letter template your office drafted tells "
                    "every investigator to report \"unanticipated problems … serious adverse "
                    "events … and any new information.\"\n\n"
                    "We did not edit it. Letter copy is yours. It is recorded as a known "
                    "exception so our automated checks do not fail on it, and so this "
                    "question does not get lost."
                ),
                questions=[
                    "Does your office use RNI as the umbrella reporting category with "
                    "\"adverse event\" retired, or do both terms live side by side?",
                    "Is there a context where \"adverse event\" is correct and RNI would be "
                    "wrong — an FDA-regulated drug or device study, a sponsor safety report, "
                    "an IND annual report?",
                    "If both are correct in different contexts, what is the signal that "
                    "tells them apart? Our checking needs a rule.",
                    "The exact sentence in the approval letter: keep as written, or replace "
                    "\"serious adverse events\" with wording you supply?",
                ],
                today="The letter is unchanged and the contradiction is recorded as a known "
                "exception.",
            ),
            Ask(
                ref="3.4",
                origin="HV4",
                title="Contested vocabulary — pick a side",
                need="Six decisions. Each is a one-line change once you answer.",
                why=(
                    "Each of these is currently decided by us. Where a rule is wrong it "
                    "produces false flags on correct prose, which is the fastest way to make "
                    "analysts ignore the feature entirely."
                ),
                questions=[
                    "\"Subject\" or \"participant\"? 45 CFR 46 says subject; many offices "
                    "have moved to participant. Which does NYSPI use in letters to "
                    "investigators — and is one of them simply wrong?",
                    "\"Convened\" or \"full board\"? We treat convened as the term. Is "
                    "\"full board\" acceptable in a letter, or is it internal shorthand?",
                    "\"Low risk.\" We currently flag it as an error alongside \"no risk\" "
                    "and \"high risk\", on the reasoning that the only categories are "
                    "minimal and greater than minimal. Is that right, or is \"low risk\" "
                    "used acceptably somewhere?",
                    "Naming a deficiency: finding, deficiency, contingency, or stipulation? "
                    "Which word appears in prose the investigator reads, and which are "
                    "internal?",
                    "Voice for the Board: \"the IRB determined\", \"the Board determined\", "
                    "or \"we determined\"? Is first-person plural ever used to an "
                    "investigator?",
                    "Which legitimate IRB phrases contain the words we ban? Our checks are "
                    "pattern matches over ordinary English and they WILL flag correct prose. "
                    "For instance: do you write \"no risk of bias\" in a methodology "
                    "discussion, or \"high risk population\" in a subpart B or C context "
                    "where it is a clinical term rather than a risk determination?",
                ],
                answer_lines=8,
            ),
            Ask(
                ref="3.5",
                origin="HV5",
                title="Should a banned word ever block a letter?",
                need="Advisory or blocking. We recommend advisory for the pilot.",
                why=(
                    "Today a flag appears with a suggested replacement and the analyst may "
                    "apply it or ignore it. Nothing is ever rewritten automatically, because "
                    "the rules are pattern matches over ordinary English and silently "
                    "changing an analyst's words to satisfy a pattern is worse than showing "
                    "a suggestion they can decline."
                ),
                questions=[
                    "Should a banned term prevent an analyst from issuing a letter until it "
                    "is cleared or overridden? Our recommendation is no, at least for the "
                    "pilot: an analyst blocked by a false positive on a letter they need to "
                    "send today will lose confidence in the whole system.",
                    "If it should ever block, confirm it blocks at the point of "
                    "confirmation and never while drafting.",
                    "If an analyst overrides a flag, should that be recorded in the audit "
                    "trail as a deliberate act, or is that noise?",
                    "Is there a subset of rules severe enough to block while the rest stay "
                    "advisory? If so, which?",
                ],
                today="Advisory only. Nothing is blocked and nothing is auto-corrected.",
            ),
        ],
    ),
    Part(
        "Part 4 — Corrections, and what the system learns from them",
        "An analyst can now tell the system what it got wrong in their own words and "
        "have the check run again with that correction applied. That is useful, and "
        "it opens a risk that our existing safeguards do not cover.",
        [
            Ask(
                ref="4.1",
                origin="SP1",
                title="Is a corrected finding still the system's finding?",
                priority=True,
                need="Tell us what the record should call it, and whether the investigator sees it.",
                why=(
                    "Our governing rule is that the system never decides — a person does. "
                    "That polices one direction. Letting an analyst re-run a check with "
                    "their own correction opens the opposite risk: an analyst argues with "
                    "the system until it agrees, and the record then shows a "
                    "system-proposed finding that the analyst actually wrote. Nobody would "
                    "set out to do that; it is simply what unlimited re-running produces."
                ),
                background=(
                    "What we have already done, so this question stays narrow: re-runs are "
                    "capped at two and no setting can raise it; every version is kept, "
                    "including the original; the number of rounds is recorded against the "
                    "finding; the system is explicitly instructed that the analyst's "
                    "statement is a correction to its previous answer and NOT a new fact "
                    "about the protocol, that it may not be used as evidence, and that if it "
                    "still believes its original answer it should keep it and say why; and "
                    "a correction is refused once a finding has been finally dispositioned."
                ),
                questions=[
                    "A finding that was proposed, corrected, and re-proposed — what should "
                    "the record call it? We currently label it \"revised after analyst "
                    "steer (round N)\" wherever it appears. Are those the right words?",
                    "Should the investigator ever see that a finding was revised, or is "
                    "that internal only?",
                    "Two re-runs, hard capped. Too few, about right, or too many?",
                    "When an analyst has used their re-runs and still disagrees, our answer "
                    "is that they reject the finding with a reason — a recorded human "
                    "decision. Is that the right end state?",
                    "Should a materially revised finding require a second reviewer? At some "
                    "institutions that is exactly what a second pair of eyes is for.",
                ],
                answer_lines=7,
            ),
            Ask(
                ref="4.2",
                origin="LL1",
                title="Do you want the system to learn your calibration at all?",
                priority=True,
                need="Yes or no, and if yes, under what limits.",
                why=(
                    "A correction can be proposed as a teaching example. If a reviewer "
                    "approves it, it is injected into every future run of that check. This "
                    "makes the system learn what your office considers a genuine deficiency "
                    "versus a false positive.\n\n"
                    "There is a real argument against, and we would rather make it than "
                    "have you discover it: an approved example is a standing instruction "
                    "derived from one case. If that case was unusual, or the reviewer was "
                    "wrong, the error becomes systematic rather than isolated — and it is "
                    "much harder to notice, because it never appears on screen."
                ),
                background=(
                    "Nothing is automatic. The analyst opts in with a checkbox that defaults "
                    "to off, a reviewer approves, and publishing is a third separate act. "
                    "Automatically drafting a candidate from every correction would create a "
                    "queue nobody reads, and a queue nobody reads is where an example "
                    "containing patient information eventually gets approved because it was "
                    "item 400.\n\n"
                    "The safeguard that matters most: approval is the one point where words "
                    "written about a single submission enter every future review. Analyst "
                    "feedback is not de-identified when written — they typed or dictated it, "
                    "possibly quoting the protocol. So approval runs it through the same "
                    "de-identification your uploaded documents go through, stores the "
                    "redacted version rather than what was typed, and refuses outright if "
                    "the check is inconclusive. A maybe is a no."
                ),
                questions=[
                    "Do you want this at all, or would you rather corrections stayed with "
                    "the individual case and the system behaved identically for everyone?",
                    "If yes: should an example expire or need periodic re-confirmation? "
                    "Today a published set stands until it is replaced.",
                    "How many examples per check is sensible before they start crowding out "
                    "the regulation itself? We have set no limit and have no basis to.",
                    "Should a published set be reviewable by someone who did not approve "
                    "the examples in it?",
                    "Is the de-identification gate described above the right bar?",
                ],
                today="Switched off. No examples exist until someone proposes one.",
                answer_lines=7,
            ),
            Ask(
                ref="4.3",
                origin="LL2 / HV6 / KB2 Q3",
                title="Who is allowed to decide what the system is taught?",
                priority=True,
                need="Name the role. One answer settles three separate questions.",
                why=(
                    "The software has two roles: ordinary user and administrator. There is "
                    "no subject-matter reviewer. So today the person who administers the "
                    "software is also the person who decides what the system is taught, how "
                    "letters read, and which of your documents it may consult. At an IRB "
                    "those are not the same person."
                ),
                background=(
                    "This same gap blocks three things: approving teaching examples, editing "
                    "the house-voice settings, and uploading your office's own documents. We "
                    "would rather build the role once than three times."
                ),
                questions=[
                    "Who at NYSPI should approve a teaching example — the IRB Director, the "
                    "Chair, a designated senior analyst?",
                    "Should the software grow a distinct reviewer role separate from system "
                    "administrator? We recommend yes.",
                    "May an analyst approve their own proposed example, or must it be a "
                    "different person? We have not enforced a separation, because guessing "
                    "at your staffing seemed worse than asking.",
                    "Who should be able to edit the house-voice settings that change how "
                    "all generated prose reads?",
                    "Does a change to those settings need review before it takes effect, or "
                    "is it a direct edit?",
                ],
                today="Everything above is gated on the administrator role as a stopgap.",
                answer_lines=6,
            ),
        ],
    ),
    Part(
        "Part 5 — Dictation",
        "Analysts can dictate feedback instead of typing it. The speech is transcribed "
        "by a model running on the analyst's own machine. No audio leaves the "
        "building, and no audio is ever written to disk — it is transcribed and "
        "discarded immediately. We deliberately refused the browser's built-in "
        "dictation, because on Safari it sends the audio to Apple.",
        [
            Ask(
                ref="5.1",
                origin="VD2",
                title="Two or three minutes of someone reading feedback aloud",
                priority=True,
                need="A phone recording. No patient information — invented cases are fine.",
                why=(
                    "This is the cheapest concrete item in this document, and it decides a "
                    "question we currently cannot answer. General speech models are trained "
                    "on general speech. This vocabulary is not general: 45 CFR 46.111(a)(4), "
                    "expedited, convened, subpart D, RNI, DSMB, HIPAA authorization, plus "
                    "drug and device names. A mis-transcribed citation is worse than no "
                    "transcription, because it looks right.\n\n"
                    "With a recording we can measure the error rate on the words that "
                    "actually matter and choose the model size on evidence. Without one we "
                    "are guessing."
                ),
                questions=[
                    "Would you send 2–3 minutes of an analyst reading typical feedback "
                    "aloud? Invented cases, no real patient information.",
                    "Which terms would be most damaging to get wrong? We can bias the "
                    "transcription toward a supplied list of vocabulary.",
                    "Do your analysts have accents, speak quickly, or dictate in a shared "
                    "office with background noise? All three change the answer.",
                ],
                today="A smaller, faster model chosen for size rather than measured accuracy.",
            ),
            Ask(
                ref="5.2",
                origin="VD1 / VD3",
                title="Is dictated patient information a different risk from typed?",
                need="Tell us whether dictation should be on or off by default.",
                why=(
                    "People say things aloud that they would not type. An analyst dictating "
                    "\"the Hartley kid's mother called about the consent form\" produces a "
                    "transcript containing a name and a relationship that the same analyst "
                    "would probably have typed as \"the subject's parent contacted us.\"\n\n"
                    "The transcript is stored with the submission record and purged on the "
                    "same clock as the rest of it. It is not put through the "
                    "de-identification pipeline, because that pipeline is built for uploaded "
                    "documents and would mangle an analyst's shorthand."
                ),
                questions=[
                    "Is analyst-written feedback about a submission expected to be free of "
                    "patient information, or is it understood to contain identifiers as a "
                    "matter of course? The same question applies to the notes analysts "
                    "already type — dictation just makes it more likely.",
                    "Should dictation show a reminder before recording — \"this is stored "
                    "with the submission record\" — or is that noise to a professional?",
                    "Should dictation default to on or off at a new installation?",
                    "Is edit-before-save the right flow? Today the transcript appears in an "
                    "editable box and nothing is saved until the analyst submits it. Would "
                    "analysts prefer speak-and-go for speed?",
                    "Should other analysts reading the record later be able to see that a "
                    "note was dictated, or is the input method irrelevant once the words "
                    "exist?",
                ],
                today="Edit-before-save. The analyst always sees the transcript first.",
                answer_lines=6,
            ),
            Ask(
                ref="5.3",
                origin="VD4",
                title="Two operational decisions for your IT",
                need="Route these to whoever manages the machines.",
                why=(
                    "Neither is an IRB question, but both will stop dictation working on "
                    "day one if nobody has decided them."
                ),
                questions=[
                    "macOS will ask each analyst once, per machine, for microphone "
                    "permission. Does your IT need to pre-approve that centrally, or is a "
                    "one-time prompt acceptable?",
                    "The dictation model is about 60 MB and installs either from a web "
                    "address we host or from a file your IT distributes. On a locked-down "
                    "network, which do you need?",
                ],
                answer_lines=4,
            ),
        ],
    ),
    Part(
        "Part 6 — Letting the system read your own documents",
        "Your office can upload its own procedures, past determinations, and precedent "
        "decisions. When a review check runs, relevant passages can be shown to the "
        "system alongside the federal regulation. The boundary this rests on: the "
        "regulation is authoritative and always cited; your own documents are local "
        "practice, are labelled as such, and can NEVER be cited as though they were "
        "regulation. That is enforced in the software, not by instruction.",
        [
            Ask(
                ref="6.1",
                origin="KB1",
                title="Confirm where local practice may and may not be used",
                priority=True,
                need="Confirm the restriction, or tell us to relax it.",
                why=(
                    "We made a restrictive choice and want it ratified rather than assumed. "
                    "Your own documents can inform the review of the approval criteria and "
                    "the drafting of letters. They are refused — not merely switched off, "
                    "but refused in the software so nobody can enable them by changing a "
                    "setting — for the jurisdictional gates and for triage.\n\n"
                    "The reason: \"is this activity research under 45 CFR 46.102(l)?\" is a "
                    "federal definition question. Injecting local precedent there is exactly "
                    "how an institution's habit becomes a regulatory conclusion. One "
                    "institution's \"program evaluation is not research\" line is "
                    "another's committee debate, and the regulation does not change between "
                    "them.\n\n"
                    "Whether a monitoring plan is adequate is different — that is a "
                    "judgment your office makes routinely, and your own past judgments are "
                    "legitimately informative."
                ),
                questions=[
                    "Confirm the jurisdictional gates and triage should never see your "
                    "institutional documents. If you disagree, tell us why — we will not "
                    "relax this without an explicit answer.",
                    "Is the review of the approval criteria the right place for it, or "
                    "would you rather the system not see local precedent even there?",
                    "Letter and stipulation drafting — does past wording help, or does it "
                    "risk making permanent a phrasing that was wrong once?",
                ],
                today="Refused at the gates and triage. Available for the criteria review and "
                "for drafting.",
            ),
            Ask(
                ref="6.2",
                origin="KB2",
                title="Which documents, and who uploads them",
                need="Name the first three or four real documents you would put in.",
                why=(
                    "The category list tells us less than the actual documents would. "
                    "Everything uploaded goes through the full de-identification pipeline "
                    "regardless of type — there is no \"procedures are not patient "
                    "information, skip it\" shortcut. Past determinations are unambiguously "
                    "identity-bearing, procedures usually are not, and \"usually\" is how "
                    "leaks happen. One misclassified upload would put identifiers into "
                    "every future review, permanently and silently."
                ),
                questions=[
                    "Which documents would you actually put in? Naming three or four real "
                    "ones would tell us more than the categories do.",
                    "Are past determinations in or out? They are the most useful content "
                    "and the most identity-bearing. If they go in, the de-identification has "
                    "to be good enough that you are comfortable with the result being shown "
                    "to the system on every future review.",
                    "Who at NYSPI should be able to upload and retire these? (See also the "
                    "reviewer-role question in Part 4.)",
                    "A retired procedure stops being consulted but is not deleted, so a "
                    "determination made under it can still be explained by it. Is that the "
                    "right lifecycle, or do retired documents need to be gone entirely?",
                    "These have no study closure to anchor a retention clock to, so they are "
                    "deliberately never auto-deleted — manual removal only. Confirm, or tell "
                    "us what clock they should be on.",
                ],
                answer_lines=7,
            ),
            Ask(
                ref="6.3",
                origin="KB3",
                title="How much should an analyst see of what the system saw?",
                need="Confirm the posture, or tell us to surface more.",
                why=(
                    "The line we are trying to hold: an analyst may inspect the "
                    "institutional passages a check was given, because that is "
                    "auditability. The interface never presents them as a recommendation, "
                    "because that would be anchoring — nudging an analyst toward a "
                    "conclusion before they have formed their own. Showing the system's "
                    "inputs is transparency; showing it as advice is influence."
                ),
                questions=[
                    "Is \"collapsed, inspectable, never summarized as a recommendation\" "
                    "right, or should analysts see institutional context up front as a "
                    "normal part of reviewing?",
                    "Would it help or hurt for a finding to note that institutional "
                    "precedent informed it?",
                    "If an analyst disagrees with a retrieved passage — the procedure is out "
                    "of date, say — what should happen? Today they can give feedback on the "
                    "check, but nothing routes that back to the document itself.",
                ],
                today="Collapsed by default, never auto-opened, never summarized as advice.",
            ),
        ],
    ),
    Part(
        "Part 7 — The console",
        "This part is different from the rest. Everywhere else asks for regulatory "
        "knowledge. This asks you to look at screenshots and say whether the thing is "
        "usable — a judgment only someone who reviews protocols all day can make. "
        "These are real captures of the running software with invented demo data.",
        [
            Ask(
                ref="7.1",
                origin="UI1",
                title="The review screen — the one that matters",
                priority=True,
                need="Tell us whether an analyst can work in this.",
                why=(
                    "This is where an analyst spends the day. Everything else in this part "
                    "is secondary to whether this screen works.\n\n"
                    "A finding is laid out the way an annotated statute is set: a narrow "
                    "left column carrying the citation, the outcome and the confidence, then "
                    "a hairline rule, then the claim and the verbatim quotation it rests on. "
                    "That left column is also where we will show whether institutional "
                    "context informed a finding, or whether an analyst corrected it — a "
                    "place for those things to live rather than a decoration."
                ),
                images=[("02-study-light.png", "The review screen")],
                questions=[
                    "Is the citation-beside-the-claim layout right, or would you rather the "
                    "finding text led and the citation sat underneath, as most systems do?",
                    "Is the evidence quotation prominent enough? It is the thing that makes "
                    "a finding checkable, and right now it is quiet — indented, italic, grey.",
                    "The disposition buttons sit inside each finding. Right place, or should "
                    "there be one decision bar for the whole review?",
                    "Is anything missing that you need on screen to disposition a finding? "
                    "Today you would open the source document separately.",
                    "Six stages across the top with ticks and \"pending\" — useful, or noise "
                    "once you know the workflow?",
                ],
                answer_lines=7,
            ),
            Ask(
                ref="7.2",
                origin="UI2",
                title="Is this too airy for a working day?",
                need="Too airy, about right, or too dense.",
                why=(
                    "We have erred toward space and legibility. That is right for a "
                    "regulatory tool a new analyst has to learn, and wrong if you are "
                    "working through fifteen submissions before lunch and want more on "
                    "screen at once. We genuinely do not know which you are, and it is much "
                    "cheaper to change now than after six months of use."
                ),
                images=[("01-dashboard-light.png", "The studies list")],
                questions=[
                    "Too airy, about right, or too dense?",
                    "Would a compact mode earn its keep, or is one well-chosen density "
                    "better than two mediocre ones?",
                    "The list shows title, investigator, id, document count, date, status "
                    "and stage. What is missing, and what would you drop?",
                ],
            ),
            Ask(
                ref="7.3",
                origin="UI0",
                title="First impression — the front page and sign-in",
                need="Does this look right for a psychiatric research institute?",
                why=(
                    "The background pattern is a guilloché — the engraved interference "
                    "pattern used on banknotes, share certificates and diplomas. It is the "
                    "visual language of documents that have to be trusted and cannot be "
                    "casually reproduced. It is drawn by the software rather than being a "
                    "photograph, because the desktop version runs with no internet "
                    "connection."
                ),
                images=[
                    ("00-landing-light.png", "The front page"),
                    ("00-signin-dark.png", "Sign-in, dark theme"),
                ],
                questions=[
                    "Does this look like something a psychiatric research institute would "
                    "put in front of its IRB office, or does it look like a startup?",
                    "The headline is \"Pre-review that shows its working.\" Is that the "
                    "right claim to lead with? The alternative is leading with time saved, "
                    "which is true but is what every vendor says.",
                    "The three guarantees on the page are the actual constraints enforced in "
                    "the software. Are they the three you would want a sceptical board "
                    "member to read?",
                    "Do you need a sign-in screen at all, or will this run for a single user "
                    "on a desktop where it is just friction?",
                ],
            ),
            Ask(
                ref="7.4",
                origin="UI3",
                title="Dark mode, and one thing you should know about it",
                need="Would your analysts use it?",
                why=(
                    "Built because reading 40-page protocols on a bright white screen is "
                    "tiring, and analysts do that for hours.\n\n"
                    "One caveat you should know: the branding wizard checks color contrast "
                    "against the light palette only. An institution's brand color is "
                    "carried into dark mode without being re-checked. If dark mode matters "
                    "to you, that check needs extending. If nobody will use it, it does not."
                ),
                images=[("01-dashboard-dark.png", "Dark theme")],
                questions=[
                    "Would your analysts use it?",
                    "Should it follow the operating system setting, or is a per-user "
                    "preference expected?",
                    "Does an IRB office have a house expectation about screenshots in "
                    "records — would a dark-theme screenshot in a file look wrong?",
                ],
            ),
            Ask(
                ref="7.5",
                origin="UI4",
                title="Is this sentence right?",
                need="One sentence of regulatory phrasing to check.",
                why=(
                    "Taking these screenshots caught two defects no test had. One showed an "
                    "internal lookup key to the analyst instead of a citation. The other "
                    "printed a raw data structure where a sentence belonged. Both were "
                    "visible in a single screenshot and invisible to 1,300 automated tests, "
                    "because tests check what a value is, not what it looks like to a "
                    "person.\n\n"
                    "The replacement sentence is engineering's phrasing of a regulatory "
                    "statement, which is exactly the thing this document exists to stop us "
                    "doing alone:\n\n"
                    "\"Missing required: complete application. May be required depending on "
                    "the study: lab manual, survey and recruitment material. Advisory — this "
                    "does not block the review.\""
                ),
                questions=[
                    "Is that wording right? If not, what should it say?",
                ],
                answer_lines=4,
            ),
            Ask(
                ref="7.6",
                origin="UI5",
                title="What we have deliberately not built",
                need="Tell us which of these you actually need.",
                why=(
                    "Stated plainly so none of it is mistaken for an oversight."
                ),
                questions=[
                    "There is no print layout. A determination letter exports properly, but "
                    "the review screen itself prints badly. Do analysts print for a convened "
                    "meeting?",
                    "There are no keyboard shortcuts. Everything is reachable by tab, but "
                    "there is no \"next finding\" key. Worth building?",
                    "There are no bulk actions — findings are dispositioned one at a time, "
                    "deliberately, because each one is meant to be a recorded human "
                    "decision. If accepting eight clean findings at once is the normal case, "
                    "that tension needs your answer rather than ours.",
                    "Text size is adjustable separately from the rest of the interface, so "
                    "more readable text fits on screen rather than everything just getting "
                    "bigger. Worth having, or clutter?",
                ],
                answer_lines=6,
            ),
        ],
    ),
    Part(
        "Part 8 — Needs someone other than an IRB reviewer",
        "These are open and blocking a pilot, but they are not subject-matter "
        "questions. They are listed so you can route them; please do not spend your "
        "own time on them.",
        [
            Ask(
                ref="8.1",
                origin="G4 (2-5)",
                title="Records Management — retention windows",
                need="Route to Records Management.",
                why=(
                    "The headline answer is settled and built: records are retained for "
                    "three years after the study closes, per 45 CFR 46.115(b). Open-study "
                    "records are never purged. What remains needs a records policy, and no "
                    "sensible default exists for us to guess."
                ),
                questions=[
                    "A retention window in days for each document kind: complete "
                    "application, protocol, consent, HIPAA authorization, investigator "
                    "brochure or drug label, instructions for use, 510(k) or PMA order, "
                    "IND/IDE letter, pharmacy manual, laboratory manual, survey, recruitment "
                    "material.",
                    "A separate window for the stored inputs and outputs of the system's own "
                    "processing.",
                    "Should retention survive a determination — keep documents for an appeal "
                    "window, for the full record-retention period, or indefinitely?",
                    "Should de-identified copies be kept longer than originals? They are "
                    "currently treated as one tier.",
                    "How often should the deletion sweep run — nightly, weekly, or only when "
                    "triggered?",
                ],
                answer_lines=8,
            ),
            Ask(
                ref="8.2",
                origin="G1",
                title="Privacy — the branding wizard sends a screenshot",
                need="Route to the Privacy office.",
                why=(
                    "To match the software to your institution's visual identity, a setup "
                    "wizard takes a screenshot of your public homepage and sends it to an AI "
                    "vision service to extract colors, fonts and logo. The page is public. "
                    "No protocols, consent forms, or patient information are ever sent."
                ),
                questions=[
                    "Is sending a screenshot of the institution's public homepage to an "
                    "external AI service acceptable? The call is recorded in the audit "
                    "trail with the address and a fingerprint of the image.",
                    "Which vendor account should that call run under?",
                    "The analyst confirms every color before anything is applied. Is that "
                    "gate sufficient?",
                    "We refuse any color combination failing accessibility contrast "
                    "standards. Right policy, or do you need an override for an institution "
                    "whose brand color happens to fail?",
                ],
                answer_lines=5,
            ),
            Ask(
                ref="8.3",
                origin="H2",
                title="Privacy — ratify the de-identification path",
                need="Route to the Privacy office.",
                why=(
                    "The architecture is settled per your earlier answer: automated "
                    "detection plus an AI verification pass, both in production. What "
                    "remains is for Privacy to ratify which vendor that verification call "
                    "runs against, under what agreement."
                ),
                questions=[
                    "Which vendor and account should the verification call use, and is the "
                    "necessary business associate agreement in place?",
                ],
                answer_lines=4,
            ),
            Ask(
                ref="8.4",
                origin="G3",
                title="Administration — who holds the keys",
                need="Route to whoever owns IRB systems.",
                why=(
                    "The administration screen exposes configuration for authentication, "
                    "storage, AI providers, retention and users. Every change is recorded "
                    "with its previous value."
                ),
                questions=[
                    "Who should have administrator access — the IRB Director, an IT security "
                    "officer, both?",
                    "Is a recorded change history sufficient for audit, or does the "
                    "compliance office need a separate change-log view?",
                    "Should every administrator see every screen, or do you need finer "
                    "roles?",
                ],
            ),
            Ask(
                ref="8.5",
                origin="G7 / LL4",
                title="Counsel — consent wording for cross-institution statistics",
                need="Route to counsel, with subject-matter input.",
                why=(
                    "The software can produce an aggregate report about which suggestions it "
                    "made and how analysts responded — counts and category codes only. No "
                    "protocol text, no findings, no patient information; that is enforced in "
                    "the software and tested, not merely promised. Nothing is ever sent "
                    "automatically: someone has to request the export, and it is refused "
                    "unless consent has been recorded.\n\n"
                    "That consent wording does not exist yet, and the report recently grew "
                    "four fields, so it needs writing before any pilot site can share "
                    "anything."
                ),
                questions=[
                    "Draft the consent wording shown in the administration screen. The "
                    "framing we can stand behind technically: content-free — your protocols, "
                    "determinations and patient information never leave the instance, and "
                    "here is exactly what is collected.",
                    "The four new fields are: how often analysts gave feedback on a "
                    "suggestion; how often they asked the system to reconsider; how many "
                    "rounds that took; and how often feedback was typed rather than "
                    "dictated. The last one is a genuine quality measure but is also, "
                    "faintly, a measure of how analysts work. Acceptable to include?",
                    "Who owns updating this wording, and does an update require asking for "
                    "consent again before the next export?",
                    "Should citation and reference rights be negotiated in the same "
                    "agreement or kept separate?",
                ],
                answer_lines=6,
            ),
        ],
    ),
]


PRIORITY_NOTE = [
    ("2.1", "Three to five real stipulations", "Every contingent letter passes through wording we invented."),
    ("3.1", "Prose that reads right, and prose that reads wrong", "Turns \"sounds like an analyst\" from an argument into a measurement."),
    ("5.1", "A 2–3 minute recording of someone reading feedback aloud", "A phone recording settles a shipping decision we cannot otherwise make."),
    ("1.1", "Ratify the three §46.111 risk-criteria corrections", "We changed regulatory content on our own reading of your report."),
    ("1.2", "Ratify what is NOT a device study", "A misclassification can push an approvable study toward contingent."),
    ("4.3", "Name who may decide what the system is taught", "One answer unblocks three separate features."),
    ("2.2", "Common false positives, per criterion", "The difference between a system analysts trust and one they skim past."),
]


# --- rendering ----------------------------------------------------------------


def _shade(cell, hex_fill: str) -> None:
    el = OxmlElement("w:shd")
    el.set(qn("w:val"), "clear")
    el.set(qn("w:fill"), hex_fill)
    cell._tc.get_or_add_tcPr().append(el)


def _borders(cell, hex_color: str = "C8D0DA", sz: int = 6) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:color"), hex_color)
        borders.append(el)
    tcPr.append(borders)
    cell._tc.get_or_add_tcPr()


def _p(doc, text="", *, size=10.5, bold=False, italic=False, color=INK,
       font=BODY_FONT, space_after=6, space_before=0, align=None, indent=None):
    para = doc.add_paragraph()
    para.paragraph_format.space_after = Pt(space_after)
    para.paragraph_format.space_before = Pt(space_before)
    if align is not None:
        para.alignment = align
    if indent is not None:
        para.paragraph_format.left_indent = Inches(indent)
    if text:
        run = para.add_run(text)
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.italic = italic
        run.font.color.rgb = color
        run.font.name = font
    return para


def _heading(doc, text, *, size, color=NAVY, space_before=18, space_after=8, bold=True):
    return _p(doc, text, size=size, bold=bold, color=color, font=HEADING_FONT,
              space_before=space_before, space_after=space_after)


def _answer_box(doc, lines: int) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    _shade(cell, "F7F9FB")
    _borders(cell, "B9C4D2", sz=8)

    label = cell.paragraphs[0]
    label.paragraph_format.space_after = Pt(2)
    run = label.add_run("YOUR ANSWER")
    run.font.size = Pt(7.5)
    run.font.bold = True
    run.font.color.rgb = MUTED
    run.font.name = BODY_FONT

    for _ in range(lines):
        para = cell.add_paragraph()
        para.paragraph_format.space_after = Pt(0)
        para.paragraph_format.space_before = Pt(0)
        run = para.add_run("")
        run.font.size = Pt(11)
    _p(doc, "", space_after=10)


def _render_ask(doc, ask: Ask) -> None:
    title = f"{ask.ref}  {ask.title}"
    para = _heading(doc, "", size=13, space_before=16, space_after=4)
    run = para.add_run(title)
    run.font.size = Pt(13)
    run.font.bold = True
    run.font.name = HEADING_FONT
    run.font.color.rgb = NAVY
    if ask.priority:
        tag = para.add_run("     PRIORITY")
        tag.font.size = Pt(8)
        tag.font.bold = True
        tag.font.color.rgb = BRASS
        tag.font.name = BODY_FONT

    need = _p(doc, "", space_after=8)
    lbl = need.add_run("What we need:  ")
    lbl.font.size = Pt(10.5)
    lbl.font.bold = True
    lbl.font.name = BODY_FONT
    lbl.font.color.rgb = INK
    val = need.add_run(ask.need)
    val.font.size = Pt(10.5)
    val.font.name = BODY_FONT
    val.font.color.rgb = INK

    for chunk in ask.why.split("\n\n"):
        _p(doc, chunk.strip(), size=10.5, space_after=7)

    if ask.background:
        for chunk in ask.background.split("\n\n"):
            for line in chunk.split("\n"):
                if line.strip():
                    _p(doc, line.strip(), size=10, color=MUTED, indent=0.22, space_after=5)

    for img, caption in ask.images:
        path = UI / img
        if not path.exists():
            _p(doc, f"[screenshot missing: {img}]", size=9, italic=True, color=BRASS)
            continue
        doc.add_picture(str(path), width=Inches(6.3))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        _p(doc, caption, size=8.5, italic=True, color=MUTED,
           align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)

    _p(doc, "Questions", size=9, bold=True, color=MUTED, space_before=4, space_after=4)
    for i, q in enumerate(ask.questions, 1):
        para = doc.add_paragraph()
        para.paragraph_format.left_indent = Inches(0.3)
        para.paragraph_format.space_after = Pt(5)
        num = para.add_run(f"{i}.  ")
        num.font.size = Pt(10.5)
        num.font.bold = True
        num.font.name = BODY_FONT
        num.font.color.rgb = NAVY
        run = para.add_run(q)
        run.font.size = Pt(10.5)
        run.font.name = BODY_FONT
        run.font.color.rgb = INK

    if ask.today:
        para = _p(doc, "", space_before=6, space_after=8)
        lbl = para.add_run("What the software does today:  ")
        lbl.font.size = Pt(9.5)
        lbl.font.bold = True
        lbl.font.italic = True
        lbl.font.color.rgb = MUTED
        lbl.font.name = BODY_FONT
        val = para.add_run(ask.today)
        val.font.size = Pt(9.5)
        val.font.italic = True
        val.font.color.rgb = MUTED
        val.font.name = BODY_FONT

    _answer_box(doc, ask.answer_lines)


def _cover(doc) -> None:
    _p(doc, "", space_after=90)
    _p(doc, "IRB EXPLORER", size=10, bold=True, color=MUTED, font=BODY_FONT, space_after=6)
    _heading(doc, "Open Questions for Subject-Matter Review", size=28,
             space_before=0, space_after=14)
    _p(doc, "Only questions that are still open. Nothing already answered is repeated here.",
       size=12, color=MUTED, space_after=40)

    for label, value in [
        ("Prepared for", "NYSPI IRB — subject-matter review"),
        ("Date", date.today().strftime("%d %B %Y")),
        ("Open asks in this packet", str(sum(len(p.asks) for p in PARTS))),
        ("Marked priority", str(sum(1 for p in PARTS for a in p.asks if a.priority))),
        ("Of those, the shortlist overleaf", str(len(PRIORITY_NOTE))),
    ]:
        para = _p(doc, "", space_after=3)
        run = para.add_run(f"{label}   ")
        run.font.size = Pt(9)
        run.font.bold = True
        run.font.color.rgb = INK
        run.font.name = BODY_FONT
        run2 = para.add_run(value)
        run2.font.size = Pt(9)
        run2.font.color.rgb = MUTED
        run2.font.name = BODY_FONT

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def _how_to_use(doc) -> None:
    _heading(doc, "How to use this", size=18, space_before=0, space_after=10)

    for text in [
        "Every question in here is one we cannot answer ourselves without guessing. "
        "Where we had to guess in order to keep building, the guess is stated under "
        "\"What the software does today\" — so if you say nothing, you know what happens.",

        "Each item has a box to write in. You can type into it, print and write on it, "
        "or ignore the boxes entirely and reply by email quoting the reference numbers. "
        "Partial answers are genuinely useful: a single line on one question is better "
        "than a complete response that takes three months.",

        "Nothing here needs you to read any code. Where a question is about something "
        "technical, we have described what it does in plain terms and asked only the "
        "part that needs your judgment.",
    ]:
        _p(doc, text, size=10.5, space_after=8)

    _heading(doc, "If you only have an hour", size=13, space_before=14, space_after=8)
    _p(doc, "Twelve asks are marked PRIORITY in the body. These seven are the "
            "shortlist within that — worth more than the rest of the document "
            "combined.", size=10, color=MUTED, space_after=8)

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for cell, text, width in zip(hdr, ["Ref", "What we need", "Why it matters"],
                                 [0.6, 2.5, 3.2]):
        _shade(cell, "EDF1F6")
        cell.width = Inches(width)
        para = cell.paragraphs[0]
        para.paragraph_format.space_after = Pt(2)
        run = para.add_run(text)
        run.font.size = Pt(9)
        run.font.bold = True
        run.font.name = BODY_FONT
        run.font.color.rgb = NAVY

    for ref, what, why in PRIORITY_NOTE:
        cells = table.add_row().cells
        for cell, text, bold, width in [
            (cells[0], ref, True, 0.6),
            (cells[1], what, False, 2.5),
            (cells[2], why, False, 3.2),
        ]:
            cell.width = Inches(width)
            para = cell.paragraphs[0]
            para.paragraph_format.space_after = Pt(2)
            run = para.add_run(text)
            run.font.size = Pt(9)
            run.font.bold = bold
            run.font.name = BODY_FONT
            run.font.color.rgb = INK if bold else MUTED

    _heading(doc, "What is deliberately not in here", size=13, space_before=16,
             space_after=8)
    for text in [
        "Anything you have already answered. The gate wording, the six letter "
        "templates, the seven review types, the document requirements matrix, the "
        "\"where to look\" guidance for each criterion, the vocabulary list, the OHRP "
        "guidance scope, the drug/device and subpart D policies, and the retention "
        "anchor are all settled and built. They are recorded in our own working "
        "document and are not repeated here.",

        "Anything paused. Post-approval oversight, the hosting decision, identity "
        "provider setup, and the choice of AI vendor were all set aside earlier and "
        "are not chased here.",
    ]:
        _p(doc, text, size=10, color=MUTED, space_after=8)

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def _crossref(doc) -> None:
    """Map each ask back to its identifier in the internal working document.

    Not for the reviewer — for whoever files the answers afterwards. Without it,
    a reply saying "yes to 2.1" cannot be matched to the item it resolves.
    """
    _heading(doc, "For our records", size=14, space_before=0, space_after=6)
    _p(doc, "Cross-reference to our internal tracking. Nothing here needs your "
            "attention.", size=9.5, color=MUTED, space_after=10)

    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ["Ref", "Internal", "Ref", "Internal"]):
        _shade(cell, "EDF1F6")
        para = cell.paragraphs[0]
        para.paragraph_format.space_after = Pt(1)
        run = para.add_run(text)
        run.font.size = Pt(8)
        run.font.bold = True
        run.font.name = BODY_FONT
        run.font.color.rgb = NAVY

    pairs = [(a.ref, a.origin or "—") for p in PARTS for a in p.asks]
    half = (len(pairs) + 1) // 2
    for left, right in zip(pairs[:half], pairs[half:] + [("", "")]):
        cells = table.add_row().cells
        for cell, text in zip(cells, [left[0], left[1], right[0], right[1]]):
            para = cell.paragraphs[0]
            para.paragraph_format.space_after = Pt(1)
            run = para.add_run(text)
            run.font.size = Pt(8)
            run.font.name = BODY_FONT
            run.font.color.rgb = MUTED


def _footer(doc) -> None:
    for section in doc.sections:
        para = section.footer.paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = para.add_run("IRB Explorer — open questions for subject-matter review")
        run.font.size = Pt(8)
        run.font.color.rgb = MUTED
        run.font.name = BODY_FONT


def build(out_path: Path) -> int:
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(10.5)
    style.font.color.rgb = INK

    for section in doc.sections:
        section.top_margin = Inches(0.9)
        section.bottom_margin = Inches(0.9)
        section.left_margin = Inches(0.95)
        section.right_margin = Inches(0.95)

    _cover(doc)
    _how_to_use(doc)

    missing_images: list[str] = []
    for part in PARTS:
        _heading(doc, part.title, size=20, space_before=0, space_after=8)
        _p(doc, part.blurb, size=10.5, color=MUTED, space_after=12)
        for ask in part.asks:
            for img, _ in ask.images:
                if not (UI / img).exists():
                    missing_images.append(img)
            _render_ask(doc, ask)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    _crossref(doc)
    _footer(doc)
    doc.save(str(out_path))

    n_asks = sum(len(p.asks) for p in PARTS)
    n_qs = sum(len(a.questions) for p in PARTS for a in p.asks)
    size_mb = out_path.stat().st_size / 1_000_000
    print(f"wrote {out_path}  ({size_mb:.1f} MB)")
    n_pri = sum(1 for p in PARTS for a in p.asks if a.priority)
    print(f"  {len(PARTS)} parts, {n_asks} asks, {n_qs} questions, "
          f"{n_pri} marked priority ({len(PRIORITY_NOTE)} on the shortlist)")
    if missing_images:
        print(f"\nWARNING — {len(missing_images)} screenshot(s) missing:")
        for img in missing_images:
            print(f"  {img}")
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="build_sme_packet")
    parser.add_argument("-o", "--out", type=Path,
                        default=REPO_ROOT / "SME_QUESTIONS.docx")
    args = parser.parse_args(argv)
    return build(args.out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
