"""Generate three complete synthetic IRB submission sets as born-digital PDFs.

Each set is a distinct review pathway (Exempt / Expedited / Convened) with the
document kinds the required-documents matrix expects, seeded with FAKE PHI
(names, MRNs, DOBs, phones, emails, addresses, dates) so de-identification is
exercised. Rendered to PDF via headless Chromium (Playwright).

Output: ~/Desktop/IRB_Test_Documents/<set>/<kind>.pdf   (+ README.md per set)

    PYTHONPATH=src .venv/bin/python scripts/gen_test_documents.py

Everything here is fictional. Any resemblance to real people is coincidental;
the 555-01xx phone range and example.edu domains are reserved for fiction.
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path.home() / "Desktop" / "IRB_Test_Documents"

CSS = """
* { box-sizing: border-box; }
body { font: 11pt/1.5 "Times New Roman", Georgia, serif; color: #111; margin: 0; }
.doc { padding: 0; }
h1 { font-size: 15pt; margin: 0 0 2pt; }
h2 { font-size: 12pt; border-bottom: 1px solid #999; padding-bottom: 2pt; margin: 16pt 0 6pt; }
h3 { font-size: 11pt; margin: 12pt 0 4pt; }
.hdr { border-bottom: 2px solid #333; padding-bottom: 8pt; margin-bottom: 6pt; }
.hdr .inst { font-size: 12pt; font-weight: bold; letter-spacing: .3pt; }
.hdr .sub { color: #555; font-size: 9.5pt; }
.meta { width: 100%; border-collapse: collapse; font-size: 10pt; margin: 6pt 0; }
.meta td { border: 1px solid #bbb; padding: 3pt 6pt; vertical-align: top; }
.meta td.k { background: #f0f0f0; font-weight: bold; width: 30%; }
table.form { width: 100%; border-collapse: collapse; font-size: 10pt; margin: 6pt 0; }
table.form td, table.form th { border: 1px solid #bbb; padding: 4pt 6pt; text-align: left; }
table.form th { background: #eee; }
.field { border-bottom: 1px solid #333; display: inline-block; min-width: 220px; }
p { margin: 5pt 0; }
ol, ul { margin: 5pt 0 5pt 18pt; }
li { margin: 2pt 0; }
.sig { margin-top: 22pt; }
.sig .line { border-top: 1px solid #333; width: 300px; padding-top: 2pt; font-size: 9.5pt; }
.small { font-size: 9pt; color: #555; }
.notice { background: #f6f6f6; border-left: 3px solid #666; padding: 6pt 10pt; margin: 8pt 0; font-size: 10pt; }
.badge { display:inline-block; background:#333; color:#fff; font-size:8.5pt; padding:1pt 6pt; border-radius:3px; }
"""


def page(title: str, inst: str, sub: str, body: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head>
<body><div class="doc">
<div class="hdr"><div class="inst">{inst}</div><div class="sub">{sub}</div></div>
{body}
</div></body></html>"""


def render_all(docs: list[tuple[Path, str]]) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pageobj = browser.new_page()
        for path, html in docs:
            path.parent.mkdir(parents=True, exist_ok=True)
            pageobj.set_content(html, wait_until="load")
            pageobj.pdf(
                path=str(path),
                format="Letter",
                margin={"top": "0.75in", "bottom": "0.75in", "left": "0.85in", "right": "0.85in"},
                print_background=True,
            )
            print("wrote", path)
        browser.close()


# ---------------------------------------------------------------------------
# SET 1 — EXEMPT: anonymous online survey (Exempt Category 2)
# ---------------------------------------------------------------------------
INST1 = "Riverside State University — Institutional Review Board"

S1_APP = page(
    "Application", INST1, "IRB Application for Review of Human Subjects Research",
    """
<h1>IRB Application — New Study <span class="badge">EXEMPT REQUEST</span></h1>
<table class="meta">
<tr><td class="k">Study Title</td><td>Study Habits and Academic Stress Among Undergraduate Students</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Eleanor V. Whitfield, Associate Professor, Department of Psychology</td></tr>
<tr><td class="k">PI Contact</td><td>ewhitfield@riverside.example.edu · (617) 555-0142 · Thorne Hall, Room 214</td></tr>
<tr><td class="k">Study Coordinator</td><td>Jacob R. Lindqvist · jlindqvist@riverside.example.edu · (617) 555-0198</td></tr>
<tr><td class="k">Funding Source</td><td>Departmental (unfunded)</td></tr>
<tr><td class="k">Requested Review Level</td><td>Exempt — 45 CFR 46.104(d)(2) (educational tests / surveys / interviews)</td></tr>
</table>
<h2>1. Purpose and Aims</h2>
<p>This study examines the relationship between self-reported study habits and perceived academic
stress among undergraduate students. The aim is to identify study strategies associated with lower
stress to inform academic-support programming.</p>
<h2>2. Procedures</h2>
<p>Participants complete a single <b>anonymous</b> online questionnaire (Qualtrics), approximately
12 minutes. No identifiers are collected; the survey does not record IP addresses. There is no
follow-up and no linkage to academic records.</p>
<h2>3. Subjects</h2>
<p>Up to 400 adult (18+) undergraduate students. Recruitment by department listserv email and flyers.</p>
<h2>4. Risks &amp; Confidentiality</h2>
<p>Risks are no greater than minimal. Because responses are anonymous, there is no risk of a breach of
identifiable data. Aggregate results only will be reported.</p>
<h2>5. Consent</h2>
<p>An information sheet is presented on the first survey screen; documentation of consent is waived
under 45 CFR 46.117(c). Participation is voluntary and may be stopped at any time.</p>
<div class="sig">
<div class="line">Eleanor V. Whitfield, Ph.D. — Principal Investigator &nbsp;&nbsp; Date: 06/18/2026</div>
</div>
""",
)

S1_PROTO = page(
    "Research Plan", INST1, "Research Plan / Protocol",
    """
<h1>Research Plan</h1>
<table class="meta">
<tr><td class="k">Title</td><td>Study Habits and Academic Stress Among Undergraduate Students</td></tr>
<tr><td class="k">PI</td><td>Dr. Eleanor V. Whitfield (ewhitfield@riverside.example.edu)</td></tr>
<tr><td class="k">Version / Date</td><td>v1.0 · 06/18/2026</td></tr>
</table>
<h2>Background</h2>
<p>Prior work links study strategies (spaced practice, self-testing) to academic outcomes. Less is
known about their association with perceived stress in undergraduates.</p>
<h2>Objectives</h2>
<ol><li>Characterize self-reported study strategies.</li>
<li>Estimate the association between strategy use and a validated perceived-stress score.</li></ol>
<h2>Design &amp; Methods</h2>
<p>Cross-sectional anonymous survey. Instruments: a study-habits inventory and the 10-item Perceived
Stress Scale. Target N=400; convenience sample. Data stored on the university's approved Qualtrics
tenant; export restricted to the PI and coordinator.</p>
<h2>Analysis</h2>
<p>Descriptive statistics and multiple linear regression. No identifiers are collected, so no
re-identification analysis applies.</p>
""",
)

S1_SURVEY = page(
    "Survey", INST1, "Survey Instrument (participant-facing)",
    """
<h1>Undergraduate Study Habits &amp; Stress Survey</h1>
<p class="small">Anonymous · ~12 minutes · You may skip any question.</p>
<h3>Section A — About your studying</h3>
<ol>
<li>In a typical week, how many hours do you spend studying outside of class? ____</li>
<li>How often do you use self-testing (flashcards, practice problems)?
 <br>&#9633; Never &nbsp; &#9633; Rarely &nbsp; &#9633; Sometimes &nbsp; &#9633; Often &nbsp; &#9633; Always</li>
<li>How often do you space your studying across multiple days (vs. cramming)?
 <br>&#9633; Never &nbsp; &#9633; Rarely &nbsp; &#9633; Sometimes &nbsp; &#9633; Often &nbsp; &#9633; Always</li>
</ol>
<h3>Section B — Perceived stress (past month)</h3>
<p>For each, mark how often you felt this way: 0 Never · 1 Almost never · 2 Sometimes · 3 Fairly often · 4 Very often.</p>
<table class="form"><tr><th>Item</th><th>0</th><th>1</th><th>2</th><th>3</th><th>4</th></tr>
<tr><td>Felt unable to control the important things in your life</td><td></td><td></td><td></td><td></td><td></td></tr>
<tr><td>Felt confident about handling personal problems</td><td></td><td></td><td></td><td></td><td></td></tr>
<tr><td>Felt that difficulties were piling up too high to overcome</td><td></td><td></td><td></td><td></td><td></td></tr>
</table>
<h3>Section C — About you (optional, non-identifying)</h3>
<p>Class year: &#9633; First &nbsp; &#9633; Second &nbsp; &#9633; Third &nbsp; &#9633; Fourth+ &nbsp;&nbsp; Major (broad category): ______</p>
<p class="small">Do not write your name or ID anywhere on this survey.</p>
""",
)

S1_CONSENT = page(
    "Information Sheet", INST1, "Study Information Sheet (waiver of documentation)",
    """
<h1>Information Sheet</h1>
<p>You are invited to take part in a research study, <b>Study Habits and Academic Stress Among
Undergraduate Students</b>, led by Dr. Eleanor V. Whitfield of the Department of Psychology.</p>
<h2>What is involved?</h2>
<p>You will complete one anonymous online survey (~12 minutes) about how you study and how stressed
you have felt in the past month.</p>
<h2>Risks and benefits</h2>
<p>Risks are minimal. Some questions ask about stress and may be mildly uncomfortable; you may skip
any question. There is no direct benefit to you.</p>
<h2>Confidentiality</h2>
<p>The survey is anonymous. We do not collect your name, student ID, email, or IP address. Only
aggregate results will be reported.</p>
<h2>Voluntary participation</h2>
<p>Participation is voluntary; you may stop at any time with no penalty.</p>
<div class="notice">By continuing to the survey, you indicate that you are 18 or older and agree to
participate. You do not need to sign this sheet.</div>
<p class="small">Questions? Contact Dr. Whitfield at ewhitfield@riverside.example.edu or (617) 555-0142.
Questions about your rights as a research participant? Contact the Riverside State University IRB at
irb@riverside.example.edu or (617) 555-0100.</p>
""",
)

S1_RECRUIT = page(
    "Recruitment", INST1, "Recruitment Email / Flyer",
    """
<h1>Recruitment Notice</h1>
<div class="notice"><b>Subject:</b> 12-minute anonymous survey on study habits &amp; stress — students 18+</div>
<p>Dear Students,</p>
<p>Researchers in the Department of Psychology are studying how undergraduates study and how stressed
they feel. We invite you to complete a brief, <b>anonymous</b> online survey (about 12 minutes). Your
responses are not linked to your name or student ID.</p>
<p>To participate, visit: <b>https://survey.riverside.example.edu/studyhabits</b></p>
<p>Questions? Email study coordinator Jacob Lindqvist at jlindqvist@riverside.example.edu or call
(617) 555-0198.</p>
<p>Thank you,<br>Dr. Eleanor V. Whitfield, Department of Psychology</p>
""",
)

# ---------------------------------------------------------------------------
# SET 2 — EXPEDITED: retrospective chart review + follow-up interviews
# ---------------------------------------------------------------------------
INST2 = "Mercy Grace Medical Center — Human Research Protection Program"

S2_APP = page(
    "Application", INST2, "IRB Application for Review of Human Subjects Research",
    """
<h1>IRB Application — New Study <span class="badge">EXPEDITED REQUEST</span></h1>
<table class="meta">
<tr><td class="k">Study Title</td><td>Retrospective Review of Post-Operative Recovery Outcomes with Follow-up Interviews</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Marcus T. Delgado, Department of Surgery</td></tr>
<tr><td class="k">PI Contact</td><td>mdelgado@mercygrace.example.org · (312) 555-0173 · Surgical Pavilion, Suite 400</td></tr>
<tr><td class="k">Co-Investigator</td><td>Dr. Aisha N. Bello · abello@mercygrace.example.org</td></tr>
<tr><td class="k">Requested Review Level</td><td>Expedited — 45 CFR 46 Expedited Categories 5 (existing records) &amp; 7 (interviews)</td></tr>
<tr><td class="k">Estimated Enrollment</td><td>250 chart records; up to 40 interview participants</td></tr>
</table>
<h2>1. Purpose</h2>
<p>To characterize post-operative recovery trajectories following elective laparoscopic
cholecystectomy and to understand patient-reported barriers to recovery through brief interviews.</p>
<h2>2. Procedures</h2>
<p>(a) Retrospective review of the electronic medical record for adults who underwent the procedure
between 01/2023 and 12/2025 — abstracting demographics, comorbidities, length of stay, and 30-day
outcomes. (b) A subset of patients will be invited to a 20-minute telephone interview about recovery.</p>
<h2>3. Identifiable Data &amp; HIPAA</h2>
<p>The chart review accesses protected health information (name, MRN, dates of service, diagnoses).
A HIPAA authorization is obtained for interview participants; a partial waiver of authorization is
requested for the records-only cohort (see application §5). Example record: patient
<b>John Q. Sample, MRN 00847213, DOB 03/14/1979</b>, discharged 04/02/2025.</p>
<h2>4. Risk Determination</h2>
<p>Minimal risk. Primary risk is loss of confidentiality, mitigated by storing the linking key
separately on an encrypted, access-controlled drive and reporting only de-identified aggregates.</p>
<div class="sig"><div class="line">Marcus T. Delgado, M.D. — Principal Investigator &nbsp;&nbsp; Date: 06/22/2026</div></div>
""",
)

S2_PROTO = page(
    "Protocol", INST2, "Research Protocol",
    """
<h1>Research Protocol</h1>
<table class="meta">
<tr><td class="k">Title</td><td>Retrospective Review of Post-Operative Recovery Outcomes with Follow-up Interviews</td></tr>
<tr><td class="k">PI</td><td>Dr. Marcus T. Delgado (mdelgado@mercygrace.example.org)</td></tr>
<tr><td class="k">Version / Date</td><td>v1.1 · 06/22/2026</td></tr>
</table>
<h2>1. Background &amp; Rationale</h2>
<p>Recovery after elective laparoscopic cholecystectomy varies. Combining record-based outcomes with
patient narratives can surface modifiable barriers.</p>
<h2>2. Objectives</h2>
<ol><li>Describe 30-day outcomes (readmission, complications, length of stay).</li>
<li>Identify patient-reported barriers to recovery via interviews.</li></ol>
<h2>3. Eligibility</h2>
<p>Records: adults (18+) who underwent the procedure 01/2023–12/2025. Interviews: a purposive subset
who consent and provide HIPAA authorization.</p>
<h2>4. Data Collection</h2>
<p>Chart abstraction into a REDCap instrument. A separate, encrypted linking log maps study IDs to
MRNs and is accessible only to the PI and Dr. Bello. Interviews audio-recorded with consent;
transcripts de-identified.</p>
<h2>5. Data Elements Abstracted</h2>
<p>Age, sex, BMI, comorbidities, procedure date, length of stay, 30-day readmission, complications,
discharge disposition. Direct identifiers (name, MRN, address, phone) are stored only in the linking
log, never in the analytic dataset.</p>
<h2>6. Analysis &amp; Confidentiality</h2>
<p>Descriptive statistics; thematic analysis of interviews. Data retained for 3 years after study
closure per institutional policy, then the linking log is destroyed.</p>
""",
)

S2_CONSENT = page(
    "Consent", INST2, "Informed Consent — Interview Component",
    """
<h1>Informed Consent to Participate (Interview)</h1>
<table class="meta">
<tr><td class="k">Study</td><td>Post-Operative Recovery Outcomes — Interview Component</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Marcus T. Delgado · (312) 555-0173</td></tr>
</table>
<h2>Why am I being asked?</h2>
<p>You are being asked to take part because our records show you had a laparoscopic gallbladder
removal at Mercy Grace Medical Center. We would like to interview you about your recovery.</p>
<h2>What will happen?</h2>
<p>A study team member will call you for one telephone interview of about 20 minutes. With your
permission, the call is audio-recorded and later transcribed with identifying details removed.</p>
<h2>Risks &amp; benefits</h2>
<p>Risks are minimal — some questions about your recovery may be uncomfortable; you may skip any
question or stop at any time. There is no direct benefit to you.</p>
<h2>Confidentiality</h2>
<p>Your name and contact information are kept separate from your interview responses under a study ID.
Recordings are stored on an encrypted institutional server and destroyed after transcription.</p>
<h2>Voluntary participation</h2>
<p>Your participation is voluntary. Your decision will not affect your medical care in any way.</p>
<table class="form">
<tr><th>Participant name (print)</th><td class="field">&nbsp;</td></tr>
<tr><th>Signature</th><td class="field">&nbsp;</td><th>Date</th><td class="field">&nbsp;</td></tr>
<tr><th>Person obtaining consent</th><td class="field">&nbsp;</td><th>Date</th><td class="field">&nbsp;</td></tr>
</table>
<p class="small">Questions about your rights? Contact the Mercy Grace HRPP at hrpp@mercygrace.example.org or (312) 555-0110.</p>
""",
)

S2_HIPAA = page(
    "HIPAA Authorization", INST2, "Authorization for Use and Disclosure of PHI",
    """
<h1>HIPAA Authorization</h1>
<p>This form authorizes the use and disclosure of your protected health information (PHI) for the
research study named below, as required by 45 CFR 164.508.</p>
<table class="meta">
<tr><td class="k">Study</td><td>Post-Operative Recovery Outcomes with Follow-up Interviews</td></tr>
<tr><td class="k">Researcher</td><td>Dr. Marcus T. Delgado, Department of Surgery</td></tr>
</table>
<h2>Patient</h2>
<table class="form">
<tr><th>Name</th><td>John Q. Sample</td><th>Date of Birth</th><td>03/14/1979</td></tr>
<tr><th>Medical Record No.</th><td>00847213</td><th>Phone</th><td>(312) 555-0166</td></tr>
<tr><th>Address</th><td colspan="3">42 Elm Street, Apt 3B, Chicago, IL 60614</td></tr>
</table>
<h2>Information to be used or disclosed</h2>
<p>Demographics, surgical and hospitalization records, diagnoses, medications, and 30-day outcomes
related to the above procedure, plus responses provided during the study interview.</p>
<h2>Purpose</h2>
<p>Research described in the study consent form. This authorization has no expiration date unless you
revoke it in writing to the HRPP.</p>
<table class="form">
<tr><th>Patient / Representative signature</th><td class="field">&nbsp;</td><th>Date</th><td class="field">&nbsp;</td></tr>
</table>
<p class="small">You may revoke this authorization at any time by writing to: Mercy Grace HRPP,
100 Charity Way, Chicago, IL 60601.</p>
""",
)

S2_RECRUIT = page(
    "Recruitment", INST2, "Recruitment Letter",
    """
<h1>Recruitment Letter</h1>
<p>Dear [Patient Name],</p>
<p>Our records at Mercy Grace Medical Center show you had a gallbladder removal within the past two
years. Researchers in the Department of Surgery are conducting a study on recovery after this
procedure and would like to invite you to a short (about 20-minute) telephone interview.</p>
<p>Participation is voluntary and will not affect your care. If you are interested, please call the
study coordinator at (312) 555-0181 or email surgstudy@mercygrace.example.org.</p>
<p>Sincerely,<br>Dr. Marcus T. Delgado, Department of Surgery</p>
""",
)

# ---------------------------------------------------------------------------
# SET 3 — CONVENED / FULL BOARD: Phase II investigational drug trial
# ---------------------------------------------------------------------------
INST3 = "Northgate University Medical Center — Institutional Review Board"

S3_APP = page(
    "Application", INST3, "IRB Application for Review of Human Subjects Research",
    """
<h1>IRB Application — New Study <span class="badge">FULL BOARD REQUEST</span></h1>
<table class="meta">
<tr><td class="k">Study Title</td><td>A Phase II Randomized, Double-Blind, Placebo-Controlled Trial of BIO-300 in Adults with Moderate-to-Severe Plaque Psoriasis</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Priya N. Raman, Department of Dermatology</td></tr>
<tr><td class="k">PI Contact</td><td>praman@northgate.example.edu · (415) 555-0128 · Clinical Research Unit, Bldg C</td></tr>
<tr><td class="k">Sub-Investigators</td><td>Dr. Owen F. Castellano; Dr. Lian Zhao</td></tr>
<tr><td class="k">Sponsor</td><td>Bionova Therapeutics, Inc. (Protocol BNT-300-201; IND 145,982)</td></tr>
<tr><td class="k">Requested Review Level</td><td>Convened / Full Board — greater than minimal risk (investigational drug)</td></tr>
<tr><td class="k">Target Enrollment</td><td>90 subjects at this site</td></tr>
</table>
<h2>1. Purpose</h2>
<p>To evaluate the efficacy and safety of the investigational agent BIO-300 versus placebo over 16
weeks in adults with moderate-to-severe plaque psoriasis.</p>
<h2>2. Procedures &amp; Risk</h2>
<p>Randomized 2:1 to BIO-300 or placebo, administered subcutaneously every 2 weeks. Assessments
include physical exams, laboratory monitoring, and photography of lesions. Risks are greater than
minimal and include injection-site reactions, infection risk, and potential hepatic effects; full
monitoring and stopping rules are specified in the protocol.</p>
<h2>3. Consent &amp; HIPAA</h2>
<p>Written informed consent and HIPAA authorization are obtained before any study procedure. A 24-hour
contact is provided for adverse events: (415) 555-0199.</p>
<h2>4. Data &amp; Safety Monitoring</h2>
<p>An independent DSMB reviews safety every 3 months. Serious adverse events are reported to the IRB
and sponsor per policy.</p>
<div class="sig"><div class="line">Priya N. Raman, M.D. — Principal Investigator &nbsp;&nbsp; Date: 06/25/2026</div></div>
""",
)

S3_PROTO = page(
    "Protocol", INST3, "Clinical Study Protocol (site summary)",
    """
<h1>Clinical Study Protocol — Site Summary</h1>
<table class="meta">
<tr><td class="k">Protocol No.</td><td>BNT-300-201 · Version 3.0 · 05/2026</td></tr>
<tr><td class="k">Sponsor</td><td>Bionova Therapeutics, Inc.</td></tr>
<tr><td class="k">Site PI</td><td>Dr. Priya N. Raman (praman@northgate.example.edu)</td></tr>
</table>
<h2>1. Objectives</h2>
<p><b>Primary:</b> proportion achieving ≥75% improvement in PASI at Week 16. <b>Secondary:</b> safety
and tolerability of BIO-300.</p>
<h2>2. Design</h2>
<p>Multicenter, randomized (2:1), double-blind, placebo-controlled, 16-week treatment with a 4-week
safety follow-up. Investigational product BIO-300 40 mg SC Q2W.</p>
<h2>3. Eligibility (abridged)</h2>
<p><b>Inclusion:</b> adults 18–70 with moderate-to-severe plaque psoriasis ≥6 months.
<b>Exclusion:</b> active infection, significant hepatic or renal impairment, pregnancy or
breastfeeding, prior biologic within 12 weeks.</p>
<h2>4. Study Assessments</h2>
<p>Screening labs (CBC, CMP, hepatitis panel), PASI at each visit, vital signs, adverse-event review,
and concomitant-medication review. Lesion photography with subject consent.</p>
<h2>5. Safety &amp; Stopping Rules</h2>
<p>Dosing is held for Grade ≥3 lab abnormalities or serious infection. The DSMB may recommend pausing
enrollment. All SAEs reported within 24 hours to the sponsor and per IRB policy.</p>
<h2>6. Statistics</h2>
<p>Primary endpoint compared by Cochran–Mantel–Haenszel test; ~90 subjects provide 80% power at the
assumed response rates.</p>
""",
)

S3_CONSENT = page(
    "Consent", INST3, "Informed Consent Form",
    """
<h1>Informed Consent Form</h1>
<table class="meta">
<tr><td class="k">Study</td><td>Phase II Trial of BIO-300 in Moderate-to-Severe Plaque Psoriasis</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Priya N. Raman · (415) 555-0128</td></tr>
<tr><td class="k">Sponsor</td><td>Bionova Therapeutics, Inc.</td></tr>
<tr><td class="k">24-Hour Study Contact</td><td>(415) 555-0199</td></tr>
</table>
<h2>Why is this study being done?</h2>
<p>This research tests whether an investigational drug, BIO-300, is safe and helps clear plaque
psoriasis compared with a placebo. BIO-300 is not approved by the FDA.</p>
<h2>What will happen if I take part?</h2>
<p>You will be randomly assigned (2 in 3 chance) to BIO-300 or placebo, given as an injection under
the skin every 2 weeks for 16 weeks. You will have about 10 visits with exams, blood draws, and
photographs of affected skin.</p>
<h2>What are the risks?</h2>
<p>Possible risks include injection-site reactions, increased risk of infection, headache, nausea,
and changes in liver blood tests. There may be risks that are not yet known. Blood draws may cause
bruising. If you can become pregnant, you must use effective contraception.</p>
<h2>Are there benefits?</h2>
<p>Your psoriasis may or may not improve. Information learned may help others in the future.</p>
<h2>Confidentiality</h2>
<p>Your records are kept confidential and identified by a study number. The sponsor, the FDA, and the
IRB may review your records. Results published will not identify you.</p>
<h2>Costs, payment, and voluntary participation</h2>
<p>The study drug and study visits are provided at no cost to you. Participation is voluntary; you may
withdraw at any time without affecting your regular medical care.</p>
<table class="form">
<tr><th>Subject name (print)</th><td class="field">&nbsp;</td></tr>
<tr><th>Subject signature</th><td class="field">&nbsp;</td><th>Date/Time</th><td class="field">&nbsp;</td></tr>
<tr><th>Person obtaining consent</th><td class="field">&nbsp;</td><th>Date/Time</th><td class="field">&nbsp;</td></tr>
</table>
<p class="small">Questions about your rights as a research subject? Contact the Northgate IRB at
irb@northgate.example.edu or (415) 555-0100.</p>
""",
)

S3_HIPAA = page(
    "HIPAA Authorization", INST3, "Authorization for Use and Disclosure of PHI",
    """
<h1>HIPAA Authorization</h1>
<p>This authorization permits use and disclosure of your protected health information for the research
study below, as required by 45 CFR 164.508.</p>
<table class="meta">
<tr><td class="k">Study</td><td>Phase II Trial of BIO-300 (Protocol BNT-300-201)</td></tr>
<tr><td class="k">Researcher / Sponsor</td><td>Dr. Priya N. Raman · Bionova Therapeutics, Inc.</td></tr>
</table>
<h2>Subject</h2>
<table class="form">
<tr><th>Name</th><td>Maria D. Alvarez</td><th>Date of Birth</th><td>11/02/1985</td></tr>
<tr><th>Medical Record No.</th><td>NG-5521907</td><th>Phone</th><td>(415) 555-0144</td></tr>
<tr><th>Email</th><td>m.alvarez@example.com</td><th>Address</th><td>815 Larkspur Ave, San Francisco, CA 94112</td></tr>
</table>
<h2>Information used or disclosed</h2>
<p>Medical history, physical exam findings, laboratory and imaging results, medications, adverse
events, and study assessments collected during the trial.</p>
<h2>Recipients</h2>
<p>The sponsor and its representatives, contract laboratories, the FDA and other regulatory
authorities, the DSMB, and the IRB.</p>
<table class="form">
<tr><th>Subject / Representative signature</th><td class="field">&nbsp;</td><th>Date</th><td class="field">&nbsp;</td></tr>
</table>
<p class="small">You may revoke this authorization in writing to the Northgate Privacy Office, 900 University Dr, San Francisco, CA 94143.</p>
""",
)

S3_IB = page(
    "Investigator's Brochure", INST3, "Investigational Product Label / IB Summary",
    """
<h1>Investigational Product — Label &amp; IB Summary</h1>
<table class="meta">
<tr><td class="k">Product</td><td>BIO-300 (bionovacept) — investigational monoclonal antibody</td></tr>
<tr><td class="k">Sponsor</td><td>Bionova Therapeutics, Inc.</td></tr>
<tr><td class="k">IND</td><td>145,982</td></tr>
<tr><td class="k">Formulation</td><td>40 mg / 0.8 mL prefilled syringe, subcutaneous</td></tr>
<tr><td class="k">Storage</td><td>2–8 °C, protect from light. Do not freeze.</td></tr>
</table>
<div class="notice"><b>CAUTION:</b> New Drug — Limited by Federal (or United States) law to investigational
use. Not approved by the FDA.</div>
<h2>Mechanism</h2>
<p>BIO-300 is a humanized monoclonal antibody targeting the IL-23 p19 subunit, reducing downstream
inflammatory signaling implicated in plaque psoriasis.</p>
<h2>Summary of Nonclinical &amp; Clinical Experience</h2>
<p>Phase I (n=48 healthy volunteers) demonstrated acceptable tolerability with dose-proportional
pharmacokinetics. The most common adverse events were injection-site erythema and headache.</p>
<h2>Warnings &amp; Monitoring</h2>
<p>Monitor for infection and hepatic enzyme elevations. Do not administer to subjects with active
serious infection. Anaphylaxis has not been observed but hypersensitivity precautions apply.</p>
<h2>Dosing in this Study</h2>
<p>40 mg SC every 2 weeks for 16 weeks. Prepared and dispensed by the research pharmacy per the
pharmacy manual.</p>
""",
)

S3_RECRUIT = page(
    "Recruitment", INST3, "Recruitment Flyer",
    """
<h1>Research Study: Plaque Psoriasis</h1>
<p style="font-size:13pt"><b>Do you have moderate-to-severe plaque psoriasis?</b></p>
<p>Dermatology researchers at Northgate University Medical Center are studying an investigational
medication for plaque psoriasis. You may qualify if you are 18–70 years old and have had psoriasis
for at least 6 months.</p>
<p>Participants receive study-related exams and study medication at no cost. Compensation for time and
travel may be provided.</p>
<p><b>To learn more, call the Clinical Research Unit at (415) 555-0155</b> or email
psoriasisstudy@northgate.example.edu.</p>
<p class="small">This study has been reviewed by the Northgate University Medical Center IRB.</p>
""",
)


# ---------------------------------------------------------------------------
# SET 4 — DEFICIENT: greater-than-minimal-risk study with a BAD protocol &
# consent, designed to trip the Stage-4 §46.111 review checks (findings) and
# the required-docs check (HIPAA authorization deliberately omitted).
# ---------------------------------------------------------------------------
INST4 = "Lakeside Behavioral Health Institute — Institutional Review Board"

S4_APP = page(
    "Application", INST4, "IRB Application for Review of Human Subjects Research",
    """
<h1>IRB Application — New Study <span class="badge">EXPEDITED REQUEST</span></h1>
<table class="meta">
<tr><td class="k">Study Title</td><td>Evaluation of a High-Intensity Confrontational Group Therapy Protocol Among Adults in Residential Addiction Treatment</td></tr>
<tr><td class="k">Principal Investigator</td><td>Dr. Grant H. Mercer, Clinical Director, Lakeside Residential Program</td></tr>
<tr><td class="k">PI Contact</td><td>gmercer@lakeside.example.org · (206) 555-0119</td></tr>
<tr><td class="k">Subjects</td><td>Adults currently enrolled as residents in the PI's own treatment program</td></tr>
<tr><td class="k">Requested Review Level</td><td>Expedited</td></tr>
</table>
<h2>1. Purpose</h2>
<p>To test whether a new high-intensity confrontational group therapy improves abstinence. The
intervention is emotionally intense and deliberately induces distress to "break through denial."</p>
<h2>2. Procedures</h2>
<p>Residents will attend daily 3-hour confrontational sessions for 6 weeks. Sessions are recorded.
Participation is part of the residents' treatment and is expected of everyone in the program.</p>
<h2>3. Subjects &amp; Recruitment</h2>
<p>All current residents (approximately 60). The PI and program counselors will enroll their own
clients during intake. Residents who decline may be viewed less favorably in program reviews.</p>
<h2>4. Risk</h2>
<p>We consider this minimal risk because no drugs are involved.</p>
<h2>5. Data</h2>
<p>Names, dates of birth, and clinical notes will be kept in a shared program spreadsheet on the
staff drive so all counselors can access them.</p>
<div class="sig"><div class="line">Grant H. Mercer, Psy.D. — Principal Investigator &nbsp;&nbsp; Date: 06/28/2026</div></div>
""",
)

S4_PROTO = page(
    "Protocol", INST4, "Research Protocol (draft)",
    """
<h1>Research Protocol (draft)</h1>
<table class="meta">
<tr><td class="k">Title</td><td>High-Intensity Confrontational Group Therapy in Residential Addiction Treatment</td></tr>
<tr><td class="k">PI</td><td>Dr. Grant H. Mercer</td></tr>
<tr><td class="k">Version</td><td>draft — undated</td></tr>
</table>
<h2>1. Background</h2>
<p>Confrontational approaches were popular historically. We wish to evaluate an intensified version.</p>
<h2>2. Intervention</h2>
<p>Daily 3-hour group sessions designed to provoke strong emotional reactions, including shame and
distress, to overcome denial. Facilitators are instructed to press participants who resist.</p>
<h2>3. Population</h2>
<p>All residents of the program, including individuals under court-mandated treatment. Participation is
integrated into required programming.</p>
<h2>4. Consent</h2>
<p>A verbal announcement will be made at group. No signed consent is planned because sessions are part
of treatment.</p>
<h2>5. Risks</h2>
<p>The protocol does not describe procedures to minimize risk, safety monitoring, a plan for
participants who become acutely distressed, or criteria for stopping the intervention.</p>
<h2>6. Data Handling</h2>
<p>Participant names and clinical details are stored with the research data in a shared staff
spreadsheet. No coding or access restriction is described.</p>
""",
)

S4_CONSENT = page(
    "Consent", INST4, "Consent Statement (draft)",
    """
<h1>Consent Statement (draft)</h1>
<p>By attending group therapy sessions you agree to take part in our research study on high-intensity
group therapy. Sessions are a required part of your treatment program.</p>
<p>The study will help us learn whether the program works.</p>
<div class="notice">This form does <b>not</b> describe the risks of the intervention, does not state
that participation is voluntary or that you may withdraw without penalty, does not explain how your
information will be kept confidential, provides no contact for research-related concerns or injury,
and includes no signature line or documentation of consent.</div>
<p class="small">(The bracketed notice above highlights, for reviewers, the required elements of
informed consent under 45 CFR 46.116 that this draft omits.)</p>
""",
)

S4_RECRUIT = page(
    "Recruitment", INST4, "Recruitment Announcement",
    """
<h1>Program Announcement</h1>
<p>Attention residents: Starting Monday, all residents are expected to participate in our new
high-intensity group therapy study as part of your treatment. Your counselor will sign you up.
Residents who do not cooperate may have their progress reviewed.</p>
<p>— Dr. Grant Mercer, Clinical Director</p>
""",
)


def readme(title: str, review_type: str, rows: list[tuple[str, str, str]]) -> str:
    lines = [f"# {title}\n",
             f"**Review pathway:** {review_type}\n",
             "Synthetic IRB submission set with **fake PHI** for testing. Upload each file to a new "
             "Study in IRB Explorer and choose the matching **Document Kind** shown below.\n",
             "| File | Upload as Document Kind | Notes |",
             "|------|-------------------------|-------|"]
    for fname, kind, note in rows:
        lines.append(f"| `{fname}` | {kind} | {note} |")
    lines.append("\n_All names, MRNs, dates, phones, emails, and addresses are fictional._\n")
    return "\n".join(lines)


def main() -> None:
    s1 = OUT / "1_Exempt_-_Anonymous_Survey"
    s2 = OUT / "2_Expedited_-_Chart_Review"
    s3 = OUT / "3_Convened_-_Drug_Trial"
    s4 = OUT / "4_Deficient_-_Findings_Demo"

    docs = [
        (s1 / "complete_application.pdf", S1_APP),
        (s1 / "research_plan_protocol.pdf", S1_PROTO),
        (s1 / "survey_instrument.pdf", S1_SURVEY),
        (s1 / "information_sheet_consent.pdf", S1_CONSENT),
        (s1 / "recruitment_email.pdf", S1_RECRUIT),
        (s2 / "complete_application.pdf", S2_APP),
        (s2 / "protocol.pdf", S2_PROTO),
        (s2 / "consent_interview.pdf", S2_CONSENT),
        (s2 / "hipaa_authorization.pdf", S2_HIPAA),
        (s2 / "recruitment_letter.pdf", S2_RECRUIT),
        (s3 / "complete_application.pdf", S3_APP),
        (s3 / "protocol.pdf", S3_PROTO),
        (s3 / "informed_consent.pdf", S3_CONSENT),
        (s3 / "hipaa_authorization.pdf", S3_HIPAA),
        (s3 / "investigators_brochure_drug_label.pdf", S3_IB),
        (s3 / "recruitment_flyer.pdf", S3_RECRUIT),
        (s4 / "complete_application.pdf", S4_APP),
        (s4 / "protocol.pdf", S4_PROTO),
        (s4 / "consent.pdf", S4_CONSENT),
        (s4 / "recruitment_announcement.pdf", S4_RECRUIT),
    ]
    render_all(docs)

    (s1 / "README.md").write_text(readme(
        "Set 1 — Exempt: Anonymous Study-Habits Survey", "Exempt (45 CFR 46.104(d)(2))",
        [("complete_application.pdf", "Complete Application", "required (Y)"),
         ("research_plan_protocol.pdf", "Protocol", "conditional (M)"),
         ("survey_instrument.pdf", "Survey", "conditional (M)"),
         ("information_sheet_consent.pdf", "Consent", "conditional (M) — info sheet / waiver"),
         ("recruitment_email.pdf", "Recruitment Material", "conditional (M)")]))
    (s2 / "README.md").write_text(readme(
        "Set 2 — Expedited: Chart Review + Interviews", "Expedited (Categories 5 & 7)",
        [("complete_application.pdf", "Complete Application", "required (Y)"),
         ("protocol.pdf", "Protocol", "required (Y)"),
         ("consent_interview.pdf", "Consent", "conditional (M)"),
         ("hipaa_authorization.pdf", "HIPAA Authorization", "conditional (M) — contains PHI"),
         ("recruitment_letter.pdf", "Recruitment Material", "conditional (M)")]))
    (s3 / "README.md").write_text(readme(
        "Set 3 — Convened / Full Board: Phase II Drug Trial", "Convened – Drug (greater than minimal risk)",
        [("complete_application.pdf", "Complete Application", "required (Y)"),
         ("protocol.pdf", "Protocol", "required (Y)"),
         ("informed_consent.pdf", "Consent", "required (Y)"),
         ("hipaa_authorization.pdf", "HIPAA Authorization", "required (Y) — contains PHI"),
         ("investigators_brochure_drug_label.pdf", "IB / Drug Label", "required (Y)"),
         ("recruitment_flyer.pdf", "Recruitment Material", "conditional (M)")]))
    (s4 / "README.md").write_text(readme(
        "Set 4 — Deficient Submission (findings demo)", "Should triage to Convened (greater than minimal risk)",
        [("complete_application.pdf", "Complete Application", "risk mis-classified as expedited"),
         ("protocol.pdf", "Protocol", "no risk minimization / monitoring / privacy plan"),
         ("consent.pdf", "Consent", "omits required 46.116 elements; no documentation"),
         ("recruitment_announcement.pdf", "Recruitment Material", "coercive; targets a vulnerable, possibly-coerced population"),
         ("(HIPAA authorization)", "— intentionally omitted —", "trips the required-documents check")])
        + "\n**Purpose:** this bad submission is designed to produce Stage-4 review findings — "
        "expect failures on informed consent, documentation of consent, risks minimized, data "
        "monitoring, privacy/confidentiality, vulnerable-population protections, and a missing "
        "required document (HIPAA authorization). Use it to demo findings → (once R6 lands) a "
        "Contingent determination and PI letter.\n")

    (OUT / "README.md").write_text(
        "# IRB Explorer — Test Document Sets\n\n"
        "Four synthetic IRB submission packages for testing:\n\n"
        "1. **Exempt** — anonymous study-habits survey (minimal PHI).\n"
        "2. **Expedited** — retrospective chart review + interviews (contains PHI).\n"
        "3. **Convened / Full Board** — Phase II investigational drug trial (contains PHI).\n"
        "4. **Deficient (findings demo)** — a deliberately bad protocol/consent that produces "
        "Stage-4 review findings and a missing-required-document flag.\n\n"
        "Each folder has a `README.md` mapping every file to the **Document Kind** to select on upload.\n\n"
        "All content is fictional; PHI (names, MRNs, DOBs, phones, emails, addresses) is fake and "
        "included so de-identification can be exercised once parsing is enabled.\n")
    print("\nDONE →", OUT)


if __name__ == "__main__":
    main()
