# Claude Code Context - Messages Attachment Browser

## Quick Context for New Session

This is a **local Flask web app** for reviewing Apple Messages attachments before cleanup. User has 122GB of attachments accumulated over 13 years and wants to backup important items before changing Messages retention to 1 year.

## Current Priority Issue

**Photos library badges not displaying.** The feature to show green "In Photos" / yellow "Not in Photos" badges is implemented but not working in UI. Debug this first.

What's implemented:
- `load_photos_library_cache()` in app.py - uses AppleScript to bulk-fetch all 62K filenames from Photos
- `check_photos_library_match()` - checks filename against cache, returns `(True/False/None, note)`
- Template conditionals in conversation.html checking `att.in_photos == true`

Likely issues:
1. Background thread may not complete before page loads
2. Template Jinja2 conditionals may need adjustment (`== true` vs `is true` vs truthy)
3. Cache may be empty set instead of populated

To debug:
```python
# Add to app.py after cache loads:
print(f"Cache size: {len(photos_library_cache)}, sample: {list(photos_library_cache)[:5]}")
```

## Key Files

- `app.py` - Main Flask app, all routes and logic (~600 lines)
- `templates/conversation.html` - Attachment grid with badges and modal
- `templates/index.html` - Conversation list sorted by size
- `PROJECT_STATUS.md` - Full project documentation

## Technical Notes

- Messages DB: `~/Library/Messages/chat.db` (requires Full Disk Access)
- Apple timestamps: nanoseconds since 2001-01-01, convert with `/1000000000 + 978307200`
- Many attachments have `created_date=0`, use message date as fallback
- HEIC thumbnails use macOS `sips` command (Pillow can't handle HEIC)
- Video thumbnails use `ffmpeg`

## User's Goal

Review 59K attachments, identify which are already in Photos library (don't need backup), export the rest to ~/Desktop/Messages_Backup/, then change Messages retention setting.

## Don't Do

- Don't implement delete functionality (too risky)
- Don't modify the Messages database (read-only)
- Don't require additional Python packages beyond Flask/Pillow
