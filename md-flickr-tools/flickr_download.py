#!/usr/bin/env python3
"""
flickr_download.py
------------------
Downloads images from your Flickr favourites and galleries.
Saves each image alongside a JSON metadata file with full citation fields.

Usage:
    python flickr_download.py           # Normal run — skips already-downloaded images
    python flickr_download.py --reset   # Re-downloads everything
    python flickr_download.py --dry-run # Shows what would change

Output:
    flickr_downloads/_manifest.json, favourites/, galleries/<gallery-name>/

Requirements:
    pip install flickrapi requests

Setup:
    1. Get a Flickr API key at https://www.flickr.com/services/apps/create/
    2. Copy example.env to .env and fill in FLICKR_API_KEY and FLICKR_API_SECRET
    3. On first run, you'll be asked to authorise via a browser URL

API methods used:
    flickr.test.login           — confirm auth, retrieve user ID
    flickr.favorites.getList    — fetch all favourited photos
    flickr.galleries.getList    — fetch all galleries belonging to user
    flickr.galleries.getPhotos  — fetch photos within a gallery
    flickr.photos.getInfo       — per-photo: dates, license, owner, location
    flickr.photos.getSizes      — per-photo: available download sizes
"""

import os
import re
import shutil
import sys
import json
import time
import argparse
import datetime
import requests
import flickrapi
from dotenv import load_dotenv
from flickr_throttle import polite
from flickr_manifest import (OUTPUT_DIR, MANIFEST, read_json, write_json,
                             load_manifest, save_manifest, record_details)

# ─── CONFIG ──────────────────────────────────────────────────────────────────

load_dotenv()

API_KEY    = os.getenv("FLICKR_API_KEY", "")
API_SECRET = os.getenv("FLICKR_API_SECRET", "")



# Image size preference, largest first, capped at ~3K (3072px on longest side).
SIZE_PREFERENCE = [
    "X-Large 3K",   # 3072px
    "Large 2048",   # 2048px
    "Large 1600",   # 1600px
    "Large",        # 1024px
    "Medium 800",   # 800px
    "Medium 640",   # 640px
    "Medium",       # 500px
    "Small 400",    # 400px
    "Small",        # 240px
]

# Flickr license IDs → (name, url)
# https://www.flickr.com/services/api/flickr.photos.licenses.getInfo.html
FLICKR_LICENSES = {
    "0":  ("All Rights Reserved",               None),
    "1":  ("CC BY-NC-SA 2.0",                   "https://creativecommons.org/licenses/by-nc-sa/2.0/"),
    "2":  ("CC BY-NC 2.0",                      "https://creativecommons.org/licenses/by-nc/2.0/"),
    "3":  ("CC BY-NC-ND 2.0",                   "https://creativecommons.org/licenses/by-nc-nd/2.0/"),
    "4":  ("CC BY 2.0",                         "https://creativecommons.org/licenses/by/2.0/"),
    "5":  ("CC BY-SA 2.0",                      "https://creativecommons.org/licenses/by-sa/2.0/"),
    "6":  ("CC BY-ND 2.0",                      "https://creativecommons.org/licenses/by-nd/2.0/"),
    "7":  ("No Known Copyright Restrictions",   "https://www.flickr.com/commons/usage/"),
    "8":  ("United States Government Work",     "http://www.usa.gov/copyright.shtml"),
    "9":  ("CC0 1.0 Public Domain Dedication",  "https://creativecommons.org/publicdomain/zero/1.0/"),
    "10": ("Public Domain Mark 1.0",            "https://creativecommons.org/publicdomain/mark/1.0/"),
}

# Flickr takengranularity values
# https://www.flickr.com/services/api/misc.dates.html
DATE_GRANULARITY = {
    0: "Exact datetime (owner's local timezone — do not convert)",
    4: "Approximate: month precision (Y-m)",
    6: "Approximate: year precision (Y)",
    8: "Circa",
}

