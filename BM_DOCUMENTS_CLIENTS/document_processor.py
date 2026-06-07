# -*- coding: utf-8 -*-
"""OCR, detection, separation et export des documents clients."""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
import warnings
from pathlib import Path

from pdf2image import convert_from_path, pdfinfo_from_path
import pytesseract
from PIL import Image, ImageOps, ImageFilter
from pypdf import PdfReader, PdfWriter

from document_classifier import classify_text, continuation_score

Image.MAX_IMAGE_PIXELS = None
warnings.simplefilter('ignore', Image.DecompressionBombWarning)

POPPLER_PATH = r"C:\poppler-24.08.0\Library\bin"
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
DPI = 220

if os.path.exists(TESSERACT_CMD):
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


def strip_accents(s: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn')


def safe_name(s: str) -> str:
    s = strip_accents(s or "").strip()
    s = re.sub(r"\(\s*copy\s*\)", " ", s, flags=re.IGNORECASE)
    s = re.sub(r'[\\/:*?\"<>|]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or "SANS_NOM"


def client_name_for_path(s: str) -> str:
    return safe_name(s).upper()


def unique_path(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return str(p)
    parent, stem, suffix = p.parent, p.stem, p.suffix
    i = 2
    while True:
        c = parent / f"{stem}_{i}{suffix}"
        if not c.exists():
            return str(c)
        i += 1


def preprocess_for_ocr(img: Image.Image) -> Image.Image:
    g = ImageOps.grayscale(img)
    g = ImageOps.autocontrast(g, cutoff=1)
    g = g.filter(ImageFilter.MedianFilter(size=3))
    g = g.filter(ImageFilter.UnsharpMask(radius=2, percent=180, threshold=2))
    return g


def ocr_text(img: Image.Image) -> str:
    pre = preprocess_for_ocr(img)
    cfg = "--oem 3 --psm 6"
    try:
        return pytesseract.image_to_string(pre, lang="fra+eng", config=cfg) or ""
    except Exception:
        return pytesseract.image_to_string(pre, config=cfg) or ""


def render_pages(input_path: str) -> list[Image.Image]:
    ext = Path(input_path).suffix.lower()
    if ext == ".pdf":
        kwargs = {"dpi": DPI}
        if os.path.isdir(POPPLER_PATH):
            kwargs["poppler_path"] = POPPLER_PATH
        _ = pdfinfo_from_path(input_path, poppler_path=kwargs.get("poppler_path"))
        return convert_from_path(input_path, **kwargs)
    if ext in [".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"]:
        return [Image.open(input_path)]
    raise RuntimeError(f"Format non pris en charge: {ext}")


def save_images_as_pdf(images: list[Image.Image], dest: str):
    rgb = [im.convert("RGB") for im in images]
    if not rgb:
        return
    rgb[0].save(dest, save_all=True, append_images=rgb[1:], quality=88)


def save_pdf_pages(original_pdf: str, page_numbers: list[int], dest: str):
    reader = PdfReader(original_pdf)
    writer = PdfWriter()
    for n in page_numbers:
        writer.add_page(reader.pages[n - 1])
    with open(dest, "wb") as f:
        writer.write(f)


def make_output_filename(code: str, base_filename: str, client_name: str, verify: bool, original_name: str, start_page: int, end_page: int) -> str:
    client = safe_name(client_name).upper().replace(" ", "_")
    if verify:
        base = safe_name(Path(original_name).stem).replace(" ", "_")
        return f"A_VERIFIER_{base}_pages_{start_page}-{end_page}.pdf"
    return f"{base_filename}_{client}.pdf"


def copy_original_to_recu(local_file: str, client_dir: str, original_name: str) -> str:
    recu_dir = os.path.join(client_dir, "00_RECU")
    os.makedirs(recu_dir, exist_ok=True)
    ext = Path(original_name).suffix or Path(local_file).suffix or ".pdf"
    dest = unique_path(os.path.join(recu_dir, safe_name(Path(original_name).stem) + ext))
    shutil.copy2(local_file, dest)
    return dest


def process_document(local_file: str, client_dir: str, client_name: str, original_name: str = "") -> list[dict]:
    os.makedirs(client_dir, exist_ok=True)
    verify_dir = os.path.join(client_dir, "A_VERIFIER")
    os.makedirs(verify_dir, exist_ok=True)

    pages = render_pages(local_file)
    if not pages:
        raise RuntimeError("Aucune page extraite")

    classified = []
    for idx, img in enumerate(pages, start=1):
        text = ocr_text(img)
        cls = classify_text(text)
        classified.append({"page": idx, "image": img, "text": text, "cls": cls})

    # Rattache certaines pages faibles au document precedent si elles ressemblent a une suite.
    # Cas important ARCKELIA / gros devis : les CGV et annexes font partie du devis complet.
    # Donc un PDF qui commence par DEVIS garde aussi les pages CGV / articles / pages faibles qui suivent,
    # sauf si une vraie nouvelle piece est reconnue fortement (Mandat, Cadre, Avis, etc.).
    starts_with_devis = classified and classified[0]["cls"].code == "DEVIS"
    for i, p in enumerate(classified):
        if i == 0:
            continue
        prev_code = classified[i - 1]["cls"].code
        if p["cls"].code == "A_VERIFIER" or p["cls"].confidence != "strong":
            if prev_code != "A_VERIFIER" and continuation_score(p["text"], prev_code) >= 2:
                p["cls"] = classified[i - 1]["cls"]
            elif starts_with_devis and prev_code == "DEVIS" and p["cls"].code == "A_VERIFIER":
                # Page annexe/peu lisible a la fin d'un devis long : on la garde dans le Devis.
                p["cls"] = classified[i - 1]["cls"]

    groups = []
    current = None
    for p in classified:
        code = p["cls"].code
        if current is None or current["code"] != code:
            current = {"code": code, "cls": p["cls"], "pages": []}
            groups.append(current)
        current["pages"].append(p)

    is_pdf = Path(local_file).suffix.lower() == ".pdf"
    results = []
    for g in groups:
        cls = g["cls"]
        page_nums = [p["page"] for p in g["pages"]]
        verify = cls.code == "A_VERIFIER" or cls.confidence == "weak"
        filename = make_output_filename(
            code=cls.code,
            base_filename=cls.base_filename,
            client_name=client_name,
            verify=verify,
            original_name=original_name or Path(local_file).name,
            start_page=page_nums[0],
            end_page=page_nums[-1],
        )
        dest_dir = verify_dir if verify else client_dir
        dest = unique_path(os.path.join(dest_dir, filename))
        if is_pdf:
            save_pdf_pages(local_file, page_nums, dest)
        else:
            save_images_as_pdf([p["image"] for p in g["pages"]], dest)

        results.append({
            "code": cls.code,
            "label": cls.label,
            "confidence": cls.confidence,
            "score": cls.score,
            "pages": page_nums,
            "output": dest,
            "filename": os.path.basename(dest),
        })
    return results
