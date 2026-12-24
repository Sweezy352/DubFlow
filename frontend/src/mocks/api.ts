import type {
  ClipStatusResponse,
  CompleteClipRequest,
  DedupSuggestion,
  LoginRequest,
  MultipartUploadInfo,
  ProblemDetails,
  RegisterRequest,
  SingleUploadInfo,
  UploadInfo,
  UploadUrlRequest,
  UploadUrlResponse,
  UserResponse,
} from "../api/contracts";

const mockUserId = "00000000-0000-4000-8000-000000000002";
const publicClipId = "00000000-0000-4000-8000-000000000001";
const ownerOnlyClipId = "00000000-0000-4000-8000-000000000003";
const maxUploadBytes = 1024 ** 3;
const multipartThresholdBytes = 100 * 1024 * 1024;
const multipartPartSize = 8 * 1024 * 1024;
const uploadUrlExpiresIn = 900;

const mimeByExtension: Record<string, string> = {
  ".mp4": "video/mp4",
  ".webm": "video/webm",
  ".mkv": "video/x-matroska",
};

interface ClipRecord {
  clip: ClipStatusResponse;
  authorId: string;
  isPublic: boolean;
  sha256: string | null;
  uploadKind: "single" | "multipart";
  partCount: number;
}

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

function isUploadUrlRequest(value: unknown): value is UploadUrlRequest {
  if (!isRecord(value)) {
    return false;
  }
  const expectedKeys = new Set([
    "filename",
    "content_type",
    "file_size",
    "sha256",
    "title",
    "source_type",
    "original_lang",
    "target_lang",
    "is_public",
    "force_upload",
  ]);
  if (Object.keys(value).some((key) => !expectedKeys.has(key))) {
    return false;
  }
  if (
    typeof value.filename !== "string" ||
    value.filename.trim() !== value.filename ||
    value.filename.length === 0 ||
    value.filename.includes("/") ||
    value.filename.includes("\\") ||
    typeof value.content_type !== "string" ||
    typeof value.file_size !== "number" ||
    !Number.isInteger(value.file_size) ||
    value.file_size <= 0 ||
    value.file_size > maxUploadBytes ||
    typeof value.sha256 !== "string" ||
    !/^[0-9a-f]{64}$/i.test(value.sha256) ||
    typeof value.title !== "string" ||
    value.title.trim().length === 0 ||
    typeof value.is_public !== "boolean" ||
    (value.force_upload !== undefined &&
      typeof value.force_upload !== "boolean")
  ) {
    return false;
  }
  if (
    !["anime", "movie", "game"].includes(String(value.source_type)) ||
    !["ja", "en", "ru", "ko", "zh"].includes(String(value.original_lang)) ||
    !["ru", "en"].includes(String(value.target_lang))
  ) {
    return false;
  }
  const dotIndex = value.filename.lastIndexOf(".");
  if (dotIndex <= 0) {
    return false;
  }
  const extension = value.filename.slice(dotIndex).toLowerCase();
  return mimeByExtension[extension] === value.content_type.toLowerCase();
}

