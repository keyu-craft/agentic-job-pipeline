# Gemini + Supabase + Vercel Opportunity Desk

A cloud-hosted job discovery pipeline and static dashboard. GitHub Actions runs the Gemini-powered discovery pipeline and writes new opportunities to Supabase; Vercel serves the dashboard, which reads and updates the same table using the project's public anon key. Candidate profiles, project history, and API keys should be supplied by each user and never committed.

> **Privacy first:** Keep your real profile, project history, generated applications, and API keys local. The committed `*.example.md` files contain placeholders only. Review every generated document before sharing or applying.

## Workflow

```mermaid
flowchart LR
    A[GitHub Actions] --> B[Tavily job search]
    B --> C[Gemini batch review and filtering]
    C --> D[Firecrawl full job descriptions]
    D --> E[Supabase opportunities table]
    F[Browser] --> G[Vercel static dashboard]
    G --> E
    H[GitHub Secrets] --> A
    I[Supabase SQL schema and RLS] --> E
```

Search results are limited by public indexing and tool availability; they do not represent every open role. The workflow never submits applications or contacts employers. The dashboard's anon-key policies allow anyone with the deployed URL to read and edit its table; use this template only with data that is safe to make public.

## Repository Layout

```text
.
├── .github/
│   ├── copilot-instructions.md
│   ├── prompts/
│   │   ├── 1-discover-roles.prompt.md
│   │   └── 2-tailor-package.prompt.md
│   └── workflows/
│       └── daily_digest.yml
├── .vscode/
│   └── mcp.example.json
├── dashboard.html                 # Supabase-backed dashboard
├── index.html                     # Vercel entry point
├── schema.sql                     # Supabase table, RLS policy, and grants
├── scripts/
│   └── daily_pipeline.py          # Gemini discovery and incremental Supabase writes
├── applications/                  # Local generated application packages
├── context/
│   ├── 01_profile.example.md      # Candidate profile template
│   ├── 02_projects.example.md     # Modular evidence and XYZ project templates
│   ├── 03_search_matrix.example.md
│   ├── 04_tailoring_rules.md
│   └── resume_template.tex        # One-page LaTeX starting point
└── README.md
```

The `.gitignore` excludes private profile files, API configuration, and generated application contents by default.

## Five-Minute Cloud Deployment

1. **Get a Gemini API key.** Create a free key in [Google AI Studio](https://aistudio.google.com/apikey). The pipeline uses `gemini-3.8-flash` with a retry/fallback path.

2. **Create the Supabase table.** Create a Supabase project, open **SQL Editor**, paste the contents of [`schema.sql`](schema.sql), and run it. Copy the project URL and the public anon/publishable key from **Project Settings → API**.

   `schema.sql` intentionally grants anon-key users read/write access for the dashboard. Do not store confidential job or application data in this public-table setup. The `service_role` key bypasses RLS and must only be used as a GitHub secret; never put it in either HTML file or Vercel client-side settings.

3. **Configure GitHub Actions secrets.** In the repository, open **Settings → Secrets and variables → Actions** and add:

   | Secret | Purpose |
   |---|---|
   | `GEMINI_API_KEY` | Gemini API key from AI Studio |
   | `SUPABASE_URL` | Supabase project URL |
   | `SUPABASE_SERVICE_KEY` | Supabase service-role key, pipeline writes only |
   | `TAVILY_API_KEY` | Search API key from [Tavily](https://app.tavily.com/) |
   | `FIRECRAWL_API_KEY` | Job-page extraction API key from [Firecrawl](https://www.firecrawl.dev/) |
   | `SMTP_USER` | Sender email address |
   | `SMTP_PASSWORD` | SMTP password or app password |
   | `RECIPIENT_EMAIL` | Digest recipient |

   The workflow requires all listed secrets. For Gmail SMTP, use an app password where required. Customize `USER_PROFILE_SUMMARY` and `TARGET_ROLES` near the top of [`scripts/daily_pipeline.py`](scripts/daily_pipeline.py), as well as your private search-matrix/profile files; do not put real personal details in public example files.

4. **Deploy the dashboard to Vercel.** Import the GitHub repository in [Vercel](https://vercel.com/new), leave the framework as **Other**, and deploy the repository root. `index.html` is the entry page; no client-side service-role key or Vercel environment variable is needed.

5. **Connect the dashboard.** Open your Vercel deployment. On first visit, Settings appears automatically; enter your Supabase project URL and anon/publishable key. A URL ending in `/rest/v1` is normalized automatically. Settings are saved in that browser's localStorage. Run the GitHub Actions workflow manually once from **Actions → Daily EU Opportunity Digest → Run workflow** to populate the table.

The scheduled GitHub Actions workflow continues to search and incrementally insert new opportunities. Review run logs in the Actions tab. Results vary with search indexing and API availability.

## Local Copilot and LaTeX Workflow

The optional local workflow can discover and tailor application materials using Copilot Chat.

### 1. Add your private candidate data

```bash
cp context/01_profile.example.md context/01_profile.md
cp context/02_projects.example.md context/02_projects.md
cp context/03_search_matrix.example.md context/03_search_matrix.md
```

Replace placeholders with accurate, supportable information. Keep private details out of the example files and do not commit the private copies.

### 2. Configure search and page extraction

Get API keys from [Tavily](https://app.tavily.com/) and [Firecrawl](https://www.firecrawl.dev/). Copy the MCP example to the local VS Code configuration:

```bash
cp .vscode/mcp.example.json .vscode/mcp.json
```

Replace `YOUR_TAVILY_API_KEY` and `YOUR_FIRECRAWL_API_KEY` in `.vscode/mcp.json` with your own keys. Keep this local file secret; it is excluded from version control. Restart or reload the MCP-enabled VS Code session so the servers become available. MCP configuration support depends on your VS Code/Copilot setup.

### 3. Install Tectonic

Install Tectonic using the instructions for your operating system from the [official Tectonic site](https://tectonic-typesetting.github.io/en-US/). For example, where Homebrew is available:

```bash
brew install tectonic
```

### 4. Discover matching jobs

In Copilot Chat, run `/1-discover-roles` and add preferences, for example:

```text
/1-discover-roles research engineer, HCI, Stockholm or remote, graduate level, posted in the last 30 days
```

Review the original listing links and the search limitations. Save a shortlist under `applications/` or ask Copilot to return it in the chat.

### 5. Tailor an application package

Select a role and run `/2-tailor-package` with its original job URL:

```text
/2-tailor-package https://example.com/careers/job-posting
```

Review the fit evidence and confirm the role before generating materials. The package includes a tailored `resume.tex`, a cover letter, application Q&A drafts, and a match assessment. Compile or recompile the resume with:

```bash
tectonic applications/<company>-<role>/resume.tex
```

Inspect the resulting PDF for exactly one page, readability, and clipping. The candidate is responsible for verifying all facts and approving every application document.

## Tailoring Principles

- No invented skills, achievements, metrics, education, dates, or visa/work-authorization claims.
- Match job requirements only to evidence in the private profile and project library.
- Use XYZ-style bullets only when the result is substantiated; omit unsupported numbers.
- Keep all generated content reviewable, and ask about important unknowns.
- See [`context/04_tailoring_rules.md`](context/04_tailoring_rules.md) for the detailed content and layout rules.

## License

Choose and add an open-source license before publishing this repository. Do not publish personal data, employer-confidential information, or API credentials.
