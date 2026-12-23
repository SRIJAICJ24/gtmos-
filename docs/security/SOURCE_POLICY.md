# Source Policy

Allowed: public company/product/job pages, public RSS, public GitHub, public YouTube
metadata/transcripts when legitimately accessible, public business information, and
user-authorized sources. Adapters must respect robots, platform terms, rate limits,
copyright, and configured jurisdictional policy.

**robots.txt** is checked before every page and feed, following RFC 9309
(`services/research_gateway/app/security/robots.py`). A disallowed page is not
requested, and the brief says it was not read. If a site's robots.txt fails with a
server error, nothing on that site is read. GoPilot identifies itself as
`GoPilotResearch`.

**Job listings** come from the public endpoints that Greenhouse, Lever and Ashby
document for reading a company's published roles. These are interfaces meant for
programs, not crawled pages, so robots.txt is not consulted for them. A board is
read only when the company's own website links to it. Listings contain job titles,
locations and dates; no applicant or employee data is requested or stored.

**Repeat checks.** The worker reads each researched company again every
`WATCH_EVERY_DAYS` days (7 by default, 0 to disable), at most once a day each.

**Not used: the Internet Archive.** Comparing a company's site with archived copies
was prototyped and dropped. The comparisons were not reliable enough to report as
fact, and in September 2026 the Archive said it was struggling with waves of
automated traffic.

Prohibited: CAPTCHA/paywall bypass, credential harvesting, private/session-backed
social scraping, unauthorized cookie reuse, private personal data, mass contact
scraping, platform-control evasion, or request-triggered dependency installation.
Unsupported or authentication-required sources return typed failures, never bypasses.
