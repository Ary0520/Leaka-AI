# Security policy

Leaka stores credentials for the apps it tests and drives a real browser with an LLM, so security reports matter
a lot to us. Thank you for taking the time.

## Reporting a vulnerability

**Please don't open a public issue.** Report privately in one of two ways:

- GitHub: **Security → Report a vulnerability** on this repository (private advisory), or
- email **aryansinhag@leaka.live** with "SECURITY" in the subject.

Include what you found, how to reproduce it, and the impact you expect. We'll acknowledge the report within
5 days, keep you updated, and credit you in the fix unless you'd rather stay anonymous.

## Supported versions

Leaka is alpha. Only the latest `main` gets security fixes.

## Scope

In scope: the backend API, workers, MCP server, frontend dashboard and browser extension in this repository.
Especially:

- reading or using another user's or workspace's data, credentials or sessions
- leaking secrets (model keys, integration tokens, test-account passwords, cookies)
- server-side request forgery from the worker or API
- prompt injection from a tested web page that makes the agent act outside the test

Out of scope: vulnerabilities in the apps you point Leaka at, and issues that need a compromised machine or
admin access you already have.

## Running Leaka safely

- Test **staging** with a **dedicated test account**, never production or a real admin login.
- Set a strong `SECRET_STORE_KEY` so stored secrets are encrypted with your own key.
- Don't expose the API to the internet without TLS and a restricted `CORS_ORIGINS`.
- Your chosen model provider receives page content and the agent's steps.