# Tags that suggest non-photographic medium
MEDIUM_HINTS = {
    "illustration":        "Illustration",
    "digitalillustration": "Digital Illustration",
    "digitalart":          "Digital Art",
    "digitalpainting":     "Digital Painting",
    "painting":            "Painting",
    "drawing":             "Drawing",
    "sketch":              "Drawing",
    "cgi":                 "CGI",
    "3d":                  "CGI",
    "3drender":            "CGI",
    "render":              "CGI",
    "generativeart":       "Generative Art",
    "aiart":               "AI-Generated Image",
    "aiimage":             "AI-Generated Image",
}


# ─── AUTHENTICATION ───────────────────────────────────────────────────────────

def get_flickr():
    if not API_KEY or not API_SECRET:
        sys.exit("Error: FLICKR_API_KEY and FLICKR_API_SECRET must be set in .env")
    flickr = flickrapi.FlickrAPI(API_KEY, API_SECRET, format='parsed-json')
    if not flickr.token_valid(perms='read'):
        flickr.get_request_token(oauth_callback='oob')
        auth_url = flickr.auth_url(perms='read')
        print(f"\nVisit this URL to authorise access:\n\n  {auth_url}\n")
        verifier = input("Paste the verifier code here: ").strip()
        flickr.get_access_token(verifier)
    return flickr


# ─── MANIFEST ────────────────────────────────────────────────────────────────

# ─── FETCH FAVOURITES ────────────────────────────────────────────────────────

def get_favourites(flickr):
    print("Fetching favourites...")
    photos = []
    page = 1
    while True:
        resp = polite(flickr.favorites.getList, 
            per_page=500, page=page,
            extras='owner_name,title,description,tags,date_faved'
        )
        batch = resp['photos']['photo']
        photos.extend(batch)
        total_pages = int(resp['photos']['pages'])
        print(f"  Page {page}/{total_pages} ({len(batch)} photos)")
        if page >= total_pages:
            break
        page += 1
    print(f"  Total favourites: {len(photos)}\n")
    return {p['id']: p for p in photos}


# ─── FETCH GALLERIES ─────────────────────────────────────────────────────────

def get_galleries(flickr, user_id):
    print("Fetching galleries...")
    galleries = []
    page = 1
    while True:
        resp = polite(flickr.galleries.getList, user_id=user_id, per_page=500, page=page)
        batch = resp['galleries']['gallery']
        galleries.extend(batch)
        total_pages = int(resp['galleries']['pages'])
        if page >= total_pages:
            break
        page += 1
    print(f"  Total galleries: {len(galleries)}\n")
    return galleries

def get_gallery_photos(flickr, gallery):
    photos = []
    page = 1
    while True:
        resp = polite(flickr.galleries.getPhotos, 
            gallery_id=gallery['id'], per_page=500, page=page,
            extras='owner_name,title,description,tags'
        )
        batch = resp['photos']['photo']
        photos.extend(batch)
        total_pages = int(resp['photos']['pages'])
        if page >= total_pages:
            break
        page += 1
    return photos


# ─── BUILD COMBINED INDEX ────────────────────────────────────────────────────

def build_index(flickr, user_id):
    favs      = get_favourites(flickr)
    galleries = get_galleries(flickr, user_id)
    index     = {}

    for pid, photo in favs.items():
        index[pid] = {'photo': photo, 'occurrences': [{'type': 'favourite'}]}

    for gallery in galleries:
        title = gallery.get('title', {}).get('_content', gallery['id'])
        print(f"  Fetching gallery: {title}")
        gphotos = get_gallery_photos(flickr, gallery)
        print(f"    {len(gphotos)} fetched (Flickr lists {gallery.get('count_photos', '?')})")
        for photo in gphotos:
            pid = photo['id']
            occurrence = {
                'type':          'gallery',
                'gallery_id':    gallery['id'],
                'gallery_title': title,
                'gallery_url':   gallery.get('url', ''),
            }
            if pid in index:
                index[pid]['occurrences'].append(occurrence)
            else:
                index[pid] = {'photo': photo, 'occurrences': [occurrence]}

    print(f"\nTotal unique photos: {len(index)}\n")
    return index


# ─── PHOTO INFO ───────────────────────────────────────────────────────────────

