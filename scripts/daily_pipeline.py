#!/usr/bin/env python3
"""Discover student opportunities, merge them safely, and send a daily digest."""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import logging
import math
import os
import re
import smtplib
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import httpx
import requests
from google import genai
from google.genai import errors as genai_errors


ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = ROOT / "context" / "01_profile.md"
PROJECTS_PATH = ROOT / "context" / "02_projects.md"
MATRIX_PATH = ROOT / "context" / "03_search_matrix.md"
OPPORTUNITIES_PATH = ROOT / "opportunities.json"
DASHBOARD_PATH = ROOT / "dashboard.html"

USER_PROFILE_SUMMARY = ""
TARGET_ROLES = (
    "HCI",
    "UX",
    "interaction/service/product design",
    "human-AI interaction",
    "human-in-the-loop",
    "AI product work",
    "data visualization",
)

TAVILY_ENDPOINT = "https://api.tavily.com/search"
FIRECRAWL_ENDPOINT = "https://api.firecrawl.dev/v2/scrape"
SUPABASE_TABLE = "opportunities"
SUPABASE_PAGE_SIZE = 1000
SUPABASE_INSERT_BATCH_SIZE = 200
SUPABASE_PIPELINE_COLUMNS = (
    "id,tier,status,url,is_new,discovered_date,title,company,location,country,"
    "role_type,match_score,summary,tailoring_angle,deadline"
)
GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_MODEL_FAILOVER_STATUS_CODES = {400, 404, 429, 503, 504}
GEMINI_MAX_ATTEMPTS_PER_MODEL = 2
GEMINI_TIMEOUT_MS = 60_000
GEMINI_REVIEW_BATCH_SIZE = 8
GEMINI_REVIEW_BATCH_DELAY_SECONDS = 2
GEMINI_NON_TEXT_MODEL_MARKERS = (
    "gemma",
    "imagen",
    "veo",
    "tts",
    "audio",
    "embedding",
    "robotics",
    "computer-use",
    "deep-research",
)
TIMEZONE = ZoneInfo("Europe/Stockholm")
MAX_RESULTS_PER_QUERY = 10
MIN_TIER_ONE_SCORE = 8.0
REQUEST_TIMEOUT = 45
MAX_RETRIES = 3
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
GEMINI_REVIEW_ROLE_TYPES = {
    "Master Thesis",
    "Internship",
    "Part-time",
    "Full-time",
    "Other",
}
BLACKLISTED_HOSTS = {
    "indeed.com",
    "coursera.org",
    "educations.com",
    "dl.acm.org",
    "studyinsweden.se",
    "github.com",
    "stanford.edu",
    "glassdoor.com",
    "robostart.eu",
}
BLACKLISTED_PATHS = ("/kurser/kurs/", "/masters-programme")
BLACKLISTED_SUBJECTS = re.compile(
    r"\b(nozzle design|aircraft design|airship|financial accounting|"
    r"construction for real life aircraft)\b",
    re.IGNORECASE,
)
AGGREGATE_TITLE = re.compile(
    r"\bnow\s+hiring\s*:|^\s*\d[\d,]*\s+.+\b"
    r"(?:jobs?|vacancies|openings|positions|lediga jobb)\b",
    re.IGNORECASE,
)
NON_SINGLE_TITLE = re.compile(
    r"\b(thesis manual|study guide|degree structure|programme overview|program overview|"
    r"how to|regulations|career opportunities|available positions|open positions|"
    r"master.?s degree programs?|master(?:'s)? programme|masters? programme|master school|current student theses|"
    r"student offers|student opportunities|internship guide|internships in the .* group|"
    r"assessment model for degree projects|application to begin.*master.?s thesis|"
    r"ansökan om att påbörja examensarbete|engaged with diversity|"
    r"external - chair of|student thesis - lehrstuhl)\b",
    re.IGNORECASE,
)
GENERIC_OPPORTUNITY_TITLE = re.compile(
    r"^\s*(?:design internships?|internships?|work\s*&\s*internships?|"
    r"student thesis\s*&\s*internship|internship with iaeste|"
    r"master thesis program|student thesis\s*-\s*lehrstuhl)\s*(?:\||$)",
    re.IGNORECASE,
)

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
LOGGER = logging.getLogger("daily_pipeline")


class PipelineError(RuntimeError):
    """Raised when a required pipeline stage cannot be completed safely."""


def stockholm_today() -> str:
    return dt.datetime.now(TIMEZONE).date().isoformat()


def decode_url(value: str) -> str:
    candidate = value.strip()
    for _ in range(3):
        decoded = html.unescape(unquote(candidate))
        if decoded == candidate:
            break
        candidate = decoded
    return candidate


def normalize_url(value: str) -> str:
    """Canonicalize encoded URLs, dropping query parameters and fragments."""
    candidate = decode_url(value)
    parts = urlsplit(candidate)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"Not an HTTP(S) URL: {value!r}")

    scheme = parts.scheme.lower()
    hostname = parts.hostname.lower()
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError(f"Invalid URL port: {value!r}") from error
    if ":" in hostname:
        hostname = f"[{hostname}]"
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        hostname = f"{hostname}:{port}"

    path = quote(parts.path or "/", safe="/:@-._~!$&'()*+,;=")
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit((scheme, hostname, path, "", ""))


