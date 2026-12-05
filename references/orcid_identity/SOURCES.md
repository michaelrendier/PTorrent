# ORCID identity sources (2026-12-02, PTorrent)
openid.md: https://raw.githubusercontent.com/ORCID/ORCID-Source/main/orcid-web/ORCID_AUTH_WITH_OPENID_CONNECT.md (read: scope, nonce, flows, claims, lifetime)
openid_info.html, openid_faq.html: info.orcid.org API tutorial and integration guide (searched, not read in full)
why_emails.html: https://info.orcid.org/ufaqs/why-cant-i-read-all-email-addresses/ (only verified emails are public)
record.json: ORCID public API, sample iD 0000-0002-1825-0097 (history.verified-email, deactivation-date)
orcid.org/.well-known/openid-configuration (claims: family_name given_name name auth_time iss sub; RS256)
NOT READ: support article "Verifying your email address" (403); email-domains and trust-markers pages (timed out); ORCID Public API terms.

## ORCID licensing (read 2026-12-05; local copies beside this file)
- openid.md: ORCID-Source, MIT-style licence (ORCID-Source_LICENSE.md): may be redistributed with that notice; excludes branding.
- Public APIs Terms of Service https://info.orcid.org/public-client-terms-of-service/ : non-commercial use only; credentials are personal to an individual and may not be shared or transferred; client secret never in public code; no continuous polling; rate limits; no spam to addresses from records; no implied endorsement.
- Brand guidelines https://info.orcid.org/brand-guidelines/ : icons used unaltered; ORCID(TM) on first prominent use; attribution language for the marks.
