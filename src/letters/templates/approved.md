---
template_id: approved
version: v1-draft
title: "Determination — Approved"
applies_to_outcome: approved
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - determination_date
  - analyst_name
  - pathway
  - approval_period_end
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
  - approved_documents
  - continuing_review_due_date
  - rationale
sme_review_status: draft_pending_review
---

# IRB Determination — Approved

**Date:** {{ determination_date }}
**Submission ID:** {{ submission_id }}
**IRB Number:** {{ irb_number }}

**To:** {{ pi_name }}
{%- if pi_address %}
{{ pi_address }}
{%- endif %}

**Re:** {{ study_title }}

Dear {{ pi_name }},

The Institutional Review Board has reviewed and **approved** the
above-referenced research. The review was conducted under the
**{{ pathway }}** pathway pursuant to 45 CFR 46.

## Approval Period

This approval is valid through **{{ approval_period_end }}**.
{%- if continuing_review_due_date %}

A continuing review is due no later than
**{{ continuing_review_due_date }}**. You will receive reminder notices
prior to that date. Continuing review is the responsibility of the
principal investigator; if you do not submit a continuing review on
time, IRB approval **will lapse** and all research activities — including
data analysis on previously collected data — must stop until approval
is reinstated.
{%- endif %}

## What Was Approved

The following materials were reviewed and approved as submitted:

{{ approved_documents }}

Any modification to the protocol, consent forms, recruitment materials,
or any other approved document requires **IRB review and approval
before implementation.** Use the institution's amendment process for
all changes other than minor administrative corrections.

## Investigator Responsibilities

As principal investigator, you are responsible for:

- Conducting the research in accordance with the approved protocol.
- Obtaining and documenting informed consent (where applicable) prior
  to enrolling each subject.
- Promptly reporting to the IRB any **unanticipated problems** involving
  risks to subjects or others, **serious adverse events**, and any new
  information that may affect the risk/benefit assessment.
- Submitting any **amendments** for IRB review and approval before
  implementing changes.
- Submitting a **continuing review** before the approval period ends.
- Notifying the IRB when the research is **closed** or completed.

## Other Regulatory Considerations

This approval addresses only the IRB / human-subjects research
requirements under 45 CFR 46. Other regulatory requirements — HIPAA,
FDA (where applicable), institutional biosafety, conflict of interest,
and sponsor-specific obligations — are governed separately.
{%- if rationale %}

## Notes

{{ rationale }}
{%- endif %}

If you have questions, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This determination letter was prepared by the IRB Explorer pre-review
system and confirmed by the named analyst. Submission `{{ submission_id }}`
was approved on {{ determination_date }} under the {{ pathway }}
pathway.*
