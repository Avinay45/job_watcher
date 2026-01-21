import os
import json
import smtplib
import hashlib
from email.message import EmailMessage
from typing import List, Dict
import requests
from datetime import datetime, timedelta

# =========================================================
# ================= USER CONTROLS =========================
# =========================================================
TIME_FILTER = "week"        # "hour" | "week" | "month" | "any"
ROLE_FILTER = "any"         # "fresher" | "experienced" | "any"

# =========================================================
# ================= EMAIL CONFIG ==========================
# =========================================================
EMAIL_FROM = os.getenv("ALERT_EMAIL_FROM")
EMAIL_TO = os.getenv("ALERT_EMAIL_TO")
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")

SEEN_FILE = "seen_jobs.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 JobWatcherBot"
}

# =========================================================
# ================= KEYWORDS ==============================
# =========================================================
ROLE_KEYWORDS = [
    "software engineer",
    "sde",
    "full stack",
    "ai engineer",
    "machine learning",
    "ml engineer",
]

FRESHER_KEYWORDS = [
    "fresher",
    "graduate",
    "new grad",
    "entry level",
    "junior",
    "0-1",
    "0-2",
]

EXPERIENCED_KEYWORDS = [
    "2+ years",
    "3+ years",
    "senior",
    "lead",
    "staff",
    "principal",
]

# =========================================================
# ================= UTILITIES =============================
# =========================================================
def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(list(seen), f, indent=2)

def job_uid(job):
    raw = f"{job['company']}|{job['title']}|{job['location']}|{job['url']}"
    return hashlib.sha256(raw.encode()).hexdigest()

def keyword_match(text):
    return any(k in text.lower() for k in ROLE_KEYWORDS)

def detect_experience(text):
    text = text.lower()
    if any(k in text for k in FRESHER_KEYWORDS):
        return "Fresher"
    if any(k in text for k in EXPERIENCED_KEYWORDS):
        return "Experienced"
    return "Any"

def experience_allowed(exp):
    if ROLE_FILTER == "any":
        return True
    return exp.lower() == ROLE_FILTER.lower()

def time_allowed(posted):
    if TIME_FILTER == "any":
        return True

    now = datetime.utcnow()
    if TIME_FILTER == "hour":
        return posted >= now - timedelta(hours=1)
    if TIME_FILTER == "week":
        return posted >= now - timedelta(days=7)
    if TIME_FILTER == "month":
        return posted >= now - timedelta(days=30)

    return True

# =========================================================
# =============== DATE PARSER (IMPORTANT) =================
# =========================================================
def parse_posted_date(date_str):
    """
    Handles inconsistent formats like:
    - 2025-01-07T10:30:00Z
    - December 7, 2025
    Falls back safely.
    """
    if not date_str:
        return datetime.utcnow()

    date_str = date_str.strip()

    # ISO format
    try:
        return datetime.fromisoformat(date_str.replace("Z", ""))
    except ValueError:
        pass

    # Human-readable format
    try:
        return datetime.strptime(date_str, "%B %d, %Y")
    except ValueError:
        pass

    return datetime.utcnow()

# =========================================================
# ================= EMAIL ================================
# =========================================================
def send_email(subject, html):
    if not all([EMAIL_FROM, EMAIL_TO, SMTP_HOST, SMTP_USER, SMTP_PASS]):
        print("⚠️ SMTP not configured; email skipped.")
        return

    msg = EmailMessage()
    msg["From"] = EMAIL_FROM
    msg["To"] = EMAIL_TO
    msg["Subject"] = subject
    msg.add_alternative(html, subtype="html")

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)

    print(f"📧 Email sent: {subject}")

# =========================================================
# ================= JOB FETCHERS ==========================
# =========================================================
def fetch_google_jobs():
    url = "https://careers.google.com/api/v3/search/"
    res = requests.get(
        url,
        params={"q": "software engineer"},
        headers=HEADERS,
        timeout=15
    ).json()

    jobs = []
    for j in res.get("jobs", []):
        title = j.get("title", "")
        if not keyword_match(title):
            continue

        exp = detect_experience(title)
        if not experience_allowed(exp):
            continue

        posted = datetime.utcnow()  # Google does not expose post date
        if not time_allowed(posted):
            continue

        jobs.append({
            "company": "Google",
            "title": title,
            "location": ", ".join(j.get("locations", [])),
            "experience": exp,
            "posted": posted.strftime("%Y-%m-%d"),
            "url": f"https://careers.google.com/jobs/results/{j.get('job_id')}"
        })

    return jobs

def fetch_amazon_jobs():
    url = "https://www.amazon.jobs/en/search.json"
    res = requests.get(
        url,
        params={"keywords": "software engineer"},
        headers=HEADERS,
        timeout=15
    ).json()

    jobs = []
    for j in res.get("jobs", []):
        title = j.get("title", "")
        if not keyword_match(title):
            continue

        exp = detect_experience(title)
        if not experience_allowed(exp):
            continue

        posted = parse_posted_date(j.get("posted_date"))
        if not time_allowed(posted):
            continue

        jobs.append({
            "company": "Amazon",
            "title": title,
            "location": j.get("location_name", ""),
            "experience": exp,
            "posted": posted.strftime("%Y-%m-%d"),
            "url": "https://www.amazon.jobs" + j.get("job_path", "")
        })

    return jobs

# =========================================================
# ================= CORE ================================
# =========================================================
def collect_jobs():
    jobs = []
    jobs.extend(fetch_google_jobs())
    jobs.extend(fetch_amazon_jobs())
    return jobs

def format_email(jobs):
    rows = ""
    for j in jobs:
        rows += f"""
        <tr>
            <td>{j['company']}</td>
            <td>{j['title']}</td>
            <td>{j['experience']}</td>
            <td>{j['location']}</td>
            <td>{j['posted']}</td>
            <td><a href="{j['url']}" target="_blank">Apply</a></td>
        </tr>
        """

    return f"""
    <html>
    <body>
        <h2>🔥 Job Alerts ({TIME_FILTER.upper()} | {ROLE_FILTER.upper()})</h2>
        <table border="1" cellpadding="8" cellspacing="0">
            <tr>
                <th>Company</th>
                <th>Role</th>
                <th>Experience</th>
                <th>Location</th>
                <th>Posted</th>
                <th>Apply</th>
            </tr>
            {rows}
        </table>
    </body>
    </html>
    """

def main():
    seen = load_seen()
    new_jobs = []

    for job in collect_jobs():
        uid = job_uid(job)
        if uid not in seen:
            seen.add(uid)
            new_jobs.append(job)

    if new_jobs:
        subject = f"[JobWatcher] {len(new_jobs)} new jobs ({TIME_FILTER}, {ROLE_FILTER})"
        send_email(subject, format_email(new_jobs))
        save_seen(seen)
    else:
        print("😴 No new jobs found")

if __name__ == "__main__":
    main()
