"""
flickr_manifest.py
------------------
The main record shared by the Flickr download scripts:
flickr_downloads/_manifest.json

A photo listed there is not downloaded again, even if its files have since been
moved or deleted. The scripts rewrite the whole file, so run one at a time.
"""

import json
import os

OUTPUT_DIR = "./flickr_downloads"
MANIFEST   = os.path.join(OUTPUT_DIR, "_manifest.json")

RECORD_FIELDS = (
    'title', 'creator', 'creator_profile_url', 'accessed_url', 'date_created',
    'license_name', 'license_url', 'tags', 'tasl', 'citation_markdown',
    'size_label', 'eagle_imported',
)


def read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path, data):
    """Atomic: an interrupted save can't corrupt the file."""
    tmp = path + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def load_manifest():
    if not os.path.exists(MANIFEST):
        return {}
    with open(MANIFEST, encoding='utf-8') as f:
        return json.load(f)   # fail loudly: never overwrite a damaged record


def save_manifest(manifest):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    write_json(MANIFEST, manifest)


def record_details(record):
    """Copy credit and licence details from the sidecars still on disk."""
    for path in record.get('files', []):
        sidecar = os.path.splitext(os.path.join(OUTPUT_DIR, path))[0] + ".json"
        meta = read_json(sidecar) or {}
        # Sidecars from the first version of the script used other names
        meta.setdefault('accessed_url', meta.get('flickr_url'))
        meta.setdefault('creator', meta.get('owner'))
        for key in RECORD_FIELDS:
            if meta.get(key):
                record[key] = meta[key]


def existing_file(record):
    """Path to a copy of this photo (with its sidecar) still on disk, or None."""
    for path in record.get('files', []):
        full = os.path.join(OUTPUT_DIR, path)
        if os.path.exists(full) and read_json(os.path.splitext(full)[0] + ".json") is not None:
            return full
    return None


def add_file(manifest, photo_id, path, gallery):
    """Record that photo_id is saved at path, as part of gallery."""
    record = manifest.setdefault(photo_id, {})
    relative = os.path.relpath(path, OUTPUT_DIR)
    record['files'] = sorted(set(record.get('files', [])) | {relative})
    galleries = {g['folder']: g for g in record.get('galleries', [])}
    galleries[gallery['folder']] = gallery
    record['galleries'] = list(galleries.values())
    record_details(record)
