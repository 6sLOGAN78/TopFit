---
phase: 4
slug: profiles-ranking-personalised-feed
status: reviewed
shadcn_initialized: true
---
# TopFit onboarding, feed and saved jobs

## Design system and registry

Extend the Phase 3 UI contract, web/src/app/globals.css and .planning/design/DESIGN.md. Use the installed Base UI shadcn primitives, lucide-react and existing Search SiteHeader, JobCard and DegradedNotice. No external registries or new fonts. Keep the current light theme.

## Spacing and layout

Use 4px increments with 8px between controls, 12px between rows, 16px card padding, 24px sections and 32px between major steps. Center a single 640px form or 800px results column. Use 16px gutters below 768px and 24px above. Stack fields and wrap actions on mobile. No horizontal scrolling at 320px. Use 8px controls, 12px cards and 44px tap targets.

## Typography and color

Inter 400/600. Use 12px/1.4 metadata, 14px/1.5 body and buttons, 16px/1.5 headings and inputs. Reserve 36px/1.2 for the existing hero. Use foreground #1a1a1a and muted #5d5b54 on white or surface #f6f5f4. Reserve brand #5645d4 with white text for the primary step action and focus rings. Use text labels alongside success, warning and destructive tokens. Keep 2px focus rings with offset. Limit transitions to 150ms, sheets to 200ms and respect reduced motion.

## Routes, copy and interaction

- Header links Search, For you and Saved mark the active route with aria-current. Preserve the search URL and settings. Collapse links into an accessible menu if they wrap.
- /onboarding shows “Step 1 of 3” and “Choose a resume”. Label the file control “PDF, DOCX or TXT · Up to 5 MB and 10 pages”. Explain “We keep extracted text until you delete it. We discard the file.” Disable duplicate submissions during “Reading resume…”. For oversized, scanned, invalid and timed-out input explain the cause and offer “Choose another file” or “Try again”. Allow “Continue without a resume” to enter fields manually.
- Step 2 “Review your profile” renders every SPEC §9.1 field including editable lists, dates, highlights, nested education and experience. Show unmapped skills for correction. Provide Add, Remove, Back and “Set preferences”. Step 3 “Choose your preferences” covers §9.2 including annual INR. “Save and view jobs” leads to /feed. Back and recoverable errors retain edits in memory. Focus the first invalid field and link its inline error.
- /feed “For you” shows three aria-hidden skeletons with a live “Finding jobs…” status. Without a profile show “Create your profile”. If exhausted show “No more matches” and “Search all jobs”. On failure show “Couldn’t load jobs” and “Try again”. When degraded announce “Showing matches based on your skills and preferences.” Keep cards usable.
- JobCard order is title, company, Strong fit / Good fit / Stretch, location and eligibility, salary, reasons, missing skills and concerns when known, then source and freshness. Use “Salary not listed” and “Eligibility unknown” for absent values. Never show percentages. Save and Skip are secondary buttons. Open links to the original posting. Use “Load more” for further results.
- Skip opens a labelled dialog with Too senior, Wrong location, Wrong stack, Job closed and Not interested. Require a choice before “Skip job”. Cancel or Escape restores focus. After successful Save or Skip announce the change and focus the next card or empty heading. On failure retain the card and offer Retry.
- /saved “Saved jobs” uses the same cards with Open and saved state. Show “No saved jobs yet” and “Browse your feed” when empty. Show expired postings as “Closed” with no active Open link. Reuse feed loading, retry and pagination patterns.
- Settings separates “Delete resume text” from “Delete all my data”. Explain what remains for each action. Require a confirmation dialog for both and typed DELETE for all data. Focus Cancel initially. After full deletion clear client state and return to Search. Announce failure with a retry action.

## Acceptance

Check at 320, 768 and 1280px, 200% zoom, keyboard only and reduced motion. Verify labelled controls, first-error focus, polite progress, assertive failures, dialog focus containment and restoration, text contrast 4.5:1 and visible focus 3:1. Verify no private fields in URLs or persistent browser storage.
