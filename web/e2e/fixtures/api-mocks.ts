// A fake of /api/* for the browser tests, typed against the generated SDK. Every value is
// synthetic. A request that has no entry here, or that leaves the test server, is aborted
// and recorded as a problem.
import type { Page, Route } from "@playwright/test";
import type {
  AdminStats,
  CandidateProfile,
  ConversationSummary,
  DonePayload,
  ErrorPayload,
  GuestSession,
  Impressions,
  Interaction,
  JobDetail,
  JobResult,
  JobsPayload,
  MemoryView,
  MetaResponse,
  ProfileView,
  ResumeDraft,
  SavedPage,
  SearchResponse,
  TokenPayload,
} from "../../src/lib/api/types.gen";

export const MATRIX = {
  search: [
    "initial",
    "results",
    "empty",
    "degraded",
    "loading",
    "expired",
    "page-failed",
  ],
  onboarding: ["upload", "review"],
  feed: ["populated", "empty", "degraded", "skipped", "expired"],
  saved: ["populated", "empty", "removed"],
  chat: [
    "new",
    "streamed",
    "compared",
    "degraded",
    "unavailable",
    "interrupted",
  ],
  account: ["register", "login", "refused", "signed-in"],
  profile: ["memories", "no-memories", "delete-dialog"],
  "/jobs": [
    "search-match",
    "profile-match",
    "guest",
    "closed",
    "not-found",
    "loading",
    "error",
  ],
  admin: ["numbers", "nothing-yet", "error", "stranger"],
  about: ["page"],
  evals: ["page"],
  privacy: ["page"],
} as const;

export type Route_ = keyof typeof MATRIX;
export type RouteState<R extends Route_ = Route_> = (typeof MATRIX)[R][number];

const WHEN = "2026-12-01T00:00:00Z";

function job(id: number): JobResult {
  const odd = id % 2 === 1;
  return {
    id,
    title: `Senior Backend Engineer, Payments Platform ${id}`,
    // Long unbroken strings, to catch overflow at 360px.
    company: odd
      ? "Acme"
      : "Internationalconsolidatedlogisticsholdingsprivatelimitedofbengaluruandpune",
    skills: ["Python", "PostgreSQL", "AWS"],
    matched_skills: ["Python"],
    cities: ["Bengaluru"],
    city: "Bengaluru",
    country_code: "IN",
    employment_type: "full_time",
    remote_type: "remote",
    remote_eligibility: odd ? "india" : "unknown",
    seniority: "mid",
    salary_min_lpa: 10,
    salary_max_lpa: 20,
    salary_is_estimate: !odd,
    ghost_reasons: odd ? [] : ["stale_60d"],
    why_matched: `Matches Python · https://example.com/${"averylongpath".repeat(6)}`,
    onsite_days_per_week: null,
    source: "remotive",
    source_display_name: "Remotive",
    posted_at: null,
    first_seen_at: WHEN,
    last_seen_at: WHEN,
    url: "https://example.com/job",
    fit_label: odd ? "Strong fit" : "Good fit",
  };
}

const JOBS = [job(1), job(2)];

/** The search log behind every list, and behind the "search-match" link. */
export const LOG_ID = "2f8fad5b-d9cb-469f-a165-70867728950e";

const SEARCH: SearchResponse = {
  items: JOBS,
  next_cursor: "next",
  search_log_id: LOG_ID,
  parsed: {
    chips: [
      {
        field: "city",
        value: "Bengaluru",
        label: "City: Bengaluru",
        source: "rules",
      },
      {
        field: "min_salary",
        value: "10",
        label: "₹10 LPA+",
        source: "haiku",
      },
    ],
    parse_source: "rules",
    skills: ["python"],
    filters: {
      cities: ["Bengaluru"],
      remote_ok: false,
      work_modes: [],
      seniority: [],
      min_salary_lpa: 10,
      exclude_estimates: false,
    },
    cached: false,
  },
  set_aside: [],
  set_aside_universe: 0,
  relax: [],
  degraded: false,
  pipeline_version: "1",
};

