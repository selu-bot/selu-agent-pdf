"""The document skill as the Selu server calls it: the real servicer and
the real renderer; pictures are handed over as files, addresses are
stand-ins that never reach a network."""

import io
import json
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import capability_pb2
import server

ROOT = Path(__file__).resolve().parents[4]
SECTIONS = [
    {"heading": "Sweet", "content": "Cakes and doughnuts."},
    {"heading": "Savoury", "content": "Burgers."},
]


def picture(kind: str = "PNG", size: tuple = (320, 200), mode: str = "RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "teal" if mode == "RGB" else (0, 120, 120, 90)).save(out, kind)
    return out.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.servicer = server.CapabilityServicer()

    def hand_over(self, data: bytes, filename: str = "cake.png", mime_type: str = "image/png") -> dict:
        """What the server does with `attachments: [{artifact_id}]`: it
        uploads the file and passes the skill's own reference."""
        chunks = [capability_pb2.UploadInputArtifactChunk(filename=filename, mime_type=mime_type, data=data)]
        response = self.servicer.UploadInputArtifact(iter(chunks), None)
        self.assertEqual(response.error, "")
        return {"capability_artifact_id": response.capability_artifact_id, "filename": filename}

    def call(self, **args) -> dict:
        args.setdefault("title", "Snacks")
        args.setdefault("sections", SECTIONS)
        request = capability_pb2.InvokeRequest(tool_name="create_pdf_document", args_json=json.dumps(args).encode())
        response = self.servicer.Invoke(request, None)
        if response.error:
            return {"grpc_error": response.error}
        return json.loads(response.result_json)

    def collected(self, result: dict) -> bytes:
        chunks = self.servicer.DownloadOutputArtifact(
            capability_pb2.DownloadOutputArtifactRequest(
                capability_artifact_id=result["artifact"]["capability_artifact_id"]
            ),
            None,
        )
        return b"".join(chunk.data for chunk in chunks)


class Documents(Base):
    def test_a_document_is_a_file_the_server_collects(self):
        result = self.call(filename="snacks")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["artifact"]["filename"], "snacks.pdf")
        self.assertEqual(result["artifact"]["mime_type"], "application/pdf")
        self.assertTrue(self.collected(result).startswith(b"%PDF-"))
        self.assertEqual(result["meta"]["images_requested"], 0)
        self.assertEqual(result["meta"]["images_left_out"], 0)

    def test_pictures_of_the_conversation_go_into_the_document(self):
        files = [
            self.hand_over(picture()),
            self.hand_over(picture("PNG", mode="RGBA"), "glass.png"),
            self.hand_over(picture("JPEG"), "photo.jpg", "application/octet-stream"),
        ]
        result = self.call(attachments=files, require_images=True, strict_mode=True)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result["meta"]["images_requested"], 3)
        self.assertEqual(result["meta"]["images_added"], 3)
        self.assertEqual(result["meta"]["image_errors"], [])
        with_pictures = len(self.collected(result))
        without = len(self.collected(self.call()))
        self.assertGreater(with_pictures, without)
        # Used once: nothing of a handed-over file is kept.
        self.assertEqual(self.servicer._uploads, {})

    def test_what_is_not_a_picture_is_named_and_left_out(self):
        files = [
            self.hand_over(b"<svg xmlns='http://www.w3.org/2000/svg' onload='x()'/>", "drawing.png"),
            self.hand_over(b"%PDF-1.7 not a picture", "list.pdf", "application/pdf"),
            self.hand_over(picture()),
            {"capability_artifact_id": "in-gone", "filename": "gone.jpg"},
        ]
        result = self.call(attachments=files)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["meta"]["images_added"], 1)
        errors = " | ".join(result["meta"]["image_errors"])
        self.assertEqual(errors.count("not a picture"), 2, errors)
        self.assertIn("drawing.png", errors)
        self.assertIn("no longer available", errors)

    def test_pictures_left_out_are_said_with_the_reason(self):
        # What happened on 25 December 2026: nine were asked for, six made
        # it, and the result gave no reason.
        asked = [f"https://pictures.example/{n}.jpg" for n in range(9)]
        with mock.patch.object(server, "_fetch_image", return_value=server._normalize_image(picture())) as fetch:
            result = self.call(cover_image_url="https://pictures.example/cover.jpg", image_urls=asked)
        self.assertTrue(result["ok"], result)
        meta = result["meta"]
        self.assertEqual(meta["images_requested"], 10)
        self.assertEqual(meta["images_added"], server.MAX_IMAGES)
        self.assertEqual(meta["images_left_out"], 2)
        self.assertIn("2 picture(s) were left out", meta["image_errors"][-1])
        self.assertIn(f"at most {server.MAX_IMAGES}", meta["image_errors"][-1])
        self.assertEqual(fetch.call_count, server.MAX_IMAGES)

    def test_an_address_that_fails_is_named_with_its_reason(self):
        def fetch(url):
            if "broken" in url:
                raise ValueError("URL does not return an image")
            return server._normalize_image(picture())

        with mock.patch.object(server, "_fetch_image", side_effect=fetch):
            result = self.call(
                cover_image_url="https://pictures.example/broken-cover.jpg",
                image_urls=["https://pictures.example/a.jpg", "https://pictures.example/broken.jpg"],
            )
        meta = result["meta"]
        self.assertEqual(meta["images_added"], 1)
        errors = " | ".join(meta["image_errors"])
        self.assertIn("broken.jpg", errors)
        self.assertIn("cover picture", errors)

    def test_addresses_inside_the_network_are_never_fetched(self):
        for url in ("http://localhost/x.jpg", "http://127.0.0.1/x.jpg", "http://192.168.1.42/x.jpg", "file:///etc/passwd"):
            with self.assertRaises(ValueError, msg=url):
                server._validate_image_url(url)

    def test_a_selu_too_old_to_hand_files_over_is_told_so(self):
        # An older server passes the conversation's id on untouched.
        result = self.call(attachments=[{"artifact_id": "2d4ddaf2-25c9"}])
        self.assertIn("too old", result["grpc_error"])
        self.assertIn("update Selu", result["grpc_error"])

    def test_a_file_that_is_too_large_is_refused(self):
        chunks = [
            capability_pb2.UploadInputArtifactChunk(filename="big.png", data=b"x" * (4 * 1024 * 1024))
            for _ in range(4)
        ]
        response = self.servicer.UploadInputArtifact(iter(chunks), None)
        self.assertIn("larger than", response.error)
        self.assertEqual(self.servicer._uploads, {})


class Texts(unittest.TestCase):
    """The manifest and the prompts say what the code does."""

    def test_the_tool_does_not_end_the_turn_with_its_data(self):
        manifest = (ROOT / "capabilities" / "pdf" / "manifest.yaml").read_text()
        self.assertNotRegex(manifest, r"(?m)^\s*terminal_on_success:\s*true")
        self.assertRegex(manifest, r"(?m)^        attachments:$")
        self.assertIn("never with the result itself", " ".join(manifest.split()))

    def test_no_prompt_names_the_skills_own_reference(self):
        for name in ("agent.md", "agent.de.md", "capabilities/pdf/prompt.md", "capabilities/pdf/prompt.de.md"):
            text = (ROOT / name).read_text()
            self.assertNotIn("capability_artifact_id", text, name)
            self.assertIn("attachments", text, name)
            self.assertNotRegex(text, r"(?i)message that includes the|mit der `artifact_id` zurueckgeben", name)


if __name__ == "__main__":
    unittest.main()
