# ATS Search Matrix (Example Template)

> Copy this file to `03_search_matrix.md` and customize roles, industries, seniority, locations, and exclusions. These are search-engine query patterns for publicly indexed job pages, not guarantees of complete coverage or access to every ATS listing.

## Search Inputs

- **Target role families:** [e.g., research engineering, product design, data science]
- **Seniority / type:** [internship, graduate, junior, mid-level, etc.]
- **Domain keywords:** [e.g., human-computer interaction, climate, health]
- **Locations:** [Cities, countries, remote, or hybrid]
- **Exclude terms:** [e.g., senior, principal, staffing agency]
- **Freshness window:** [e.g., posted in the last 14 days; confirm dates on the original listing]

## Boolean Query Patterns

Replace bracketed terms and adjust syntax for the search engine. Keep related synonyms in parentheses; quote multiword phrases. Add locations or seniority terms as needed.

| Track | Role keyword group | Example query |
|---|---|---|
| Research / HCI | `("research engineer" OR "UX researcher" OR "HCI researcher" OR "user researcher")` | `("research engineer" OR "UX researcher" OR "HCI researcher" OR "user researcher") ("[domain]" OR "[method]") "[location]"` |
| Software / AI | `("software engineer" OR "ML engineer" OR "AI engineer" OR "research engineer")` | `("software engineer" OR "ML engineer" OR "AI engineer") ("[language]" OR "[framework]") "[location]"` |
| Data / Analytics | `("data scientist" OR "data analyst" OR "research scientist" OR "analytics engineer")` | `("data scientist" OR "data analyst" OR "analytics engineer") ("[domain]" OR "[tool]") "[location]"` |
| Product / Design | `("product designer" OR "UX designer" OR "interaction designer" OR "product manager")` | `("product designer" OR "UX designer" OR "interaction designer") ("[product area]" OR "[method]") "[location]"` |
| Graduate / Internship | `("intern" OR "internship" OR "graduate" OR "new grad" OR "working student")` | `("[role]" OR "[role synonym]") ("intern" OR "internship" OR "graduate" OR "working student") "[location]"` |

## ATS-Specific Search Operators

Use one ATS domain at a time for more reliable results. Search engines may change indexing and syntax; verify each result on the employer's original careers page.

| ATS | Common public job-page domains | Query prefix |
|---|---|---|
| Ashby | `jobs.ashbyhq.com` | `site:jobs.ashbyhq.com ("[role]" OR "[role synonym]") "[location]"` |
| Greenhouse | `boards.greenhouse.io`, `job-boards.greenhouse.io` | `(site:boards.greenhouse.io OR site:job-boards.greenhouse.io) ("[role]" OR "[role synonym]") "[location]"` |
| Lever | `jobs.lever.co` | `site:jobs.lever.co ("[role]" OR "[role synonym]") "[location]"` |
| Teamtailor | `teamtailor.com`, including employer-specific career pages | `site:teamtailor.com ("[role]" OR "[role synonym]") "[location]"` |
| Workday | `myworkdayjobs.com` | `site:myworkdayjobs.com ("[role]" OR "[role synonym]") "[location]"` |

### Optional Exclusions

Append exclusions only when they help narrow noisy results; search-engine implementations differ:

```text
-senior -principal -"talent community" -"job alert"
```

### Broad Multi-ATS Discovery

```text
(site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:job-boards.greenhouse.io OR site:jobs.lever.co OR site:teamtailor.com OR site:myworkdayjobs.com) ("[role]" OR "[role synonym]") "[location]"
```

## Results Log

| Found date | Company | Role | Location | ATS | Original job URL | Posted / close date | Status | Notes |
|---|---|---|---|---|---|---|---|---|
| [YYYY-MM-DD] | [Company] | [Role] | [Location] | [ATS] | [URL] | [Date or unknown] | [Review / Shortlist / Pass] | [Evidence or reason] |

Verify that each listing is active, deduplicate reposts, retain the original URL, and record unknown dates as unknown rather than estimating them.