const PROFILE: CandidateProfile = {
  full_name: "Test Candidate",
  headline: "Backend developer",
  location: "Pune",
  years_experience: 2,
  seniority: "mid",
  skills: ["Python", "PostgreSQL"],
  primary_roles: ["Backend engineer"],
  projects: ["Queue worker"],
  experience: [
    {
      title: "Developer",
      company: "Example Labs",
      start: "2024-01",
      end: null,
      skills_used: ["Python"],
      highlights: ["Built an API"],
    },
  ],
  education: [
    {
      institution: "Example Institute",
      degree: "BE",
      field: "Computer Science",
      graduation_year: 2023,
    },
  ],
};

const PROFILE_VIEW: ProfileView = {
  has_resume: true,
  profile: PROFILE,
  preferences: {
    cities: ["Pune"],
    seniority: ["mid"],
    remote_types: ["remote"],
  },
  skills_unmapped: ["zig"],
};

const DRAFT: ResumeDraft = { profile: PROFILE, skills_unmapped: ["zig"] };

const MEMORIES: MemoryView[] = [
  {
    id: 1,
    content: "Prefers Pune",
    created_at: WHEN,
    kind: "preference",
    effects: [{ field: "cities", value: "Pune" }],
  },
  {
    id: 2,
    content: "Likes small teams",
    created_at: WHEN,
    kind: "fact",
    effects: [],
  },
];

const SESSION: GuestSession = {
  user: { id: "0f8fad5b-d9cb-469f-a165-70867728950e", is_guest: true },
  csrf_token: "test-token",
};

const META: MetaResponse = {
  active_jobs: 1234,
  cities: ["Bengaluru", "Pune"],
  parse_models: ["haiku", "jev"],
};

const CONVERSATION: ConversationSummary = {
  id: "1f8fad5b-d9cb-469f-a165-70867728950e",
  title: "Backend roles",
  updated_at: WHEN,
};

type Frame =
  | ["token", TokenPayload]
  | ["jobs", JobsPayload]
  | ["done", DonePayload]
  | ["error", ErrorPayload];

const REPLY: Frame[] = [
  ["token", { text: "Try [[job:1]] at ₹10 LPA or more." }],
  ["jobs", { items: JOBS }],
];

const STREAMS: Partial<Record<RouteState<"chat">, Frame[]>> = {
  new: [],
  streamed: [
    ...REPLY,
    [
      "done",
      { conversation_id: CONVERSATION.id, message_id: 2, degraded: false },
    ],
  ],
  degraded: [
    ...REPLY,
    [
      "done",
      { conversation_id: CONVERSATION.id, message_id: 2, degraded: true },
    ],
  ],
  compared: [
    ["token", { text: "The first one pays more." }],
    ["jobs", { items: JOBS, compared_job_ids: JOBS.map((j) => j.id) }],
    [
      "done",
      { conversation_id: CONVERSATION.id, message_id: 2, degraded: false },
    ],
  ],
  unavailable: [
    ["error", { code: "llm_unavailable", message: "Chat is unavailable." }],
  ],
  // No terminal event: the connection dropped.
  interrupted: REPLY,
};

