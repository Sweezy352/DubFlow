import type {
  ClipStatusResponse,
  LoginRequest,
  ProblemDetails,
  RegisterRequest,
  UserResponse,
} from "../api/contracts";

const mockUserId = "00000000-0000-4000-8000-000000000002";
const publicClipId = "00000000-0000-4000-8000-000000000001";
const ownerOnlyClipId = "00000000-0000-4000-8000-000000000003";

const publicClip: ClipStatusResponse = {
  id: publicClipId,
  title: "Public sample clip",
  status: "ready",
  duration_ms: 12_500,
  error_message: null,
};

const ownerOnlyClip: ClipStatusResponse = {
  id: ownerOnlyClipId,
  title: "Owner-only sample clip",
  status: "processing",
  duration_ms: null,
  error_message: null,
};

function response<T>(
  body: T,
  status: number,
  mediaType = "application/json",
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": mediaType },
  });
}

function problem(
  status: number,
  title: string,
  detail: string,
  instance: string,
): Response {
  const body: ProblemDetails = {
    type: "about:blank",
    title,
    status,
    detail,
    instance,
  };
  return response(body, status, "application/problem+json");
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isRegisterRequest(value: unknown): value is RegisterRequest {
  return (
    isRecord(value) &&
    typeof value.username === "string" &&
    value.username.trim().length > 0 &&
    typeof value.email === "string" &&
    value.email.includes("@") &&
    typeof value.password === "string" &&
    value.password.length > 0
  );
}

function isLoginRequest(value: unknown): value is LoginRequest {
  return (
    isRecord(value) &&
    typeof value.email === "string" &&
    value.email.includes("@") &&
    typeof value.password === "string" &&
    value.password.length > 0
  );
}

function isUuid(value: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
    value,
  );
}

async function requestJson(request: Request): Promise<unknown> {
  try {
    return await request.json();
  } catch (error) {
    if (error instanceof SyntaxError) {
      return null;
    }
    throw error;
  }
}

export function createMockApi(): (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response> {
  let currentUser: UserResponse | null = null;
  const users = new Map<string, { password: string; user: UserResponse }>();

  return async (input, init) => {
    const request =
      input instanceof Request
        ? input
        : new Request(new URL(String(input), "http://localhost"), init);
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method.toUpperCase();

    if (method === "GET" && path === "/health") {
      return response({ status: "ok" as const }, 200);
    }

    if (method === "POST" && path === "/api/auth/register") {
      const payload = await requestJson(request);
      if (!isRegisterRequest(payload)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid registration request.",
          path,
        );
      }
      const email = payload.email.trim().toLowerCase();
      if (
        [...users.values()].some(
          (existing) =>
            existing.user.email === email ||
            existing.user.username === payload.username.trim(),
        )
      ) {
        return problem(
          409,
          "Conflict",
          "Username or email is already registered.",
          path,
        );
      }
      const user: UserResponse = {
        id: mockUserId,
        username: payload.username.trim(),
        email,
      };
      users.set(email, { password: payload.password, user });
      currentUser = user;
      return response(user, 201);
    }

    if (method === "POST" && path === "/api/auth/login") {
      const payload = await requestJson(request);
      if (!isLoginRequest(payload)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid login request.",
          path,
        );
      }
      const account = users.get(payload.email.trim().toLowerCase());
      if (!account || account.password !== payload.password) {
        return problem(401, "Unauthorized", "Invalid email or password.", path);
      }
      const { user } = account;
      currentUser = user;
      return response(user, 200);
    }

    if (method === "GET" && path === "/api/auth/me") {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      return response(currentUser, 200);
    }

    const clipMatch = path.match(/^\/api\/clips\/([^/]+)$/);
    if (method === "GET" && clipMatch) {
      const clipId = clipMatch[1];
      if (!isUuid(clipId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid clip identifier.",
          path,
        );
      }
      if (clipId === publicClip.id) {
        return response(publicClip, 200);
      }
      if (clipId === ownerOnlyClip.id && currentUser?.id === mockUserId) {
        return response(ownerOnlyClip, 200);
      }
      return problem(404, "Not Found", "Clip not found.", path);
    }

    return problem(404, "Not Found", "Resource not found.", path);
  };
}