def read_context_file(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Required context file not found: {path}")
    return path.read_text(encoding="utf-8")


def remove_embedded_images(text: str) -> str:
    """Keep local text evidence while excluding embedded image payloads."""
    text = re.sub(r"!\[[^\]]*\]\(<data:image/.*?>\)", " ", text, flags=re.DOTALL)
    return re.sub(
        r"data:image/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+",
        " ",
        text,
    )


def load_context() -> dict[str, str]:
    return {
        "profile": remove_embedded_images(read_context_file(PROFILE_PATH)),
        "projects": remove_embedded_images(read_context_file(PROJECTS_PATH)),
        "matrix": remove_embedded_images(read_context_file(MATRIX_PATH)),
    }


def parse_keyword_group(matrix: str, heading: str) -> list[str]:
    marker = f"### {heading}"
    if marker not in matrix:
        raise PipelineError(f"Search matrix is missing required section: {heading}")
    section = matrix.split(marker, 1)[1].split("\n### ", 1)[0]
    match = re.search(r"`([^`]+)`", section)
    if not match:
        raise PipelineError(f"Search matrix section has no keyword list: {heading}")
    terms = [
        term.strip()
        for keyword_group in re.findall(r"`([^`]+)`", section)
        for term in keyword_group.split(",")
        if term.strip()
    ]
    terms = list(dict.fromkeys(terms))
    if not terms:
        raise PipelineError(f"Search matrix section has an empty keyword list: {heading}")
    return terms


def query_terms(terms: list[str]) -> str:
    return " OR ".join(f'"{term}"' if " " in term else term for term in terms)


def build_search_queries(matrix: str) -> list[str]:
    interaction = parse_keyword_group(matrix, "交互与设计")
    human_ai = parse_keyword_group(matrix, "人智交互与前沿研究")
    data_product = parse_keyword_group(matrix, "数据与产品")

    queries = [
        (
            '("Exjobb" OR Examensarbete OR "Degree Project" OR thesis OR internship) '
            f"({query_terms(interaction)}) (Sweden OR Europe)"
        ),
        (
            '("Thesis" OR internship OR "Working Student" OR "Student Assistant") '
            f"({query_terms(human_ai)}) (Sweden OR Europe)"
        ),
        (
            '("Exjobb" OR thesis OR internship OR "Working Student" OR Werkstudent) '
            f"({query_terms(data_product)}) (Sweden OR Europe)"
        ),
        (
            '("Part-time" OR "Working Student" OR Werkstudent OR "Student Assistant") '
            '(HCI OR UX OR User OR "User Research" OR "Human-AI Interaction" OR "AI Product") '
            "(Sweden OR Germany OR Netherlands OR Finland OR Denmark OR Europe)"
        ),
        (
            'site:jobs.* OR site:careers.* '
            '(Exjobb OR Examensarbete OR thesis OR internship OR "working student") '
            "(HCI OR UX OR AI OR design OR data) (Sweden OR Europe)"
        ),
        (
            'site:jobs.scania.com ("Thesis Worker" OR Exjobb OR "Master Thesis") '
            "(human OR HCI OR UX OR data OR AI OR design)"
        ),
        (
            'site:linkedin.com/jobs/view '
            '(Exjobb OR thesis OR internship OR "Working Student" OR Werkstudent OR "Student Assistant") '
            "(HCI OR UX OR AI OR design OR product) (Sweden OR Europe)"
        ),
        (
            'site:kth.se OR site:chalmers.se OR site:aalto.fi OR site:tudelft.nl '
            '(Exjobb OR "Degree Project" OR thesis OR internship) '
            "(HCI OR UX OR AI OR design)"
        ),
        (
            'site:tue.nl OR site:dtu.dk OR site:tum.de OR site:euraxess.ec.europa.eu '
            '(thesis OR "working student" OR internship OR "student assistant") '
            "(HCI OR UX OR AI OR design)"
        ),
    ]
    for query in queries:
        if len(query) > 400:
            raise PipelineError(f"Generated Tavily query exceeds 400 characters: {query}")
    return queries


def request_json(
    session: requests.Session,
    method: str,
    url: str,
    *,
    timeout: int = REQUEST_TIMEOUT,
    **kwargs: Any,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(MAX_RETRIES):
        try:
            response = session.request(method, url, timeout=timeout, **kwargs)
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES - 1:
                retry_after = response.headers.get("Retry-After", "2")
                delay = min(int(retry_after), 30) if retry_after.isdecimal() else 2
                LOGGER.warning(
                    "Retryable API response %s from %s; retrying in %s seconds",
                    response.status_code,
                    urlsplit(url).netloc,
                    delay,
                )
                time.sleep(delay)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise PipelineError(f"Expected a JSON object from {urlsplit(url).netloc}")
            return payload
        except requests.RequestException as error:
            last_error = error
            if attempt == MAX_RETRIES - 1:
                break
            delay = 2 ** attempt
            LOGGER.warning(
                "Request to %s failed; retrying in %s seconds",
                urlsplit(url).netloc,
                delay,
            )
            time.sleep(delay)
        except ValueError as error:
            raise PipelineError(f"Invalid JSON response from {urlsplit(url).netloc}") from error
    if last_error:
        raise last_error
    raise PipelineError(f"Request to {urlsplit(url).netloc} failed after retries")


def search_tavily(
    session: requests.Session,
    api_key: str,
    queries: list[str],
) -> list[dict[str, Any]]:
    aggregated: dict[str, dict[str, Any]] = {}
    for query in queries:
        response = request_json(
            session,
            "POST",
            TAVILY_ENDPOINT,
            json={
                "api_key": api_key,
                "query": query,
                "search_depth": "advanced",
                "max_results": MAX_RESULTS_PER_QUERY,
                "include_raw_content": False,
                "include_answer": False,
            },
        )
        results = response.get("results", [])
        if not isinstance(results, list):
            raise PipelineError("Tavily response has an invalid results field")
        for result in results:
            if not isinstance(result, dict):
                continue
            url = result.get("url")
            title = clean_text(str(result.get("title", "")))
            if not url or not title:
                continue
            try:
                normalized = normalize_url(str(url))
            except ValueError:
                LOGGER.warning("Skipping a Tavily result with an invalid URL")
                continue
            snippet = clean_text(str(result.get("content", "")))
            if normalized not in aggregated:
                aggregated[normalized] = {
                    "candidate_id": f"job-{hashlib.sha256(normalized.encode('utf-8')).hexdigest()[:16]}",
                    "title": title,
                    "url": html.unescape(str(url)),
                    "normalized_url": normalized,
                    "snippet": snippet,
                    "search_score": numeric_score(result.get("score")),
                    "source_queries": [query],
                }
            else:
                previous = aggregated[normalized]
                if query not in previous["source_queries"]:
                    previous["source_queries"].append(query)
                if len(snippet) > len(previous["snippet"]):
                    previous["snippet"] = snippet
                previous["search_score"] = max(
                    previous["search_score"], numeric_score(result.get("score"))
                )
    return list(aggregated.values())


def clean_text(value: str) -> str:
    value = html.unescape(value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    return re.sub(r"\s+", " ", value).strip()


def numeric_score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return score if 0 <= score <= 1 else 0.0


def create_gemini_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key, http_options={"timeout": GEMINI_TIMEOUT_MS})


def create_supabase_client(url: str, service_key: str) -> Any:
    from supabase import create_client

    return create_client(url, service_key)


SUPABASE_OPPORTUNITY_FIELDS = (
    "id",
    "tier",
    "title",
    "company",
    "location",
    "country",
    "role_type",
    "match_score",
    "language",
    "deadline",
    "url",
    "summary",
    "matching_projects",
    "tailoring_angle",
    "status",
    "applied_date",
    "notes",
    "is_new",
    "discovered_date",
)


def to_supabase_opportunity(record: dict[str, Any]) -> dict[str, Any]:
    row = {field: record.get(field) for field in SUPABASE_OPPORTUNITY_FIELDS}
    if row["applied_date"] == "":
        row["applied_date"] = None
    if row["is_new"] is None:
        row["is_new"] = False
    return row


def fetch_supabase_opportunities(client: Any) -> list[dict[str, Any]]:
    opportunities: list[dict[str, Any]] = []
    offset = 0
    while True:
        response = (
            client.table(SUPABASE_TABLE)
            .select(SUPABASE_PIPELINE_COLUMNS)
            .order("id")
            .range(offset, offset + SUPABASE_PAGE_SIZE - 1)
            .execute()
        )
        page = response.data
        if not isinstance(page, list):
            raise PipelineError("Supabase returned an invalid opportunities page")
        for item in page:
            if not isinstance(item, dict):
                raise PipelineError("Supabase returned a malformed opportunity row")
            row = dict(item)
            if row.get("is_new") is None:
                row["is_new"] = False
            if row.get("discovered_date") is None:
                row.pop("discovered_date", None)
            opportunities.append(row)
        if len(page) < SUPABASE_PAGE_SIZE:
            return opportunities
        offset += SUPABASE_PAGE_SIZE


def insert_supabase_opportunities(client: Any, opportunities: list[dict[str, Any]]) -> None:
    for offset in range(0, len(opportunities), SUPABASE_INSERT_BATCH_SIZE):
        batch = [
            to_supabase_opportunity(item)
            for item in opportunities[
                offset : offset + SUPABASE_INSERT_BATCH_SIZE
            ]
        ]
        client.table(SUPABASE_TABLE).insert(batch).execute()


def gemini_error_status_code(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    values = (
        getattr(error, "code", None),
        getattr(error, "status_code", None),
        getattr(error, "status", None),
        getattr(response, "status_code", None),
        str(error),
    )
    for value in values:
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, int):
            if value in {404, 429} or 500 <= value <= 599:
                return value
            continue
        normalized = str(value).upper()
        if "INVALID_ARGUMENT" in normalized:
            return 400
        if "DEADLINE_EXCEEDED" in normalized:
            return 504
        if "RESOURCE_EXHAUSTED" in normalized:
            return 429
        if "UNAVAILABLE" in normalized:
            return 503
        if "NOT_FOUND" in normalized:
            return 404
        match = re.search(r"\b(404|429|5\d{2})\b", normalized)
        if match:
            return int(match.group(1))
    return None


def normalize_gemini_role_type(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = re.sub(r"[\s_-]+", " ", value.casefold()).strip()
    if "thesis" in normalized:
        return "Master Thesis"
    if any(marker in normalized for marker in ("intern", "working student", "trainee")):
        return "Internship"
    if any(marker in normalized for marker in ("full", "graduate", "junior", "associate")):
        return "Full-time"
    if any(marker in normalized for marker in ("part time", "student assistant")):
        return "Part-time"
    return None


def _safe_review_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_review_score(value: Any) -> float:
    try:
        if isinstance(value, bool):
            return 7.0
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return 7.0
    if not math.isfinite(score):
        return 7.0
    if 10 < score <= 100:
        score /= 10
    return min(10.0, max(0.0, score))


def _rejected_candidate_review(candidate_id: str, reason: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "is_valid": False,
        "match_score": 0.0,
        "role_type": "Other",
        "location": "Europe",
        "country": "EU",
        "match_reason": "",
        "rejection_reason": reason,
    }


def available_gemini_models(client: genai.Client) -> list[str]:
    available: list[str] = []
    seen: set[str] = set()
    for model_info in client.models.list():
        name = (
            model_info.get("name")
            if isinstance(model_info, dict)
            else getattr(model_info, "name", None)
        )
        actions = (
            model_info.get("supported_actions")
            if isinstance(model_info, dict)
            else getattr(model_info, "supported_actions", None)
        )
        if (
            not isinstance(name, str)
            or not name.lower().startswith("models/gemini-")
            or not isinstance(actions, (list, tuple, set))
        ):
            continue
        if not any(
            isinstance(action, str) and action.lower() == "generatecontent"
            for action in actions
        ):
            continue
        model_name = name.rsplit("/", 1)[-1]
        normalized_name = model_name.lower()
        if any(marker in normalized_name for marker in GEMINI_NON_TEXT_MODEL_MARKERS):
            continue
        if model_name not in seen:
            seen.add(model_name)
            available.append(model_name)

    preferred = [model for model in available if model.lower() == GEMINI_MODEL]
    alternatives = [
        model
        for model in available
        if model.lower() != GEMINI_MODEL
        and ("flash" in model.lower() or "lite" in model.lower())
    ]
    pro_models = [
        model
        for model in available
        if "pro" in model.lower()
        and model not in preferred
        and model not in alternatives
    ]
    return preferred + alternatives + pro_models


def generate_gemini_content(
    client: genai.Client,
    contents: str,
    model_queue: list[str] | None = None,
) -> Any:
    models = model_queue if model_queue is not None else available_gemini_models(client)
    if not models:
        raise PipelineError("Gemini account has no available generateContent models")

    for model in models:
        for attempt in range(GEMINI_MAX_ATTEMPTS_PER_MODEL):
            try:
                LOGGER.info("Trying Gemini model: %s", model)
                config: dict[str, Any] = {
                    "response_mime_type": "application/json"
                }
                if "flash" in model.lower():
                    config["thinking_config"] = {"thinking_budget": 0}
                return client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
            except Exception as error:
                status_code = gemini_error_status_code(error)
                is_network_timeout = isinstance(
                    error,
                    (TimeoutError, httpx.TimeoutException),
                )
                is_server_error = isinstance(error, genai_errors.ServerError)
                is_http_failure = (
                    status_code in GEMINI_MODEL_FAILOVER_STATUS_CODES
                    or (
                        status_code is not None
                        and 500 <= status_code <= 599
                    )
                )
                if not (is_network_timeout or is_server_error or is_http_failure):
                    raise
                failure = status_code if status_code is not None else type(error).__name__
                LOGGER.warning(
                    "Gemini model %s returned %s; skipping to the next model",
                    model,
                    failure,
                )
                break
    raise PipelineError("Gemini models exhausted all retry attempts")


def review_candidates(
    client: genai.Client,
    candidates: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    if not candidates:
        return {}
    candidate_ids = {candidate["candidate_id"] for candidate in candidates}
    if len(candidate_ids) != len(candidates):
        raise PipelineError("Candidate list contains duplicate ids")
    model_queue = available_gemini_models(client)
    if not model_queue:
        raise PipelineError("Gemini account has no available generateContent models")

    target_roles = ", ".join(TARGET_ROLES)
    profile_summary = USER_PROFILE_SUMMARY.strip() or "Not provided."
    review_prompt = f"""You are a conservative semantic reviewer for European student jobs.
Today's date is {stockholm_today()} in Europe/Stockholm.
Return a decision for every candidate, using only the supplied title, URL, and search snippet.
Do not infer missing facts from the employer, domain, or your prior knowledge. A missing year alone is not a reason to reject.
Candidate profile summary: {profile_summary}
Target role areas: {target_roles}

Set is_valid=true only when all of these are supported by the evidence:
1. It is one specific, active, currently accepting Thesis/Degree Project, Internship, Working Student, Student Assistant, or Part-time opportunity. Reject articles, guides, degree-program pages, search/listing pages, generic career pages, closed/expired roles, and unclear application status.
2. Its work/study location is in Europe, or the description explicitly supports remote work from Europe. Do not infer European eligibility from the employer's headquarters.
3. The actual work is substantially related to at least one of the target role areas listed above.

If any condition is missing or uncertain, set is_valid=false and explain why. For valid candidates, choose role_type from Master Thesis, Internship, or Part-time; provide the location and country stated or clearly supported by the evidence (use "Remote (Europe)" and "Europe" for explicitly Europe-wide remote roles). match_score is 0-10 for direct fit to the stated focus, independent of validity; scores of 8 or higher require a close, evidence-backed fit. Provide a concise evidence-based match_reason. Never invent an application status, location, role, or qualification.

Input candidates follow as JSON. Return one JSON object with a "reviews" array,
containing exactly one review per candidate_id. Each review must include
candidate_id, is_valid, match_score, role_type, location, country, match_reason,
and rejection_reason, using the specified types and no additional prose."""

    reviews: dict[str, dict[str, Any]] = {}
    for offset in range(0, len(candidates), GEMINI_REVIEW_BATCH_SIZE):
        if offset:
            time.sleep(GEMINI_REVIEW_BATCH_DELAY_SECONDS)
        batch = candidates[offset : offset + GEMINI_REVIEW_BATCH_SIZE]
        batch_reviews = _review_candidate_batch(
            client,
            batch,
            review_prompt,
            model_queue,
        )
        reviews.update(batch_reviews)
    return reviews


def _review_candidate_batch(
    client: genai.Client,
    candidates: list[dict[str, Any]],
    review_prompt: str,
    model_queue: list[str],
) -> dict[str, dict[str, Any]]:
    candidate_ids = {candidate["candidate_id"] for candidate in candidates}
    candidates_by_id = {
        candidate["candidate_id"]: candidate for candidate in candidates
    }
    candidate_payload = [
        {
            "candidate_id": candidate["candidate_id"],
            "title": candidate["title"],
            "url": candidate["url"],
            "snippet": candidate["snippet"],
        }
        for candidate in candidates
    ]
    contents = (
        review_prompt
        + "\n\n"
        + json.dumps({"candidates": candidate_payload}, ensure_ascii=False)
    )
    response = generate_gemini_content(client, contents, model_queue)
    try:
        payload = json.loads(response.text or "")
    except (json.JSONDecodeError, TypeError) as error:
        raise PipelineError("Gemini returned invalid JSON for candidate review") from error
    raw_reviews = payload.get("reviews") if isinstance(payload, dict) else None
    if not isinstance(raw_reviews, list):
        raise PipelineError("Gemini response is missing the reviews array")

    reviews = {
        candidate_id: _rejected_candidate_review(
            candidate_id,
            "Gemini review was missing or malformed.",
        )
        for candidate_id in candidate_ids
    }
    processed_ids: set[str] = set()
    for raw_review in raw_reviews:
        candidate_id: str | None = None
        try:
            if not isinstance(raw_review, dict):
                raise ValueError("review entry is not an object")
            candidate_id = raw_review.get("candidate_id")
            if not isinstance(candidate_id, str) or candidate_id not in candidate_ids:
                raise ValueError("review has an unknown or missing candidate_id")
            if candidate_id in processed_ids:
                raise ValueError("duplicate review for candidate")
            processed_ids.add(candidate_id)

            if "keep" in raw_review:
                keep_value = raw_review.get("keep")
            else:
                keep_value = raw_review.get("is_valid")
            if isinstance(keep_value, str):
                keep_value = keep_value.strip().casefold() not in {
                    "",
                    "false",
                    "no",
                    "none",
                    "null",
                    "0",
                }
            if not keep_value:
                reviews[candidate_id] = _rejected_candidate_review(
                    candidate_id,
                    "Candidate rejected by Gemini.",
                )
                continue

            is_valid = True
            raw_role_type = raw_review.get("role_type")
            role_type = normalize_gemini_role_type(raw_role_type)
            if role_type not in GEMINI_REVIEW_ROLE_TYPES:
                LOGGER.warning(
                    "Skipping candidate %s with unsupported role type %r",
                    candidate_id,
                    raw_role_type,
                )
                role_type = "Other"
                is_valid = False
                rejection_reason = (
                    f"Unsupported role type: {_safe_review_text(raw_role_type)}."
                )
            elif role_type == "Full-time":
                LOGGER.warning(
                    "Skipping candidate %s because Full-time roles are unsupported",
                    candidate_id,
                )
                is_valid = False
                rejection_reason = (
                    "Full-time roles are outside the supported role types."
                )
            else:
                rejection_reason = _safe_review_text(
                    raw_review.get("rejection_reason")
                )

            match_reason = _safe_review_text(
                raw_review.get("match_reason", raw_review.get("summary"))
            )
            if not is_valid and not rejection_reason:
                rejection_reason = "Candidate is outside the supported role types."
            source_candidate = candidates_by_id[candidate_id]
            fallback_title = (
                _safe_review_text(source_candidate.get("title"))
                or "Untitled opportunity"
            )
            title = _safe_review_text(raw_review.get("title")) or fallback_title
            source_url = _safe_review_text(source_candidate.get("url"))
            company = (
                _safe_review_text(raw_review.get("company"))
                or _safe_review_text(source_candidate.get("company"))
                or infer_company(title, source_url)
            )
            if company == "Unknown":
                company = "Unknown Company"
            summary = (
                _safe_review_text(raw_review.get("summary")) or match_reason
            )
            reviews[candidate_id] = {
                **raw_review,
                "candidate_id": candidate_id,
                "is_valid": is_valid,
                "match_score": _safe_review_score(raw_review.get("match_score")),
                "role_type": role_type,
                "title": title,
                "company": company,
                "location": _safe_review_text(raw_review.get("location")) or "Europe",
                "country": _safe_review_text(raw_review.get("country")) or "EU",
                "match_reason": match_reason,
                "rejection_reason": rejection_reason,
                "summary": summary,
                "tailoring_angle": _safe_review_text(
                    raw_review.get("tailoring_angle")
                ),
            }
        except Exception as exc:
            LOGGER.warning(
                "Skipping malformed Gemini review for candidate %s: %s",
                candidate_id or "unknown",
                type(exc).__name__,
            )
            if (
                isinstance(candidate_id, str)
                and candidate_id in candidate_ids
                and candidate_id not in processed_ids
            ):
                reviews[candidate_id] = _rejected_candidate_review(
                    candidate_id,
                    "Gemini review was malformed.",
                )
    missing_ids = candidate_ids - processed_ids
    if missing_ids:
        LOGGER.warning(
            "Gemini omitted %s candidate reviews; skipping those candidates",
            len(missing_ids),
        )
    return reviews


def is_blacklisted_candidate(candidate: dict[str, Any]) -> bool:
    title = str(candidate.get("title", "")).strip()
    searchable = " ".join(
        str(candidate.get(field, ""))
        for field in ("title", "snippet", "summary")
    )
    url = decode_url(str(candidate.get("url", "")))
    try:
        parts = urlsplit(url)
        hostname = (parts.hostname or "").lower()
    except ValueError:
        return True
    if any(hostname == domain or hostname.endswith(f".{domain}") for domain in BLACKLISTED_HOSTS):
        return True
    if any(marker in parts.path.lower() for marker in BLACKLISTED_PATHS):
        return True
    if (
        AGGREGATE_TITLE.search(title)
        or BLACKLISTED_SUBJECTS.search(searchable)
        or NON_SINGLE_TITLE.search(title)
        or GENERIC_OPPORTUNITY_TITLE.search(title)
    ):
        return True
    return False


def is_job_result(candidate: dict[str, Any]) -> bool:
    if not candidate.get("title") or is_blacklisted_candidate(candidate):
        return False
    return True


def _duplicate_priority(item: dict[str, Any]) -> tuple[int, int, int, int, float]:
    score = item.get("match_score")
    valid_score = float(score) if isinstance(score, (int, float)) else 0.0
    has_user_edits = int(
        item.get("status") != "To Review"
        or bool(item.get("applied_date"))
        or bool(item.get("notes"))
    )
    return (
        has_user_edits,
        int(item.get("tier") == 1),
        int(bool(item.get("applied_date"))),
        int(bool(item.get("notes"))),
        valid_score,
    )


def _merge_duplicate_group(group: list[dict[str, Any]]) -> dict[str, Any]:
    winner = dict(max(group, key=_duplicate_priority))
    for field, default in (("status", "To Review"), ("applied_date", "")):
        values = {item.get(field, default) for item in group if item.get(field, default) != default}
        if len(values) > 1:
            raise PipelineError(f"Conflicting {field} values for duplicate opportunity URLs")
        if values:
            winner[field] = values.pop()

    notes = list(dict.fromkeys(item["notes"].strip() for item in group if item.get("notes", "").strip()))
    if notes:
        winner["notes"] = "\n\n".join(notes)
    projects = list(
        dict.fromkeys(
            project
            for item in group
            for project in item.get("matching_projects", [])
        )
    )
    if projects:
        winner["matching_projects"] = projects
    dates = [item["discovered_date"] for item in group if item.get("discovered_date")]
    if dates:
        winner["discovered_date"] = max(dates)
        winner["is_new"] = any(item.get("is_new") is True for item in group)
    return winner


def clean_existing_opportunities(
    opportunities: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in opportunities:
        if is_blacklisted_candidate(item):
            continue
        normalized = normalize_url(str(item["url"]))
        grouped.setdefault(normalized, []).append(item)
    return [_merge_duplicate_group(group) for group in grouped.values()]


COUNTRY_ALIASES = {
    "austria": "Austria",
    "belgium": "Belgium",
    "bulgaria": "Bulgaria",
    "croatia": "Croatia",
    "cyprus": "Cyprus",
    "czech republic": "Czechia",
    "czechia": "Czechia",
    "denmark": "Denmark",
    "estonia": "Estonia",
    "finland": "Finland",
    "france": "France",
    "germany": "Germany",
    "greece": "Greece",
    "hungary": "Hungary",
    "ireland": "Ireland",
    "italy": "Italy",
    "latvia": "Latvia",
    "lithuania": "Lithuania",
    "luxembourg": "Luxembourg",
    "malta": "Malta",
    "netherlands": "Netherlands",
    "poland": "Poland",
    "portugal": "Portugal",
    "romania": "Romania",
    "slovakia": "Slovakia",
    "slovenia": "Slovenia",
    "spain": "Spain",
    "sweden": "Sweden",
}

CITY_COUNTRIES = {
    "aarhus": ("Aarhus", "Denmark"),
    "amsterdam": ("Amsterdam", "Netherlands"),
    "barcelona": ("Barcelona", "Spain"),
    "berlin": ("Berlin", "Germany"),
    "brussels": ("Brussels", "Belgium"),
    "copenhagen": ("Copenhagen", "Denmark"),
    "delft": ("Delft", "Netherlands"),
    "eindhoven": ("Eindhoven", "Netherlands"),
    "esp oo": ("Espoo", "Finland"),
    "espoo": ("Espoo", "Finland"),
    "ghent": ("Ghent", "Belgium"),
    "gothenburg": ("Gothenburg", "Sweden"),
    "göteborg": ("Gothenburg", "Sweden"),
    "helsinki": ("Helsinki", "Finland"),
    "köln": ("Cologne", "Germany"),
    "cologne": ("Cologne", "Germany"),
    "lund": ("Lund", "Sweden"),
    "madrid": ("Madrid", "Spain"),
    "malmö": ("Malmö", "Sweden"),
    "malmo": ("Malmö", "Sweden"),
    "munich": ("Munich", "Germany"),
    "münchen": ("Munich", "Germany"),
    "paris": ("Paris", "France"),
    "stockholm": ("Stockholm", "Sweden"),
    "södertälje": ("Södertälje", "Sweden"),
    "sodertalje": ("Södertälje", "Sweden"),
    "utrecht": ("Utrecht", "Netherlands"),
    "vienna": ("Vienna", "Austria"),
    "wien": ("Vienna", "Austria"),
    "linköping": ("Linköping", "Sweden"),
    "linkoping": ("Linköping", "Sweden"),
    "karlskrona": ("Karlskrona", "Sweden"),
}

KNOWN_COMPANIES = {
    "jobs.scania.com": "Scania / TRATON R&D",
    "jobs.ericsson.com": "Ericsson",
    "jobs.ikea.com": "IKEA",
    "huaweisweden.teamtailor.com": "Huawei Sweden R&D",
    "career.zenseact.com": "Zenseact",
    "jobs.volvogroup.com": "Volvo Group",
    "careers.nordhealth.com": "Nordhealth",
}


def infer_location(text: str) -> tuple[str, str]:
    lowered = text.casefold()
    for city, (label, country) in CITY_COUNTRIES.items():
        if re.search(rf"(?<!\w){re.escape(city)}(?!\w)", lowered):
            return label, country
    for alias, country in COUNTRY_ALIASES.items():
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", lowered):
            return country, country
    return "Unknown", "Unknown"


def infer_company(title: str, url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    for domain, company in KNOWN_COMPANIES.items():
        if host == domain or host.endswith(f".{domain}"):
            return company
    match = re.search(r"\b(?:at|@)\s+([^|·–—]+?)(?:\s+[|·–—]|$)", title, re.IGNORECASE)
    if match:
        company = match.group(1).strip(" -")
        if company and company.casefold() not in {"linkedin", "jobs", "careers"}:
            return company
    return "Unknown"


def parse_deadline(text: str) -> str | None:
    match = re.search(
        r"\b(?:deadline|application deadline|apply before|closing date|"
        r"publication date until|last day to apply)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    try:
        return dt.date.fromisoformat(match.group(1)).isoformat()
    except ValueError:
        return None


def first_sentence(text: str, fallback: str = "") -> str:
    text = clean_text(text)
    text = re.sub(r"(?m)^\s*#+\s*", "", text)
    text = re.sub(r"(?m)^\s*[-*]\s*", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        text = clean_text(fallback)
    if not text:
        return "Search result identified as a potentially relevant student opportunity."
    sentence = re.split(r"(?<=[.!?。])\s+", text, maxsplit=1)[0].strip()
    if len(sentence) > 380:
        sentence = sentence[:377].rsplit(" ", 1)[0] + "..."
    return sentence


def project_blocks(projects_text: str) -> list[tuple[str, str, str]]:
    matches = list(re.finditer(r"(?m)^##\s+P(\d{2})\s*[·.-]?\s*([^\n]+)", projects_text))
    blocks: list[tuple[str, str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(projects_text)
        blocks.append((f"P{match.group(1)}", match.group(2).strip(), projects_text[match.start() : end]))
    return blocks


def contains_term(text: str, term: str) -> bool:
    if re.fullmatch(r"[A-Za-z0-9]+", term):
        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None
    return term.casefold() in text.casefold()


def matching_project_ids(
    job_text: str,
    projects: list[tuple[str, str, str]],
    groups: dict[str, list[str]],
) -> list[str]:
    job_terms = [
        term
        for terms in groups.values()
        for term in terms
        if len(term) > 3 and contains_term(job_text, term)
    ]
    ranked: list[tuple[int, str]] = []
    for project_id, _title, content in projects:
        hits = sum(1 for term in job_terms if contains_term(content, term))
        if hits:
            ranked.append((hits, project_id))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]))
    return [project_id for _hits, project_id in ranked[:4]]


def score_match(
    job_text: str,
    role_type: str,
    context: dict[str, str],
    groups: dict[str, list[str]],
    projects: list[tuple[str, str, str]],
) -> tuple[float, list[str], dict[str, list[str]]]:
    hits = {
        group: [term for term in terms if contains_term(job_text, term)]
        for group, terms in groups.items()
    }
    score = 4.0
    weights = {
        "交互与设计": 1.5,
        "人智交互与前沿研究": 1.8,
        "数据与产品": 1.3,
    }
    for group, terms in hits.items():
        if terms:
            score += weights[group]
            if any(contains_term(context["profile"], term) for term in terms):
                score += 0.2
            if any(contains_term(context["projects"], term) for term in terms):
                score += 0.2
    project_ids = matching_project_ids(job_text, projects, groups)
    score += min(0.9, len(project_ids) * 0.3)
    if role_type in {"Thesis", "Internship", "Part-time"}:
        score += 0.3
    return round(min(10.0, score), 1), project_ids, hits


def build_tailoring_angle(
    hits: dict[str, list[str]],
    project_ids: list[str],
) -> str:
    evidence = ", ".join(project_ids) if project_ids else "相关项目证据"
    if hits["人智交互与前沿研究"]:
        topic = hits["人智交互与前沿研究"][0]
        return (
            f"围绕岗位中的「{topic}」场景提出可验证的用户研究或评估问题，"
            f"以 {evidence} 说明人本研究、原型验证与产品交付证据。"
        )
    if hits["交互与设计"]:
        topic = hits["交互与设计"][0]
        return (
            f"聚焦「{topic}」相关用户任务，结合 {evidence} 展示从需求洞察、"
            "交互方案到可用性评估的完整路径。"
        )
    if hits["数据与产品"]:
        topic = hits["数据与产品"][0]
        return (
            f"围绕「{topic}」对应的用户或业务决策问题，结合 {evidence} "
            "说明如何把复杂需求转化为可理解、可验证的产品方案。"
        )
    return f"从岗位职责中选定一个可验证问题，并用 {evidence} 提供相关证据。"


def extract_jd_markdown(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise PipelineError("Firecrawl response has no data object")
    markdown = data.get("markdown") or data.get("content")
    metadata = data.get("metadata", {})
    if not isinstance(markdown, str) or not markdown.strip():
        raise PipelineError("Firecrawl returned no full-page markdown")
    return markdown, metadata if isinstance(metadata, dict) else {}


def scrape_firecrawl(
    session: requests.Session,
    api_key: str,
    url: str,
) -> tuple[str, dict[str, Any]]:
    payload = request_json(
        session,
        "POST",
        FIRECRAWL_ENDPOINT,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"url": url, "formats": ["markdown"], "onlyMainContent": True},
        timeout=60,
    )
    if payload.get("success") is False:
        raise PipelineError("Firecrawl did not return a successful scrape")
    return extract_jd_markdown(payload)


CLOSED_LISTING = re.compile(
    r"no longer accepting applications|position has been filled|"
    r"applications are closed|job posting is closed|no longer available",
    re.IGNORECASE,
)


def build_stage_one_record(
    candidate: dict[str, Any],
    today: str,
) -> dict[str, Any]:
    review = candidate["review"]
    location = review["location"]
    country = review["country"]
    url = candidate["url"]
    score = review["match_score"]
    role_type = review["role_type"]
    title = _safe_review_text(review.get("title")) or _safe_review_text(
        candidate.get("title")
    ) or "Untitled opportunity"
    company = (
        _safe_review_text(review.get("company"))
        or _safe_review_text(candidate.get("company"))
        or infer_company(title, url)
    )
    if company == "Unknown":
        company = "Unknown Company"
    if role_type == "Master Thesis":
        role_type = "Thesis"
    return {
        "id": candidate["candidate_id"],
        "tier": 1 if score >= MIN_TIER_ONE_SCORE else 2,
        "title": title,
        "company": company,
        "location": location,
        "country": country,
        "role_type": role_type,
        "match_score": score,
        "language": "Unknown (not stated in search summary)",
        "deadline": parse_deadline(candidate["snippet"]),
        "url": url,
        "summary": first_sentence(
            _safe_review_text(review.get("summary"))
            or _safe_review_text(review.get("match_reason")),
            _safe_review_text(candidate.get("snippet")),
        ),
        "matching_projects": [],
        "tailoring_angle": _safe_review_text(review.get("tailoring_angle"))
        or (
            "待 Firecrawl 深查"
            if score >= MIN_TIER_ONE_SCORE
            else "语义审查通过；暂不深查"
        ),
        "status": "To Review",
        "applied_date": "",
        "notes": "",
        "is_new": True,
        "discovered_date": today,
    }


def assess_tier_one(
    record: dict[str, Any],
    candidate: dict[str, Any],
    session: requests.Session,
    firecrawl_key: str,
    context: dict[str, str],
    groups: dict[str, list[str]],
    projects: list[tuple[str, str, str]],
) -> dict[str, Any]:
    markdown, metadata = scrape_firecrawl(session, firecrawl_key, record["url"])
    if CLOSED_LISTING.search(markdown):
        record["notes"] = "完整 JD 已读取，但页面显示该职位不再接受申请；保留为高匹配发现。"
        record["tier"] = 2
        return record

    job_text = clean_text(markdown)
    _local_score, project_ids, hits = score_match(
        job_text, record["role_type"], context, groups, projects
    )
    if metadata.get("title") and isinstance(metadata["title"], str):
        scraped_title = clean_text(metadata["title"])
        if scraped_title and len(scraped_title) < 180 and "job details" not in scraped_title.casefold():
            record["title"] = scraped_title
    location, country = infer_location(f"{job_text} {metadata}")
    if location != "Unknown":
        record["location"] = location
        record["country"] = country
    record["summary"] = first_sentence(markdown, candidate["snippet"])
    record["deadline"] = parse_deadline(job_text) or record["deadline"]
    if re.search(r"\benglish\b", job_text, re.IGNORECASE):
        record["language"] = "English mentioned in JD; working language not inferred"
    record["tier"] = 1
    record["matching_projects"] = project_ids
    record["tailoring_angle"] = build_tailoring_angle(hits, project_ids)
    return record


def merge_opportunities(
    existing: list[dict[str, Any]],
    discovered: list[dict[str, Any]],
    today: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge by canonical URL; never overwrite user-owned fields on existing rows."""
    merged: list[dict[str, Any]] = []
    by_url: dict[str, dict[str, Any]] = {}
    ids: set[str] = set()
    for original in existing:
        item = dict(original)
        normalized = normalize_url(str(item["url"]))
        if normalized in by_url:
            raise PipelineError(f"Duplicate normalized URL already exists: {normalized}")
        if item["id"] in ids:
            raise PipelineError(f"Duplicate opportunity id already exists: {item['id']}")
        ids.add(item["id"])
        item["is_new"] = item.get("discovered_date") == today
        by_url[normalized] = item
        merged.append(item)

    added: list[dict[str, Any]] = []
    for original in discovered:
        item = dict(original)
        normalized = normalize_url(str(item["url"]))
        if normalized in by_url:
            continue
        if item["id"] in ids:
            raise PipelineError(f"New opportunity id collides with an existing id: {item['id']}")
        item["is_new"] = True
        item["discovered_date"] = today
        ids.add(item["id"])
        by_url[normalized] = item
        merged.append(item)
        added.append(item)
    return merged, added


def load_opportunities(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Opportunity data file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise PipelineError("opportunities.json must contain a JSON array")
    required = {
        "id",
        "tier",
        "title",
        "company",
        "location",
        "country",
        "role_type",
        "match_score",
        "language",
        "deadline",
        "url",
        "summary",
        "matching_projects",
        "tailoring_angle",
        "status",
        "applied_date",
        "notes",
    }
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise PipelineError(f"Opportunity {index + 1} is not a JSON object")
        missing = required - item.keys()
        if missing:
            raise PipelineError(
                f"Opportunity {index + 1} is missing required fields: {', '.join(sorted(missing))}"
            )
        if item["tier"] not in {1, 2}:
            raise PipelineError(f"Opportunity {item['id']} has an invalid tier")
        if item["role_type"] not in {"Thesis", "Internship", "Part-time"}:
            raise PipelineError(f"Opportunity {item['id']} has an invalid role_type")
        score = item["match_score"]
        if score is not None and (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise PipelineError(f"Opportunity {item['id']} has an invalid match_score")
        if "is_new" in item and not isinstance(item["is_new"], bool):
            raise PipelineError(f"Opportunity {item['id']} has an invalid is_new flag")
        if "discovered_date" in item:
            discovered_date = item["discovered_date"]
            try:
                if not isinstance(discovered_date, str) or not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}", discovered_date
                ):
                    raise ValueError("date must use YYYY-MM-DD")
                dt.date.fromisoformat(discovered_date)
            except (TypeError, ValueError) as error:
                raise PipelineError(
                    f"Opportunity {item['id']} has an invalid discovered_date"
                ) from error
        normalize_url(str(item["url"]))
    return data


def is_new_today(item: dict[str, Any], today: str) -> bool:
    return item.get("is_new") is True and item.get("discovered_date") == today


def make_digest_html(
    opportunities: list[dict[str, Any]],
    today: str,
) -> str:
    new_today = [item for item in opportunities if is_new_today(item, today)]
    tier_one = sorted(
        (item for item in new_today if item["tier"] == 1),
        key=lambda item: item["match_score"] or 0,
        reverse=True,
    )
    tier_two = [item for item in new_today if item["tier"] == 2]
    applied = sum(item["status"] == "Applied" for item in opportunities)
    interviewing = sum(item["status"] == "Interviewing" for item in opportunities)
    tailoring = sum(item["status"] == "Tailoring" for item in opportunities)

    def tier_one_score_label(item: dict[str, Any]) -> str:
        score = item.get("match_score")
        return f"{score:.1f}/10" if isinstance(score, (int, float)) else "人工升级 · 未深评"

    tier_one_cards = "".join(
        (
            '<article style="border:1px solid #e4e8e3;border-radius:12px;padding:18px;margin:12px 0;background:#fff">'
            f'<div style="font-size:12px;color:#52705b;font-weight:700">TIER 1 · {tier_one_score_label(item)}</div>'
            f'<h3 style="margin:8px 0 4px;font-size:18px">{html.escape(item["title"])}</h3>'
            f'<p style="margin:0;color:#626a62">{html.escape(item["company"])} · '
            f'{html.escape(item["location"])} · {html.escape(item["country"])}</p>'
            f'<p style="line-height:1.55">{html.escape(item["summary"])}</p>'
            f'<p style="line-height:1.55"><b>匹配切入点：</b>{html.escape(item["tailoring_angle"])}</p>'
            f'<p style="margin:0 0 14px;color:#626a62"><b>截止日期：</b>'
            f'{html.escape(item["deadline"] or "未注明")}</p>'
            f'<a href="{html.escape(item["url"], quote=True)}" style="display:inline-block;background:#496d59;'
            'color:#fff;padding:10px 14px;border-radius:8px;text-decoration:none;font-weight:700">查看岗位 / 申请</a>'
            "</article>"
        )
        for item in tier_one
    )
    tier_two_rows = "".join(
        (
            '<tr><td style="padding:10px 8px;border-bottom:1px solid #e8e9e4">'
            f'<a href="{html.escape(item["url"], quote=True)}" style="color:#365b42;font-weight:700">'
            f'{html.escape(item["title"])}</a><br><span style="color:#687068">'
            f'{html.escape(item["company"])} · {html.escape(item["location"])} · '
            f'{html.escape(item["role_type"])}</span><br>{html.escape(item["summary"])}</td></tr>'
        )
        for item in tier_two
    )
    if not tier_one:
        tier_one_cards = '<p style="color:#687068">今天没有新增 Tier 1 深度匹配岗位。</p>'
    if not tier_two:
        tier_two_rows = '<tr><td style="padding:10px 8px;color:#687068">今天没有新增 Tier 2 线索。</td></tr>'

    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>每日岗位简报 · {html.escape(today)}</title></head>
<body style="margin:0;background:#f5f7f4;color:#20231f;font-family:Arial,Helvetica,sans-serif">
<main style="max-width:720px;margin:0 auto;padding:20px 14px 36px">
  <header style="padding:16px 4px 8px">
    <div style="font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#496d59;font-weight:700">EUROPE · OPPORTUNITY DIGEST</div>
    <h1 style="font-size:26px;margin:8px 0">每日岗位简报</h1>
    <p style="color:#687068;margin:0">{html.escape(today)} · 今日新增 {len(new_today)} 个岗位</p>
  </header>
  <section style="display:flex;flex-wrap:wrap;gap:8px;margin:16px 0">
    <div style="flex:1;min-width:120px;background:#fff;border:1px solid #e4e8e3;border-radius:10px;padding:12px"><b>{len(opportunities)}</b><br><span style="color:#687068">岗位总数</span></div>
    <div style="flex:1;min-width:120px;background:#fff;border:1px solid #e4e8e3;border-radius:10px;padding:12px"><b>{sum(item["tier"] == 1 for item in opportunities)}</b><br><span style="color:#687068">Tier 1</span></div>
    <div style="flex:1;min-width:120px;background:#fff;border:1px solid #e4e8e3;border-radius:10px;padding:12px"><b>{applied}</b><br><span style="color:#687068">已投递</span></div>
    <div style="flex:1;min-width:120px;background:#fff;border:1px solid #e4e8e3;border-radius:10px;padding:12px"><b>{interviewing}</b><br><span style="color:#687068">面试中</span></div>
    <div style="flex:1;min-width:120px;background:#fff;border:1px solid #e4e8e3;border-radius:10px;padding:12px"><b>{tailoring}</b><br><span style="color:#687068">准备定制</span></div>
  </section>
  <h2 style="font-size:19px;margin:26px 0 10px">今日新增 · Tier 1 精选</h2>
  {tier_one_cards}
  <h2 style="font-size:19px;margin:26px 0 10px">今日新增 · Tier 2 可能相关</h2>
  <table role="presentation" style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e4e8e3;border-radius:10px">
    <tbody>{tier_two_rows}</tbody>
  </table>
  <p style="font-size:12px;color:#687068;margin-top:22px">Tier 2 仅依据搜索摘要整理，开放状态和资格请打开原始链接核实。看板文件随邮件附上。</p>
</main>
</body></html>"""


def send_digest_email(
    opportunities: list[dict[str, Any]],
    today: str,
    smtp_user: str,
    smtp_password: str,
    recipient: str,
) -> None:
    message = EmailMessage()
    message["Subject"] = f"EU 求职每日岗位简报 · {today}"
    message["From"] = smtp_user
    message["To"] = recipient
    message["Date"] = email.utils.format_datetime(dt.datetime.now(TIMEZONE))
    message.set_content(f"{today} 的岗位简报，请使用支持 HTML 的邮件客户端查看。")
    message.add_alternative(make_digest_html(opportunities, today), subtype="html")

    path = DASHBOARD_PATH
    maintype, subtype = "text", "html"
    message.add_attachment(
        path.read_bytes(),
        maintype=maintype,
        subtype=subtype,
        filename=path.name,
    )

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
        smtp.login(smtp_user, smtp_password.replace(" ", ""))
        smtp.send_message(message)


def require_environment() -> dict[str, str]:
    names = (
        "TAVILY_API_KEY",
        "FIRECRAWL_API_KEY",
        "GEMINI_API_KEY",
        "SUPABASE_URL",
        "SUPABASE_SERVICE_KEY",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "RECIPIENT_EMAIL",
    )
    values = {name: os.environ.get(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise PipelineError(
            "Missing required environment variables: " + ", ".join(missing)
        )
    return values


def run_pipeline() -> None:
    secrets = require_environment()
    context = load_context()
    groups = {
        "交互与设计": parse_keyword_group(context["matrix"], "交互与设计"),
        "人智交互与前沿研究": parse_keyword_group(context["matrix"], "人智交互与前沿研究"),
        "数据与产品": parse_keyword_group(context["matrix"], "数据与产品"),
    }
    projects = project_blocks(context["projects"])
    if not projects:
        raise PipelineError("No project sections were found in context/02_projects.md")

    supabase_client = create_supabase_client(
        secrets["SUPABASE_URL"],
        secrets["SUPABASE_SERVICE_KEY"],
    )
    existing = fetch_supabase_opportunities(supabase_client)
    existing_urls = {normalize_url(str(item["url"])) for item in existing}
    LOGGER.info("Loaded %s existing opportunities from Supabase", len(existing))
    today = stockholm_today()
    queries = build_search_queries(context["matrix"])
    LOGGER.info("Running %s broad Tavily queries for %s", len(queries), today)

    with requests.Session() as session:
        search_results = search_tavily(session, secrets["TAVILY_API_KEY"], queries)
        candidates: list[dict[str, Any]] = []
        for result in search_results:
            if not is_job_result(result):
                continue
            if result["normalized_url"] in existing_urls:
                continue
            candidates.append(result)

        LOGGER.info(
            "Tavily returned %s unique URLs; %s new non-blacklisted candidates remain",
            len(search_results),
            len(candidates),
        )
        gemini_client = create_gemini_client(secrets["GEMINI_API_KEY"])
        reviews = review_candidates(gemini_client, candidates)
        accepted: list[dict[str, Any]] = []
        for candidate in candidates:
            review = reviews[candidate["candidate_id"]]
            if not review["is_valid"]:
                continue
            candidate["review"] = review
            accepted.append(candidate)

        stage_one = [build_stage_one_record(candidate, today) for candidate in accepted]
        LOGGER.info(
            "Gemini accepted %s of %s candidates; %s qualify for Tier 1 before full-JD checks",
            len(accepted),
            len(candidates),
            sum(record["tier"] == 1 for record in stage_one),
        )

        for candidate, record in zip(accepted, stage_one):
            if record["tier"] != 1:
                continue
            try:
                assessed = assess_tier_one(
                    record,
                    candidate,
                    session,
                    secrets["FIRECRAWL_API_KEY"],
                    context,
                    groups,
                    projects,
                )
                record.update(assessed)
            except (PipelineError, requests.RequestException, ValueError) as error:
                LOGGER.warning(
                    "Full-JD assessment failed for %s; retaining as Tier 2: %s",
                    record["title"],
                    error.__class__.__name__,
                )
                record["notes"] = "本次未能取得完整 JD；保留在 Tier 2，后续检索可重试。"
                record["tier"] = 2
                record["matching_projects"] = []
                record["tailoring_angle"] = "待 Tier 1 深查"

    _, added = merge_opportunities([], stage_one, today)
    insert_supabase_opportunities(supabase_client, added)
    for item in existing:
        item["is_new"] = item.get("discovered_date") == today
    merged = existing + added
    LOGGER.info(
        "Inserted %s new listings into Supabase (%s Tier 1, %s Tier 2)",
        len(added),
        sum(item["tier"] == 1 for item in added),
        sum(item["tier"] == 2 for item in added),
    )

    send_digest_email(
        merged,
        today,
        secrets["SMTP_USER"],
        secrets["SMTP_PASSWORD"],
        secrets["RECIPIENT_EMAIL"],
    )
    LOGGER.info("Daily digest sent to the configured recipient")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_pipeline()


if __name__ == "__main__":
    main()
