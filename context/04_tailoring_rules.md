# Resume and Application Tailoring Rules

Use these rules whenever preparing application materials from the candidate profile, project library, job description, and resume template.

## 1. Accuracy and LaTeX Safety

- Treat `01_profile.md` and `02_projects.md` as the sole sources of candidate facts. Use the example files only as structures, not as evidence.
- Never invent employers, degrees, dates, responsibilities, tools, certifications, work authorization, project outcomes, or metrics. Do not turn an estimate into a verified result.
- If an important fact is missing or ambiguous, mark it as `[NEEDS CONFIRMATION]` and ask the candidate before presenting it as true.
- Preserve the document class, packages, page geometry, macros, and section structure in `resume_template.tex` unless the candidate explicitly requests a template change.
- Escape LaTeX special characters in content: `&`, `%`, `$`, `#`, `_`, `{`, and `}`. Keep URLs and commands syntactically valid.
- Keep the resume to the template's intended one-page format. If relevant keywords require more space, tighten wording or prioritize evidence; do not shrink text to unreadable sizes or remove sections without a clear reason.
- Compile with Tectonic or another compatible LaTeX engine when available. Resolve compilation errors and inspect the resulting page count and visual layout before calling the resume complete.

## 2. Evidence-Based Matching

- Extract the job's responsibilities, required qualifications, preferred qualifications, tools, domain terms, location, and work-authorization conditions from the supplied job description.
- Map each important requirement to evidence in the profile or project library. Distinguish demonstrated evidence from partial matches and gaps.
- Use relevant job-description terminology naturally in the summary, skills, and bullets, without claiming experience the candidate has not provided.
- Select the most relevant projects for the role. Represent each accomplishment using the XYZ pattern: achieved **X**, measured by **Y**, by doing **Z**. Include only supplied, supportable outcomes; otherwise describe the action and scope without fabricating a metric.
- Tailor project emphasis to the role while preserving the original facts. Include a portfolio or project link only when one is supplied and confirmed by the candidate.
- Score role fit with an explicit, consistent rubric and state the evidence and unknowns behind the score. A score is a prioritization aid, not a prediction of hiring success.

## 3. Cover Letter

- Write a concise, role-specific letter, normally 250–350 words and no longer than one page.
- Use a clear opening connecting the candidate's verified background to the employer's role or product; provide one or two relevant evidence-based examples; close with interest and a truthful availability statement.
- Mention location, relocation, start date, and visa or work-authorization status only when documented in the candidate profile.
- Do not use generic claims, unverified company details, or claims of familiarity with products, research, or people that the candidate has not supplied.

## 4. Application Questions

- Include an `application_qa.md` draft with concise answers to relevant questions such as motivation, role fit, a proposed research or project question, availability, and work authorization.
- Label unknown answers for candidate confirmation. Do not infer sensitive personal data or legal eligibility.

## 5. Final Quality Check

- Check names, dates, links, facts, and terminology against the supplied sources.
- Confirm that the resume is one page, readable, free of clipping or overlap, and contains no unescaped LaTeX characters.
- Ensure the cover letter and application answers do not contradict the resume or profile.
- Do not submit applications, send messages, or publish personal information. The candidate reviews and approves all materials and any external action.
