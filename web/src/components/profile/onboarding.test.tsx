// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Page from "@/app/onboarding/page";
import { PrivacyControls } from "@/components/search/settings-sheet";

const api = vi.hoisted(() => ({
  uploadResumeApiProfileResumePost: vi.fn(),
  getProfileApiProfileGet: vi.fn(),
  updateProfileApiProfilePut: vi.fn(),
  deleteResumeApiProfileResumeDelete: vi.fn(),
  deleteAccountApiAuthAccountDelete: vi.fn(),
}));
const session = vi.hoisted(() => ({
  guestSession: vi.fn(),
  changeSession: vi.fn(),
}));
const replace = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => api);
vi.mock("@/lib/session", () => session);
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  usePathname: () => "/onboarding",
}));
vi.mock("@/components/search/site-header", () => ({ SiteHeader: () => null }));

beforeEach(() => {
  vi.resetAllMocks();
  api.getProfileApiProfileGet.mockResolvedValue({
    data: { preferences: { cities: ["Pune"] } },
  });
});
afterEach(cleanup);
function setup(privacy = false) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      {privacy ? <PrivacyControls /> : <Page />}
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), client };
}
const button = (name: string) => screen.getByRole("button", { name });
const file = () => screen.getByLabelText(/PDF, DOCX or TXT/);
it.each(["timeout", "scanned", "invalid"])(
  "offers recovery for %s",
  async (code) => {
    api.uploadResumeApiProfileResumePost.mockResolvedValue({
      error: { error: { code, message: "Try another resume." } },
    });
    const { user } = setup();
    await user.upload(file(), new File(["text"], "cv.txt"));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "Try another resume.",
    );
    expect(screen.getByText("Choose another file")).toBeTruthy();
    expect(api.updateProfileApiProfilePut).not.toHaveBeenCalled();
  },
);
it("rejects oversized input before uploading", async () => {
  const { user } = setup();
  await user.upload(file(), new File([new Uint8Array(5000001)], "cv.pdf"));
  expect((await screen.findByRole("alert")).textContent).toContain("5 MB");
  expect(api.uploadResumeApiProfileResumePost).not.toHaveBeenCalled();
});
it("retains nested fields across Back and failed approval", async () => {
  api.uploadResumeApiProfileResumePost.mockResolvedValue({
    data: {
      profile: {
        years_experience: 1,
        seniority: "junior",
        experience: [
          { title: "Engineer", company: "A", skills_used: ["python"] },
        ],
      },
      skills_unmapped: ["NewSkill"],
    },
  });
  api.updateProfileApiProfilePut
    .mockRejectedValueOnce(new Error())
    .mockResolvedValueOnce({ data: {} });
  const { user } = setup();
  await user.upload(file(), new File(["text"], "cv.txt"));
  const skills = await screen.findByLabelText("Skills used");
  await user.type(skills, ", SQL");
  await user.click(button("Set preferences"));
  await user.click(button("Back"));
  expect(screen.getByDisplayValue("python, SQL")).toBeTruthy();
  await user.click(button("Set preferences"));
  expect(api.updateProfileApiProfilePut).not.toHaveBeenCalled();
  await user.click(button("Save and view jobs"));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(replace).not.toHaveBeenCalled();
  await user.click(button("Save and view jobs"));
  expect(
    api.updateProfileApiProfilePut.mock.calls[1][0].body.profile.experience[0]
      .skills_used,
  ).toEqual(["python", "SQL"]);
  expect(replace).toHaveBeenCalledWith("/feed");
});
it("requires valid annual INR for manual entry", async () => {
  const { user } = setup();
  await user.click(button("Continue without a resume"));
  await user.selectOptions(await screen.findByLabelText("Seniority"), "mid");
  await user.click(button("Set preferences"));
  const salary = screen.getByLabelText(/Minimum annual salary/);
  await user.type(salary, "-1");
  await user.click(button("Save and view jobs"));
  expect(document.activeElement).toBe(salary);
  expect(api.updateProfileApiProfilePut).not.toHaveBeenCalled();
});
it("separates removal and erasure and restores focus on cancel", async () => {
  const { user, client } = setup(true);
  client.setQueryData(["private"], "profile");
  session.changeSession.mockImplementation((c: QueryClient) => c.clear());
  const trigger = button("Delete resume text");
  await user.click(trigger);
  await waitFor(() => expect(document.activeElement).toBe(button("Cancel")));
  await user.click(button("Cancel"));
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  await user.click(trigger);
  await user.click(button("Confirm removal"));
  expect(api.deleteResumeApiProfileResumeDelete).toHaveBeenCalledOnce();
  expect(client.getQueryData(["private"])).toBe("profile");
  await user.click(button("Delete all my data"));
  expect(button("Confirm deletion").hasAttribute("disabled")).toBe(true);
  await user.type(screen.getByLabelText(/Type DELETE/), "DELETE");
  await user.click(button("Confirm deletion"));
  expect(api.deleteAccountApiAuthAccountDelete).toHaveBeenCalledOnce();
  expect(session.changeSession).toHaveBeenCalledOnce();
  expect(client.getQueryData(["private"])).toBeUndefined();
  expect(replace).toHaveBeenCalledWith("/");
});

it("saves only the preferences edited here, over what chat has remembered", async () => {
  api.updateProfileApiProfilePut.mockResolvedValue({ data: {} });
  const { user } = setup();
  await user.click(button("Continue without a resume"));
  await user.selectOptions(await screen.findByLabelText("Seniority"), "mid");
  await user.click(button("Set preferences"));
  await user.type(screen.getByLabelText("Cities"), ", Delhi");
  // Meanwhile chat drops Pune and remembers an industry to avoid.
  api.getProfileApiProfileGet.mockResolvedValue({
    data: { preferences: { cities: [], exclude_industries: ["fintech"] } },
  });
  await user.click(button("Save and view jobs"));
  await waitFor(() => expect(replace).toHaveBeenCalled());
  const { body } = api.updateProfileApiProfilePut.mock.calls[0][0];
  expect(body.preferences).toEqual({ cities: ["Delhi"] });
});
it("sends no preferences when none were edited", async () => {
  api.updateProfileApiProfilePut.mockResolvedValue({ data: {} });
  const { user } = setup();
  await user.click(button("Continue without a resume"));
  await user.selectOptions(await screen.findByLabelText("Seniority"), "mid");
  await user.click(button("Set preferences"));
  await user.click(button("Save and view jobs"));
  await waitFor(() => expect(replace).toHaveBeenCalled());
  const { body } = api.updateProfileApiProfilePut.mock.calls[0][0];
  expect(Object.keys(body)).toEqual(["profile"]);
});
