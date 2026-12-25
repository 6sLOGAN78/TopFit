/**
 * Records the two-minute demo on the live site (LNCH-03). Not a test: CI never runs it.
 *
 *   node e2e/demo.record.ts https://topfit.duckdns.org OUT_DIR [--rehearse] [GRAFANA_PNG]
 *
 * It uses a new guest and a made-up resume, and deletes that guest at the end. Two chat messages
 * and one resume reading cost a few cents of AI credit; --rehearse leaves the chat messages out.
 */
import { readFile } from "node:fs/promises";
import path from "node:path";
import { chromium, type Locator, type Page } from "@playwright/test";

const args = process.argv.slice(2);
const rehearse = args.includes("--rehearse");
const [site, out, picture] = args.filter((arg) => !arg.startsWith("--"));
if (!site || !out) throw new Error("usage: demo.record.ts SITE OUT_DIR");

const size = { width: 1280, height: 720 };
const browser = await chromium.launch();
const context = await browser.newContext({
  baseURL: site,
  viewport: size,
  colorScheme: "light",
  recordVideo: { dir: out, size },
});
const page = await context.newPage();
page.setDefaultTimeout(45_000);
const started = Date.now();
const pause = (seconds: number) => page.waitForTimeout(seconds * 1000);
const log = (step: string) =>
  console.log(((Date.now() - started) / 1000).toFixed(1).padStart(6), step);

/** One line at the bottom of the picture. It does not take clicks. */
async function say(text: string) {
  log(text);
  await page.evaluate((words) => {
    const id = "demo-caption";
    const box =
      document.getElementById(id) ??
      document.body.appendChild(document.createElement("div"));
    box.id = id;
    box.textContent = words;
    Object.assign(box.style, {
      position: "fixed",
      left: "50%",
      bottom: "12px",
      transform: "translateX(-50%)",
      width: "max-content",
      maxWidth: "1200px",
      padding: "9px 18px",
      borderRadius: "12px",
      background: "rgba(17,17,17,.92)",
      color: "#fff",
      font: "600 21px/1.35 system-ui, sans-serif",
      textAlign: "center",
      zIndex: "2147483647",
      pointerEvents: "none",
    });
  }, text);
}
async function open(
  address: string,
  text: string,
  ready: (p: Page) => Locator,
) {
  await page.goto(address);
  await say(text);
  await ready(page).first().waitFor();
}
const scroll = (by: number) =>
  page.evaluate((top) => window.scrollBy({ top, behavior: "smooth" }), by);
const type = (box: Locator, text: string) =>
  box.pressSequentially(text, { delay: 32 });
const article = (p: Page) => p.getByRole("article");

