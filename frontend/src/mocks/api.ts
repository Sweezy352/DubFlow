import type {
  AdminComplaintListResponse,
  AdminComplaintResponse,
  ClipDeleteResponse,
  ClipDetailResponse,
  ClipLibraryResponse,
  ClipPublicationResponse,
  ClipStatusResponse,
  ClipSummary,
  ComplaintCategory,
  ComplaintCloseRequest,
  ComplaintCreateRequest,
  ComplaintReceipt,
  ComplaintStatus,
  ComplaintTargetType,
  CompleteClipRequest,
  DedupSuggestion,
  LoginRequest,
  ModerationRequest,
  ModerationResponse,
  MultipartUploadInfo,
  OriginalLang,
  ProblemDetails,
  PublicDubSummary,
  RegisterRequest,
  SingleUploadInfo,
  SourceType,
  SyncMode,
  TargetLang,
  UploadInfo,
  UploadUrlRequest,
  UploadUrlResponse,
  UserResponse,
} from "../api/contracts";

const mockUserId = "00000000-0000-4000-8000-000000000002";
const publicClipId = "00000000-0000-4000-8000-000000000001";
const ownerOnlyClipId = "00000000-0000-4000-8000-000000000003";
const publicDubId = "00000000-0000-4000-8000-000000000004";
const mockAdminEmail = "admin@example.test";
const maxUploadBytes = 1024 ** 3;
const multipartThresholdBytes = 100 * 1024 * 1024;
const multipartPartSize = 8 * 1024 * 1024;
const uploadUrlExpiresIn = 900;
const getUrlExpiresIn = 3600;
const complaintHourlyLimit = 10;

const mimeByExtension: Record<string, string> = {
  ".mp4": "video/mp4",
  ".webm": "video/webm",
  ".mkv": "video/x-matroska",
};

interface ClipRecord {
  clip: ClipStatusResponse;
  authorId: string;
  isPublic: boolean;
  sourceType: SourceType;
  originalLang: OriginalLang;
  targetLang: TargetLang;
  createdAt: string;
  isHidden: boolean;
  isDeleting: boolean;
  sha256: string | null;
  uploadKind: "single" | "multipart";
  partCount: number;
}

interface DubRecord {
  id: string;
  clipId: string;
  userId: string;
  targetLang: TargetLang;
  selectedRole: string | null;
  syncMode: SyncMode;
  createdAt: string;
  resultVideoUrl: string | null;
  isPublic: boolean;
  isHidden: boolean;
  isDeleting: boolean;
}

interface ComplaintRecord {
  id: string;
  reporterId: string;
  targetType: ComplaintTargetType;
  targetId: string;
  category: ComplaintCategory;
  comment: string | null;
  status: ComplaintStatus;
  createdAt: string;
  closedAt: string | null;
  closedByAdminId: string | null;
}