def get_photo_info(flickr, photo_id):
    """
    flickr.photos.getInfo — dates, license, owner details, location (if public).
    One API call per photo.
    """
    try:
        resp = polite(flickr.photos.getInfo, photo_id=photo_id)
        return resp.get('photo')
    except Exception as e:
        print(f"    Could not fetch info for {photo_id}: {e}")
        return None


# ─── IMAGE SIZE SELECTION ─────────────────────────────────────────────────────

def get_size_urls(flickr, photo_id):
    """
    flickr.photos.getSizes — (url, label) pairs, best first.
    Flickr sometimes lists a size whose file is missing, so we keep the others.
    """
    try:
        resp = polite(flickr.photos.getSizes, photo_id=photo_id)
        available = {s['label']: s['source'] for s in resp['sizes']['size']}
        labels = [l for l in SIZE_PREFERENCE if l in available]
        if not labels:
            labels = [l for l in reversed(list(available)) if l.lower() != 'original']
        return [(available[l], l) for l in labels]
    except Exception as e:
        print(f"    Could not retrieve sizes for {photo_id}: {e}")
        return []


# ─── LOCATION ────────────────────────────────────────────────────────────────

def extract_location(info):
    """
    Pull location from getInfo response if present and public.
    Returns a dict or None.
    """
    loc = info.get('location') if info else None
    if not loc:
        return None
    def content(field):
        val = loc.get(field)
        if isinstance(val, dict):
            return val.get('_content') or None
        return val or None
    return {
        "latitude":  loc.get('latitude')  or None,
        "longitude": loc.get('longitude') or None,
        "accuracy":  loc.get('accuracy')  or None,
        "locality":  content('locality'),
        "county":    content('county'),
        "region":    content('region'),
        "country":   content('country'),
    }


# ─── CITATION HELPERS ────────────────────────────────────────────────────────

def format_access_date(iso_string):
    """'2026-04-21T12:00:00Z' → '21 Apr 2026'"""
    dt = datetime.datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
    return dt.strftime("%-d %b %Y")

def infer_medium(tags):
    """Default to Photograph; sniff tag array for evidence of other media."""
    for tag in tags:
        if tag.lower() in MEDIUM_HINTS:
            return MEDIUM_HINTS[tag.lower()]
    return "Photograph"

def build_citation(creator, year, title, medium, institution, institution_location,
                   accessed_url, access_date_str, license_name, license_url):
    """
    Harvard-adjacent citation in Markdown.
    Author (yyyy). _Title_. [Medium]. Institution, Location.
    Available at [URL](URL) (Accessed dd mmm yyyy). Licensed under [Licence](url).
    """
    parts = [f"{creator} ({year}). _{title}_. [{medium}]."]
    if institution:
        loc = f"{institution}, {institution_location}" if institution_location else institution
        parts.append(f" {loc}.")
    parts.append(f" Available at [{accessed_url}]({accessed_url}) (Accessed {access_date_str}).")
    if license_url:
        parts.append(f" Licensed under [{license_name}]({license_url}).")
    else:
        parts.append(f" {license_name}.")
    return "".join(parts)

def build_tasl(title, accessed_url, creator, creator_url, license_name, license_url):
    """
    TASL attribution line in Markdown.
    [Title](page url) — [Author](profile url) — [Licence](url)
    """
    title_part   = f"[{title}]({accessed_url})"
    creator_part = f"[{creator}]({creator_url})" if creator_url else creator
    license_part = f"[{license_name}]({license_url})" if license_url else license_name
    return f"{title_part} — {creator_part} — {license_part}"


# ─── DOWNLOAD ────────────────────────────────────────────────────────────────

def download_image(url, filepath):
    r = requests.get(url, stream=True, timeout=30)
    r.raise_for_status()
    with open(filepath, 'wb') as f:
        for chunk in r.iter_content(chunk_size=8192):
            f.write(chunk)


