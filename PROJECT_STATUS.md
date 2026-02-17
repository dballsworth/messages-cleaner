# Messages Attachment Browser - Project Status

## Project Overview

A local web application to help analyze, review, and selectively backup attachments from Apple Messages before changing the retention policy from "Forever" to "1 Year".

**Problem:** 122.5 GB of Messages attachments accumulated over 13 years (2013-2026), with 630K messages and 59K+ attachments. Need to identify what's worth keeping before cleanup.

**Solution:** Flask-based local web app that:
- Browses conversations sorted by attachment size
- Shows paginated thumbnail grids with previews
- Filters by type (photo/video) and year
- Identifies files already in Photos library (safe to skip)
- Exports selected attachments to backup folder

---

## Current State (as of 2026-02-16)

### What's Working
- [x] Main page listing all conversations by attachment size
- [x] Conversation detail page with paginated attachment grid (50/page)
- [x] Thumbnail generation for JPG/PNG images
- [x] Thumbnail generation for HEIC images (via macOS `sips`)
- [x] Video thumbnail extraction (via `ffmpeg`)
- [x] Filter by type (All/Photos/Videos)
- [x] Filter by year (dropdown populated from message dates)
- [x] Full-size preview modal with keyboard navigation
- [x] Select mode for picking individual items
- [x] Export selected attachments to ~/Desktop/Messages_Backup/
- [x] Export all from conversation (respects filters)
- [x] Photos library integration via AppleScript (bulk filename fetch)

### Known Issues / In Progress
- [ ] **Photos library badges not displaying** - The AppleScript indexing runs but badges (green="In Photos", yellow="Not in Photos") aren't showing in UI. Needs debugging:
  - AppleScript bulk fetch works (tested: 35 seconds for 62K items)
  - Cache loading happens in background thread
  - Issue may be: cache not ready when page loads, or template conditional logic
  - Debug by checking terminal output for "Indexed X items from Photos library"

- [ ] **Dates showing as "2000-12-31 19:00"** - Some attachments have `created_date=0` in database. Fixed by using `COALESCE(NULLIF(a.created_date, 0), m.date)` to fall back to message date, but some still show wrong. May need to investigate specific records.

### Not Yet Implemented
- [ ] Batch "skip all in Photos" functionality
- [ ] Progress indicator for Photos library indexing
- [ ] Remember export selections across sessions
- [ ] Delete/cleanup functionality (intentionally omitted for safety)

---

## Technical Architecture

### Files
```
messages_cleaner/
├── app.py                 # Main Flask application
├── templates/
│   ├── index.html         # Conversations list page
│   └── conversation.html  # Attachment grid + preview modal
├── requirements.txt       # Python dependencies
├── analyze_messages.py    # Original analysis script (standalone)
├── preview_messages.py    # Original HTML generator (standalone)
└── messages_analysis_20260125.txt  # Analysis output
```

### Key Data Sources
- **Messages DB:** `~/Library/Messages/chat.db` (read-only access)
- **Attachments:** `~/Library/Messages/Attachments/`
- **Photos Library:** Accessed via AppleScript (not direct DB access)
- **Export Location:** `~/Desktop/Messages_Backup/`

### Dependencies
- Python 3.9+
- Flask 2.0+
- Pillow 9.0+ (image processing)
- ffmpeg (video thumbnails, install via `brew install ffmpeg`)
- macOS built-in: `sips` (HEIC conversion), `osascript` (Photos access)

### Permissions Required
- **Full Disk Access** for Terminal.app (System Settings > Privacy & Security)
- This allows reading the Messages database

---

## Database Schema Notes

Key tables in `chat.db`:
- `chat` - Conversations (ROWID, chat_identifier, display_name)
- `message` - Messages (ROWID, date, is_from_me, text)
- `attachment` - Files (ROWID, filename, mime_type, total_bytes, created_date)
- `chat_message_join` - Links chats to messages
- `message_attachment_join` - Links messages to attachments

**Important:** Apple timestamps are nanoseconds since 2001-01-01 (APPLE_EPOCH = 978307200)

Conversion: `datetime(timestamp/1000000000 + 978307200, 'unixepoch')`

---

## User's Data Profile
- 630,050 total messages (2013-2026)
- 59,202 attachments in database (101.6 GB)
- 62,821 files on disk (112.87 GB) - ~3,600 orphaned files
- 41,464 photos (63 GB)
- 2,199 videos (34.5 GB)
- 62,591 items in Photos library

Top conversations by size:
1. +19083375646: 21.23 GB (8,125 photos, 446 videos)
2. Famsquad: 18.51 GB (5,138 photos, 632 videos)
3. Beercationers: 9.26 GB

---

## Next Steps (Priority Order)

1. **Debug Photos library badges** - Check why green/yellow indicators aren't showing
   - Add console logging to verify cache is populated
   - Check template conditionals for `in_photos == true` vs truthy
   - Consider adding a status endpoint to check cache state

2. **Add loading indicator** - Show "Photos index loading..." in UI until ready

3. **Add summary stats** - Show "X items in Photos (safe to skip), Y items need backup"

4. **Batch operations** - "Select all NOT in Photos" button

---

## How to Run

```bash
cd ~/Desktop/messages_cleaner
python3 app.py
# Open http://127.0.0.1:5000 in browser
```

Terminal should show:
```
============================================================
Messages Attachment Browser
============================================================
Database: /Users/.../Library/Messages/chat.db
Export folder: /Users/.../Desktop/Messages_Backup

Found X conversations in database

Loading Photos library index in background...

Open http://127.0.0.1:5000 in your browser
Press Ctrl+C to stop
============================================================
Indexed 62591 items from Photos library   <-- Wait for this!
```

---

## Migration Notes

To continue on another Mac:
1. Copy entire `messages_cleaner/` folder
2. Install dependencies: `pip3 install flask Pillow`
3. Install ffmpeg: `brew install ffmpeg`
4. Grant Full Disk Access to Terminal
5. Run `python3 app.py`

The app reads from the LOCAL Messages database, so it will show that Mac's messages, not the original Mac's messages (unless using same iCloud account with Messages sync enabled).
