"""OCR for scanned pages and images.

Provider is chosen by OCR_PROVIDER:
  openparser  OpenParser OCR router (prototype default; model set by OPENPARSER_OCR_MODEL)
  google      Google Cloud Vision REST API with an API key
Only pages without usable embedded text are sent. Deployment will swap in a local model here.
"""

import base64
from dataclasses import dataclass

import httpx

from app.config import get_settings

VISION_URL = "https://vision.googleapis.com/v1/images:annotate"
MAX_IMAGE_BYTES = 9 * 1024 * 1024


class OcrUnavailable(RuntimeError):
    pass


@dataclass
class OcrResult:
    text: str
    confidence: float | None


def ocr_image(image_bytes: bytes) -> OcrResult:
    s = get_settings()
    if s.ocr_provider == "openparser":
        return _openparser(image_bytes)
    return _google(image_bytes)


def _openparser(image_bytes: bytes) -> OcrResult:
    s = get_settings()
    if not s.openparser_api_key:
        raise OcrUnavailable("OpenParser OCR is not configured (OPENPARSER_API_KEY)")
    from openparser import OpenParserClient
    from openparser.errors import OpenParserError

    file = {"filename": "page.png", "content": image_bytes, "mime_type": "image/png"}
    try:
        with OpenParserClient(api_key=s.openparser_api_key, timeout_seconds=120, max_retries=2) as client:
            result = client.parse.sync({"ocr_model": s.openparser_ocr_model}, file=file)
            data = dict(result)
            if "text" not in data and data.get("id"):  # long job: accepted, poll until finished
                job = dict(client.wait_for_job(data["id"], timeout_seconds=180))
                if job.get("status") != "succeeded":
                    raise RuntimeError(f"OpenParser job {job.get('status')}")
                data = dict(client.jobs.result(data["id"]))
    except OpenParserError as exc:
        raise RuntimeError(f"OpenParser error: {exc}") from exc
    scores = []
    for page in data.get("pages") or []:
        conf = page.get("confidence") if isinstance(page, dict) else None
        if isinstance(conf, dict) and isinstance(conf.get("score"), (int, float)):
            scores.append(float(conf["score"]))
    return OcrResult(text=data.get("text") or "", confidence=round(sum(scores) / len(scores), 4) if scores else None)


def _google(image_bytes: bytes) -> OcrResult:
    key = get_settings().google_vision_api_key
    if not key:
        raise OcrUnavailable("Google Vision OCR is not configured (GOOGLE_VISION_API_KEY)")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        image_bytes = _shrink(image_bytes)
    body = {"requests": [{
        "image": {"content": base64.b64encode(image_bytes).decode("ascii")},
        "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
        "imageContext": {"languageHints": ["en", "hi"]},
    }]}
    with httpx.Client(timeout=90) as client:
        r = client.post(VISION_URL, json=body, headers={"X-Goog-Api-Key": key})
    if r.status_code >= 400:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        raise RuntimeError(f"Google Vision error {r.status_code}: {msg[:300]}")
    resp = (r.json().get("responses") or [{}])[0]
    if resp.get("error"):
        raise RuntimeError(f"Google Vision error: {resp['error'].get('message', '')[:300]}")
    annotation = resp.get("fullTextAnnotation") or {}
    confidences = [p["confidence"] for p in annotation.get("pages", []) if p.get("confidence")]
    return OcrResult(text=annotation.get("text", ""),
                     confidence=round(sum(confidences) / len(confidences), 4) if confidences else None)


def _shrink(png: bytes) -> bytes:
    import pymupdf

    pix = pymupdf.Pixmap(png)
    data = png
    for quality in (85, 70, 55):
        data = pix.tobytes("jpg", jpg_quality=quality)
        if len(data) <= MAX_IMAGE_BYTES:
            break
    return data