def process_photo(flickr, photo_id, entry, output_dir, manifest):
    photo = entry['photo']
    title = photo.get('title', '') or photo_id
    img_path  = os.path.join(output_dir, f"{photo_id}.jpg")
    json_path = os.path.join(output_dir, f"{photo_id}.json")

    if photo_id in manifest:
        print(f"  [skip]  {title}")
        return

    # Extended info — flickr.photos.getInfo
    info = get_photo_info(flickr, photo_id)
    if not info:
        # Don't save a photo with a guessed licence; the next run will retry it
        print(f"  [error] No details for {photo_id}, skipped — {title}")
        return

    # Available sizes — flickr.photos.getSizes
    sizes = get_size_urls(flickr, photo_id)
    if not sizes:
        print(f"  [error] No downloadable URL for {photo_id} — {title}")
        return

    for src_url, size_label in sizes:
        try:
            polite(download_image, src_url, img_path)
            break
        except Exception as e:
            if '404 Client Error' not in str(e) or src_url == sizes[-1][0]:
                print(f"  [error] Download failed for {photo_id} ({title}): {e}")
                return

    # ── Dates ──────────────────────────────────────────────────────────────

    date_created             = None
    date_created_granularity = None
    date_created_note        = None
    date_posted              = None
    year                     = None

    if info:
        dates           = info.get('dates', {})
        raw_taken       = dates.get('taken')        # "2004-11-19 12:51:19" local time
        raw_posted      = dates.get('posted')       # Unix timestamp string (UTC)
        granularity_raw = dates.get('takengranularity')

        if raw_taken:
            date_created             = raw_taken[:10]  # "yyyy-mm-dd"
            year                     = raw_taken[:4]
            date_created_granularity = int(granularity_raw) if granularity_raw is not None else 0
            date_created_note        = DATE_GRANULARITY.get(date_created_granularity,
                                           f"Unknown granularity ({date_created_granularity})")

        if raw_posted:
            # posted is UTC Unix timestamp
            dt_posted   = datetime.datetime.fromtimestamp(int(raw_posted), datetime.UTC)
            date_posted = dt_posted.strftime('%Y-%m-%d')
            if not year:
                year = date_posted[:4]

    date_accessed = datetime.datetime.now(datetime.UTC).isoformat().replace('+00:00', 'Z')
    access_date   = format_access_date(date_accessed)

    # ── License ────────────────────────────────────────────────────────────

    license_id                = str(info.get('license', '0')) if info else '0'
    license_name, license_url = FLICKR_LICENSES.get(license_id, ("All Rights Reserved", None))

    # ── Creator ────────────────────────────────────────────────────────────

    owner_obj   = info.get('owner', {}) if info else {}
    creator     = (owner_obj.get('realname') or owner_obj.get('username')
                   or photo.get('ownername', photo.get('owner', '')))
    owner_nsid  = owner_obj.get('nsid') or photo.get('owner', '')
    creator_url = f"https://www.flickr.com/photos/{owner_nsid}/" if owner_nsid else None

    # ── Description (kept as raw HTML; labelled below) ─────────────────────

    description = photo.get('description', '')
    if isinstance(description, dict):
        description = description.get('_content', '')
    if not description and info:
        description = info.get('description', {}).get('_content', '')

    # ── Tags → array ───────────────────────────────────────────────────────

    raw_tags = photo.get('tags', '')
    if not raw_tags and info:
        raw_tags = ' '.join(t.get('raw', '') for t in info.get('tags', {}).get('tag', []))
    tags = [t for t in raw_tags.split() if t] if isinstance(raw_tags, str) else raw_tags

    # ── Medium ─────────────────────────────────────────────────────────────

    medium = infer_medium(tags)

    # ── Location ───────────────────────────────────────────────────────────

    location = extract_location(info)

    # ── URLs ───────────────────────────────────────────────────────────────

    accessed_url = f"https://www.flickr.com/photos/{owner_nsid}/{photo_id}"

    # ── Copyright line ─────────────────────────────────────────────────────

    copyright_line = None
    if license_id == '0' and creator and year:
        copyright_line = f"© {year} {creator}"

    # ── Citations ──────────────────────────────────────────────────────────

    citation_markdown = build_citation(
        creator=creator,
        year=year or 'n.d.',
        title=title,
        medium=medium,
        institution=None,
        institution_location=None,
        accessed_url=accessed_url,
        access_date_str=access_date,
        license_name=license_name,
        license_url=license_url,
    )

    tasl = build_tasl(
        title=title,
        accessed_url=accessed_url,
        creator=creator,
        creator_url=creator_url,
        license_name=license_name,
        license_url=license_url,
    )

    # ── Assemble ───────────────────────────────────────────────────────────

    metadata = {
        # About the image
        "photo_id":                    photo_id,
        "title":                       title,
        "accessed_url":                accessed_url,
        "src_url":                     src_url,
        "size_label":                  size_label,
        "date_created":                date_created,
        "date_created_granularity":    date_created_granularity,
        "date_created_note":           date_created_note,
        "date_posted":                 date_posted,
        "date_accessed":               date_accessed,
        "medium":                      medium,

        # Extended data
        "description":                 description,
        "description_format":          "html",
        "tags":                        tags,
        "occurrences":                 entry['occurrences'],
        "location":                    location,

        # About the creator
        "creator":                     creator,
        "creator_profile_url":         creator_url,
        "institution":                 None,
        "institution_location":        None,
        "website":                     "Flickr",
        "website_url":                 "https://www.flickr.com",

        # Rights
        "license_id":                  license_id,
        "license_name":                license_name,
        "license_url":                 license_url,
        "copyright_line":              copyright_line,

        # Citations
        "citation_markdown":           citation_markdown,
        "tasl":                        tasl,
    }

    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    manifest[photo_id] = {
        'date_accessed': date_accessed,
        'filename':      f"{photo_id}.jpg",
        'size_label':    size_label,
    }

    print(f"  [done]  {title} ({size_label})")


