import io
import os
import traceback

from PIL import Image
from fastapi import HTTPException, status

from app.schemas.image_schema import ImageCleanResponse
from app.services.c2pa_service import C2PAService
from app.services.forensic.hashing import ImageHasher
from app.services.image_service import ImageService
from app.storage.file_manager import file_manager


class CleaningService:

    @staticmethod
    def clean_image(
        file_bytes: bytes,
    ) -> tuple[bytes, int, bool, list[str]]:
        """
        Remove common image metadata by re-encoding the image.

        Returns:
            cleaned_bytes
            removed_exif_count
            c2pa_stripped
            removed_metadata_types
        """

        removed_types: list[str] = []
        removed_count = 0
        c2pa_stripped = False

        try:
            # ---------------------------------------------------------
            # 1. Open original image
            # ---------------------------------------------------------
            image = Image.open(io.BytesIO(file_bytes))

            # Force basic image information to be available
            image.load()

            original_format = (image.format or "JPEG").upper()

            print("=" * 60)
            print("ORIGINAL FORMAT:", original_format)
            print("ORIGINAL MODE  :", image.mode)
            print("ORIGINAL SIZE  :", image.size)
            print("INPUT BYTES    :", len(file_bytes))
            print("=" * 60)

            # ---------------------------------------------------------
            # 2. Count EXIF metadata
            # ---------------------------------------------------------
            raw_exif = None

            try:
                if hasattr(image, "_getexif"):
                    raw_exif = image._getexif()
            except Exception:
                raw_exif = None

            if raw_exif:
                removed_count = len(raw_exif)
                removed_types.append("EXIF")

                # GPS EXIF tag
                if 34853 in raw_exif:
                    removed_types.append("GPS Coordinates")

            # ---------------------------------------------------------
            # 3. Detect XMP/IPTC
            # ---------------------------------------------------------
            lower_bytes = file_bytes.lower()

            if (
                b"http://ns.adobe.com/xap/1.0/" in lower_bytes
                or b"<x:xmpmeta" in lower_bytes
            ):
                removed_types.append("XMP Packet")

            if (
                b"photoshop 3.0" in lower_bytes
                or b"\x1c\x02" in file_bytes
            ):
                removed_types.append("IPTC Profile")

            # ---------------------------------------------------------
            # 4. Detect C2PA BEFORE re-encoding
            # ---------------------------------------------------------
            c2pa_manifest = C2PAService.inspect_c2pa_manifest(
                file_bytes
            )

            has_c2pa = c2pa_manifest.has_c2pa

            if has_c2pa:
                print("C2PA/JUMBF detected in original image")

            # ---------------------------------------------------------
            # 5. Create clean image
            # ---------------------------------------------------------
            cleaned_image = image.copy()

            output = io.BytesIO()

            # ---------------------------------------------------------
            # 6. Re-encode safely
            # ---------------------------------------------------------
            if original_format == "JPEG":

                # JPEG requires RGB or L mode
                if cleaned_image.mode not in ("RGB", "L"):
                    cleaned_image = cleaned_image.convert("RGB")

                cleaned_image.save(
                    output,
                    format="JPEG",
                    quality=95,
                    optimize=True,
                    exif=b"",
                )

            elif original_format == "PNG":

                cleaned_image.save(
                    output,
                    format="PNG",
                    optimize=True,
                )

            elif original_format == "WEBP":

                # WebP supports RGB/RGBA
                if cleaned_image.mode not in (
                    "RGB",
                    "RGBA",
                ):
                    if "A" in cleaned_image.getbands():
                        cleaned_image = cleaned_image.convert("RGBA")
                    else:
                        cleaned_image = cleaned_image.convert("RGB")

                cleaned_image.save(
                    output,
                    format="WEBP",
                    quality=95,
                )

            else:
                # Safe fallback
                if cleaned_image.mode not in ("RGB", "RGBA", "L"):
                    cleaned_image = cleaned_image.convert("RGB")

                cleaned_image.save(
                    output,
                    format=original_format,
                )

            cleaned_bytes = output.getvalue()

            print("=" * 60)
            print("CLEANED FORMAT:", original_format)
            print("OUTPUT BYTES  :", len(cleaned_bytes))
            print("=" * 60)

            # ---------------------------------------------------------
            # 7. Validate the newly generated image
            # ---------------------------------------------------------
            try:
                validation_image = Image.open(
                    io.BytesIO(cleaned_bytes)
                )

                validation_image.load()

                print("IMAGE VALIDATION: OK")
                print("VALID FORMAT:", validation_image.format)
                print("VALID SIZE:", validation_image.size)

            except Exception as exc:
                print(
                    "IMAGE VALIDATION FAILED:",
                    repr(exc),
                )

                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Image cleaning produced an invalid image.",
                ) from exc

            # ---------------------------------------------------------
            # 8. C2PA handling
            # ---------------------------------------------------------
            #
            # The image was re-encoded by Pillow above.
            # We therefore do NOT modify binary bytes manually.
            #
            if has_c2pa:
                c2pa_stripped = True
                removed_types.append(
                    "C2PA Content Credentials"
                )

                print(
                    "C2PA removed through image re-encoding"
                )

            # ---------------------------------------------------------
            # 9. Default metadata result
            # ---------------------------------------------------------
            if not removed_types:
                removed_types.append(
                    "Standard Header Metadata"
                )

            # ---------------------------------------------------------
            # 10. FINAL validation
            # ---------------------------------------------------------
            try:
                final_image = Image.open(
                    io.BytesIO(cleaned_bytes)
                )

                final_image.load()

                print("=" * 60)
                print("FINAL IMAGE VALIDATION: OK")
                print("FINAL FORMAT:", final_image.format)
                print("FINAL MODE:", final_image.mode)
                print("FINAL SIZE:", final_image.size)
                print("FINAL BYTES:", len(cleaned_bytes))
                print("=" * 60)

            except Exception as exc:
                print(
                    "FINAL IMAGE VALIDATION FAILED:",
                    repr(exc),
                )

                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=(
                        "Final cleaned image failed validation."
                    ),
                ) from exc

            return (
                cleaned_bytes,
                removed_count,
                c2pa_stripped,
                removed_types,
            )

        except HTTPException:
            raise

        except Exception as exc:
            traceback.print_exc()

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Image cleaning failed: {exc}",
            ) from exc

    @staticmethod
    def clean_image_by_id(
        image_id: str,
    ) -> ImageCleanResponse:
        """
        Load an uploaded image, clean it, save it,
        and return the cleaning result.
        """

        # -------------------------------------------------------------
        # 1. Find original
        # -------------------------------------------------------------
        original_path = ImageService._find_original_file_path(
            image_id
        )

        # -------------------------------------------------------------
        # 2. Read original
        # -------------------------------------------------------------
        try:
            with open(original_path, "rb") as file:
                file_bytes = file.read()

        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Unable to read image: {exc}",
            ) from exc

        # -------------------------------------------------------------
        # 3. SHA256 BEFORE
        # -------------------------------------------------------------
        sha256_before = ImageHasher.calculate_sha256(
            file_bytes
        )

        # -------------------------------------------------------------
        # 4. Clean
        # -------------------------------------------------------------
        (
            cleaned_bytes,
            removed_count,
            c2pa_stripped,
            removed_types,
        ) = CleaningService.clean_image(file_bytes)

        # -------------------------------------------------------------
        # 5. SHA256 AFTER
        # -------------------------------------------------------------
        sha256_after = ImageHasher.calculate_sha256(
            cleaned_bytes
        )

        # -------------------------------------------------------------
        # 6. Save cleaned image
        # -------------------------------------------------------------
        cleaned_filename, cleaned_path = (
            file_manager.save_clean(
                cleaned_bytes,
                os.path.basename(original_path),
            )
        )

        # -------------------------------------------------------------
        # 7. Verify saved file
        # -------------------------------------------------------------
        try:
            with open(cleaned_path, "rb") as file:
                saved_bytes = file.read()

            if saved_bytes != cleaned_bytes:
                raise ValueError(
                    "Saved image bytes differ from cleaned bytes."
                )

            saved_image = Image.open(
                io.BytesIO(saved_bytes)
            )

            saved_image.load()

            print("=" * 60)
            print("CLEANED FILE SAVED SUCCESSFULLY")
            print("PATH:", cleaned_path)
            print("EXISTS:", os.path.exists(cleaned_path))
            print("SIZE:", os.path.getsize(cleaned_path))
            print("FORMAT:", saved_image.format)
            print("IMAGE SIZE:", saved_image.size)
            print("VALIDATION: OK")
            print("=" * 60)

        except Exception as exc:
            print(
                "SAVED FILE VALIDATION FAILED:",
                repr(exc),
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Cleaned image could not be validated after saving.",
            ) from exc

        # -------------------------------------------------------------
        # 8. Response
        # -------------------------------------------------------------
        return ImageCleanResponse(
            image_id=image_id,
            original_filename=os.path.basename(
                original_path
            ),
            cleaned_filename=cleaned_filename,
            cleaned_file_url=(
                f"/api/v1/images/{image_id}/download"
            ),
            sha256_before=sha256_before,
            sha256_after=sha256_after,
            file_size_before_bytes=len(file_bytes),
            file_size_after_bytes=len(cleaned_bytes),
            removed_metadata_types=removed_types,
            removed_exif_count=removed_count,
            c2pa_stripped=c2pa_stripped,
            new_security_score=100,
        )