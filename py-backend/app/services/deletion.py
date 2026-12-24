from botocore.exceptions import ClientError


class StorageUnavailableError(Exception):
    pass


def is_missing_object(error: ClientError) -> bool:
    code = str(error.response.get("Error", {}).get("Code", ""))
    status = int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
    return code in {"404", "NoSuchKey", "NotFound"} or status == 404


def dedupe_keys(keys) -> list[str]:
    return list(dict.fromkeys(key for key in keys if key))


def delete_object_idempotent(storage, key: str) -> None:
    try:
        storage.delete_object(key)
    except ClientError as error:
        if is_missing_object(error):
            return
        raise StorageUnavailableError from error
    except Exception as error:
        raise StorageUnavailableError from error


def delete_keys_idempotent(storage, keys) -> None:
    for key in dedupe_keys(keys):
        delete_object_idempotent(storage, key)