# ─── FOLDER LAYOUT ───────────────────────────────────────────────────────────
#
#   flickr_downloads/
#     _manifest.json            every photo: where its files are, where it came from
#     favourites/               one .jpg + .json per favourite
#     galleries/<gallery-name>/ one .jpg + .json per photo, + _gallery_manifest.json
#
# _manifest.json is the permanent record. A photo listed there is not downloaded
# again, even if its files have since been moved or deleted (--reset overrides).
# A photo needed in a second folder is copied locally, if it is still here.

FAVOURITES_DIR = "favourites"
GALLERIES_DIR  = "galleries"
IMAGE_EXTS     = {".jpg", ".jpeg", ".png", ".gif"}


def scan_folder(folder):
    """{photo_id: image filename} for every complete image + sidecar pair."""
    found = {}
    path = os.path.join(OUTPUT_DIR, folder)
    if not os.path.isdir(path):
        return found
    for name in sorted(os.listdir(path)):
        stem, ext = os.path.splitext(name)
        pid = stem.split('_')[0]
        if ext.lower() in IMAGE_EXTS and pid.isdigit():
            if read_json(os.path.join(path, stem + ".json")) is not None:
                found[pid] = name
    return found


def short_id(gallery_id):
    """'12345-72157700000000000' and '72157700000000000' are the same gallery."""
    return str(gallery_id).split('-')[-1]


def slugify(text, max_len=60):
    """Same folder naming as flickr_gallery_download.py."""
    text = re.sub(r'[^\w\s-]', '', text.lower().strip())
    return re.sub(r'[\s_-]+', '-', text).strip('-')[:max_len]


def existing_gallery_folders():
    """{gallery_id: folder} read from the sidecars already on disk."""
    mapping = {}
    root = os.path.join(OUTPUT_DIR, GALLERIES_DIR)
    if not os.path.isdir(root):
        return mapping
    for name in sorted(os.listdir(root)):
        folder = os.path.join(GALLERIES_DIR, name)
        for filename in scan_folder(folder).values():
            sidecar = os.path.join(OUTPUT_DIR, folder, os.path.splitext(filename)[0] + ".json")
            gallery = (read_json(sidecar) or {}).get('gallery')
            if gallery:
                mapping.setdefault(short_id(gallery['gallery_id']), folder)
                break
    return mapping


def gallery_owner(url):
    match = re.search(r'/photos/([^/]+)/galleries/', url or '')
    return match.group(1) if match else None


