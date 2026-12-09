# Test protocols

Nine real studies in eight directories — 17 documents, 350 pages — used to
exercise the review pipeline end to end against submissions nobody on this
project wrote. `OTL38/` holds two unrelated studies; see the table below.

**Why these are committed, when `tests/fixtures/**/*.pdf` is gitignored.**
The gitignored fixtures are re-downloadable: `make fixtures` fetches them from
a URL and verifies `CHECKSUMS.txt`. These were supplied directly, and no fetch
script covers them, so ignoring them would mean losing them. Each one is also
posted on ClinicalTrials.gov (see [Sources](#sources)), so a lost file can be
fetched again by hand.

## Provenance and PHI

Every document here is a **publicly posted** protocol, statistical analysis
plan, blank informed consent form, or blank HIPAA authorization, taken from
the trial's ClinicalTrials.gov record. Verified 2026-12-09: 16 of the 17 files
are byte-identical to the posted copy, and the 17th is the same document in an
earlier rendering (see [Sources](#sources)). Only 7 of the 17 print their NCT
number on page 1, so use the Sources table, not the document, to find the
registration.

Some protocols still carry the sponsor's pre-posting confidentiality legend
(for example ZipLine's "Do not copy or distribute without written permission",
On Target Laboratories' "may not be … disclosed without the prior written
consent", and the VR study's "confidential communication" statement). Those
legends predate public posting; the posted copies carry them too.

They contain **no subject data**. Consent forms and HIPAA authorizations are
blank templates: `Name of the Research Study: …`, signature lines unsigned.
Verified across all 350 pages — no SSNs, no MRNs, no dates of birth, no filled
subject-name fields. Investigator names and institutional contacts do appear;
those are public, and appear on the trial registration.

If you add a document here, check that before you do. This directory is
committed and pushed, so anything in it is published.

## What is here, and what each is good for

| Directory | Study | Exercises |
| --- | --- | --- |
| `OTL38/` (`OTL38 protocol.pdf`) | Intraoperative folate-targeted fluorescence in renal cell carcinoma (Indiana, IUSCC-0546; NCT02645409), 65p | The drug pathway, and the longest protocol in the set |
| `OTL38/` (`Prot_SAP_000.pdf`) | **A separate study, not part of OTL38:** ZipLine Medical's Zip® surgical skin closure device vs. staples after bilateral knee arthroplasty, Protocol No. 006 (NCT02460172), 31p CIP | Post-market device study |
| `invisaredfolder/` | invisa-RED IR REHAB, an FDA 510(k) clinical trial (WCG IRB #20241885; NCT06393088) — protocol + ICF | The device pathway with a real 510(k) context |
| `device protocol/` | Aerin Medical TP423, Vivaer Stylus for nasal airway obstruction (NCT03156270), 28p | Device. Note: the title page has **no text layer** — the rest does, so this is the one that exercises partial-extraction handling |
| `Bonemarrow study/` | Autologous bone marrow concentrate in knee osteochondral allograft transplantation (Rush; NCT04739930) — protocol + consent + HIPAA authorization. The protocol's text cites NCT00332254, which is a different trial it references, not this study's registration | A complete three-document submission, and the only HIPAA authorization in the set |
| `VR study/` | Virtual reality as a substitute for procedural sedation during epidural steroid injections (NCT04887285), 49p | Procedural intervention; greater than minimal risk |
| `PTSD/` | Personalizing cognitive processing therapy (VA Central IRB; NCT04407767), 44p + 12p ICF | Behavioural intervention, vulnerable population, subpart considerations |
| `PLAN study/` | Latinos' beliefs and communication about advance care planning (NCT04889144) | Social/behavioural research; equitable-selection and privacy criteria |
| `Digital intervention/` | Digital clinical hypnosis for chronic pain (NCT06050083, UW) — protocol + two ICFs | Minimal-risk digital intervention; the two-consent-form case |

Between them they cover drug, device, behavioural and social research, so the
triage classifier and all seven review pathways have something real to run
against — including the drug/device carve-outs, where a study that merely
*uses* equipment must not be pulled into the device pathway.

## Sources

Each file's posting on ClinicalTrials.gov. The download URL is
`https://cdn.clinicaltrials.gov/large-docs/<last two digits of NCT>/<NCT>/<posted file>`.

| Local file | NCT | Posted file |
| --- | --- | --- |
| `OTL38/OTL38 protocol.pdf` | NCT02645409 | `Prot_SAP_000.pdf` |
| `OTL38/Prot_SAP_000.pdf` | NCT02460172 | `Prot_SAP_000.pdf` |
| `invisaredfolder/protocol invisared.pdf` | NCT06393088 | `Prot_SAP_000.pdf` |
| `invisaredfolder/ICF_001 invisa red.pdf` | NCT06393088 | `ICF_001.pdf` |
| `device protocol/Viver.pdf` | NCT03156270 | `Prot_SAP_000.pdf` |
| `Bonemarrow study/Prot_bonemarrow.pdf` | NCT04739930 | `Prot_001.pdf` |
| `Bonemarrow study/main consent bone marrow.pdf` | NCT04739930 | `ICF_002.pdf` |
| `Bonemarrow study/HIPAA bonemarrow.pdf` | NCT04739930 | `ICF_000.pdf` |
| `VR study/Prot_VR.pdf` | NCT04887285 | `Prot_SAP_000.pdf` |
| `VR study/ICF_VR.pdf` | NCT04887285 | `ICF_001.pdf` |
| `PTSD/Protocol pTSD.pdf` | NCT04407767 | `Prot_SAP_003.pdf` (see note) |
| `PTSD/ICF_ptsd.pdf` | NCT04407767 | `ICF_001.pdf` |
| `PLAN study/Protocol PLAN.pdf` | NCT04889144 | `Prot_SAP_001.pdf` |
| `PLAN study/ICF_PLAN.pdf` | NCT04889144 | `ICF_000.pdf` |
| `Digital intervention/dig clin protocol.pdf` | NCT06050083 | `Prot_SAP_000.pdf` |
| `Digital intervention/ICF_001 dig clin.pdf` | NCT06050083 | `ICF_001.pdf` |
| `Digital intervention/ICF_002 dig clin.pdf` | NCT06050083 | `ICF_002.pdf` |

**PTSD protocol note.** The local file is the original 2025-07-17 export
(LibreOffice, 44p, text layer intact). ClinicalTrials.gov's current copy is a
2026 re-rendering of the same document: same 44 pages and content, plus an NCT
header stamp, but its text layer does not extract. It will not match
`CHECKSUMS.txt`. Keep the local file; it is the better test input.

## Checksums

```bash
cd corpus/protocols && shasum -a 256 -c CHECKSUMS.txt
```

Regenerate after adding a document:

```bash
cd corpus/protocols && find . -name "*.pdf" -print0 | sort -z \
  | xargs -0 shasum -a 256 > CHECKSUMS.txt
```
