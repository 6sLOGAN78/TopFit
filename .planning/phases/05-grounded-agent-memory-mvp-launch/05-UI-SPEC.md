---
phase: 5
slug: grounded-agent-memory-mvp-launch
status: reviewed
shadcn_initialized: true
---
# TopFit chat and profile UI contract

## Design system and spacing

Inherit Phase 4 cards, dialogs, preference fields and header, plus the existing Base UI shadcn components and Lucide icons. No external registry. Use Inter at 12/14/16/36px with line heights 1.4/1.5/1.5/1.2 and weights 400/600. Reserve 36px for the search hero. Use 16px inputs. Use 4px increments, 8px control gaps, 12px row gaps, 16px padding, 24px sections and 32px page gutters, reduced to 16px on mobile. Retain 8px controls, 12px cards, 44px targets and 2px offset focus rings.

## Color and motion

Light background #ffffff, surface #f6f5f4, ink #1a1a1a, secondary #5d5b54, primary #5645d4 on white with white button text. Dark background #141419, surface #22222b, ink #fafafa, secondary #c4c4ce and primary #bcb3ff with #141419 text. Apply through semantic tokens across all routes. Audit borders, alerts, focus and links in both themes. Use system preference initially with a Settings choice of System, Light or Dark. Persist only the theme choice. Use 150ms transitions and disable motion and smooth scroll under reduced motion.

## Chat

- Header adds Chat and Profile, collapsing navigation behind a labelled menu when it wraps. /chat has a New chat action, conversation picker and “What kind of job are you looking for?” with a labelled multiline input. Send is primary. Enter submits, Shift+Enter inserts a line break. Preserve IME composition.
- At 960px and up, use two minmax(0,1fr) columns inside 1200px with a 24px gap. Transcript and composer on the left, “Jobs from this chat” on the right. Below 960px stack transcript, composer and jobs in document order. A “View jobs (N)” link moves focus to the results heading. Ensure the keyboard and composer never obscure focus.
- Show “Searching jobs…”, “Checking job details…”, “Updating preferences…” or “Saving job…” from tool names. Stream text without moving focus. Announce status and complete replies politely once, never each token. Stop cancels. Do not force scroll when reading earlier messages. Render validated references as links to card headings, with the same Open, Save and Skip controls as the feed.
- Empty results say “No jobs matched those filters. Try a wider location or lower salary.” Partial failure retains verified cards. For unavailable or budget-limited chat display “Chat is unavailable right now. You can still search jobs.” Offer “Search jobs” without copying private messages to the URL. Show “Connection interrupted” and “Try again” after an interrupted stream. Never automatically replay mutations.

## Profile

At /profile use a 640px column with editable Preferences, “What I remember” and “Your data”. Display each memory with its effect, date and a Delete button named for that item. “Delete this memory?” explains which preference will change. Focus Cancel initially, trap focus, support Escape and return to the next row after success. Refresh preferences and feed. Show “No memories yet” when empty. Reuse the Phase 4 account deletion dialog with typed DELETE. Acknowledge successful edits with “Preferences saved”.

## State and accessibility checks

Apply the matrix to Search, onboarding, feed, saved, chat and profile. Use aria-hidden placeholders with a polite loading label. Empty states link to a useful next action. Failed edits retain input and offer Retry. Degraded ranking keeps cards usable with the Phase 4 notice. Model outages retain manual entry and ordinary search. Status changes use text plus icon. Verify 360, 768 and 1280px, 200% zoom, keyboard order, screen reader names, focus restoration, wrapping long URLs and no horizontal overflow. Require 4.5:1 normal text and 3:1 large text and essential UI contrast. Record exceptions by route and theme.
