---
template_id: pi_clarification
version: v1-draft
title: "Request for Clarification"
applies_to_outcome: null
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - request_date
  - analyst_name
  - questions
  - question_count
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
sme_review_status: draft_pending_review
---

{# Stage 4, not Stage 5. This letter is sent while the review is still open:
   the analyst has questions on specific findings and needs answers before a
   determination can be made. It carries no determination and no stipulations,
   because none has been decided — saying otherwise would tell the
   investigator the Board has concluded something it has not.

   Register follows the SME's four verbatim exemplars: state what is unclear,
   then ask, addressed to the investigator in the second person, naming the
   document to change. -#}

# Request for Clarification

**Date:** {{ request_date }}
**Submission ID:** {{ submission_id }}
{%- if irb_number %}
**IRB Number:** {{ irb_number }}
{%- endif %}

**To:** {{ pi_name }}
{%- if pi_address %}
{{ pi_address }}
{%- endif %}

**Re:** {{ study_title }}

Dear {{ pi_name }},

The Institutional Review Board is reviewing the above-referenced research.
Before the review can be completed, we need clarification on the
{{ question_count }} item{{ '' if question_count == 1 else 's' }} below.

**This letter is not a determination.** No decision has been made on your
submission, and nothing here should be read as approval, disapproval, or a
required change to your study.

## Items Requiring Clarification

{{ questions }}

## Submitting Your Response

Please respond to each item in the same numbered order. Where an item asks
for a change to a study document, attach the revised document with the
changes clearly marked.

If an item is unclear, or you believe it rests on a misreading of your
submission, please contact the IRB office — we would rather resolve that in
a conversation than in writing.

## What Happens Next

The review resumes when your response is received. Once the IRB has what it
needs, the submission proceeds to determination, and you will receive a
determination letter at that point.

Sincerely,

{{ analyst_name }}
Institutional Review Board
