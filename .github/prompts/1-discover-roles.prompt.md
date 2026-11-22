---
name: 1-discover-roles
description: Search ATS-hosted job listings using the candidate's target roles and locations, then return a traceable shortlist.
argument-hint: "[role, location, seniority, domain, or freshness preferences]"
---

Run Stage 1 of the workflow in `.github/copilot-instructions.md`.

Use `context/01_profile.md` and `context/03_search_matrix.md` when they exist. If either is missing, ask for the minimum information needed or clearly state the assumptions; never treat example placeholders as candidate facts. Apply these additional preferences if provided: $ARGUMENTS

Search publicly indexed listings on Ashby, Greenhouse, Lever, Teamtailor, and Workday using the configured search tools. Confirm that each result still resolves to an employer-hosted job page when possible. Do not fabricate listings, posting dates, locations, or requirements. Deduplicate results.

Return a Markdown table with company, role, location, ATS, original listing URL, date found, posted/closing date (or `Unknown`), and a brief match rationale. Include search terms and retrieval limitations. Keep a broader set of plausible matches rather than silently making a final decision. Save the table under `applications/` only if a suitable path can be chosen without overwriting existing files; otherwise return it in the conversation and ask before writing.
