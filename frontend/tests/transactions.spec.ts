import { expect, test } from "@playwright/test"

test("pages through transactions without COUNT and keeps filters", async ({
  page,
}) => {
  await page.route("**/api/auth/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        user: { id: "admin", username: "admin" },
        csrf_token: "token",
      },
    }),
  )
  await page.route("**/api/health", (route) =>
    route.fulfill({ json: { status: "ok", database: "ok" } }),
  )
  await page.route("**/api/info", (route) =>
    route.fulfill({
      json: {
        name: "EPP Lab",
        version: "test",
        epp_bind: "700",
        environment: "test",
      },
    }),
  )
  const requests: string[] = []
  await page.route("**/api/epp/transactions?*", (route) => {
    const url = new URL(route.request().url())
    requests.push(url.search)
    const number = Number(url.searchParams.get("page"))
    return route.fulfill({
      json: {
        items: [
          {
            id: `tx-${number}`,
            session_id: "session",
            registrar: null,
            command: "hello",
            object_name: null,
            cl_trid: `fixture-${number}`,
            sv_trid: `server-${number}`,
            request_xml: null,
            response_xml: null,
            response_code: 1000,
            delivery_status: "delivered",
            delivery_error: null,
            started_at: "2026-12-09T12:00:00Z",
            finished_at: "2026-12-09T12:00:00Z",
            duration_ms: 1,
          },
        ],
        page: number,
        page_size: 50,
        total: null,
        total_pages: null,
        has_next_page: number === 1,
      },
    })
  })
  await page.goto(
    "/transactions?page=1&command=hello&delivery_status=delivered&trid=fixture",
  )
  await expect(page.getByText("fixture-1", { exact: true })).toBeVisible()
  await expect(page.getByText("1 transactions on this page")).toBeVisible()
  await page.getByRole("button", { name: "Next", exact: true }).click()
  await expect(page.getByText("fixture-2", { exact: true })).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Next", exact: true }),
  ).toBeDisabled()
  await page.getByRole("button", { name: "Previous", exact: true }).click()
  await expect(page.getByText("fixture-1", { exact: true })).toBeVisible()
  for (const request of requests) {
    const params = new URLSearchParams(request)
    expect(params.get("include_total")).toBe("false")
    expect(params.get("command")).toBe("hello")
    expect(params.get("delivery_status")).toBe("delivered")
    expect(params.get("trid")).toBe("fixture")
  }
})
