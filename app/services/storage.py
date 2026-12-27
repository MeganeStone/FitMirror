"""对象存储：把本地图片临时上传到阿里云 OSS 并生成带签名的公网 URL，用完即删。"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import oss2

from app.config import Settings

logger = logging.getLogger("fitmirror")


class StorageError(Exception):
    """对象存储操作失败。"""


class OssStorage:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool(
            s.oss_endpoint and s.oss_bucket and s.oss_access_key_id and s.oss_access_key_secret
        )

    def _bucket(self) -> Any:
        if not self.configured:
            raise StorageError(
                "OSS 未配置（需要 OSS_ENDPOINT / OSS_BUCKET / OSS_ACCESS_KEY_ID / OSS_ACCESS_KEY_SECRET）"
            )
        s = self._settings
        endpoint = s.oss_endpoint
        if not endpoint.startswith("http"):
            endpoint = "https://" + endpoint
        auth = oss2.Auth(s.oss_access_key_id, s.oss_access_key_secret)
        return oss2.Bucket(auth, endpoint, s.oss_bucket)

    def build_key(self, task_id: str, name: str) -> str:
        return f"tmp-fitmirror/{date.today().isoformat()}/{task_id}/{name}"

    def upload_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> str:
        """上传并返回带签名的临时访问 URL（有效期 OSS_SIGNED_URL_TTL_SECONDS）。"""
        try:
            bucket = self._bucket()
            bucket.put_object(key, data, headers={"Content-Type": content_type})
            return bucket.sign_url(
                "GET", key, self._settings.oss_signed_url_ttl_seconds, slash_safe=True
            )
        except StorageError:
            raise
        except Exception as exc:  # oss2 异常类型较多，统一转为 StorageError
            raise StorageError(f"OSS 上传失败：{exc}") from exc

    def delete(self, key: str) -> None:
        """删除临时对象；失败只记日志，不影响主流程。"""
        try:
            self._bucket().delete_object(key)
        except Exception:
            logger.warning("删除 OSS 临时对象失败：%s", key)
