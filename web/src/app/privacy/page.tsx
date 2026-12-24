import type { Metadata } from "next";
import {
  InfoPage,
  List,
  Section,
  Terms,
  TextLink,
} from "@/components/info/info-page";
import facts from "@/content/site-facts.json";

export const metadata: Metadata = {
  title: "Privacy · TopFit",
  description: "What TopFit stores, who receives it, and how to delete it.",
};

// The groups are in site-facts.json, where a test compares them with the database tables.
const STORED: Record<string, [name: string, what: string]> = {
  guest: [
    "Your guest ID",
    "A random ID with the date it was made. Opening any page creates one. There are no accounts.",
  ],
  profile: [
    "Resume text, profile and preferences",
    "The text we read from your resume, and the profile and preferences you confirm, such as your name, work history, education and skills. Also lists of numbers computed from your profile, and from your saves and skips, to compare you with jobs. We read the resume file in memory and do not store it.",
  ],
  searches: [
    "Searches",
    "The words and filters you search with, the jobs we found, and which of them you saw on screen. This includes your feed and the searches that chat makes for you.",
  ],
  feedback: [
    "Saves, skips and opened jobs",
    "What you saved, skipped or undid, your reason for skipping, and which job pages and original postings you opened.",
  ],
  chat: ["Chats", "Your messages, the replies, and summaries of long chats."],
  memories: [
    "Memories",
    "Facts and preferences that chat picked up from your messages. You can see them on your profile page.",
  ],
  system: [
    "Technical records",
    "For each AI call: its purpose, model, size and cost, but not the text. Also background tasks, which hold IDs and not your text.",
  ],
};

