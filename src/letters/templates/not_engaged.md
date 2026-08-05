---
template_id: not_engaged
version: v1-draft
title: "Determination — Institution Not Engaged"
applies_to_outcome: not_engaged
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - determination_date
  - analyst_name
  - rationale
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
  - lead_institution_name
sme_review_status: draft_pending_review
---

# IRB Determination — Institution Not Engaged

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
submission. While the activity meets the federal definition of
*research* and involves *human subjects*, the IRB has determined that
**this institution is not *engaged*** in the human-subjects research
under OHRP's "Guidance on Engagement of Institutions in Human Subjects
Research."

## Basis for the Determination

OHRP's engagement guidance provides that an institution is engaged in
research when its employees or agents, for the purposes of the
research, intervene or interact with living individuals, obtain
identifiable private information about them, obtain informed consent,
or receive a direct federal HHS award supporting the research.

{{ rationale }}

## What This Means

Because this institution is not engaged in the research, the IRB at
this institution **does not have jurisdiction** over the activity and
no IRB approval is required from this institution. The IRB of the
engaged institution(s){% if lead_institution_name %} — typically
{{ lead_institution_name }} —{% endif %} remains responsible for the
human-subjects oversight of the project.

This determination is **specific to the role of this institution as
described in the current submission.** If any of the following changes,
the institution's status may shift to *engaged* and IRB review must be
obtained at this institution **before** the change is implemented:

- Institutional employees begin to interact or intervene with subjects
  for research purposes.
- Institutional employees obtain identifiable private information about
  subjects.
- Institutional employees obtain informed consent of subjects.
- This institution begins to receive a direct federal HHS award for the
  research (vs. acting solely as a subrecipient with no engagement
  activity).
- The coding key for shared data becomes accessible to institutional
  investigators.

## Important Reminders

- This determination addresses **only** the IRB engagement question.
  Data-use agreements, business associate agreements (HIPAA), material
  transfer agreements, and other contractual obligations are governed
  separately. Consult the appropriate offices.
- Retain a copy of this letter for sponsor reporting, journal
  submissions, and your institutional records.

If you have questions, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This determination letter was prepared by the IRB Explorer pre-review
system and confirmed by the named analyst. Submission `{{ submission_id }}`
was determined Institution Not Engaged on {{ determination_date }}.*
