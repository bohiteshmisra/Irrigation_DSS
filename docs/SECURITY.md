# Security and privacy

No independent security audit has been done. A CERT-In empanelled auditor must test the system before go-live.

## Controls in place

| Area | Control |
|---|---|
| Sign-in | Argon2 password hashes, 12-character rule, 15-minute lock after 5 failures, TOTP MFA for administrators, secretariat, chief and executive engineers |
| Sessions | Random token stored as a hash, HttpOnly and SameSite=Strict cookie, 30-minute idle and 12-hour total limit, new token after MFA |
| Access | Role and jurisdiction checked on the server for every endpoint, tile, report and photo |
| Requests | Custom header against cross-site requests, rate limits, strict content security policy, upload size limit, parameterised queries |
| Personal data | Owner names masked. Revealing needs a role and a written purpose, which goes to the audit log. Uploads with an Aadhaar column or a number that looks like one are refused |
| Audit | Append-only by database trigger and chained by hash. **Administration > Check integrity** or `manage verify-audit` finds a changed row |
| Secrets | Generated at installation in `.env`, readable only by administrators and the service account. MFA secrets are encrypted |
| Field equipment | No code that writes to SCADA. Place the server outside the control zone and allow only read access to a historian (IEC 62443) |

## Known limits

- Removing the newest audit rows by a database superuser would not break the chain. Copy the last hash to a separate system daily
- The application database user owns its tables, so a person holding that password could switch off the triggers. Restrict access to `.env`
- Landholder names are stored as text protected by access rules and disk encryption, not by column encryption
- The rate limit counts per web process

## Needs legal or departmental confirmation

1. Purpose, notice and retention periods for landholder data under the Digital Personal Data Protection Act 2023 and its Rules
2. Agreements for each government data source, including permitted storage
3. Log retention and incident reporting under the CERT-In directions
4. Sharing and accuracy limits for canal and structure locations under national geospatial guidelines
5. Hosting location, backup location and certificate authority
6. GIGW and WCAG conformance audit
7. Whether this repository should stay public
