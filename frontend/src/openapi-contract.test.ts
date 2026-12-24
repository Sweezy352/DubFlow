import { expect, test } from "vitest";
import openApiDocument from "../openapi.json";

const mockApiModules = import.meta.glob("./mocks/api.ts");
type MockApiModule = {
  createMockApi: () => (
    input: RequestInfo | URL,
    init?: RequestInit,
  ) => Promise<Response>;
};

async function loadMockApi() {
  const loadModule = mockApiModules["./mocks/api.ts"] as
    | (() => Promise<MockApiModule>)
    | undefined;
  if (!loadModule) {
    throw new Error("OpenAPI mock API module is missing");
  }
  return loadModule();
}

function expectRequiredSchemaFields(value: unknown, schemaName: string) {
  const document = openApiDocument as unknown as {
    components: { schemas: Record<string, { required?: string[] }> };
  };
  const required = document.components.schemas[schemaName]?.required;
  expect(required).toBeDefined();
  expect(typeof value).toBe("object");
  expect(value).not.toBeNull();
  for (const field of required ?? []) {
    expect(Object.hasOwn(value as object, field)).toBe(true);
  }
}

test("frontend provides a mock API implementation for the OpenAPI contract", () => {
  expect(Object.keys(mockApiModules)).toContain("./mocks/api.ts");
});

test("mock API implements auth, problem details, and public clip status responses", async () => {
  const { createMockApi } = await loadMockApi();
  const mockFetch = createMockApi();
  const health = await mockFetch("/health");
  expect(health.status).toBe(200);
  const healthBody = await health.json();
  expectRequiredSchemaFields(healthBody, "HealthResponse");
  expect(healthBody).toEqual({ status: "ok" });

  const registered = await mockFetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: "test-user",
      email: "test@example.test",
      password: "test-password",
    }),
  });
  expect(registered.status).toBe(201);
  expect(registered.headers.get("content-type")).toContain("application/json");
  const user = await registered.json();
  expectRequiredSchemaFields(user, "UserResponse");
  expect(user).toMatchObject({
    id: expect.any(String),
    username: "test-user",
    email: "test@example.test",
  });

  const me = await mockFetch("/api/auth/me");
  expect(me.status).toBe(200);
  expect(await me.json()).toEqual(user);

  const badLogin = await mockFetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: user.email, password: "wrong-password" }),
  });
  expect(badLogin.status).toBe(401);
  expect(badLogin.headers.get("content-type")).toContain(
    "application/problem+json",
  );

  const successfulLogin = await mockFetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: user.email, password: "test-password" }),
  });
  expect(successfulLogin.status).toBe(200);

  const unauthorizedApi = createMockApi();
  const unauthorized = await unauthorizedApi("/api/auth/me");
  expect(unauthorized.status).toBe(401);
  expect(unauthorized.headers.get("content-type")).toContain(
    "application/problem+json",
  );
  const problemBody = await unauthorized.json();
  expect(problemBody).toMatchObject({
    type: "about:blank",
    title: "Unauthorized",
    status: 401,
    detail: expect.any(String),
    instance: "/api/auth/me",
  });
  expectRequiredSchemaFields(problemBody, "ProblemDetails");

  const publicClip = await mockFetch(
    "/api/clips/00000000-0000-4000-8000-000000000001",
  );
  expect(publicClip.status).toBe(200);
  const publicClipBody = await publicClip.json();
  expectRequiredSchemaFields(publicClipBody, "ClipStatusResponse");
  expect(publicClipBody).toMatchObject({
    id: "00000000-0000-4000-8000-000000000001",
    title: expect.any(String),
    status: "ready",
  });

  const ownerClip = await mockFetch(
    "/api/clips/00000000-0000-4000-8000-000000000003",
  );
  expect(ownerClip.status).toBe(200);
  expectRequiredSchemaFields(await ownerClip.json(), "ClipStatusResponse");

  const missingClip = await mockFetch(
    "/api/clips/00000000-0000-4000-8000-000000000099",
  );
  expect(missingClip.status).toBe(404);
  expect(missingClip.headers.get("content-type")).toContain(
    "application/problem+json",
  );

  const guestApi = createMockApi();
  const hiddenOwnerClip = await guestApi(
    "/api/clips/00000000-0000-4000-8000-000000000003",
  );
  expect(hiddenOwnerClip.status).toBe(404);
});
