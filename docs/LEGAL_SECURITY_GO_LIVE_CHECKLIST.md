# Junior Lawyer Legal & Security Go-Live Review Checklist

Release Candidate: **0.30.0-rc.1**  
Database Revision: **20260818_0050**

Before enabling production traffic for a law firm pilot or production rollout, each item in this checklist must be verified and signed off by the security lead and supervising advocate.

---

## 1. Security & Authentication Baseline

- [ ] **MFA Enforcement**: TOTP MFA is mandatory for all owner, dmin, and partner memberships.
- [ ] **Session Security**:
  - SECURITY_COOKIE_SECURE=true (Secure flag on all cookies).
  - SameSite=Lax or SameSite=Strict enforced.
  - Session TTL bounded to 24 hours max with explicit revocation on logout.
- [ ] **Cross-Origin & CSRF Protection**:
  - FRONTEND_ORIGINS explicitly restricted to production HTTPS domains (e.g. https://legal.example.com).
  - No wildcard * allowed in production CORS headers.
  - Custom CSRF header / anti-forgery validation enabled on state-modifying requests.
- [ ] **Security Headers & CSP**:
  - Content-Security-Policy configured without unsafe-eval.
  - X-Frame-Options: DENY or rame-ancestors 'none'.
  - X-Content-Type-Options: nosniff.
  - Strict-Transport-Security: max-age=31536000; includeSubDomains.

---

## 2. Rate Limiting & Denial-of-Service Defense

- [ ] **Distributed Redis Limiter**: RATE_LIMIT_BACKEND=redis active with TLS connection string (ediss://).
- [ ] **Fail-Closed Verification**: Tested that missing Redis or connection failure fails closed and produces HTTP 503 on /health/ready.
- [ ] **Strict Auth Rate Limits**: Login, MFA, and client portal authentication endpoints restricted to <= 10 attempts / minute per IP.

---

## 3. Legal Compliance & Data Privacy

- [ ] **AI Provider Data Protection Agreement (DPA)**:
  - Zero Data Retention (ZDR) addendum signed with LLM provider (Google Vertex AI / Azure OpenAI / Anthropic).
  - Client confidential documents and draft filings are NOT used for foundation model training.
- [ ] **Court Data Licensing & Connectors**:
  - Public court judgment feeds compliant with open-access terms.
  - Automated CAPTCHA bypass is strictly disabled; manual captcha or licensed API endpoints used.
- [ ] **Ethical Walls & Multi-Tenancy**:
  - Multi-tenant client/matter data isolation validated with zero cross-organization leakage in security matrix test.

---

## 4. Legal Accuracy & Remedy Rules Verification

- [ ] **Supervising Lawyer Sign-Off**:
  - Active statutory remedy rule packs (CPC, CrPC/BNSS, IBC, N.I. Act) reviewed and approved by licensed advocate.
  - Limitation period calculations verified against relevant statutory schedules.
- [ ] **Unverified Rule Safeguard**:
  - All draft or unverified legal remedy rules remain disabled (enabled=false) until formal validation.

---

## 5. Accessibility & Multilingual Review (EN / HI)

- [ ] **Keyboard Navigation**: Complete matter intake, document review, and search flows operable entirely without mouse (Tab/Shift-Tab, Enter, Escape).
- [ ] **Screen-Reader Compatibility**:
  - NVDA / VoiceOver / JAWS pass on critical forms and document viewer in English.
  - Screen-reader pass completed on Hindi UI elements and vernacular OCR outputs.
- [ ] **Contrast & Focus Indicators**: Visible focus rings on all interactive elements; WCAG 2.1 AA color contrast compliance.

---

## Sign-Off

| Role | Name / Identifier | Decision | Date |
|---|---|---|---|
| **Security Officer** | ________________________ | [ ] Approved / [ ] Blocked | ____________ |
| **Supervising Advocate** | ________________________ | [ ] Approved / [ ] Blocked | ____________ |