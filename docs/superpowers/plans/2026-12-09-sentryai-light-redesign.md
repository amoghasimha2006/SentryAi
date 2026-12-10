# SentryAI Light Redesign Implementation Plan

> **For agentic workers:** Use Superpowers executing-plans for inline execution.

**Goal:** Redesign every SentryAI route as a cohesive, light-first academic demo.

**Architecture:** Keep routes, data requests, forms and workflow state in the current application. Use shared presentation components, CSS tokens and Recharts formatters.

**Tech stack:** React, TypeScript, Tailwind, Recharts, Lucide and Vite.

**Spec:** The approved page-by-page design and follow-up requirements in this chat.

## Constraints

- Keep the existing dependencies, API contracts, database, model code, and saved results.
- Preserve risk colors, missing values, and numerical meaning.
- Validate the rendered UI at desktop, laptop, and mobile widths.

## Tasks

- [x] Capture the original UI and verify the Git checkpoint before changes.
- [x] Build shared tokens, authentication layout, route shell and result scope controls. Verify protected navigation and sign-in.
- [x] Redesign the operational and model workflow pages with their existing request and form handlers. Verify filters, preview, training and alert actions.
- [x] Build shared chart tooltips and formatters, then update fleet, model, SMART, SHAP and data quality views. Verify units, missing values, hover, keyboard and responsive layout.
- [x] Run the frontend build, backend tests and browser checks using the demo data. Capture the final comparison screenshots.
