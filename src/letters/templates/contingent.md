---
template_id: contingent
version: v1-draft
title: "Determination — Contingent Approval"
applies_to_outcome: contingent
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - determination_date
  - analyst_name
  - pathway
  - stipulations
  - stipulation_count
  - response_due_date
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
  - rationale
sme_review_status: draft_pending_review
---

# IRB Determination — Contingent Approval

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
research under the **{{ pathway }}** pathway and has determined that the
study is **approvable contingent on satisfactory response** to the
stipulations below. Final approval will be issued once the IRB confirms
that all stipulations have been adequately addressed.

**You may not begin (or continue, if applicable) any research activity
under this study until you receive a final approval letter from the
IRB.**

## Stipulations Requiring Response

The following items must be addressed before final approval is granted:

{{ stipulations }}

## Submitting Your Response

Please submit your response through the institution's amendment /
revision process by **{{ response_due_date }}**. Your response should:

- Address **each** stipulation individually, in the same numbered order
  as above.
- Provide revised study documents (protocol, consent form, recruitment
  materials, etc.) as needed, with changes tracked or otherwise clearly
  marked.
- Include a brief cover memo explaining how each stipulation has been
  resolved.

If you cannot meet a stipulation as written or believe a stipulation
rests on an incorrect premise, please contact the IRB office before
submitting your response. We are happy to discuss.

## What Happens Next

When the IRB receives your response, an analyst will review it for
adequacy. If the response is satisfactory, the IRB will issue a final
**Approval** letter and you may begin (or resume) research activities.
If the response is not satisfactory, the IRB may issue additional
stipulations or move the submission to a different determination.
{%- if rationale %}

## Notes

{{ rationale }}
{%- endif %}

If you have questions, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This contingent-approval letter was prepared by the IRB Explorer
pre-review system and confirmed by the named analyst. Submission
`{{ submission_id }}` received contingent approval on {{ determination_date }}
under the {{ pathway }} pathway. {{ stipulation_count }} stipulations
require response.*
