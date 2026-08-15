# Test protocols

Eight real study packets — 17 documents, 350 pages — used to exercise the
review pipeline end to end against submissions nobody on this project wrote.

**Why these are committed, when `tests/fixtures/**/*.pdf` is gitignored.**
The gitignored fixtures are re-downloadable: `make fixtures` fetches them from
a URL and verifies `CHECKSUMS.txt`. These were supplied directly and have no
fetch script, so ignoring them would mean losing them. `CHECKSUMS.txt` is
still tracked, so corruption is detectable even though re-download is not.

## Provenance and PHI

Every document here is a **publicly posted** protocol, statistical analysis
plan, blank informed consent form, or blank HIPAA authorization — the kind of
document sponsors post to ClinicalTrials.gov alongside results. Most carry
their NCT number on the first page.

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
| `OTL38/` | Intraoperative folate-targeted fluorescence in renal cell carcinoma (Indiana, IUSCC-0546), 65p + the Zip surgical skin closure CIP, 31p | The drug pathway, and the longest protocol in the set |
| `invisaredfolder/` | invisa-RED IR REHAB, an FDA 510(k) clinical trial (WCG IRB #20241885) | The device pathway with a real 510(k) context |
| `device protocol/` | Aerin Medical TP423, 28p | Device. Note: the title page has **no text layer** — the rest does, so this is the one that exercises partial-extraction handling |
| `Bonemarrow study/` | Autologous bone marrow concentrate in knee osteochondral allograft transplantation (Rush) — protocol + consent + HIPAA authorization | A complete three-document submission, and the only HIPAA authorization in the set |
| `VR study/` | Virtual reality as a substitute for procedural sedation during epidural steroid injections (NCT04887285), 49p | Procedural intervention; greater than minimal risk |
| `PTSD/` | Personalizing cognitive processing therapy (44p + 12p ICF) | Behavioural intervention, vulnerable population, subpart considerations |
| `PLAN study/` | Latinos' beliefs and communication about advance care planning (NCT04889144) | Social/behavioural research; equitable-selection and privacy criteria |
| `Digital intervention/` | Digital clinical hypnosis for chronic pain (NCT06050083, UW) — protocol + two ICFs | Minimal-risk digital intervention; the two-consent-form case |

Between them they cover drug, device, behavioural and social research, so the
triage classifier and all seven review pathways have something real to run
against — including the drug/device carve-outs, where a study that merely
*uses* equipment must not be pulled into the device pathway.

## Checksums

```bash
cd corpus/protocols && shasum -a 256 -c CHECKSUMS.txt
```

Regenerate after adding a document:

```bash
cd corpus/protocols && find . -name "*.pdf" -print0 | sort -z \
  | xargs -0 shasum -a 256 > CHECKSUMS.txt
```
