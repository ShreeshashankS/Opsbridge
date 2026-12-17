import { expect, test } from "@playwright/test";

const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
const EMAIL = process.env.E2E_EMAIL ?? "supervisor@opsbridge.dev";
const PASSWORD = process.env.E2E_PASSWORD ?? "SupervisorLocal123!";

/**
 * The journey this suite protects: a ticket arrives, the model proposes an
 * intent, and a supervisor overrides it — with the override visible in the
 * audit trail. If that stops working, the product's central claim stops being
 * true, whatever the unit tests say.
 */
test("supervisor can review and correct a ticket's prediction", async ({ page, request }) => {
  // 1. Create a ticket through the API so the test does not depend on seed data.
  const loginResponse = await request.post(`${API_URL}/api/v1/auth/login/json`, {
    data: { email: EMAIL, password: PASSWORD },
  });
  expect(loginResponse.ok()).toBeTruthy();
  const { access_token: accessToken } = await loginResponse.json();

  const uniqueSubject = `E2E card stolen ${Date.now()}`;
  const createResponse = await request.post(`${API_URL}/api/v1/tickets`, {
    headers: { Authorization: `Bearer ${accessToken}` },
    data: {
      customer_id: `e2e-${Date.now()}`,
      subject: uniqueSubject,
      description: "My card was stolen on the train and I need it blocked immediately.",
    },
  });
  expect(createResponse.status()).toBeLessThan(400);

  // 2. Sign in through the UI.
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();

  // 3. Find the ticket and open it.
  await page.getByLabel("Search tickets").fill(uniqueSubject);
  await page.getByRole("link", { name: uniqueSubject }).click();

  await expect(page.getByRole("heading", { name: uniqueSubject })).toBeVisible();

  // 4. The model's recommendation is visible, with its confidence.
  const predictionPanel = page.locator("section", { hasText: "AI recommendation" });
  await expect(predictionPanel).toBeVisible();
  await expect(predictionPanel).toContainText("Predicted intent");

  // 5. Correct the intent and record a reason.
  await page.getByLabel("Correct intent").fill("compromised_card");
  await page.getByLabel("Reason (recorded in the audit trail)").fill(
    "Customer confirmed unauthorised spending.",
  );
  await page.getByRole("button", { name: "Record review" }).click();

  // 6. The correction lands in the audit trail and the panel shows it as reviewed.
  await expect(page.getByText("Reviewed — current intent")).toBeVisible();
  await expect(page.getByText(/Reviewer corrected the intent/)).toBeVisible();
  await expect(page.getByText(/unauthorised|compromised card/i).first()).toBeVisible();
});

test("an agent cannot reach the analytics page", async ({ page }) => {
  const agentEmail = process.env.E2E_AGENT_EMAIL ?? "agent@opsbridge.dev";
  const agentPassword = process.env.E2E_AGENT_PASSWORD ?? "AgentLocal123!";

  await page.goto("/login");
  await page.getByLabel("Email").fill(agentEmail);
  await page.getByLabel("Password").fill(agentPassword);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();
  // The navigation item is hidden for agents; the direct URL is refused too.
  await expect(page.getByRole("link", { name: "Analytics" })).toHaveCount(0);

  await page.goto("/analytics");
  await expect(page.getByText("You do not have access to this page.")).toBeVisible();
});
