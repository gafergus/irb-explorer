---
template_id: deferred_disapproved
version: v1-draft
title: "Determination — Deferred or Disapproved"
applies_to_outcome:
  - deferred
  - disapproved
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - determination_date
  - analyst_name
  - pathway
  - outcome
  - rationale
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
  - resubmission_due_date
  - reconsideration_window_days
sme_review_status: draft_pending_review
---

# IRB Determination — {{ outcome|title }}

**Date:** {{ determination_date }}
**Submission ID:** {{ submission_id }}
**IRB Number:** {{ irb_number }}

**To:** {{ pi_name }}
{%- if pi_address %}
{{ pi_address }}
{%- endif %}

**Re:** {{ study_title }}

Dear {{ pi_name }},

The Institutional Review Board has reviewed the above-referenced
research under the **{{ pathway }}** pathway. The IRB has determined
that the study is **{{ outcome }}** at this time.

**You may not begin or continue any research activity under this
study.** This applies to all enrollment, intervention, data collection,
and data analysis on data collected for this study.

## Basis for the Determination

The IRB's review identified the following concerns:

{{ rationale }}

## What Happens Next

{% if outcome == 'deferred' -%}
This determination is *deferred*, meaning the IRB has not made a final
decision and additional information or substantial revision is required
before the IRB can complete its review. You may submit a **revised
version of the study** addressing the concerns above. Please submit
your revised submission by **{{ resubmission_due_date }}**.

A deferred determination is not a final disapproval. The IRB recognizes
that the science or the proposed protections may be salvageable with
revision. Please address each concern thoroughly in your revised
submission.
{%- elif outcome == 'disapproved' -%}
This determination is *disapproved*, meaning the IRB has concluded that
the criteria for approval at 45 CFR 46.111 cannot be satisfied as the
study is currently designed.

If you believe the IRB's determination is based on a misunderstanding
of the protocol or the proposed protections, you may request
reconsideration in writing within **{{ reconsideration_window_days }}
days** of the date of this letter. A request for reconsideration
should specifically address each concern raised above and provide
evidence or argument for why the IRB's interpretation should be
revised.

You may also submit a **substantively redesigned study** addressing the
concerns above. A substantively redesigned study is a new submission
and will receive a new submission ID.
{%- endif %}

If you have questions or wish to discuss this determination before
deciding how to proceed, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This determination letter was prepared by the IRB Explorer pre-review
system and confirmed by the named analyst. Submission `{{ submission_id }}`
was {{ outcome }} on {{ determination_date }} under the {{ pathway }}
pathway.*
