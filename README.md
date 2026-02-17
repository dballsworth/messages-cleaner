# Messages Attachment Browser

A local web app for reviewing Apple Messages attachments before cleanup. Browse, filter, and export your important photos, videos, and files before changing the Messages retention setting.

Built for macOS only (requires access to `~/Library/Messages/chat.db`).

## Why

If you've used iMessage for years, your Messages data can grow to 100GB+. Before setting Messages to auto-delete after 1 year, you want to make sure anything important is backed up. This app helps you:

- Browse all attachments by conversation, sorted by size
- See which photos/videos are already in your Photos library (safe to lose)
- Filter to just the items **not** in Photos that need backup
- Filter out junk (link previews, stickers, tiny thumbnails)
- Deduplicate identical attachments
- Export what you want to keep to `~/Desktop/Messages_Backup/`

## Requirements

- macOS (tested on Ventura/Sonoma/Sequoia)
- Python 3.9+
- **Full Disk Access** for Terminal/iTerm (to read the Messages database)
- `ffmpeg` (optional, for video thumbnails)

## Setup

```bash
git clone https://github.com/YOUR_USERNAME/messages-cleaner.git
cd messages-cleaner

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Grant Full Disk Access

The app reads `~/Library/Messages/chat.db` which is protected. You must grant Full Disk Access to your terminal app:

1. Open **System Settings > Privacy & Security > Full Disk Access**
2. Enable your terminal app (Terminal.app, iTerm2, etc.)
3. Restart your terminal

## Usage

```bash
source venv/bin/activate
python app.py
```

Then open http://127.0.0.1:5000 in your browser.

### Filters

- **All / Photos / Videos** — filter by media type
- **Not in Photos** — show only items not already in your Photos library
- **Min size dropdown** — skip tiny thumbnails (> 50 KB, > 100 KB, etc.)
- **Hide duplicates** — collapse identical files (same name + size)
- **Year dropdown** — filter by year

### Recommended workflow

1. Open the largest conversations first
2. Set filters: **Not in Photos** + **> 100 KB** + **Hide duplicates**
3. Browse year by year
4. Use **Select Items** to pick what to export, or **Export All** with current filters
5. Exports go to `~/Desktop/Messages_Backup/<conversation>/`

## Safety

This app is **read-only**. It never modifies the Messages database or deletes any files. Export copies files to your Desktop.

## Notes

- The Photos library index loads in the background at startup (30-60 seconds for ~60K items). A banner will tell you when it's ready.
- HEIC thumbnails use the macOS `sips` command since Pillow can't decode HEIC.
- Video thumbnails require `ffmpeg` (`brew install ffmpeg`).
- Attachments with `created_date = 0` fall back to the message send date.
