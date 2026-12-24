export interface RegisterRequest {
  username: string;
  email: string;
  password: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface UserResponse {
  id: string;
  username: string;
  email: string;
}

export interface ClipStatusResponse {
  id: string;
  title: string;
  status: "uploading" | "processing" | "ready" | "failed";
  duration_ms: number | null;
  error_message: string | null;
}

export interface UploadUrlRequest {
  filename: string;
  content_type: string;
  file_size: number;
  sha256: string;
  title: string;
  source_type: "anime" | "movie" | "game";
  original_lang: "ja" | "en" | "ru" | "ko" | "zh";
  target_lang: "ru" | "en";
  is_public: boolean;
  force_upload?: boolean;
}

export interface CompletePartRequest {
  part_number: number;
  etag: string;
}

export interface CompleteClipRequest {
  upload_id?: string | null;
  parts?: CompletePartRequest[] | null;
}

export interface SingleUploadInfo {
  kind: "single";
  url: string;
  content_type: string;
  expires_in: number;
}

export interface MultipartPartUrl {
  part_number: number;
  url: string;
}

export interface MultipartUploadInfo {
  kind: "multipart";
  upload_id: string;
  content_type: string;
  part_size: number;
  part_count: number;
  parts: MultipartPartUrl[];
  expires_in: number;
}

export type UploadInfo = SingleUploadInfo | MultipartUploadInfo;

export interface DedupSuggestion {
  id: string;
  title: string;
  status: "ready";
}

export interface UploadUrlResponse {
  clip: ClipStatusResponse | null;
  upload: UploadInfo | null;
  dedup_suggestion: DedupSuggestion | null;
}

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance: string;
}

export type SourceType = "anime" | "movie" | "game";
export type OriginalLang = "ja" | "en" | "ru" | "ko" | "zh";
export type TargetLang = "ru" | "en";
export type ClipStatus = "uploading" | "processing" | "ready" | "failed";
export type SyncMode = "timed" | "free";
export type ComplaintCategory =
  "copyright" | "inappropriate" | "spam" | "other";
export type ComplaintTargetType = "clip" | "dub_session";
export type ComplaintStatus = "open" | "resolved" | "rejected";

export interface ClipSummary {
  id: string;
  title: string;
  source_type: SourceType;
  original_lang: OriginalLang;
  target_lang: TargetLang;
  duration_ms: number | null;
  created_at: string;
}

export interface ClipLibraryResponse {
  items: ClipSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface PublicDubSummary {
  id: string;
  target_lang: TargetLang;
  selected_role: string | null;
  sync_mode: SyncMode;
  created_at: string;
  result_video_url: string | null;
}

export interface ClipDetailResponse {
  id: string;
  title: string;
  status: ClipStatus;
  duration_ms: number | null;
  error_message: string | null;
  source_type: SourceType;
  original_lang: OriginalLang;
  target_lang: TargetLang;
  is_public: boolean;
  is_hidden: boolean;
  created_at: string;
  video_url: string | null;
  thumbnail_url: string | null;
  public_dubs: PublicDubSummary[];
}

export interface ClipPublicationRequest {
  is_public: boolean;
}

export interface ClipPublicationResponse {
  id: string;
  is_public: boolean;
}

export interface ClipDeleteResponse {
  id: string;
  outcome: "deleted" | "hidden";
}

export interface ComplaintCreateRequest {
  target_type: ComplaintTargetType;
  target_id: string;
  category: ComplaintCategory;
  comment?: string | null;
}

export interface ComplaintReceipt {
  id: string;
  target_type: ComplaintTargetType;
  target_id: string;
  category: ComplaintCategory;
  comment: string | null;
  created_at: string;
}

export interface AdminComplaintResponse {
  id: string;
  reporter_id: string;
  target_type: ComplaintTargetType;
  target_id: string;
  category: ComplaintCategory;
  comment: string | null;
  status: ComplaintStatus;
  created_at: string;
  closed_at: string | null;
  closed_by_admin_id: string | null;
}

export interface AdminComplaintListResponse {
  items: AdminComplaintResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ComplaintCloseRequest {
  status: "resolved" | "rejected";
  reason: string;
}

export interface ModerationRequest {
  is_hidden: boolean;
  reason: string;
}

export interface ModerationResponse {
  target_type: ComplaintTargetType;
  target_id: string;
  is_hidden: boolean;
}
