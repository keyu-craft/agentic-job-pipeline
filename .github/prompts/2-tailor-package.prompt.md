---
name: 2-tailor-package
description: Retrieve and assess a job description, then prepare a truthful tailored LaTeX resume and application package.
argument-hint: "[job URL or company and role]"
---

Run Stages 2 and 3 of `.github/copilot-instructions.md` for this role: $ARGUMENTS

Use the original job listing as the source for role requirements. Fetch it with the configured Firecrawl or Tavily tools when available. If the URL or full job description is missing or cannot be retrieved, ask the user to provide it; do not infer missing requirements.

Before creating application documents:

1. Read `context/01_profile.md`, `context/02_projects.md`, `context/04_tailoring_rules.md`, and `context/resume_template.tex`. Treat missing facts as unknown and ask about material gaps.
2. Return a 0–100 fit score using the rubric in `.github/copilot-instructions.md`, with evidence, gaps, and unknowns.
3. If the user has not selected or confirmed the role for tailoring, present the assessment and ask whether to proceed.

After confirmation, create a new folder at `applications/<company>-<role>/` (use a safe, lowercase slug and do not overwrite existing files) containing:

- `resume.tex`: A one-page, role-tailored copy of the supplied template, using only verified candidate facts.
- `cover_letter.md`: A concise, role-specific letter following `context/04_tailoring_rules.md`.
- `application_qa.md`: Draft answers for relevant application questions; mark uncertain facts `[NEEDS CONFIRMATION]`.
- `match_assessment.md`: The job URL, retrieval date, fit score, evidence, gaps, unknowns, and any verification limitations.

Use the most relevant projects and truthful XYZ bullets. Never invent metrics, credentials, work authorization, dates, or achievements. Compile the resume with Tectonic if installed, verify it is exactly one page and visually readable, and report any compile or layout issue explicitly. Do not submit the application or contact the employer.
