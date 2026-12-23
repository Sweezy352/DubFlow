import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.services.s3 import S3Storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    origins = os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
    storage = S3Storage.from_environment()
    storage.configure_cors(origins)
    app.state.storage = storage
    yield


app = FastAPI(title="DubFlow API", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}
