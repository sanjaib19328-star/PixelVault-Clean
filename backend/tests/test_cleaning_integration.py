import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def create_test_image(fmt: str = "JPEG", mode: str = "RGB") -> bytes:
    """Helper to generate dummy image bytes in memory."""
    buf = io.BytesIO()
    img = Image.new(mode, (100, 100), color="blue")
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_jpeg_upload_analyze_clean_download():
    # 1. Generate JPEG bytes
    jpeg_bytes = create_test_image("JPEG", "RGB")

    # 2. Upload
    upload_res = client.post(
        "/api/v1/images/upload",
        files={"file": ("test_image.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert upload_res.status_code == 200
    upload_data = upload_res.json()
    image_id = upload_data["image_id"]
    assert image_id

    # 3. Analyze
    analyze_res = client.post(f"/api/v1/images/{image_id}/analyze")
    assert analyze_res.status_code == 200
    analyze_data = analyze_res.json()
    assert analyze_data["format"] == "JPEG"

    # 4. Clean
    clean_res = client.post(f"/api/v1/images/{image_id}/clean")
    assert clean_res.status_code == 200
    clean_data = clean_res.json()
    assert clean_data["image_id"] == image_id
    assert clean_data["sha256_after"]

    # 5. Download
    download_res = client.get(f"/api/v1/images/{image_id}/download")
    assert download_res.status_code == 200
    downloaded_bytes = download_res.content

    # 6. Validate downloaded bytes with Pillow
    cleaned_img = Image.open(io.BytesIO(downloaded_bytes))
    cleaned_img.load()
    assert cleaned_img.format == "JPEG"
    assert cleaned_img.size == (100, 100)


def test_png_upload_analyze_clean_download():
    # 1. Generate PNG with RGBA
    png_bytes = create_test_image("PNG", "RGBA")

    # 2. Upload
    upload_res = client.post(
        "/api/v1/images/upload",
        files={"file": ("test_sample.png", png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    image_id = upload_res.json()["image_id"]

    # 3. Clean
    clean_res = client.post(f"/api/v1/images/{image_id}/clean")
    assert clean_res.status_code == 200

    # 4. Download & validate
    download_res = client.get(f"/api/v1/images/{image_id}/download")
    assert download_res.status_code == 200
    cleaned_img = Image.open(io.BytesIO(download_res.content))
    cleaned_img.load()
    assert cleaned_img.format == "PNG"
    assert cleaned_img.size == (100, 100)


def test_webp_upload_analyze_clean_download():
    # 1. Generate WebP image
    webp_bytes = create_test_image("WEBP", "RGB")

    # 2. Upload
    upload_res = client.post(
        "/api/v1/images/upload",
        files={"file": ("test_graphic.webp", webp_bytes, "image/webp")},
    )
    assert upload_res.status_code == 200
    image_id = upload_res.json()["image_id"]

    # 3. Clean
    clean_res = client.post(f"/api/v1/images/{image_id}/clean")
    assert clean_res.status_code == 200

    # 4. Download & validate
    download_res = client.get(f"/api/v1/images/{image_id}/download")
    assert download_res.status_code == 200
    cleaned_img = Image.open(io.BytesIO(download_res.content))
    cleaned_img.load()
    assert cleaned_img.format == "WEBP"
    assert cleaned_img.size == (100, 100)


def test_download_nonexistent_clean_file():
    # Upload an image but do NOT clean it
    jpeg_bytes = create_test_image("JPEG", "RGB")
    upload_res = client.post(
        "/api/v1/images/upload",
        files={"file": ("uncleaned.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert upload_res.status_code == 200
    image_id = upload_res.json()["image_id"]

    # Attempt download before cleaning
    download_res = client.get(f"/api/v1/images/{image_id}/download")
    assert download_res.status_code == 404