export default function Privacy() {
  const { ai, features, retention } = facts;
  const active = ai.userPurposes.filter((p) => p.active);
  const open = active.filter((p) => !p.noCollection);
  return (
    <InfoPage
      title="Privacy"
      summary={
        <>
          <p>
            You use TopFit as a guest. We store your resume text, profile,
            searches, chats and saved jobs under a random ID, and a cookie links
            your browser to it.
          </p>
          <p>
            <strong>
              Your resume text, your chats and some search words go to an AI
              provider.
            </strong>{" "}
            Leave out anything sensitive that is not needed, such as ID numbers,
            passwords, health details or your home address.
          </p>
          <p>
            You can delete everything on your{" "}
            <TextLink href="/profile">profile page</TextLink>, but only while
            your browser still has the cookie.
          </p>
        </>
      }
    >
      <Section title="What we store">
        <Terms rows={facts.storedData.map(({ id }) => STORED[id])} />
        <p>Three more things are not linked to your guest ID:</p>
        <List>
          <li>
            <strong>Counters against misuse.</strong> We count requests per
            internet address. The database holds a coded form of the address (a
            keyed hash), not the address itself.
          </li>
          <li>
            <strong>AI answers about search words.</strong> If a search runs
            before your guest ID exists, we may keep the filters that the AI
            read from it. They are stored under a code computed from the words
            (a hash), without the words or an owner.
          </li>
          <li>
            <strong>Server logs.</strong> Normally they hold the page address
            without your search words, the time and the result.{" "}
            <strong>
              If our app does not answer a request, the log entry also holds
              your internet address and the full link, including any search
              words in it.
            </strong>
          </li>
        </List>
      </Section>

      <Section title="Why">
        <List>
          <li>
            Your profile, preferences, saves, skips and memories decide which
            jobs you see and in what order.
          </li>
          <li>
            Search records let you load more results, explain why a job matched,
            and show us whether the ranking puts useful jobs first.
          </li>
          <li>Chats are kept so that you can continue them.</li>
          <li>
            Counters, technical records and logs protect the site, limit what we
            spend on AI, and help us fix errors.
          </li>
        </List>
      </Section>

      <Section title="Who else receives it">
        <h3 className="font-semibold">AI provider: {ai.provider}</h3>
        <p>
          {ai.provider} passes the text on to a company that runs the model. We
          use {ai.chatModel} for chat and {ai.smallModel} for the rest.
        </p>
        <Terms rows={active.map((p) => [p.when, `${p.sends}.`])} />
        <p>
          For resumes and chat we ask {ai.provider} to use only providers that
          do not collect the text.{" "}
          {open.length ? (
            <strong>We do not ask this for search words.</strong>
          ) : null}{" "}
          We never send your guest ID.
        </p>
        <p>
          The search settings may offer a second model, Jev by TypeSafe AI. Only
          if you choose it, your search words go to Jev, also through{" "}
          {ai.provider}.
        </p>
        {features.hackerNews ? (
          <p>
            Public hiring posts from Hacker News also go to the AI provider,
            which picks out the jobs. They are not about our users.
          </p>
        ) : null}
        <h3 className="font-semibold">Other services</h3>
        <Terms
          rows={[
            [
              "Microsoft Azure",
              "Runs our server and its database, in Central India.",
            ],
            [
              "Sentry",
              "Receives error reports: the type of error, where in our code it happened, the page address without search words, and the time. Not your text, cookies or internet address.",
            ],
            [
              "GitHub",
              features.backups
                ? "Stores our backups in a private place. They hold everything in the database, encrypted before they leave our server. GitHub does not have the key."
                : "Will store our encrypted backups. Backups are not switched on yet, so today it receives none of your data.",
            ],
          ]}
        />
        <p>
          The service that checks whether the site is up, and the one that
          provides our web address, receive none of this data. When you open an
          original posting, you go to that company’s or job board’s site, and
          its own rules apply.
        </p>
      </Section>

      <Section title="How long we keep it">
        <p>
          <strong>
            If you never come back, your data stays without a time limit.
          </strong>{" "}
          We do not remove inactive guests automatically today. After{" "}
          {retention.sessionDays} days, or if you clear your cookies, nobody can
          open your data any more,{" "}
          <strong>and you can no longer delete it yourself.</strong> If you are
          done with TopFit, delete your data first.
        </p>
        <Terms
          rows={[
            [
              "Resume text, profile, preferences, saves, skips, chats and memories",
              "Until you delete them. Technical records of AI calls also stay until you delete all your data.",
            ],
            [
              "Searches and the jobs you saw in them",
              `${retention.searchLogDays} days. Sooner if they need too much space, but not in the first ${retention.searchLogMinDays} days.`,
            ],
            ["Opened jobs", `${retention.openedJobDays} days.`],
            [
              "Finished background tasks",
              `${retention.finishedTaskDays} days.`,
            ],
            ["Counters against misuse", `${retention.counterDays} days.`],
            [
              "AI answers about search words",
              "No time limit. Nothing links them to you.",
            ],
            [
              "Server logs",
              `The newest ${retention.serverLogMegabytes} MB of each service, not a fixed number of days.`,
            ],
            [
              "Backups",
              <>
                {features.backups
                  ? null
                  : "We do not make backups yet. Once we do, this applies: "}
                Backups are deleted within {retention.backupDays} days. If
                backups stop, the most recent one is kept until the service is
                restored or shut down.
              </>,
            ],
          ]}
        />
        <p>
          A cleanup removes old records once a day, so they can stay up to a day
          longer than shown.
        </p>
      </Section>

      <Section title="How to delete it">
        <p>
          Open your <TextLink href="/profile">profile page</TextLink> and find
          “Your data” at the bottom. The search settings have the same buttons.
        </p>
        <List>
          <li>
            <strong>Delete all my data</strong> removes everything linked to
            your guest ID at once, including chats and memories. You cannot undo
            it.
          </li>
          <li>
            <strong>Delete resume text</strong> removes only that text. The
            profile made from it stays.
          </li>
          <li>
            <strong>Delete</strong> next to a memory removes that memory. The
            chat message it came from stays, and so does a code without the
            text, so that we do not learn it again.
          </li>
        </List>
        <p>
          There is no button yet to delete a single chat. Deleting all your data
          removes every chat.
        </p>
        <p>After you delete all your data, this stays:</p>
        <List>
          <li>what we spent on AI each month, as one total for all users;</li>
          <li>
            the counters per internet address, the AI answers about search words
            and the server logs described above;
          </li>
          <li>
            encrypted backups made before the deletion, for the time given
            above. {features.backups ? null : "There are none today."}
          </li>
        </List>
        <p>
          If we ever have to restore a backup, things you deleted after it was
          made can come back. We would say so on the site, so that you can
          delete them again.
        </p>
        <p>
          We cannot take back text that already went to the AI provider. Its own
          rules decide how long it is kept there.
        </p>
      </Section>

      <Section title="Cookies">
        <Terms
          rows={[
            [
              "rk_session",
              `Links your browser to your guest ID. Lasts ${retention.sessionDays} days and is not renewed.`,
            ],
            [
              "rk_gid",
              `A second random ID that limits how many searches one browser can make. Lasts ${retention.searchCookieDays} days after your last search.`,
            ],
          ]}
        />
        <p>
          Your browser also remembers your theme and your choice of search
          model. That stays on your device. We use no advertising or analytics
          cookies.
        </p>
      </Section>

      <Section title="Contact">
        <p>
          Ask questions on our{" "}
          <TextLink href={`${facts.repositoryUrl}/issues`}>
            GitHub issues page
          </TextLink>
          . <strong>Everyone can read it, so do not post personal data.</strong>
        </p>
      </Section>
    </InfoPage>
  );
}
