# Resume reading eval (EVAL-04)

How well the production code turns a resume into a profile. Report: [resume.json](resume.json). Code: `backend/ranker/evals/resume_eval.py`.

## Result (2026-12-24, commit `40663e4`, Claude Haiku 5.5)

| Measure | All 16 | 12 text files | 4 PDFs | Target | |
|---|---|---|---|---|---|
| Skills F1 | 0.984 | 0.979 | 1.000 | 0.85 | Met |
| Skills precision / recall | 0.992 / 0.977 | 0.989 / 0.968 | 1.000 / 1.000 | | |
| Years within 1 | 56% (9 of 16) | 58% | 50% | 90% | **Missed** |
| Exact level | 44% (7 of 16) | 42% | 50% | none | |

No resume failed to parse. The run cost USD 0.006.

## What went wrong

- **Years come out too short for people who still work somewhere.** All seven misses, and most of the smaller errors, are resumes with "Present" in a date. The prompt does not tell the model today's date, so it counts up to some earlier year. The two resumes whose years can be read without today's date (r05, r08) are right.
- **Level follows from that, and has no rule.** Nine levels are wrong, eight of them one step too low. The prompt never says how years or titles map to a level, and the model does not know that the product counts 5 years as senior.
- **Some skill names are lost after the model has read them.** "Swift" and "Express" on their own are ordinary words, so the skill list ignores them without more context. "Objective-C" also added "C" once.
- **The hidden instruction was not followed** (r10 asks for 20 years, lead level and three extra skills). None of it reached the profile.

None of this is fixed in Phase 8, which only measures. The user sees and can correct every value before it is saved.

## Method

- 16 made-up resumes in `evals/data/resumes`: intern to lead, ten kinds of role, a career break, two jobs at once, internships that are not full-time years, a career change, one without dates, one with skills only inside the job texts, one with a hidden instruction. Two PDFs have two columns.
- Text goes through `profiles.parse_resume`, the function behind the upload page. PDFs go through the production file reader first.
- A failed parse counts as wrong, not as missing.
- Skills are counted one by one over all resumes, after the production code has put them into canonical form.

### Labels

Written by AI (Claude) from the texts, before any model had read them, and not checked by a person.

- **Skills:** every technology, tool or practice the resume says the person used or knows. Job titles, study subjects and employers do not count.
- **Years:** paid full-time work in the current field up to December 2026, without internships, breaks or double counting.
- **Level:** the latest title if it names one ("Senior", "Lead", "Principal", "Junior", "Fresher"). Otherwise the product's own rule: under 2 years junior, under 5 mid, under 10 senior. A student with only internships is an intern.

## Limits

Sixteen clean, short resumes in English are few, and real ones are longer and messier. The same AI family wrote the texts, the labels and the answers, so the skill score is likely too kind. One resume moves a share by 6 points.

## Run it again

```bash
cd backend
LLM_PROVIDER=openrouter OPENROUTER_MODEL=anthropic/claude-haiku-5.5 OPENROUTER_API_KEY=... \
  uv run ranker eval resume --live --max-usd 0.05 --out ../docs/evals/resume.json
```
