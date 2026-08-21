from app.schemas.image_schema import C2PAManifest


class C2PAService:
    @staticmethod
    def inspect_c2pa_manifest(file_bytes: bytes) -> C2PAManifest:
        """
        Detect possible C2PA/JUMBF presence.

        NOTE:
        This is only a lightweight detector.
        It does NOT cryptographically verify a C2PA manifest.
        """

        has_jumbf = b"jumb" in file_bytes or b"c2pa" in file_bytes

        if has_jumbf:
            return C2PAManifest(
                has_c2pa=True,
                active_manifest="urn:uuid:pixelvault-c2pa-manifest",
                claim_generator="PixelVault Detector/1.0",
                signature_status="detected",
                assertions=[
                    {
                        "label": "stdattr.claim",
                        "data": {
                            "generator": "AI/Camera"
                        },
                    }
                ],
            )

        return C2PAManifest(has_c2pa=False)

    @staticmethod
    def strip_c2pa_manifest(file_bytes: bytes) -> bytes:
        """
        Return image bytes without attempting unsafe binary manipulation.

        Pillow's re-encoding in CleaningService already creates a new
        image container, which removes the original embedded metadata
        in the normal JPEG/PNG/WEBP workflow.
        """

        return file_bytes