interface MockAccount {
  password: string;
  user: UserResponse;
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

function isClipPublicationRequest(
  value: unknown,
): value is { is_public: boolean } {
  return (
    isRecord(value) &&
    Object.keys(value).length === 1 &&
    typeof value.is_public === "boolean"
  );
}

function parseComplaintRequest(value: unknown): ComplaintCreateRequest | null {
  if (!isRecord(value)) {
    return null;
  }
  const allowedKeys = new Set([
    "target_type",
    "target_id",
    "category",
    "comment",
  ]);
  if (Object.keys(value).some((key) => !allowedKeys.has(key))) {
    return null;
  }
  const targetTypes: readonly string[] = ["clip", "dub_session"];
  const categories: readonly string[] = [
    "copyright",
    "inappropriate",
    "spam",
    "other",
  ];
  if (
    typeof value.target_type !== "string" ||
    !targetTypes.includes(value.target_type) ||
    typeof value.target_id !== "string" ||
    !isUuid(value.target_id) ||
    typeof value.category !== "string" ||
    !categories.includes(value.category)
  ) {
    return null;
  }
  let comment: string | null = null;
  if (value.comment !== undefined && value.comment !== null) {
    if (typeof value.comment !== "string" || value.comment.length > 1000) {
      return null;
    }
    comment = value.comment.trim() || null;
  }
  if (value.category === "other" && comment === null) {
    return null;
  }
  return {
    target_type: value.target_type as ComplaintTargetType,
    target_id: value.target_id,
    category: value.category as ComplaintCategory,
    comment,
  };
}

function parseComplaintCloseRequest(
  value: unknown,
): ComplaintCloseRequest | null {
  if (
    !isRecord(value) ||
    Object.keys(value).some((key) => key !== "status" && key !== "reason")
  ) {
    return null;
  }
  if (
    (value.status !== "resolved" && value.status !== "rejected") ||
    typeof value.reason !== "string" ||
    value.reason.length === 0 ||
    value.reason.length > 1000 ||
    value.reason.trim().length === 0
  ) {
    return null;
  }
  return { status: value.status, reason: value.reason.trim() };
}

function parseModerationRequest(value: unknown): ModerationRequest | null {
  if (
    !isRecord(value) ||
    Object.keys(value).some((key) => key !== "is_hidden" && key !== "reason")
  ) {
    return null;
  }
  if (
    typeof value.is_hidden !== "boolean" ||
    typeof value.reason !== "string" ||
    value.reason.length === 0 ||
    value.reason.length > 1000 ||
    value.reason.trim().length === 0
  ) {
    return null;
  }
  return { is_hidden: value.is_hidden, reason: value.reason.trim() };
}

function parseQueryInteger(
  value: string | null,
  defaultValue: number,
  minimum: number,
  maximum?: number,
): number | null {
  if (value === null) {
    return defaultValue;
  }
  if (!/^\d+$/.test(value)) {
    return null;
  }
  const parsed = Number(value);
  if (
    !Number.isSafeInteger(parsed) ||
    parsed < minimum ||
    (maximum !== undefined && parsed > maximum)
  ) {
    return null;
  }
  return parsed;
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

function formatClipSummary(record: ClipRecord): ClipSummary {
  return {
    id: record.clip.id,
    title: record.clip.title,
    source_type: record.sourceType,
    original_lang: record.originalLang,
    target_lang: record.targetLang,
    duration_ms: record.clip.duration_ms,
    created_at: record.createdAt,
  };
}

function formatDub(dub: DubRecord): PublicDubSummary {
  return {
    id: dub.id,
    target_lang: dub.targetLang,
    selected_role: dub.selectedRole,
    sync_mode: dub.syncMode,
    created_at: dub.createdAt,
    result_video_url: dub.resultVideoUrl,
  };
}

export function createMockApi(): (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response> {
  let currentUser: UserResponse | null = null;
  let currentUserIsAdmin = false;
  let nextEntityNumber = 5;
  const users = new Map<string, MockAccount>();
  const clips = new Map<string, ClipRecord>();
  const dubs = new Map<string, DubRecord>();
  const complaints: ComplaintRecord[] = [];
  const reservationsByUser = new Map<string, number>();
  clips.set(publicClipId, {
    clip: publicClip,
    authorId: "00000000-0000-4000-8000-000000000001",
    isPublic: true,
    sourceType: "anime",
    originalLang: "ja",
    targetLang: "ru",
    createdAt: "2026-01-02T00:00:00.000Z",
    isHidden: false,
    isDeleting: false,
    sha256: "a".repeat(64),
    uploadKind: "single",
    partCount: 1,
  });
  clips.set(ownerOnlyClipId, {
    clip: ownerOnlyClip,
    authorId: mockUserId,
    isPublic: false,
    sourceType: "game",
    originalLang: "en",
    targetLang: "ru",
    createdAt: "2026-01-01T00:00:00.000Z",
    isHidden: false,
    isDeleting: false,
    sha256: null,
    uploadKind: "single",
    partCount: 1,
  });
  dubs.set(publicDubId, {
    id: publicDubId,
    clipId: publicClipId,
    userId: mockUserId,
    targetLang: "en",
    selectedRole: "Narrator",
    syncMode: "timed",
    createdAt: "2026-01-02T01:00:00.000Z",
    resultVideoUrl: `http://localhost:3900/mock-bucket/processed/dubs/${publicDubId}/result.mp4?X-Amz-Expires=${getUrlExpiresIn}`,
    isPublic: true,
    isHidden: false,
    isDeleting: false,
  });

  function nextUuid(): string {
    const id = `00000000-0000-4000-8000-${String(nextEntityNumber).padStart(12, "0")}`;
    nextEntityNumber += 1;
    return id;
  }

  function isPublicReady(record: ClipRecord): boolean {
    return (
      record.isPublic &&
      record.clip.status === "ready" &&
      !record.isHidden &&
      !record.isDeleting
    );
  }

  function formatClipDetail(record: ClipRecord): ClipDetailResponse {
    const publicDubs = [...dubs.values()]
      .filter(
        (dub) =>
          dub.clipId === record.clip.id &&
          dub.isPublic &&
          !dub.isHidden &&
          !dub.isDeleting,
      )
      .sort(
        (left, right) =>
          right.createdAt.localeCompare(left.createdAt) ||
          right.id.localeCompare(left.id),
      )
      .map(formatDub);
    const hasReadyMedia = record.clip.status === "ready";
    return {
      id: record.clip.id,
      title: record.clip.title,
      status: record.clip.status,
      duration_ms: record.clip.duration_ms,
      error_message: record.clip.error_message,
      source_type: record.sourceType,
      original_lang: record.originalLang,
      target_lang: record.targetLang,
      is_public: record.isPublic,
      is_hidden: record.isHidden,
      created_at: record.createdAt,
      video_url: hasReadyMedia
        ? `http://localhost:3900/mock-bucket/processed/clips/${record.clip.id}/video.mp4?X-Amz-Expires=${getUrlExpiresIn}`
        : null,
      thumbnail_url: hasReadyMedia
        ? `http://localhost:3900/mock-bucket/processed/clips/${record.clip.id}/thumbnail.jpg?X-Amz-Expires=${getUrlExpiresIn}`
        : null,
      public_dubs: publicDubs,
    };
  }

  function complaintReceipt(record: ComplaintRecord): ComplaintReceipt {
    return {
      id: record.id,
      target_type: record.targetType,
      target_id: record.targetId,
      category: record.category,
      comment: record.comment,
      created_at: record.createdAt,
    };
  }

  function adminComplaint(record: ComplaintRecord): AdminComplaintResponse {
    return {
      id: record.id,
      reporter_id: record.reporterId,
      target_type: record.targetType,
      target_id: record.targetId,
      category: record.category,
      comment: record.comment,
      status: record.status,
      created_at: record.createdAt,
      closed_at: record.closedAt,
      closed_by_admin_id: record.closedByAdminId,
    };
  }

  function complaintTargetOwner(
    targetType: ComplaintTargetType,
    targetId: string,
  ): string | null {
    if (targetType === "clip") {
      const record = clips.get(targetId);
      return record && isPublicReady(record) ? record.authorId : null;
    }
    const dub = dubs.get(targetId);
    if (!dub?.isPublic || dub.isHidden || dub.isDeleting) {
      return null;
    }
    const clip = clips.get(dub.clipId);
    return clip && isPublicReady(clip) ? dub.userId : null;
  }

  function requireAdmin(path: string): Response | null {
    if (!currentUser) {
      return problem(401, "Unauthorized", "Authentication is required.", path);
    }
    if (!currentUserIsAdmin) {
      return problem(
        403,
        "Forbidden",
        "Administrator access is required.",
        path,
      );
    }
    return null;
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
      currentUserIsAdmin = email === mockAdminEmail;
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
      currentUserIsAdmin = user.email === mockAdminEmail;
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

    if (method === "GET" && path === "/api/clips") {
      const limit = parseQueryInteger(
        url.searchParams.get("limit"),
        20,
        1,
        100,
      );
      const offset = parseQueryInteger(url.searchParams.get("offset"), 0, 0);
      const sourceType = url.searchParams.get("source_type");
      if (
        limit === null ||
        offset === null ||
        (sourceType !== null &&
          !["anime", "movie", "game"].includes(sourceType))
      ) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid library query.",
          path,
        );
      }
      const visible = [...clips.values()]
        .filter(
          (record) =>
            isPublicReady(record) &&
            (sourceType === null || record.sourceType === sourceType),
        )
        .sort(
          (left, right) =>
            right.createdAt.localeCompare(left.createdAt) ||
            right.clip.id.localeCompare(left.clip.id),
        );
      const body: ClipLibraryResponse = {
        items: visible.slice(offset, offset + limit).map(formatClipSummary),
        total: visible.length,
        limit,
        offset,
      };
      return response(body, 200);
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
          !record.isHidden &&
          !record.isDeleting &&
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
        sourceType: payload.source_type,
        originalLang: payload.original_lang,
        targetLang: payload.target_lang,
        createdAt: new Date().toISOString(),
        isHidden: false,
        isDeleting: false,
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

    const detailsMatch = path.match(/^\/api\/clips\/([^/]+)\/details$/);
    if (method === "GET" && detailsMatch) {
      const clipId = detailsMatch[1];
      if (!isUuid(clipId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid clip identifier.",
          path,
        );
      }
      const record = clips.get(clipId);
      if (!record || record.isDeleting) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      const isOwner = currentUser?.id === record.authorId;
      if (!isOwner && !isPublicReady(record)) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      return response(formatClipDetail(record), 200);
    }

    const publicationMatch = path.match(/^\/api\/clips\/([^/]+)\/publication$/);
    if (method === "PUT" && publicationMatch) {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      const clipId = publicationMatch[1];
      if (!isUuid(clipId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid clip identifier.",
          path,
        );
      }
      const payload = await requestJson(request);
      if (!isClipPublicationRequest(payload)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid publication request.",
          path,
        );
      }
      const record = clips.get(clipId);
      if (!record || record.authorId !== currentUser.id || record.isDeleting) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      record.isPublic = payload.is_public;
      const body: ClipPublicationResponse = {
        id: record.clip.id,
        is_public: record.isPublic,
      };
      return response(body, 200);
    }

    if (method === "POST" && path === "/api/complaints") {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      const payload = await requestJson(request);
      const parsed = parseComplaintRequest(payload);
      if (!parsed) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid complaint request.",
          path,
        );
      }
      const ownerId = complaintTargetOwner(
        parsed.target_type,
        parsed.target_id,
      );
      if (ownerId === null) {
        return problem(404, "Not Found", "Complaint target not found.", path);
      }
      if (ownerId === currentUser.id) {
        return problem(
          403,
          "Forbidden",
          "You cannot report your own content.",
          path,
        );
      }
      const existing = complaints.find(
        (complaint) =>
          complaint.reporterId === currentUser?.id &&
          complaint.targetType === parsed.target_type &&
          complaint.targetId === parsed.target_id &&
          complaint.status === "open",
      );
      if (existing) {
        return response(complaintReceipt(existing), 200);
      }
      const now = new Date();
      const recentCount = complaints.filter(
        (complaint) =>
          complaint.reporterId === currentUser?.id &&
          now.getTime() - Date.parse(complaint.createdAt) < 3_600_000,
      ).length;
      if (recentCount >= complaintHourlyLimit) {
        return problem(
          429,
          "Too Many Requests",
          "Too many new complaints. Try again later.",
          path,
        );
      }
      const complaint: ComplaintRecord = {
        id: nextUuid(),
        reporterId: currentUser.id,
        targetType: parsed.target_type,
        targetId: parsed.target_id,
        category: parsed.category,
        comment: parsed.comment ?? null,
        status: "open",
        createdAt: now.toISOString(),
        closedAt: null,
        closedByAdminId: null,
      };
      complaints.push(complaint);
      return response(complaintReceipt(complaint), 201);
    }

