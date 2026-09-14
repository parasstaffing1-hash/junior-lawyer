"""Tests for S3/R2 storage backend configuration, health checks, and error handling."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


class TestS3ClientConfiguration:
    """Test _s3_client() properly handles R2-specific configuration."""

    @patch("app.services.documents.storage.settings")
    def test_missing_bucket_raises(self, mock_settings):
        mock_settings.storage_s3_bucket = None
        mock_settings.storage_s3_endpoint_url = None
        from app.services.documents.storage import _s3_client
        with pytest.raises(RuntimeError, match="STORAGE_S3_BUCKET"):
            _s3_client()

    @patch("app.services.documents.storage.settings")
    def test_endpoint_url_passed_to_client(self, mock_settings):
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://abc123.r2.cloudflarestorage.com"
        mock_settings.storage_s3_region = "auto"
        mock_settings.storage_s3_access_key = "r2-key-id"
        mock_settings.storage_s3_secret_key = "r2-secret"
        mock_settings.storage_s3_secure = True

        from app.services.documents.storage import _s3_client
        with patch("boto3.client") as mock_boto:
            mock_boto.return_value = MagicMock()
            client = _s3_client()
            call_kwargs = mock_boto.call_args[1]
            assert call_kwargs["endpoint_url"] == "https://abc123.r2.cloudflarestorage.com"
            assert call_kwargs["region_name"] == "auto"

    @patch("app.services.documents.storage.settings")
    def test_ssl_verify_disabled_when_secure_false(self, mock_settings):
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://minio.local:9000"
        mock_settings.storage_s3_region = "us-east-1"
        mock_settings.storage_s3_access_key = "minio-key"
        mock_settings.storage_s3_secret_key = "minio-secret"
        mock_settings.storage_s3_secure = False

        from app.services.documents.storage import _s3_client
        with patch("boto3.client") as mock_boto:
            mock_boto.return_value = MagicMock()
            client = _s3_client()
            call_kwargs = mock_boto.call_args[1]
            assert call_kwargs["verify"] is False

    @patch("app.services.documents.storage.settings")
    def test_ssl_verify_not_set_when_secure_true(self, mock_settings):
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://r2.example.com"
        mock_settings.storage_s3_region = "auto"
        mock_settings.storage_s3_access_key = "key"
        mock_settings.storage_s3_secret_key = "secret"
        mock_settings.storage_s3_secure = True

        from app.services.documents.storage import _s3_client
        with patch("boto3.client") as mock_boto:
            mock_boto.return_value = MagicMock()
            client = _s3_client()
            call_kwargs = mock_boto.call_args[1]
            assert "verify" not in call_kwargs

    @patch("app.services.documents.storage.settings")
    def test_no_credentials_uses_instance_role(self, mock_settings):
        """When no access key is set, boto3 uses IAM instance role / env credentials."""
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://r2.example.com"
        mock_settings.storage_s3_region = "auto"
        mock_settings.storage_s3_access_key = None
        mock_settings.storage_s3_secret_key = None
        mock_settings.storage_s3_secure = True

        from app.services.documents.storage import _s3_client
        with patch("boto3.client") as mock_boto:
            mock_boto.return_value = MagicMock()
            client = _s3_client()
            call_kwargs = mock_boto.call_args[1]
            assert "aws_access_key_id" not in call_kwargs
            assert "aws_secret_access_key" not in call_kwargs


class TestStorageHealthCheck:
    """Test check_storage_health with various backend configurations."""

    @patch("app.services.documents.storage.settings")
    def test_s3_missing_bucket(self, mock_settings):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = None
        from app.services.documents.storage import check_storage_health
        result = check_storage_health()
        assert result["ready"] is False
        assert "STORAGE_S3_BUCKET" in result["error"]

    @patch("app.services.documents.storage.settings")
    def test_s3_missing_endpoint(self, mock_settings):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = None
        mock_settings.storage_s3_access_key = "key"
        mock_settings.storage_s3_secret_key = "secret"
        from app.services.documents.storage import check_storage_health
        result = check_storage_health()
        assert result["ready"] is False
        assert "ENDPOINT" in result["error"]

    @patch("app.services.documents.storage.settings")
    def test_s3_missing_credentials(self, mock_settings):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://r2.example.com"
        mock_settings.storage_s3_access_key = None
        mock_settings.storage_s3_secret_key = None
        from app.services.documents.storage import check_storage_health
        result = check_storage_health()
        assert result["ready"] is False
        assert "ACCESS_KEY" in result["error"]

    @patch("app.services.documents.storage.settings")
    def test_s3_healthy(self, mock_settings):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://r2.example.com"
        mock_settings.storage_s3_access_key = "key"
        mock_settings.storage_s3_secret_key = "secret"
        mock_settings.storage_s3_region = "auto"

        mock_client = MagicMock()
        with patch("app.services.documents.storage._s3_client", return_value=mock_client):
            from app.services.documents.storage import check_storage_health
            result = check_storage_health()
            assert result["ready"] is True
            assert result["backend"] == "s3"
            assert result["bucket"] == "my-bucket"
            assert "endpoint" in result

    @patch("app.services.documents.storage.settings")
    def test_s3_connection_error(self, mock_settings):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = "my-bucket"
        mock_settings.storage_s3_endpoint_url = "https://r2.example.com"
        mock_settings.storage_s3_access_key = "key"
        mock_settings.storage_s3_secret_key = "secret"

        mock_client = MagicMock()
        mock_client.head_bucket.side_effect = Exception("ConnectionRefused")
        with patch("app.services.documents.storage._s3_client", return_value=mock_client):
            from app.services.documents.storage import check_storage_health
            result = check_storage_health()
            assert result["ready"] is False
            assert result["error"] == "Exception"

    @patch("app.services.documents.storage.settings")
    def test_local_backend_healthy(self, mock_settings, tmp_path):
        mock_settings.storage_backend = "local"
        mock_settings.storage_root = tmp_path / "docs"
        from app.services.documents.storage import check_storage_health
        result = check_storage_health()
        assert result["ready"] is True
        assert result["backend"] == "local"

    @patch("app.services.documents.storage.settings")
    def test_unsupported_backend(self, mock_settings):
        mock_settings.storage_backend = "ftp"
        from app.services.documents.storage import check_storage_health
        result = check_storage_health()
        assert result["ready"] is False
        assert result["error"] == "unsupported_backend"


class TestPromoteUpload:
    """Test promote_upload routes to the correct backend."""

    @patch("app.services.documents.storage.settings")
    def test_promote_s3_uploads_to_bucket(self, mock_settings, tmp_path):
        mock_settings.storage_backend = "s3"
        mock_settings.storage_s3_bucket = "my-bucket"

        staged_file = tmp_path / "test.pdf"
        staged_file.write_bytes(b"%PDF-1.4 fake content")

        from app.services.documents.storage import StagedUpload, promote_upload
        staged = StagedUpload(
            path=staged_file,
            original_filename="test.pdf",
            safe_filename="test.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            sha256="abc123",
            size_bytes=19,
        )

        mock_client = MagicMock()
        with patch("app.services.documents.storage._s3_client", return_value=mock_client):
            from uuid import UUID
            key = promote_upload(staged, matter_id=UUID("00000000-0000-0000-0000-000000000001"), document_id=UUID("00000000-0000-0000-0000-000000000002"))
            mock_client.upload_file.assert_called_once()
            assert not staged_file.exists()  # staged file removed after upload

    @patch("app.services.documents.storage.settings")
    def test_promote_local_copies_to_storage_root(self, mock_settings, tmp_path):
        mock_settings.storage_backend = "local"
        mock_settings.storage_root = tmp_path / "storage"

        staged_file = tmp_path / "test.pdf"
        staged_file.write_bytes(b"%PDF-1.4 fake content")

        from app.services.documents.storage import StagedUpload, promote_upload
        staged = StagedUpload(
            path=staged_file,
            original_filename="test.pdf",
            safe_filename="test.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            sha256="abc123",
            size_bytes=19,
        )

        from uuid import UUID
        key = promote_upload(staged, matter_id=UUID("00000000-0000-0000-0000-000000000001"), document_id=UUID("00000000-0000-0000-0000-000000000002"))
        assert key.startswith("00000000-0000-0000-0000-000000000001")
        dest = mock_settings.storage_root / key
        assert dest.exists()
