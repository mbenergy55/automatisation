# -*- coding: utf-8 -*-
"""Moteur Monday -> Drive pour documents clients, multi-tableaux."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

import requests

from document_processor import client_name_for_path, copy_original_to_recu, process_document, safe_name

MONDAY_API_URL = "https://api.monday.com/v2"
API_VERSION = "2025-04"

BOARD_CONFIGS = [
    {"id": 5097410554, "name": "Dossier test"},
    {"id": 5082280907, "name": "ARCKELIA"},
    {"id": 5091848583, "name": "BYG Renovation"},
    {"id": 5096853784, "name": "Pack Ecologie"},
]

TARGET_GROUP_TITLE = "NOUVEAU DOSSIER"
FILE_COLUMN_TITLE = "Fichier"

# Colonnes fichier de sortie Monday (optionnelles). Le programme upload seulement ces 5 types.
UPLOAD_COLUMN_TITLES = {
    "DEVIS": "Fichier Devis",
    "MANDAT_MPR": "Fichier Mandat MPR",
    "CADRE_CONTRIBUTION": "Fichier Cadre contribution",
    "ATTESTATION_REPRESENTANT_UNIQUE": "Fichier Attestation représentant unique",
    "AVIS_IMPOT": "Fichier Avis impot",
}
UPLOAD_CODES = set(UPLOAD_COLUMN_TITLES.keys())

PRENOM_TITLE_CANDIDATES = ["@PRENOM", "👶 PRENOM", "PRENOM", "Prénom", "Prenom", "prenom"]


def monday(api_key: str, query: str, variables: dict | None = None) -> dict:
    r = requests.post(
        MONDAY_API_URL,
        headers={
            "Authorization": api_key,
            "Content-Type": "application/json",
            "API-Version": API_VERSION,
        },
        json={"query": query, "variables": variables or {}},
        timeout=45,
    )
    r.raise_for_status()
    data = r.json()
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data["data"]


def monday_file_upload(api_key: str, item_id: str, column_id: str, file_path: str) -> dict:
    """Upload un fichier local dans une colonne fichier Monday."""
    mutation = """
    mutation ($file: File!) {
      add_file_to_column(item_id: ITEM_ID_PLACEHOLDER, column_id: "COLUMN_ID_PLACEHOLDER", file: $file) { id }
    }
    """.replace("ITEM_ID_PLACEHOLDER", str(item_id)).replace("COLUMN_ID_PLACEHOLDER", column_id)

    with open(file_path, "rb") as f:
        files = {
            "query": (None, mutation),
            "variables[file]": (os.path.basename(file_path), f, "application/pdf"),
        }
        r = requests.post(
            "https://api.monday.com/v2/file",
            headers={"Authorization": api_key, "API-Version": API_VERSION},
            files=files,
            timeout=180,
        )
    r.raise_for_status()
    data = r.json()
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data.get("data") or {}


def optional_column_id(columns, title: str, type_filter: str | None = None) -> tuple[str | None, str | None]:
    try:
        return find_column_id(columns, title, type_filter=type_filter)
    except Exception:
        return None, None


def with_retry(fn, tries=6, base_sleep=1.0, factor=1.4, stop_event: threading.Event | None = None):
    sleep = base_sleep
    last = None
    for _ in range(tries):
        if stop_event and stop_event.is_set():
            raise RuntimeError("Arret demande")
        try:
            return fn()
        except Exception as e:
            last = e
            waited = 0.0
            while waited < sleep:
                if stop_event and stop_event.is_set():
                    raise RuntimeError("Arret demande")
                time.sleep(0.2)
                waited += 0.2
            sleep *= factor
    raise last


def _norm_title(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def get_board_structure(api_key: str, board_id: int):
    q = """
    query ($board_ids: [ID!]!) {
      boards(ids: $board_ids) {
        groups { id title }
        columns { id title type }
      }
    }
    """
    data = monday(api_key, q, {"board_ids": [str(board_id)]})
    if not data.get("boards"):
        raise RuntimeError(f"Board introuvable: {board_id}")
    b = data["boards"][0]
    return b["groups"], b["columns"]


def find_group_id(groups, title: str) -> str:
    for g in groups:
        if (g.get("title") or "").strip() == title.strip():
            return g["id"]
    for g in groups:
        if (g.get("title") or "").strip().lower() == title.strip().lower():
            return g["id"]
    raise RuntimeError(f'Groupe "{title}" introuvable')


def find_column_id(columns, title: str, type_filter: str | None = None) -> tuple[str, str]:
    candidates = [c for c in columns if not type_filter or c.get("type") == type_filter]
    for c in candidates:
        if (c.get("title") or "").strip() == title.strip():
            return c["id"], c["title"]
    for c in candidates:
        if (c.get("title") or "").strip().lower() == title.strip().lower():
            return c["id"], c["title"]
    names = ", ".join([f'{c.get("title")} (id={c.get("id")}, type={c.get("type")})' for c in candidates])
    raise RuntimeError(f'Colonne "{title}" introuvable. Colonnes dispo: {names}')


def find_prenom_column_id(columns) -> tuple[str, str]:
    for cand in PRENOM_TITLE_CANDIDATES:
        try:
            return find_column_id(columns, cand)
        except Exception:
            pass
    for c in columns:
        title = c.get("title") or ""
        if "PRENOM" in _norm_title(title):
            return c["id"], title
    names = ", ".join([c.get("title") or "" for c in columns])
    raise RuntimeError(f"Colonne PRENOM introuvable. Colonnes: {names}")


def list_items_in_group(api_key: str, board_id: int, group_id: str, limit=100):
    q = """
    query ($board_ids: [ID!]!, $group_id: String!, $limit: Int!) {
      boards(ids: $board_ids) {
        groups(ids: [$group_id]) {
          items_page(limit: $limit) { items { id name } }
        }
      }
    }
    """
    data = monday(api_key, q, {"board_ids": [str(board_id)], "group_id": group_id, "limit": limit})
    groups = data["boards"][0]["groups"]
    return groups[0]["items_page"]["items"] if groups else []


def get_item_columns(api_key: str, item_id: str, column_ids: list[str]):
    q = """
    query ($item_ids: [ID!]!, $cols: [String!]) {
      items(ids: $item_ids) {
        id name
        column_values(ids: $cols) { id value text }
      }
    }
    """
    data = monday(api_key, q, {"item_ids": [str(item_id)], "cols": column_ids})
    item = data["items"][0]
    cols = {c["id"]: c for c in item["column_values"]}
    return item["name"], cols


def extract_assets_from_file_column(file_value_json: str) -> list[dict]:
    if not file_value_json:
        return []
    try:
        v = json.loads(file_value_json)
    except Exception:
        return []
    assets = []
    for f in v.get("files") or []:
        aid = f.get("assetId") or f.get("id")
        if aid:
            assets.append({"id": str(aid), "name": f.get("name") or None, "source": "colonne:Fichier", "public_url": None})
    return assets


def get_update_assets(api_key: str, item_id: str) -> list[dict]:
    q = """
    query ($item_ids: [ID!]!) {
      items(ids: $item_ids) {
        updates(limit: 50) {
          id
          assets { id name public_url url }
        }
      }
    }
    """
    try:
        data = monday(api_key, q, {"item_ids": [str(item_id)]})
    except Exception:
        return []
    assets = []
    for upd in data["items"][0].get("updates") or []:
        for a in upd.get("assets") or []:
            if a.get("id"):
                assets.append({
                    "id": str(a["id"]),
                    "name": a.get("name") or None,
                    "source": "mise_a_jour",
                    "public_url": a.get("public_url") or a.get("url"),
                })
    return assets


def get_asset_public_url(api_key: str, asset_id: str) -> tuple[str, str]:
    q = """
    query ($asset_ids: [ID!]!) {
      assets(ids: $asset_ids) { id public_url url name }
    }
    """
    data = monday(api_key, q, {"asset_ids": [str(asset_id)]})
    assets = data.get("assets") or []
    if not assets:
        raise RuntimeError(f"Asset introuvable: {asset_id}")
    a = assets[0]
    url = a.get("public_url") or a.get("url")
    if not url:
        raise RuntimeError(f"Aucun lien disponible pour asset: {asset_id}")
    return url, (a.get("name") or f"asset_{asset_id}.pdf")


def download(url: str, dest: str):
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if chunk:
                    f.write(chunk)


def load_processed(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            pass
    return {}


def save_processed(path: str, processed: dict):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(processed, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def journal(client_dir: str, msg: str):
    os.makedirs(client_dir, exist_ok=True)
    path = os.path.join(client_dir, "_journal_traitement.txt")
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def build_client_name(item_name: str, prenom: str) -> str:
    # item_name = Nom, prenom = colonne PRENOM. On enlève (copy) et on met proprement en majuscules.
    return client_name_for_path(f"{item_name or ''} {prenom or ''}".strip())


def prepare_boards(api_key: str, board_ids: list[int]):
    prepared = []
    for bid in board_ids:
        groups, columns = get_board_structure(api_key, bid)
        group_id = find_group_id(groups, TARGET_GROUP_TITLE)
        file_col_id, file_col_title = find_column_id(columns, FILE_COLUMN_TITLE, type_filter="file")
        prenom_col_id, prenom_col_title = find_prenom_column_id(columns)
        cfg_name = next((b["name"] for b in BOARD_CONFIGS if b["id"] == bid), str(bid))
        upload_columns = {}
        upload_info = []
        for code, title in UPLOAD_COLUMN_TITLES.items():
            col_id, col_title = optional_column_id(columns, title, type_filter="file")
            if col_id:
                upload_columns[code] = {"id": col_id, "title": col_title or title}
                upload_info.append(f"{title}->{col_id}")
            else:
                upload_info.append(f"{title}->ABSENTE")
        prepared.append({
            "id": bid,
            "name": cfg_name,
            "group_id": group_id,
            "file_col_id": file_col_id,
            "file_col_title": file_col_title,
            "prenom_col_id": prenom_col_id,
            "prenom_col_title": prenom_col_title,
            "upload_columns": upload_columns,
        })
        print(f"Board {bid} ({cfg_name}) | groupe={group_id} | fichier={file_col_title}->{file_col_id} | prenom={prenom_col_title}->{prenom_col_id}")
        print("   Colonnes upload: " + " | ".join(upload_info))
    return prepared


def process_one_asset(api_key: str, save_root: str, processed_db: str, processed: dict, board: dict, item_id: str, client_name: str, asset: dict, stop_event=None) -> dict | None:
    asset_id = str(asset["id"])
    process_key = f"{board['id']}:{asset_id}"
    if process_key in processed:
        return None

    client_dir = os.path.join(save_root, client_name)
    os.makedirs(client_dir, exist_ok=True)
    os.makedirs(os.path.join(client_dir, "00_RECU"), exist_ok=True)
    os.makedirs(os.path.join(client_dir, "A_VERIFIER"), exist_ok=True)

    journal(client_dir, f"NOUVEAU FICHIER board={board['id']} item={item_id} asset_id={asset_id} source={asset.get('source')}")
    print(f"NOUVEAU FICHIER | board={board['id']} | client={client_name} | asset={asset_id} | source={asset.get('source')}")

    def get_url():
        if asset.get("public_url") and asset.get("name"):
            return asset["public_url"], asset["name"]
        return get_asset_public_url(api_key, asset_id)

    public_url, filename = with_retry(get_url, tries=6, stop_event=stop_event)
    filename = filename or asset.get("name") or f"asset_{asset_id}.pdf"
    journal(client_dir, f"Lien OK: {filename}")

    with tempfile.TemporaryDirectory() as tmp:
        ext = Path(filename).suffix or ".pdf"
        local_file = os.path.join(tmp, safe_name(Path(filename).stem) + ext)
        journal(client_dir, f"Telechargement brut vers 00_RECU: {filename}")
        with_retry(lambda: download(public_url, local_file), tries=4, stop_event=stop_event)
        raw_path = copy_original_to_recu(local_file, client_dir, filename)
        journal(client_dir, f"Fichier brut conserve: {raw_path}")
        results = process_document(local_file, client_dir, client_name=client_name, original_name=filename)

    # Upload automatique vers Monday pour les documents demandés.
    uploaded = []
    skipped_upload = []
    for r in results:
        if r.get("code") in UPLOAD_CODES and r.get("confidence") in ("strong", "medium"):
            col = (board.get("upload_columns") or {}).get(r["code"])
            if col:
                try:
                    journal(client_dir, f"Upload Monday vers {col['title']}: {r['filename']}")
                    monday_file_upload(api_key, item_id=item_id, column_id=col["id"], file_path=r["output"])
                    uploaded.append(f"{r['filename']} -> {col['title']}")
                    journal(client_dir, f"✅ UPLOAD MONDAY OK: {r['filename']} -> {col['title']}")
                except Exception as e:
                    skipped_upload.append(f"{r['filename']} -> ERREUR upload {type(e).__name__}: {e}")
                    journal(client_dir, f"❌ UPLOAD MONDAY ERREUR: {r['filename']} -> {col['title']} | {type(e).__name__}: {e}")
            else:
                skipped_upload.append(f"{r['filename']} -> colonne absente")
                journal(client_dir, f"UPLOAD NON FAIT: colonne Monday absente pour {r['label']} ({UPLOAD_COLUMN_TITLES.get(r['code'])})")

    outputs = [r["filename"] for r in results]
    labels = ", ".join([r["label"] for r in results]) or "Aucun resultat"
    journal(client_dir, f"✅ FICHIER TERMINE: asset_id={asset_id} fichier={filename} resultats={labels}")
    for r in results:
        journal(client_dir, f"   Sortie: {r['filename']} pages={r['pages']} confidence={r['confidence']} score={r['score']}")
    if uploaded:
        journal(client_dir, "   Uploads Monday: " + " | ".join(uploaded))
    if skipped_upload:
        journal(client_dir, "   Uploads non faits: " + " | ".join(skipped_upload))

    processed[process_key] = {
        "board_id": board["id"],
        "item_id": item_id,
        "asset_id": asset_id,
        "client": client_name,
        "source": asset.get("source"),
        "original_name": filename,
        "results": [{k: v for k, v in r.items() if k != "output"} for r in results],
        "uploaded_to_monday": uploaded,
        "upload_skipped": skipped_upload,
        "processed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_processed(processed_db, processed)

    print(f"✅ FICHIER TERMINE | board={board['id']} | client={client_name} | fichier={filename} | resultats={labels}")
    print("   Sorties: " + ", ".join(outputs))
    if uploaded:
        print("   Uploads Monday: " + " | ".join(uploaded))
    if skipped_upload:
        print("   Uploads non faits: " + " | ".join(skipped_upload))
    return {"filename": filename, "labels": labels, "outputs": outputs}


def run_documents_watcher(
    api_key: str,
    save_root: str,
    board_ids: list[int],
    poll_seconds: int = 60,
    stop_event: threading.Event | None = None,
    on_status: Callable[[str], None] | None = None,
    on_done: Callable[[dict], None] | None = None,
    on_error: Callable[[str], None] | None = None,
):
    def status(msg: str):
        if callable(on_status):
            on_status(msg)

    os.makedirs(save_root, exist_ok=True)
    processed_db = os.path.join(save_root, "_processed_assets_documents_multi.json")
    processed = load_processed(processed_db)

    print("=== BM DOCUMENTS CLIENTS MULTI TABLEAUX ===")
    print("Boards:", ", ".join(map(str, board_ids)))
    print("Groupe:", TARGET_GROUP_TITLE)
    print("Colonne fichier:", FILE_COLUMN_TITLE)
    print("Galerie de fichiers: NON scannee")
    print("Upload Monday: Devis, Mandat MPR, Cadre contribution, Attestation representant unique, Avis impot")
    print("Sortie:", save_root)
    boards = prepare_boards(api_key, board_ids)
    print("-------------------------------------------")

    status("En attente de nouveaux fichiers documents...")

    while True:
        if stop_event and stop_event.is_set():
            status("Arret demande. Fermeture...")
            break

        for board in boards:
            if stop_event and stop_event.is_set():
                break
            try:
                items = list_items_in_group(api_key, board["id"], board["group_id"], limit=100)
                for it in items:
                    if stop_event and stop_event.is_set():
                        break
                    item_id = str(it["id"])
                    try:
                        item_name, cvals = get_item_columns(api_key, item_id, [board["file_col_id"], board["prenom_col_id"]])
                        prenom_val = (cvals.get(board["prenom_col_id"], {}).get("text") or "").strip()
                        client_name = build_client_name(item_name, prenom_val)
                        client_dir = os.path.join(save_root, client_name)

                        assets = []
                        assets.extend(extract_assets_from_file_column(cvals.get(board["file_col_id"], {}).get("value")))
                        assets.extend(get_update_assets(api_key, item_id))

                        seen = set()
                        unique_assets = []
                        for a in assets:
                            if a["id"] not in seen:
                                seen.add(a["id"])
                                unique_assets.append(a)

                        if unique_assets:
                            journal(client_dir, f"Verification item board={board['id']} item={item_id} client={client_name} fichiers_trouves={len(unique_assets)}")
                            journal(client_dir, "INFO: Galerie de fichiers non scannee. Mettre les fichiers dans colonne Fichier ou Mise a jour.")

                        treated = []
                        for asset in unique_assets:
                            res = process_one_asset(api_key, save_root, processed_db, processed, board, item_id, client_name, asset, stop_event=stop_event)
                            if res:
                                treated.append(res)
                                status(f"Termine: {client_name} - {res['filename']}")

                        if treated:
                            labels = "; ".join([t["labels"] for t in treated])
                            journal(client_dir, f"✅ DOSSIER TERMINE: board={board['id']} item={item_id} client={client_name} {len(treated)} fichier(s) traite(s) | {labels}")
                            print(f"✅ DOSSIER TERMINE | board={board['id']} | item={item_id} | client={client_name} | {len(treated)} fichier(s) traite(s) | {labels}")
                            if callable(on_done):
                                on_done({"board_id": board["id"], "item_id": item_id, "client": client_name, "count": len(treated), "labels": labels})
                    except Exception as e:
                        msg = f"ERR ITEM board={board['id']} item={item_id}: {type(e).__name__} | {e}"
                        print(msg)
                        status(f"Erreur item {item_id}: {type(e).__name__}")
                        if callable(on_error):
                            on_error(msg)
            except Exception as e:
                msg = f"ERR BOARD {board['id']}: {type(e).__name__} | {e}"
                print(msg)
                status(f"Erreur board {board['id']}: {type(e).__name__}")
                if callable(on_error):
                    on_error(msg)

        status("En attente de nouveaux fichiers documents...")
        waited = 0.0
        while waited < poll_seconds:
            if stop_event and stop_event.is_set():
                break
            time.sleep(0.5)
            waited += 0.5
