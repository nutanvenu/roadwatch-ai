import asyncio
from functools import lru_cache
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from .config import get_settings


def _client(endpoint: str) -> Any:
    settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=settings.object_storage_access_key,
        aws_secret_access_key=settings.object_storage_secret_key,
        region_name=settings.object_storage_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


@lru_cache
def storage_client() -> Any:
    return _client(get_settings().object_storage_endpoint)


@lru_cache
def signing_client() -> Any:
    # Presigning is offline; it only needs the browser-reachable endpoint.
    return _client(get_settings().signing_endpoint)


def _ensure_bucket_sync() -> None:
    client = storage_client()
    bucket = get_settings().object_storage_bucket
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError:
        client.create_bucket(Bucket=bucket)
    # Private bucket: no public policy is ever attached; access is via signed URLs only.


async def ensure_bucket() -> None:
    await asyncio.to_thread(_ensure_bucket_sync)


async def put_object(key: str, data: bytes, content_type: str) -> None:
    settings = get_settings()
    extra: dict[str, str] = {}
    if settings.environment == "production":
        extra["ServerSideEncryption"] = "AES256"
    await asyncio.to_thread(
        storage_client().put_object,
        Bucket=settings.object_storage_bucket,
        Key=key,
        Body=data,
        ContentType=content_type,
        **extra,
    )


async def get_object(key: str) -> bytes:
    bucket = get_settings().object_storage_bucket
    response = await asyncio.to_thread(storage_client().get_object, Bucket=bucket, Key=key)
    body: bytes = await asyncio.to_thread(response["Body"].read)
    return body


async def delete_objects(keys: list[str]) -> None:
    if not keys:
        return
    bucket = get_settings().object_storage_bucket
    await asyncio.to_thread(
        storage_client().delete_objects,
        Bucket=bucket,
        Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True},
    )


def signed_url(key: str) -> str:
    settings = get_settings()
    url: str = signing_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.object_storage_bucket, "Key": key},
        ExpiresIn=settings.signed_url_seconds,
    )
    return url
