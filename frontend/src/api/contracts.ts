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
