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

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance: string;
}
