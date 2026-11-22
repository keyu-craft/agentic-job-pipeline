# Agentic Job Search & LaTeX Tailoring Pipeline

A reusable, candidate-controlled workflow for discovering ATS-hosted roles, evaluating job descriptions against verified experience, and producing tailored LaTeX resumes and application materials. It combines structured profile and project templates with optional Tavily and Firecrawl MCP tools.

> **Privacy first:** Keep your real profile, project history, generated applications, and API keys local. The committed `*.example.md` files contain placeholders only. Review every generated document before sharing or applying.

## Workflow

```mermaid
flowchart TD
    A[Candidate profile and modular project library] --> B[Search preferences and ATS query matrix]
    B --> C[Stage 1: Discover Ashby, Greenhouse, Lever, Teamtailor, Workday roles]
    C --> D[Verify original listing and deduplicate]
    D --> E[Stage 2: Fetch job description]
    E --> F[Score fit with evidence, gaps, and unknowns]
    F --> G{Candidate selects role?}
    G -- No --> C
    G -- Yes --> H[Stage 3: Tailor resume and cover letter]
    H --> I[Draft application Q&A]
    I --> J[Compile and check one-page layout]
    J --> K[Candidate review and approval]
```

Search results are limited by public indexing and tool availability; they do not represent every open role. The workflow never submits applications or contacts employers.

## Repository Layout

```text
.
├── .github/
│   ├── copilot-instructions.md
│   └── prompts/
│       ├── 1-discover-roles.prompt.md
│       └── 2-tailor-package.prompt.md
├── .vscode/
│   └── mcp.example.json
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

## Five-Minute Quick Start

### 1. Add your private candidate data

Copy the example files and customize the copies:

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

Check the installation:

```bash
tectonic --version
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