def gallery_sources(index):
    """Who made each gallery on disk, and whether it is one of yours."""
    yours = {gallery_owner(o.get('gallery_url'))
             for entry in index.values() for o in entry['occurrences']
             if o['type'] == 'gallery'} - {None}
    sources = {}
    root = os.path.join(OUTPUT_DIR, GALLERIES_DIR)
    if not os.path.isdir(root):
        return sources
    for name in sorted(os.listdir(root)):
        folder = os.path.join(GALLERIES_DIR, name)
        files = scan_folder(folder)
        for filename in files.values():
            sidecar = os.path.join(OUTPUT_DIR, folder, os.path.splitext(filename)[0] + ".json")
            gallery = (read_json(sidecar) or {}).get('gallery') or {}
            owner = gallery_owner(gallery.get('gallery_url'))
            if owner:
                sources[folder] = {
                    'folder':      folder,
                    'title':       gallery.get('title'),
                    'gallery_url': gallery.get('gallery_url'),
                    'owner':       owner,
                    'yours':       owner in yours if yours else None,
                    'photos':      len(files),
                }
                break
    return sources


def destinations(entry, folders):
    """The folders a photo belongs in, favourites first."""
    wanted = {}
    for occ in entry['occurrences']:
        if occ['type'] == 'favourite':
            wanted[FAVOURITES_DIR] = None
            continue
        gid = short_id(occ['gallery_id'])
        if gid not in folders:
            folder = os.path.join(GALLERIES_DIR, slugify(occ['gallery_title']) or gid)
            if folder in folders.values():
                folder = f"{folder}-{gid}"
            folders[gid] = folder
        wanted[folders[gid]] = occ
    return wanted


def place(source, folder, occurrence, move=False):
    """Copy (or move) an image and its sidecar into folder."""
    target = os.path.join(OUTPUT_DIR, folder)
    os.makedirs(target, exist_ok=True)
    image = os.path.join(target, os.path.basename(source))
    old_json = os.path.splitext(source)[0] + ".json"
    new_json = os.path.splitext(image)[0] + ".json"
    meta = read_json(old_json)

    if source != image:
        if move:
            os.replace(source, image)
            os.replace(old_json, new_json)
        else:
            shutil.copy2(source, image)

    meta.pop('gallery', None)
    if occurrence:
        meta['gallery'] = {
            "gallery_id":  short_id(occurrence['gallery_id']),
            "title":       occurrence['gallery_title'],
            "gallery_url": occurrence.get('gallery_url', ''),
        }
    write_json(new_json, meta)
    return image


def record_in_gallery_manifest(folder, photo_id, filename, title):
    """Keeps flickr_gallery_download.py from downloading the same photo again."""
    path = os.path.join(OUTPUT_DIR, folder, "_gallery_manifest.json")
    data = read_json(path) or {}
    if photo_id not in data:
        data[photo_id] = {
            "title":      title,
            "filename":   filename,
            "downloaded": datetime.datetime.now(datetime.UTC).isoformat().replace('+00:00', 'Z'),
        }
        write_json(path, data)