try {
  // 1. Search
  await open("/", "TopFit finds open tech jobs and ranks them for you", (p) =>
    p.getByRole("searchbox").or(p.getByRole("textbox")),
  );
  await pause(3);
  await say("Search in plain words: role, city, pay");
  const search = page.getByRole("searchbox").or(page.getByRole("textbox"));
  await type(search.first(), "python backend in Bengaluru, at least 10 LPA");
  await search.first().press("Enter");
  await article(page).first().waitFor();
  await say(
    "It reads the filters from your words, and says why each job matched",
  );
  await pause(4);
  await scroll(320);
  await pause(4);

  // 2. Resume
  await open("/onboarding", "Upload a resume to get your own ranking", (p) =>
    p.getByRole("button", { name: "Continue without a resume" }),
  );
  await pause(2);
  await page.locator('input[type="file"]').setInputFiles({
    name: "resume.txt",
    mimeType: "text/plain",
    buffer: await readFile(
      path.join(
        import.meta.dirname,
        "../../evals/data/resumes/r01_backend.txt",
      ),
    ),
  });
  await say("AI reads the resume. This one is made up. The file is not stored");
  await page.getByRole("button", { name: "Set preferences" }).waitFor();
  await say("You check everything before it is saved");
  await pause(3);
  await scroll(450);
  await pause(3);
  await page.getByRole("button", { name: "Set preferences" }).click();
  await pause(2.5);
  await page.getByRole("button", { name: "Save and view jobs" }).click();

  // 3. Feed
  await page.waitForURL("**/feed");
  await say("Now it ranks the open jobs against this resume");
  await article(page).first().waitFor();
  await say(
    "Your feed: ranked by skills, level, place, pay and age of the job",
  );
  await pause(4);
  await page.getByRole("button", { name: "Save", exact: true }).first().click();
  await say("Save what you like");
  await pause(2.5);
  await page.getByRole("button", { name: "Skip", exact: true }).first().click();
  const why = page.getByRole("dialog");
  await why.getByRole("radio", { name: "Not interested" }).click();
  await say(
    "Skip what you do not like, and say why. The order learns from both",
  );
  await pause(2);
  await why.getByRole("button", { name: "Skip job" }).click();
  await pause(2.5);

  // 4. Chat
  await open("/chat", "Or just chat", (p) =>
    p.getByRole("textbox", { name: "What kind of job are you looking for?" }),
  );
  const box = page.getByRole("textbox", {
    name: "What kind of job are you looking for?",
  });
  if (!rehearse) {
    const jobs = page.getByRole("region", { name: "Jobs from this chat" });
    const send = async (text: string) => {
      await type(box, text);
      await box.press("Enter");
      await page.getByRole("button", { name: "Stop", exact: true }).waitFor();
      await page
        .getByRole("button", { name: "Stop", exact: true })
        .waitFor({ state: "detached", timeout: 90_000 });
    };
    await send(
      "Backend roles in Bengaluru, Python, at least 15 LPA. No fintech please.",
    );
    await say(
      "It searches real jobs. Every job it shows is checked by the server",
    );
    await jobs.getByRole("article").first().waitFor();
    await pause(5);
    await send("Compare the first two for me");
    // The page does not follow the answer by itself.
    await page
      .locator("li p", { hasText: "Compare the first two for me" })
      .evaluate((message) =>
        window.scrollBy({
          top: message.getBoundingClientRect().top - 80,
          behavior: "smooth",
        }),
      );
    await say("It compares them using only what the postings say");
    await pause(6);
    await open(
      "/profile",
      "What it learned is on your profile, and you can delete it",
      (p) => p.getByRole("heading", { name: "What I remember" }),
    );
    await page
      .getByRole("heading", { name: "What I remember" })
      .scrollIntoViewIfNeeded();
    await pause(5);
  }

  // 5. Results
  await open(
    "/evals",
    "Test results are public, also the ones that missed",
    (p) => p.getByRole("heading", { name: "Test results" }),
  );
  await pause(3);
  for (let i = 0; i < 4; i++) {
    await scroll(430);
    await pause(2.2);
  }
  if (picture) {
    const data = (await readFile(picture)).toString("base64");
    await page.setContent(
      `<body style="margin:0;background:#111217"><img style="width:1280px" src="data:image/png;base64,${data}">`,
    );
    await say(
      "Behind it: Prometheus and Grafana watch speed, errors, memory and AI cost",
    );
    await pause(6);
  }
  await open("/", "topfit.duckdns.org. Free, no account needed", (p) =>
    p.getByRole("main"),
  );
  await pause(4);
  log("end");
} catch (error) {
  await page.screenshot({ path: path.join(out, "failed.png") });
  throw error;
} finally {
  const video = page.video();
  await page.close();
  // Not part of the video: remove the guest and everything it did.
  const cleanup = await context.newPage();
  await cleanup.goto("/profile");
  await cleanup.getByRole("button", { name: "Delete all my data" }).click();
  await cleanup.getByLabel("Type DELETE to confirm").fill("DELETE");
  await cleanup.getByRole("button", { name: "Confirm deletion" }).click();
  await cleanup.waitForURL((url) => url.pathname === "/");
  log("guest deleted");
  const extra = cleanup.video();
  await context.close();
  await extra?.delete();
  console.log(await video?.path());
  await browser.close();
}