function isCompleteRequest(value: unknown): value is CompleteClipRequest {
  if (!isRecord(value)) {
    return false;
  }
  const keys = Object.keys(value);
  if (keys.some((key) => key !== "upload_id" && key !== "parts")) {
    return false;
  }
  const uploadId = value.upload_id;
  const parts = value.parts;
  if (
    uploadId !== undefined &&
    uploadId !== null &&
    (typeof uploadId !== "string" || uploadId.trim().length === 0)
  ) {
    return false;
  }
  if (parts !== undefined && parts !== null) {
    if (!Array.isArray(parts) || parts.length === 0) {
      return false;
    }
    let previous = 0;
    for (const part of parts) {
      if (
        !isRecord(part) ||
        Object.keys(part).some(
          (key) => key !== "part_number" && key !== "etag",
        ) ||
        typeof part.part_number !== "number" ||
        !Number.isInteger(part.part_number) ||
        part.part_number <= previous ||
        part.part_number > 10_000 ||
        typeof part.etag !== "string" ||
        part.etag.trim().length === 0
      ) {
        return false;
      }
      previous = part.part_number;
    }
  }
  return (uploadId == null) === (parts == null);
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

function suggestionFor(record: ClipRecord): DedupSuggestion {
  return {
    id: record.clip.id,
    title: record.clip.title,
    status: "ready",
  };
}

export function createMockApi(): (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response> {
  let currentUser: UserResponse | null = null;
  let nextClipNumber = 4;
  const users = new Map<string, { password: string; user: UserResponse }>();
  const clips = new Map<string, ClipRecord>();
  const reservationsByUser = new Map<string, number>();
  clips.set(publicClipId, {
    clip: publicClip,
    authorId: "00000000-0000-4000-8000-000000000001",
    isPublic: true,
    sha256: "a".repeat(64),
    uploadKind: "single",
    partCount: 1,
  });
  clips.set(ownerOnlyClipId, {
    clip: ownerOnlyClip,
    authorId: mockUserId,
    isPublic: false,
    sha256: null,
    uploadKind: "single",
    partCount: 1,
  });

  function nextUuid(): string {
    const id = `00000000-0000-4000-8000-${String(nextClipNumber).padStart(12, "0")}`;
    nextClipNumber += 1;
    return id;
  }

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

    if (method === "POST" && path === "/api/clips/upload-url") {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      const payload = await requestJson(request);
      if (!isUploadUrlRequest(payload)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid upload metadata.",
          path,
        );
      }
      const visibleMatch = [...clips.values()].find(
        (record) =>
          record.clip.status === "ready" &&
          record.sha256 === payload.sha256.toLowerCase() &&
          (record.authorId === currentUser?.id || record.isPublic),
      );
      const dedupSuggestion = visibleMatch ? suggestionFor(visibleMatch) : null;
      if (dedupSuggestion && !payload.force_upload) {
        const body: UploadUrlResponse = {
          clip: null,
          upload: null,
          dedup_suggestion: dedupSuggestion,
        };
        return response(body, 200);
      }
      const reservations = reservationsByUser.get(currentUser.id) ?? 0;
      if (reservations >= 10) {
        return problem(
          429,
          "Too Many Requests",
          "Daily upload reservation quota exceeded.",
          path,
        );
      }
      reservationsByUser.set(currentUser.id, reservations + 1);

      const clipId = nextUuid();
      const clip: ClipStatusResponse = {
        id: clipId,
        title: payload.title.trim(),
        status: "uploading",
        duration_ms: null,
        error_message: null,
      };
      const extension = payload.filename.slice(
        payload.filename.lastIndexOf(".") + 1,
      );
      const isMultipart = payload.file_size > multipartThresholdBytes;
      const partCount = isMultipart
        ? Math.ceil(payload.file_size / multipartPartSize)
        : 1;
      clips.set(clipId, {
        clip,
        authorId: currentUser.id,
        isPublic: payload.is_public,
        sha256: payload.sha256.toLowerCase(),
        uploadKind: isMultipart ? "multipart" : "single",
        partCount,
      });

      let upload: UploadInfo;
      if (!isMultipart) {
        const single: SingleUploadInfo = {
          kind: "single",
          url: `http://localhost:3900/mock-bucket/raw/clips/${clipId}/mock.${extension}?X-Amz-Expires=${uploadUrlExpiresIn}&X-Amz-SignedHeaders=content-type`,
          content_type: payload.content_type.toLowerCase(),
          expires_in: uploadUrlExpiresIn,
        };
        upload = single;
      } else {
        const uploadId = `mock-upload-${clipId}`;
        const multipart: MultipartUploadInfo = {
          kind: "multipart",
          upload_id: uploadId,
          content_type: payload.content_type.toLowerCase(),
          part_size: multipartPartSize,
          part_count: partCount,
          parts: Array.from({ length: partCount }, (_, index) => {
            const partNumber = index + 1;
            return {
              part_number: partNumber,
              url: `http://localhost:3900/mock-bucket/raw/clips/${clipId}/mock.${extension}?uploadId=${uploadId}&partNumber=${partNumber}&X-Amz-Expires=${uploadUrlExpiresIn}`,
            };
          }),
          expires_in: uploadUrlExpiresIn,
        };
        upload = multipart;
      }
      const body: UploadUrlResponse = {
        clip,
        upload,
        dedup_suggestion: dedupSuggestion,
      };
      return response(body, 201);
    }

    const completeMatch = path.match(/^\/api\/clips\/([^/]+)\/complete$/);
    if (method === "POST" && completeMatch) {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      const clipId = completeMatch[1];
      if (!isUuid(clipId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid clip identifier.",
          path,
        );
      }
      const record = clips.get(clipId);
      if (!record || record.authorId !== currentUser.id) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      if (record.clip.status !== "uploading") {
        return response(record.clip, 200);
      }
      const payload = await requestJson(request);
      if (record.uploadKind === "multipart") {
        if (
          !isCompleteRequest(payload) ||
          typeof payload.upload_id !== "string" ||
          payload.upload_id.length === 0 ||
          !payload.parts ||
          payload.parts.length !== record.partCount ||
          payload.parts.some((part, index) => part.part_number !== index + 1)
        ) {
          return problem(
            422,
            "Unprocessable Content",
            "Multipart upload confirmation requires upload_id and ordered parts.",
            path,
          );
        }
      } else if (
        payload !== null &&
        isCompleteRequest(payload) &&
        (payload.upload_id != null || payload.parts != null)
      ) {
        return problem(
          422,
          "Unprocessable Content",
          "Single uploads do not accept multipart confirmation fields.",
          path,
        );
      } else if (payload !== null && !isRecord(payload)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid completion request.",
          path,
        );
      }
      record.clip = { ...record.clip, status: "processing" };
      return response(record.clip, 200);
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
      const record = clips.get(clipId);
      if (!record) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      const isOwner = currentUser?.id === record.authorId;
      const isPublicReady = record.isPublic && record.clip.status === "ready";
      if (!isOwner && !isPublicReady) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      return response(record.clip, 200);
    }

    return problem(404, "Not Found", "Resource not found.", path);
  };
}