    if (method === "GET" && path === "/api/admin/complaints") {
      const authProblem = requireAdmin(path);
      if (authProblem) {
        return authProblem;
      }
      const limit = parseQueryInteger(
        url.searchParams.get("limit"),
        20,
        1,
        100,
      );
      const offset = parseQueryInteger(url.searchParams.get("offset"), 0, 0);
      if (limit === null || offset === null) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid complaint query.",
          path,
        );
      }
      const ordered = [...complaints].sort(
        (left, right) =>
          right.createdAt.localeCompare(left.createdAt) ||
          right.id.localeCompare(left.id),
      );
      const body: AdminComplaintListResponse = {
        items: ordered.slice(offset, offset + limit).map(adminComplaint),
        total: ordered.length,
        limit,
        offset,
      };
      return response(body, 200);
    }

    const adminComplaintMatch = path.match(
      /^\/api\/admin\/complaints\/([^/]+)$/,
    );
    if (method === "GET" && adminComplaintMatch) {
      const authProblem = requireAdmin(path);
      if (authProblem) {
        return authProblem;
      }
      const complaintId = adminComplaintMatch[1];
      if (!isUuid(complaintId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid complaint identifier.",
          path,
        );
      }
      const complaint = complaints.find((item) => item.id === complaintId);
      if (!complaint) {
        return problem(404, "Not Found", "Complaint not found.", path);
      }
      return response(adminComplaint(complaint), 200);
    }

    const closeComplaintMatch = path.match(
      /^\/api\/admin\/complaints\/([^/]+)\/close$/,
    );
    if (method === "POST" && closeComplaintMatch) {
      const authProblem = requireAdmin(path);
      if (authProblem) {
        return authProblem;
      }
      const complaintId = closeComplaintMatch[1];
      if (!isUuid(complaintId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid complaint identifier.",
          path,
        );
      }
      const payload = await requestJson(request);
      const parsed = parseComplaintCloseRequest(payload);
      if (!parsed) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid complaint close request.",
          path,
        );
      }
      const complaint = complaints.find((item) => item.id === complaintId);
      if (!complaint) {
        return problem(404, "Not Found", "Complaint not found.", path);
      }
      if (complaint.status !== "open") {
        return problem(409, "Conflict", "Complaint is already closed.", path);
      }
      complaint.status = parsed.status;
      complaint.closedAt = new Date().toISOString();
      complaint.closedByAdminId = currentUser?.id ?? null;
      return response(adminComplaint(complaint), 200);
    }

    const moderationMatch = path.match(
      /^\/api\/admin\/moderation\/([^/]+)\/([^/]+)$/,
    );
    if (method === "PUT" && moderationMatch) {
      const authProblem = requireAdmin(path);
      if (authProblem) {
        return authProblem;
      }
      const targetType = moderationMatch[1];
      const targetId = moderationMatch[2];
      if (
        (targetType !== "clip" && targetType !== "dub_session") ||
        !isUuid(targetId)
      ) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid moderation target.",
          path,
        );
      }
      const payload = await requestJson(request);
      const parsed = parseModerationRequest(payload);
      if (!parsed) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid moderation request.",
          path,
        );
      }
      if (targetType === "clip") {
        const record = clips.get(targetId);
        if (!record) {
          return problem(
            404,
            "Not Found",
            "Moderation target not found.",
            path,
          );
        }
        record.isHidden = parsed.is_hidden;
      } else {
        const dub = dubs.get(targetId);
        if (!dub) {
          return problem(
            404,
            "Not Found",
            "Moderation target not found.",
            path,
          );
        }
        dub.isHidden = parsed.is_hidden;
      }
      const body: ModerationResponse = {
        target_type: targetType as ComplaintTargetType,
        target_id: targetId,
        is_hidden: parsed.is_hidden,
      };
      return response(body, 200);
    }

    const dubMatch = path.match(/^\/api\/dub-sessions\/([^/]+)$/);
    if (method === "DELETE" && dubMatch) {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
      const sessionId = dubMatch[1];
      if (!isUuid(sessionId)) {
        return problem(
          422,
          "Unprocessable Content",
          "Invalid dub session identifier.",
          path,
        );
      }
      const dub = dubs.get(sessionId);
      if (!dub || dub.userId !== currentUser.id || dub.isDeleting) {
        return problem(404, "Not Found", "Dub session not found.", path);
      }
      dubs.delete(sessionId);
      return new Response(null, { status: 204 });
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
      if (!record || record.isDeleting) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      const isOwner = currentUser?.id === record.authorId;
      if (!isOwner && !isPublicReady(record)) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      return response(record.clip, 200);
    }

    if (method === "DELETE" && clipMatch) {
      if (!currentUser) {
        return problem(
          401,
          "Unauthorized",
          "Authentication is required.",
          path,
        );
      }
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
      if (!record || record.authorId !== currentUser.id) {
        return problem(404, "Not Found", "Clip not found.", path);
      }
      if (record.clip.status === "processing") {
        return problem(
          409,
          "Conflict",
          "A clip being processed cannot be deleted.",
          path,
        );
      }
      clips.delete(clipId);
      for (const [dubId, dub] of [...dubs.entries()]) {
        if (dub.clipId === clipId) {
          dubs.delete(dubId);
        }
      }
      const body: ClipDeleteResponse = {
        id: clipId,
        outcome: "deleted",
      };
      return response(body, 200);
    }

    return problem(404, "Not Found", "Resource not found.", path);
  };
}