const sse = (frames: Frame[]) =>
  frames
    .map(
      ([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`,
    )
    .join("");

function search(state: RouteState): SearchResponse {
  if (state === "empty") return { ...SEARCH, items: [], next_cursor: null };
  return { ...SEARCH, degraded: state === "degraded" };
}

function saved(empty: boolean): SavedPage {
  return {
    items: empty
      ? []
      : JOBS.map((j) => ({ ...j, closed: j.id === 1, saved_at: WHEN })),
    next_cursor: null,
  };
}

const FEATURES: [string, number, number][] = [
  ["sem", 0.181, 0.22],
  ["lex", 0.08, 0.08],
  ["skill", 0.133, 0.2],
  ["role", 0.094, 0.12],
  ["seniority", 0.1, 0.1],
  ["location", 0.024, 0.08],
  ["salary", 0.025, 0.05],
  ["recency", 0.031, 0.05],
  ["pref", 0.05, 0.05],
  ["feedback", 0.025, 0.05],
];

function match(basis: "search" | "profile"): JobDetail["match"] {
  const omitted = basis === "profile" ? ["sem", "lex", "feedback"] : [];
  return {
    basis,
    fit_label: basis === "search" ? "Good fit" : null,
    reasons: ["Matches Python, PostgreSQL", "Matches your seniority"],
    missing_skills: ["AWS", "Kubernetes"],
    concerns: ["Salary range falls below your minimum"],
    features: FEATURES.filter(([name]) => !omitted.includes(name)).map(
      ([name, contribution, maximum]) => ({ name, contribution, maximum }),
    ),
    omitted,
  };
}

function detail(state: RouteState): JobDetail {
  const closed = state === "closed";
  const base = job(closed ? 2 : 1);
  const source = {
    job_id: base.id,
    source: base.source,
    source_display_name: base.source_display_name,
    url: base.url,
  };
  return {
    job: base,
    description: [
      "About the role",
      "You will build and run the payments platform with a small team.\n- Design APIs in Python\n- Keep PostgreSQL fast",
      // Must appear as written, and neither run nor widen the page.
      '<script>document.title = "run"</script><img src="x" onerror="alert(1)"> [apply](https://example.com/x)',
      `https://example.com/${"averylongpath".repeat(12)}`,
    ].join("\n\n"),
    description_truncated: closed,
    status: closed ? "closed" : "open",
    canonical_id: base.id,
    sources: [
      ...(closed ? [] : [source]),
      {
        ...source,
        job_id: 3,
        source: "greenhouse",
        source_display_name: "Greenhouse",
      },
      {
        ...source,
        job_id: 4,
        source: "hn",
        source_display_name: "Hacker News",
      },
    ],
    match:
      state === "search-match"
        ? match("search")
        : state === "profile-match"
          ? match("profile")
          : null,
  };
}

const rate = (count: number, seen: number) => ({
  count,
  seen,
  rate: seen < 20 ? null : count / seen,
});
const STATS: AdminStats = {
  days: 7,
  launch: {
    first_day: "2026-12-26",
    last_day: "2027-01-08",
    real_users: 4,
    target_users: 20,
    interactions: 31,
    target_interactions: 100,
  },
  online: {
    ctr_at_10: rate(6, 50),
    save_rate: rate(1, 3),
    skip_rate: rate(2, 60),
    searches: 9,
    sessions: 4,
    searches_per_session: 2.25,
  },
  llm: {
    month_usd: 0.53,
    month_limit_usd: 2,
    days: ["agent_chat", "memory_extract", "query_parse", "rerank"].map(
      (purpose) => ({ day: "2026-12-27", purpose, calls: 3, cost_usd: 0.006 }),
    ),
  },
  index: ["active", "expired", "removed"].map((status) => ({
    source: "board_discovery",
    status,
    jobs: 1200,
  })),
  runs: ["succeeded", "partial", "failed", "running"].map((status, i) => ({
    source: "board_discovery",
    status,
    started_at: `2026-12-0${i + 1}T22:15:00Z`,
    finished_at: status === "running" ? null : `2026-12-0${i + 1}T22:18:00Z`,
    fetched: 12000,
    inserted: 40,
    updated: 100,
    expired: 9,
    failed: 1,
  })),
};
const NO_STATS: AdminStats = {
  ...STATS,
  launch: { ...STATS.launch, first_day: null, last_day: null },
  online: { ...STATS.online, searches: 0, searches_per_session: null },
  llm: { ...STATS.llm, days: [] },
  index: [],
  runs: [],
};

/** What the browser may record: opens and views of listed jobs, and never their position. */
function checkTracking(
  route: Route_,
  body: Interaction | Impressions,
  csrf: string | undefined,
  problems: string[],
) {
  const seen = "job_ids" in body;
  if (!seen && body.action !== "click" && body.action !== "apply_click") return;
  const lists = seen ? ["search", "feed"] : ["search", "feed", "/jobs"];
  if (!lists.includes(route)) problems.push(`${route} recorded a view or open`);
  if (body.search_log_id !== LOG_ID)
    problems.push("tracking did not name the search log");
  if (csrf !== SESSION.csrf_token) problems.push("tracking had no CSRF token");
  if ("position" in body) problems.push("tracking sent a position");
}

