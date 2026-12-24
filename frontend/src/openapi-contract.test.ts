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

test("mock API implements upload-url, complete, multipart, and problem responses", async () => {
  const { createMockApi } = await loadMockApi();
  const mockFetch = createMockApi();

  const unauthorizedUpload = await mockFetch("/api/clips/upload-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  expect(unauthorizedUpload.status).toBe(401);
  expect(unauthorizedUpload.headers.get("content-type")).toContain(
    "application/problem+json",
  );
  expectRequiredSchemaFields(await unauthorizedUpload.json(), "ProblemDetails");

  const registered = await mockFetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: "upload-user",
      email: "upload@example.test",
      password: "test-password",
    }),
  });
  expect(registered.status).toBe(201);

  const invalidUpload = await mockFetch("/api/clips/upload-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename: "clip.avi",
      content_type: "video/x-msvideo",
    }),
  });
  expect(invalidUpload.status).toBe(422);
  expect(invalidUpload.headers.get("content-type")).toContain(
    "application/problem+json",
  );

  const singleUpload = await mockFetch("/api/clips/upload-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename: "clip.mp4",
      content_type: "video/mp4",
      file_size: 1024,
      sha256: "b".repeat(64),
      title: "Mock single clip",
      source_type: "anime",
      original_lang: "ja",
      target_lang: "en",
      is_public: false,
    }),
  });
  expect(singleUpload.status).toBe(201);
  const singleBody = await singleUpload.json();
  expectRequiredSchemaFields(singleBody, "UploadUrlResponse");
  expectRequiredSchemaFields(singleBody.clip, "ClipStatusResponse");
  expectRequiredSchemaFields(singleBody.upload, "SingleUploadInfo");
  expect(singleBody).toMatchObject({
    dedup_suggestion: null,
    clip: { title: "Mock single clip", status: "uploading" },
    upload: { kind: "single", expires_in: 900 },
  });

  const singleComplete = await mockFetch(
    `/api/clips/${singleBody.clip.id}/complete`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
  );
  expect(singleComplete.status).toBe(200);
  const completedBody = await singleComplete.json();
  expectRequiredSchemaFields(completedBody, "ClipStatusResponse");
  expect(completedBody).toMatchObject({ status: "processing" });

  const multipartUpload = await mockFetch("/api/clips/upload-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename: "large.mkv",
      content_type: "video/x-matroska",
      file_size: 100 * 1024 * 1024 + 1,
      sha256: "c".repeat(64),
      title: "Mock multipart clip",
      source_type: "movie",
      original_lang: "en",
      target_lang: "ru",
      is_public: true,
    }),
  });
  expect(multipartUpload.status).toBe(201);
  const multipartBody = await multipartUpload.json();
  expectRequiredSchemaFields(multipartBody, "UploadUrlResponse");
  expectRequiredSchemaFields(multipartBody.upload, "MultipartUploadInfo");
  expect(multipartBody.upload).toMatchObject({
    kind: "multipart",
    part_size: 8 * 1024 * 1024,
    part_count: 13,
    expires_in: 900,
  });
  expect(multipartBody.upload.parts).toHaveLength(13);

  const invalidMultipartComplete = await mockFetch(
    `/api/clips/${multipartBody.clip.id}/complete`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        upload_id: multipartBody.upload.upload_id,
        parts: [{ part_number: 2, etag: '"etag-2"' }],
      }),
    },
  );
  expect(invalidMultipartComplete.status).toBe(422);
  expect(invalidMultipartComplete.headers.get("content-type")).toContain(
    "application/problem+json",
  );

  const validParts = Array.from({ length: 13 }, (_, index) => ({
    part_number: index + 1,
    etag: `"etag-${index + 1}"`,
  }));
  const multipartComplete = await mockFetch(
    `/api/clips/${multipartBody.clip.id}/complete`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        upload_id: multipartBody.upload.upload_id,
        parts: validParts,
      }),
    },
  );
  expect(multipartComplete.status).toBe(200);
  expectRequiredSchemaFields(
    await multipartComplete.json(),
    "ClipStatusResponse",
  );

  const missingComplete = await mockFetch(
    "/api/clips/00000000-0000-4000-8000-000000000099/complete",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
  );
  expect(missingComplete.status).toBe(404);
  expect(missingComplete.headers.get("content-type")).toContain(
    "application/problem+json",
  );
});