def sync(flickr, index, manifest, reset=False, dry_run=False):
    folders = existing_gallery_folders()
    root = os.path.join(OUTPUT_DIR, GALLERIES_DIR)
    on_disk = {FAVOURITES_DIR: scan_folder(FAVOURITES_DIR)}
    if os.path.isdir(root):
        for name in os.listdir(root):
            folder = os.path.join(GALLERIES_DIR, name)
            on_disk[folder] = scan_folder(folder)
    loose = scan_folder("")
    counts = {"downloaded": 0, "copied": 0, "moved": 0, "unchanged": 0, "failed": 0}

    for i, (pid, entry) in enumerate(index.items(), 1):
        wanted = destinations(entry, folders)
        if not wanted:
            continue
        title = entry['photo'].get('title', '') or pid
        first = next(iter(wanted))
        have = {f: os.path.join(OUTPUT_DIR, f, files[pid])
                for f, files in on_disk.items() if pid in files}
        record = manifest.get(pid, {})
        changed = False

        # Files left at the top level by the old script move into their folder
        if pid in loose and first not in have:
            changed = True
            counts["moved"] += 1
            source = os.path.join(OUTPUT_DIR, loose[pid])
            have[first] = source if dry_run else place(source, first, wanted[first], move=True)

        known = pid in manifest
        if reset or (not have and not known):
            changed = True
            counts["downloaded"] += 1
            if dry_run:
                have[first] = os.path.join(OUTPUT_DIR, first, f"{pid}.jpg")
            else:
                print(f"[{i}/{len(index)}]", end=' ')
                target = os.path.join(OUTPUT_DIR, first)
                os.makedirs(target, exist_ok=True)
                result = {}
                process_photo(flickr, pid, entry, output_dir=target, manifest=result)
                if pid not in result:
                    counts["downloaded"] -= 1
                    counts["failed"] += 1
                    continue
                record['size_label'] = result[pid]['size_label']
                record['downloaded_at'] = result[pid]['date_accessed']
                have = {first: place(os.path.join(target, result[pid]['filename']), first, wanted[first])}

        source = next(iter(have.values()), None)   # None: files moved elsewhere
        for folder, occurrence in (wanted.items() if source else []):
            if folder not in have:
                changed = True
                counts["copied"] += 1
                have[folder] = (os.path.join(OUTPUT_DIR, folder, os.path.basename(source))
                                if dry_run else place(source, folder, occurrence))
            if occurrence and not dry_run:
                record_in_gallery_manifest(folder, pid, os.path.basename(have[folder]), title)

        if not changed:
            counts["unchanged"] += 1

        if not dry_run:
            record.pop('filename', None)
            record.update(
                title=title,
                files=sorted({f for f in record.get('files', []) if os.path.dirname(f)}
                             | {os.path.relpath(p, OUTPUT_DIR) for p in have.values()}),
                occurrences=entry['occurrences'],
            )
            manifest[pid] = record
            if changed:
                save_manifest(manifest)

    if not dry_run:
        # Also list photos on disk that are no longer favourited or in your galleries
        for folder, files in {**on_disk, "": scan_folder("")}.items():
            for pid, filename in files.items():
                if pid not in index:
                    record = manifest.setdefault(pid, {})
                    record.pop('filename', None)
                    path = os.path.join(folder, filename)
                    record['files'] = sorted(set(record.get('files', [])) | {path})

        # Record credits, licences and whose gallery each photo came from
        sources = gallery_sources(index)
        for record in manifest.values():
            record_details(record)
            galleries = {g['folder']: g for g in record.get('galleries', [])}
            for f in record.get('files', []):
                folder = os.path.dirname(f)
                if folder in sources:
                    galleries[folder] = {k: sources[folder][k] for k in ('folder', 'owner', 'yours')}
            record['galleries'] = list(galleries.values())
        save_manifest(manifest)

    return counts


# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Download Flickr favourites and gallery images with full citation metadata.'
    )
    parser.add_argument(
        '--reset', action='store_true',
        help='Download everything again, keeping the manifest'
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='Show what would be moved, copied and downloaded, without changing anything'
    )
    args = parser.parse_args()

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    manifest = load_manifest()
    flickr   = get_flickr()

    user_info = polite(flickr.test.login)
    user_id   = user_info['user']['id']
    username  = user_info['user']['username']['_content']
    print(f"Logged in as: {username} ({user_id})\n")

    index = build_index(flickr, user_id)

    backup = os.path.join(OUTPUT_DIR, "_manifest.backup.json")
    if not args.dry_run and os.path.exists(MANIFEST) and not os.path.exists(backup):
        shutil.copy2(MANIFEST, backup)

    counts = sync(flickr, index, manifest, reset=args.reset, dry_run=args.dry_run)

    print("\nDry run, nothing changed. It would have:" if args.dry_run else "\nFinished.")
    for label, n in counts.items():
        print(f"  {label}: {n}")
    print("\nGallery folders already on disk:")
    for g in gallery_sources(index).values():
        whose = "yours" if g['yours'] else f"by {g['owner']}"
        print(f"  {g['folder']}: {g['photos']} photos ({whose})")
    print(f"\nFolder: {os.path.abspath(OUTPUT_DIR)}")


if __name__ == '__main__':
    main()