/** Call before `page.goto`. Anything unexpected is pushed to `problems`. */
export async function installMocks<R extends Route_>(
  page: Page,
  route: R,
  state: RouteState<R>,
  problems: string[],
) {
  const origin = "http://localhost:3100";
  await page.context().route("**/*", async (request: Route) => {
    const method = request.request().method();
    const url = new URL(request.request().url());
    if (url.origin !== origin) {
      problems.push(`request to another host: ${url.origin}`);
      return request.abort();
    }
    if (!url.pathname.startsWith("/api/")) return request.continue();

    const json = (body: unknown) => request.fulfill({ json: body });
    const nextPage = () => {
      const expired = state === "expired";
      if (!expired && state !== "page-failed")
        problems.push("an unexpected request for another page");
      return request.fulfill({
        status: expired ? 422 : 503,
        json: {
          error: {
            code: expired ? "http_error" : "unavailable",
            message: expired ? "invalid_cursor" : "",
          },
        },
      });
    };
    switch (`${method} ${url.pathname.replace(/\/\d+$/, "/{id}")}`) {
      case "POST /api/auth/guest":
        return json(SESSION);
      case "POST /api/auth/register":
        return json({
          ...SESSION,
          user: { ...SESSION.user, is_guest: false, email: "asha@example.com" },
        } satisfies GuestSession);
      case "POST /api/auth/login":
        return request.fulfill({
          status: 401,
          json: {
            error: {
              code: "wrong_credentials",
              message: "Wrong email or password.",
            },
          },
        });
      case "GET /api/admin/stats":
        if (state === "stranger" || state === "error")
          return request.fulfill({
            status: state === "error" ? 503 : 404,
            json: { error: { code: "x", message: "" } },
          });
        return json(state === "numbers" ? STATS : NO_STATS);
      case "GET /api/meta":
        return json(META);
      case "GET /api/jobs/search":
        // Never answered: the skeleton stays for as long as the checks take.
        if (state === "loading") return;
        if (url.searchParams.get("cursor")) return nextPage();
        return json(search(state));
      case "GET /api/jobs/{id}":
        if (state === "loading") return;
        if (state === "not-found" || state === "error")
          return request.fulfill({
            status: state === "error" ? 503 : 404,
            json: {
              error: {
                code: state === "error" ? "unavailable" : "not_found",
                message: "",
              },
            },
          });
        if (
          state === "search-match" &&
          url.searchParams.get("search_log_id") !== LOG_ID
        )
          problems.push("the job page did not send its search log");
        return json(detail(state));
      case "GET /api/recommendations":
        if (url.searchParams.get("cursor")) return nextPage();
        return json({
          ...SEARCH,
          items: state === "empty" ? [] : JOBS,
          next_cursor: state === "expired" ? "next" : null,
          degraded: state === "degraded",
        } satisfies SearchResponse);
      case "GET /api/saved":
        return json(saved(state === "empty"));
      case "POST /api/interactions":
      case "POST /api/interactions/impressions": {
        const body = request.request().postDataJSON();
        const csrf = request.request().headers()["x-csrf-token"];
        checkTracking(route, body, csrf, problems);
        return "job_ids" in body
          ? request.fulfill({ status: 204 })
          : json(body);
      }
      case "GET /api/profile":
      case "PUT /api/profile":
        return json(PROFILE_VIEW);
      case "POST /api/profile/resume":
        return json(DRAFT);
      case "GET /api/memory":
        return json(state === "no-memories" ? [] : MEMORIES);
      case "DELETE /api/memory/{id}":
        return request.fulfill({ status: 204 });
      case "GET /api/conversations":
        return json([] satisfies ConversationSummary[]);
      case "POST /api/chat": {
        const frames =
          route === "chat"
            ? STREAMS[state as RouteState<"chat">]
            : STREAMS.streamed;
        return request.fulfill({
          contentType: "text/event-stream",
          body: sse(frames ?? []),
        });
      }
    }
    problems.push(`unmocked request: ${method} ${url.pathname}`);
    return request.abort();
  });
}
