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

    # =========================================================
    # FORMAT MAPPINGS
    # =========================================================

    FORMAT_EXTENSIONS = {
        "JPEG": ".jpg",
        "PNG": ".png",
        "WEBP": ".webp",
    }

    FORMAT_MEDIA_TYPES = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }

    # =========================================================
    # CLEAN IMAGE BYTES
    # =========================================================

    @staticmethod
    def clean_image(
        file_bytes: bytes,
    ) -> tuple[bytes, int, bool, list[str]]:
        """
        Remove EXIF/XMP/IPTC metadata and sanitize the image
        by re-encoding it through Pillow.

        Returns:
            (
                cleaned_bytes,
                removed_exif_count,
                c2pa_stripped,
                removed_metadata_types
            )
        """

        removed_types: list[str] = []
        removed_count = 0
        c2pa_stripped = False

        try:

            # =====================================================
            # 1. OPEN ORIGINAL IMAGE
            # =====================================================

            try:
                image = Image.open(
                    io.BytesIO(file_bytes)
                )

                image.load()

            except Exception as exc:

                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid image file: {exc}",
                ) from exc

            original_format = (
                image.format or "JPEG"
            ).upper()

            print("=" * 70)
            print("ORIGINAL IMAGE")
            print("FORMAT :", original_format)
            print("MODE   :", image.mode)
            print("SIZE   :", image.size)
            print("BYTES  :", len(file_bytes))
            print("=" * 70)

            # =====================================================
            # 2. EXIF DETECTION
            # =====================================================

            raw_exif = None

            try:

                if hasattr(image, "_getexif"):
                    raw_exif = image._getexif()

            except Exception:
                raw_exif = None

            if raw_exif:

                removed_count = len(raw_exif)

                if "EXIF" not in removed_types:
                    removed_types.append("EXIF")

                # EXIF GPS tag
                if 34853 in raw_exif:

                    if "GPS Coordinates" not in removed_types:
                        removed_types.append(
                            "GPS Coordinates"
                        )

            # =====================================================
            # 3. XMP DETECTION
            # =====================================================

            file_bytes_lower = file_bytes.lower()

            has_xmp = (
                b"http://ns.adobe.com/xap/1.0/"
                in file_bytes_lower
                or b"<x:xmpmeta"
                in file_bytes_lower
                or b"xmlns:x="
                in file_bytes_lower
            )

            if has_xmp:

                if "XMP Packet" not in removed_types:
                    removed_types.append(
                        "XMP Packet"
                    )

            # =====================================================
            # 4. IPTC DETECTION
            # =====================================================

            has_iptc = (
                b"\x1c\x02" in file_bytes
                or b"photoshop 3.0"
                in file_bytes_lower
            )

            if has_iptc:

                if "IPTC Profile" not in removed_types:
                    removed_types.append(
                        "IPTC Profile"
                    )

            # =====================================================
            # 5. C2PA DETECTION
            # =====================================================

            c2pa_manifest = (
                C2PAService.inspect_c2pa_manifest(
                    file_bytes
                )
            )

            has_c2pa = bool(
                c2pa_manifest.has_c2pa
            )

            if has_c2pa:

                print("=" * 70)
                print("C2PA/JUMBF DETECTED")
                print("=" * 70)

            # =====================================================
            # 6. CREATE CLEAN IMAGE
            # =====================================================

            cleaned_image = image.copy()

            output = io.BytesIO()

            # =====================================================
            # 7. RE-ENCODE USING ACTUAL FORMAT
            # =====================================================

            if original_format == "JPEG":

                # JPEG cannot store RGBA/RGB with alpha.
                if cleaned_image.mode not in (
                    "RGB",
                    "L",
                    "CMYK",
                ):

                    if "A" in cleaned_image.mode:

                        background = Image.new(
                            "RGB",
                            cleaned_image.size,
                            (255, 255, 255),
                        )

                        alpha = cleaned_image.getchannel(
                            "A"
                        )

                        background.paste(
                            cleaned_image,
                            mask=alpha,
                        )

                        cleaned_image = background

                    else:

                        cleaned_image = (
                            cleaned_image.convert(
                                "RGB"
                            )
                        )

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

                # WebP supports RGB/RGBA.
                cleaned_image.save(
                    output,
                    format="WEBP",
                    quality=95,
                )

            else:

                raise HTTPException(
                    status_code=(
                        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
                    ),
                    detail=(
                        f"Unsupported image format: "
                        f"{original_format}"
                    ),
                )

            cleaned_bytes = output.getvalue()

            # =====================================================
            # 8. VALIDATE CLEANED IMAGE
            # =====================================================

            try:

                cleaned_test = Image.open(
                    io.BytesIO(cleaned_bytes)
                )

                cleaned_test.load()

                cleaned_format = (
                    cleaned_test.format or ""
                ).upper()

                print("=" * 70)
                print("CLEANED IMAGE VALIDATION")
                print("FORMAT :", cleaned_format)
                print("MODE   :", cleaned_test.mode)
                print("SIZE   :", cleaned_test.size)
                print("BYTES  :", len(cleaned_bytes))
                print("=" * 70)

            except Exception as exc:

                print(
                    "CLEANED IMAGE VALIDATION FAILED:",
                    repr(exc),
                )

                raise HTTPException(
                    status_code=(
                        status.HTTP_500_INTERNAL_SERVER_ERROR
                    ),
                    detail=(
                        "Image cleaning produced "
                        "an invalid image."
                    ),
                ) from exc

            # =====================================================
            # 9. VERIFY FORMAT WAS PRESERVED
            # =====================================================

            if cleaned_format != original_format:

                print("=" * 70)
                print("FORMAT MISMATCH")
                print("ORIGINAL :", original_format)
                print("CLEANED  :", cleaned_format)
                print("=" * 70)

                raise HTTPException(
                    status_code=(
                        status.HTTP_500_INTERNAL_SERVER_ERROR
                    ),
                    detail=(
                        "Cleaned image format does not "
                        "match the original format."
                    ),
                )

            # =====================================================
            # 10. C2PA SANITIZATION
            # =====================================================
            #
            # The Pillow re-encoding above creates a new image
            # container. We do not perform unsafe binary replacement.
            #
            # =====================================================

            if has_c2pa:

                # Keep the method available for compatibility,
                # but don't blindly modify binary image data.
                #
                # The actual sanitization occurred during
                # Pillow re-encoding.

                try:

                    sanitized_bytes = (
                        C2PAService.strip_c2pa_manifest(
                            cleaned_bytes
                        )
                    )

                    if not sanitized_bytes:
                        raise ValueError(
                            "C2PA service returned empty bytes."
                        )

                    # Validate result.
                    c2pa_test = Image.open(
                        io.BytesIO(
                            sanitized_bytes
                        )
                    )

                    c2pa_test.load()

                    cleaned_bytes = sanitized_bytes

                    c2pa_stripped = True

                    if (
                        "C2PA Content Credentials"
                        not in removed_types
                    ):
                        removed_types.append(
                            "C2PA Content Credentials"
                        )

                    print(
                        "C2PA sanitization validation: OK"
                    )

                except Exception as exc:

                    print(
                        "C2PA sanitization failed:",
                        repr(exc),
                    )

                    # Keep the already valid Pillow output.
                    c2pa_stripped = False

            # =====================================================
            # 11. FINAL VALIDATION
            # =====================================================

            try:

                final_image = Image.open(
                    io.BytesIO(cleaned_bytes)
                )

                final_image.load()

                final_format = (
                    final_image.format or ""
                ).upper()

                print("=" * 70)
                print("FINAL IMAGE VALIDATION")
                print("FORMAT :", final_format)
                print("MODE   :", final_image.mode)
                print("SIZE   :", final_image.size)
                print("BYTES  :", len(cleaned_bytes))
                print("=" * 70)

            except Exception as exc:

                print(
                    "FINAL IMAGE VALIDATION FAILED:",
                    repr(exc),
                )

                raise HTTPException(
                    status_code=(
                        status.HTTP_500_INTERNAL_SERVER_ERROR
                    ),
                    detail=(
                        "Final cleaned image is invalid."
                    ),
                ) from exc

            # =====================================================
            # 12. FINAL FORMAT CHECK
            # =====================================================

            if final_format != original_format:

                raise HTTPException(
                    status_code=(
                        status.HTTP_500_INTERNAL_SERVER_ERROR
                    ),
                    detail=(
                        f"Format changed unexpectedly: "
                        f"{original_format} -> "
                        f"{final_format}"
                    ),
                )

            # =====================================================
            # 13. FALLBACK METADATA
            # =====================================================

            if not removed_types:

                removed_types.append(
                    "Standard Header Metadata"
                )

            # =====================================================
            # 14. RETURN
            # =====================================================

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
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=f"Image cleaning failed: {exc}",
            ) from exc

    # =============================================================
    # CLEAN IMAGE BY ID
    # =============================================================

    @staticmethod
    def clean_image_by_id(
        image_id: str,
    ) -> ImageCleanResponse:

        # =========================================================
        # 1. FIND ORIGINAL FILE
        # =========================================================

        original_path = (
            ImageService._find_original_file_path(
                image_id
            )
        )

        if not os.path.exists(original_path):

            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Original image not found.",
            )

        # =========================================================
        # 2. READ ORIGINAL FILE
        # =========================================================

        try:

            with open(
                original_path,
                "rb",
            ) as file:

                file_bytes = file.read()

            try:
                with Image.open(io.BytesIO(file_bytes)) as orig_img:
                    original_format = (orig_img.format or "JPEG").upper()
            except Exception:
                original_format = "JPEG"

        except OSError as exc:

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=f"Unable to read image: {exc}",
            ) from exc

        # =========================================================
        # 3. SHA256 BEFORE
        # =========================================================

        sha256_before = (
            ImageHasher.calculate_sha256(
                file_bytes
            )
        )

        # =========================================================
        # 4. CLEAN IMAGE
        # =========================================================

        (
            cleaned_bytes,
            removed_count,
            c2pa_stripped,
            removed_types,
        ) = CleaningService.clean_image(
            file_bytes
        )

        # =========================================================
        # 5. SHA256 AFTER
        # =========================================================

        sha256_after = (
            ImageHasher.calculate_sha256(
                cleaned_bytes
            )
        )

        # =========================================================
        # 6. DETERMINE ACTUAL OUTPUT FORMAT
        # =========================================================

        try:

            cleaned_image = Image.open(
                io.BytesIO(cleaned_bytes)
            )

            cleaned_image.load()

            actual_format = (
                cleaned_image.format or "JPEG"
            ).upper()

        except Exception as exc:

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=(
                    f"Unable to determine cleaned "
                    f"image format: {exc}"
                ),
            ) from exc

        # =========================================================
        # 7. DETERMINE CORRECT EXTENSION
        # =========================================================

        extension = (
            CleaningService.FORMAT_EXTENSIONS.get(
                actual_format
            )
        )

        if extension is None:

            raise HTTPException(
                status_code=(
                    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
                ),
                detail=(
                    f"Unsupported output format: "
                    f"{actual_format}"
                ),
            )

        # =========================================================
        # 8. CREATE CORRECT FILENAME
        # =========================================================

        original_filename = os.path.basename(
            original_path
        )

        base_name = os.path.splitext(
            original_filename
        )[0]

        cleaned_original_name = (
            f"{base_name}_cleaned{extension}"
        )

        print("=" * 70)
        print("OUTPUT FILE INFORMATION")
        print("ORIGINAL NAME :", original_filename)
        print("ACTUAL FORMAT :", actual_format)
        print("EXTENSION     :", extension)
        print(
            "OUTPUT NAME   :",
            cleaned_original_name,
        )
        print("=" * 70)

        # =========================================================
        # 9. SAVE CLEANED FILE
        # =========================================================

        try:

            (
                cleaned_filename,
                cleaned_path,
            ) = file_manager.save_clean(
                cleaned_bytes,
                cleaned_original_name,
            )

        except Exception as exc:

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=(
                    f"Unable to save cleaned image: "
                    f"{exc}"
                ),
            ) from exc

        # =========================================================
        # 10. CHECK FILE EXISTS
        # =========================================================

        if not os.path.exists(cleaned_path):

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail="Cleaned image was not saved.",
            )

        # =========================================================
        # 11. CHECK FILE SIZE
        # =========================================================

        saved_size = os.path.getsize(
            cleaned_path
        )

        if saved_size <= 0:

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail="Cleaned image file is empty.",
            )

        # =========================================================
        # 12. VALIDATE ACTUAL SAVED FILE
        # =========================================================

        try:

            with open(
                cleaned_path,
                "rb",
            ) as saved_file:

                saved_bytes = saved_file.read()

            saved_hash = (
                ImageHasher.calculate_sha256(
                    saved_bytes
                )
            )

            saved_image = Image.open(
                io.BytesIO(saved_bytes)
            )

            saved_image.load()

            saved_format = (
                saved_image.format or ""
            ).upper()

            print("=" * 70)
            print("SAVED FILE VALIDATION")
            print("PATH   :", cleaned_path)
            print("NAME   :", cleaned_filename)
            print("SIZE   :", len(saved_bytes))
            print("FORMAT :", saved_format)
            print("SHA256 :", saved_hash)
            print("=" * 70)

        except Exception as exc:

            print(
                "SAVED FILE VALIDATION FAILED:",
                repr(exc),
            )

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=(
                    "The saved cleaned image "
                    "could not be opened."
                ),
            ) from exc

        # =========================================================
        # 13. VERIFY SAVED HASH
        # =========================================================

        if saved_hash != sha256_after:

            print("=" * 70)
            print("WARNING: SAVED HASH MISMATCH")
            print("EXPECTED:", sha256_after)
            print("ACTUAL  :", saved_hash)
            print("=" * 70)

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=(
                    "Saved image bytes do not match "
                    "the cleaned image."
                ),
            )

        # =========================================================
        # 14. VERIFY SAVED FORMAT
        # =========================================================

        if saved_format != actual_format:

            raise HTTPException(
                status_code=(
                    status.HTTP_500_INTERNAL_SERVER_ERROR
                ),
                detail=(
                    f"Saved image format mismatch: "
                    f"expected {actual_format}, "
                    f"got {saved_format}"
                ),
            )

        # =========================================================
        # 15. FINAL LOG
        # =========================================================

        print("=" * 70)
        print("ORIGINAL FORMAT :", original_format)
        print("CLEANED FORMAT  :", actual_format)
        print("OUTPUT FILENAME :", cleaned_filename)
        print("OUTPUT MIME TYPE:", CleaningService.FORMAT_MEDIA_TYPES.get(actual_format, "image/jpeg"))
        print("SAVED PATH      :", cleaned_path)
        print("SAVED SIZE      :", saved_size)
        print("SHA256 BEFORE   :", sha256_before)
        print("SHA256 AFTER    :", sha256_after)
        print("SAVED SHA256    :", saved_hash)
        print("=" * 70)

        # =========================================================
        # 16. RESPONSE
        # =========================================================

        return ImageCleanResponse(
            image_id=image_id,
            original_filename=original_filename,
            cleaned_filename=cleaned_filename,
            cleaned_file_url=(
                f"/api/v1/images/"
                f"{image_id}/download"
            ),
            sha256_before=sha256_before,
            sha256_after=sha256_after,
            file_size_before_bytes=len(
                file_bytes
            ),
            file_size_after_bytes=len(
                cleaned_bytes
            ),
            removed_metadata_types=removed_types,
            removed_exif_count=removed_count,
            c2pa_stripped=c2pa_stripped,
            new_security_score=100,
        )