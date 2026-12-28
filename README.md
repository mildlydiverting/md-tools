# md-tools

Small tools for collecting, describing, tidying and finding reference material: images, books, links, notes and tasks. Small pieces, loosely joined.

*State checked 28 December 2026, from each folder's notes, code and git history. "Working" means the notes say so. Only the `md-checkin` tests were run for this summary.*

## At a glance

| State | Meaning |
|---|---|
| 🟢 Working | In use or tested |
| 🟡 Gaps | Works, with known problems or unfinished parts |
| ⚪ Untested | Built, with no record found of a real-world test |
| 🔵 Proposed | Design only, or not yet approved |
| 📁 Reference | Copies, data or study material |

## Collect

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [md-alfred-dezoomify](md-alfred-dezoomify/) | Alfred workflow (v1.2): saves full-size tiled museum images with a JSON sidecar | 🟡 Gaps | National Gallery and Art Institute of Chicago work. Rijksmuseum picks the wrong image, Met fails, NGV untested |
| [md-flickr-tools](md-flickr-tools/) | Downloads Flickr favourites and galleries with citation data; imports them into Eagle | 🟡 Gaps | No names for licences 11–16 (CC 4.0). TASL line has no Source part |
| [wiki-cite](wiki-cite/) | Safari bookmarklet: citations from Wikipedia and Commons file pages, in five formats | 🟢 Working | File pages only; English labels only |
| [obsidian-clipper-templates](obsidian-clipper-templates/) | Web Clipper template for Commons artwork pages (v5) | 🟡 Gaps | Some fields fragile or empty; `wiki-cite` is more reliable. README partly out of date |
| [md-ember-to-eagle](md-ember-to-eagle/) | Imports LittleSnapper/Ember snaps into Eagle and restores capture dates | 🟡 Gaps | Tested on 28 sample snaps. Check the real library for tags and collections before a full run |

## Tidy and organise

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [md-obsidian-vault-management](md-obsidian-vault-management/) | Scripts to fix frontmatter, list and remap tags, and move Pinterest notes | 🟡 Gaps | Tag clean-up unfinished. Newest property scripts tested on sample files only. Two older fixers are superseded |
| [md-flickr-to-eagle](md-flickr-to-eagle/) | Makes filenames Dropbox-safe; moves Pinterest notes with their images | 🟡 Gaps | Eagle can overwrite repairs to its `metadata.json`. The two "patch" files are already applied |
| [md-pkim-library](md-pkim-library/) | Reads PDF and EPUB metadata, flags duplicates, writes a spreadsheet | 🟢 Working | Read-only. Renaming files is not built |

## Vocabulary and schema

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [md-pkim-schema](md-pkim-schema/) | Checks the PKIM vocabulary and builds a visual map of it | 🔵 Proposed | Design awaits approval. Vocabulary and documents live in the dev notes vault |
| [md-pkim-classification](md-pkim-classification/) | Category, tag and book lists behind the classification system | 📁 Reference | Pinboard analysis scripts are in the folder but not in git |

## Tasks

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [md-checkin](md-checkin/) | "Three things" daily check-in: web page, script and skill, using Workflowy and calendar feeds | 🟢 Working | Calendar fetch is run by hand. API key sits in a git-ignored `config.js` |
| [md-taskpaper-alfred](md-taskpaper-alfred/) | Adds tasks to a TaskPaper inbox from Alfred or Terminal | 🟡 Gaps | Decide: retire it, or point it at Workflowy. Its `CLAUDE.md` mentions a `--dry-run` that `inbox.py` lacks |

## Text and links

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [md-titler](md-titler/) | Turns URLs into titled Markdown links (macOS Services and Sublime plugin) | 🟢 Working | Services don't work inside Sublime; use the plugin there |
| [md-open-urls](md-open-urls/) | Opens a list of URLs in gentle batches (v1.1) | ⚪ Untested | Has `--dry-run` |

## Colour, Eagle and housekeeping

| Tool | What it does | State | Next / known issues |
|---|---|---|---|
| [colour-palette-tools](colour-palette-tools/) | Sorts, groups and draws colour palettes | 🟢 Working | Two versions of `palette_sort`; choose one (`palette_report.py` uses the first) |
| [md-chat-index](md-chat-index/) | Builds a chat index and project summary for a Claude project | 🟢 Working | Used for the 4 November 2026 run |
| [md-eagle-metadata](md-eagle-metadata/) | Eagle plugin | 🟡 Stub | Only shows the plugin's own details |
| [md-eagle-safari](md-eagle-safari/) | Copy of the Eagle for Safari app, kept to study how it works | 📁 Reference | Third-party code, not ours. Local only, ignored by git |

## [md-scripts](md-scripts/): odds and ends

| Item | What it does |
|---|---|
| `alfred-workflows/`, `services/` | Reference copies of Alfred workflows and Automator Quick Actions |
| `add dates to files/`, `append-date-to-filename.sh` | Add dates to filenames |
| `make-folders.zsh`, `make-folders.sh` | Create folder trees |
| `png-to-webp.sh` | Convert PNG to WebP |
| `site_alt_crawler.py` | Record a website's images and alt text |
| `colour and swatch manipulation/`, `swatch conversion output files/`, `csv to adobe illustrator.js` | Make Adobe and Apple swatches from CSV |
| `photoshop scripts and actions/` | Layer sorting, actions and patterns |
| `anylist-recipe-pdf-maker/` | Third-party (MIT) script: saves AnyList recipes as PDFs |

State of these was not checked individually.

## Setup

- Most Python scripts share one virtual environment: `source .venv/bin/activate`.
- Dependencies are in [requirements.txt](requirements.txt). Its setup comments still use the old `md-tools` path, as do some folder notes.
- Run with `--dry-run` first where offered. Flags differ, so read the folder's notes.
- New session notes can start from [handoff-template.md](handoff-template.md).

Are.na tools and the drawing knowledge base live in separate projects.
