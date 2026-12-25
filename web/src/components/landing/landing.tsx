import { SearchHero } from "@/components/search/search-hero";
import { JobDots } from "./job-dots";
import { Questions } from "./questions";
import { RankedDemo } from "./ranked-demo";
import { SmoothScroll } from "./smooth-scroll";
import { TestResults } from "./test-results";
import { WaysToStart } from "./ways-to-start";

export function Landing({ onSearch }: { onSearch: (q: string) => void }) {
  return (
    <>
      <SmoothScroll />
      <SearchHero onSearch={onSearch} />
      <div className="mx-auto w-full max-w-6xl px-4 pb-24 sm:px-6 lg:pb-32">
        <div className="relative -mt-24">
          <RankedDemo />
        </div>
      </div>
      <JobDots />
      <div className="mx-auto w-full max-w-6xl px-4 py-24 sm:px-6 lg:py-32">
        <WaysToStart />
      </div>
      <TestResults />
      <div className="mx-auto w-full max-w-6xl px-4 pt-20 pb-8 sm:px-6 lg:pt-28">
        <Questions />
      </div>
    </>
  );
}
