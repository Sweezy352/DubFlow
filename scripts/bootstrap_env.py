import os
import secrets
from pathlib import Path


env_path = Path(".env")
if not env_path.exists():
    access_key = f"GK{secrets.token_hex(16)}"
    secret_key = secrets.token_hex(32)
    database_password = secrets.token_hex(24)
    rpc_secret = secrets.token_hex(32)
    values = [
        "POSTGRES_DB=dubflow",
        "POSTGRES_USER=dubflow",
        f"POSTGRES_PASSWORD={database_password}",
        (
            "DATABASE_URL=postgresql+psycopg://dubflow:"
            f"{database_password}@localhost:5432/dubflow"
        ),
        "REDIS_URL=redis://localhost:6379/0",
        "CELERY_TASK_SOFT_TIME_LIMIT=300",
        "CELERY_TASK_TIME_LIMIT=330",
        "CELERY_REDIS_VISIBILITY_TIMEOUT=360",
        "S3_ENDPOINT_URL=http://localhost:3900",
        "S3_REGION=garage",
        "S3_BUCKET=dubflow-dev",
        f"AWS_ACCESS_KEY_ID={access_key}",
        f"AWS_SECRET_ACCESS_KEY={secret_key}",
        f"GARAGE_DEFAULT_ACCESS_KEY={access_key}",
        f"GARAGE_DEFAULT_SECRET_KEY={secret_key}",
        "GARAGE_DEFAULT_BUCKET=dubflow-dev",
        f"GARAGE_RPC_SECRET={rpc_secret}",
        "CORS_ALLOWED_ORIGINS=http://localhost:3000",
    ]
    try:
        descriptor = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, "w", encoding="utf-8") as env_file:
            env_file.write("\n".join(values) + "\n")
