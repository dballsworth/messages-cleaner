#!/usr/bin/env python3
"""
Messages Attachment Browser - Local Web App
Browse, preview, and backup attachments from Apple Messages before cleanup.
"""

import sqlite3
import os
import hashlib
import shutil
from datetime import datetime
from pathlib import Path
from io import BytesIO
import base64
import subprocess

from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for

app = Flask(__name__)

# Configuration
APPLE_EPOCH = 978307200
DB_PATH = Path.home() / "Library" / "Messages" / "chat.db"
ATTACHMENTS_DIR = Path.home() / "Library" / "Messages" / "Attachments"
PHOTOS_LIBRARY = Path.home() / "Pictures" / "Photos Library.photoslibrary"
EXPORT_DIR = Path.home() / "Desktop" / "Messages_Backup"

# Cache for thumbnails (in-memory, cleared on restart)
thumbnail_cache = {}


def get_db():
    """Get read-only connection to Messages database."""
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        # Test the connection
        conn.execute("SELECT 1 FROM chat LIMIT 1")
        return conn
    except sqlite3.DatabaseError as e:
        if "authorization denied" in str(e):
            raise RuntimeError(
                "Cannot access Messages database. "
                "Please grant Full Disk Access to Terminal:\n"
                "  System Settings > Privacy & Security > Full Disk Access\n"
                "  Add and enable Terminal.app, then restart Terminal."
            )
        raise


def apple_timestamp_to_datetime(timestamp):
    """Convert Apple's nanosecond timestamp to datetime."""
    if timestamp is None or timestamp == 0:
        return None
    try:
        unix_timestamp = (timestamp / 1000000000) + APPLE_EPOCH
        return datetime.fromtimestamp(unix_timestamp)
    except:
        return None


def format_size(bytes_size):
    """Convert bytes to human-readable format."""
    if bytes_size is None or bytes_size == 0:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} TB"


def resolve_attachment_path(file_path):
    """Resolve attachment path to actual filesystem location."""
    if not file_path:
        return None
    if file_path.startswith('~'):
        return Path(file_path).expanduser()
    elif file_path.startswith('/'):
        # Could be absolute or relative to Messages folder
        if Path(file_path).exists():
            return Path(file_path)
        return Path.home() / "Library" / "Messages" / file_path.lstrip('/')
    return ATTACHMENTS_DIR / file_path


# Global cache for Photos library filenames
photos_library_cache = None
photos_cache_loading = False


def load_photos_library_cache():
    """Load all filenames from Photos library using AppleScript (run once at startup)."""
    global photos_library_cache, photos_cache_loading

    if photos_library_cache is not None or photos_cache_loading:
        return

    photos_cache_loading = True
    print("Loading Photos library index (this may take 30-60 seconds)...")

    try:
        # Check if Photos is currently running
        check_running = subprocess.run(
            ['osascript', '-e',
             'tell application "System Events" to return (name of every process) contains "Photos"'],
            capture_output=True, text=True, timeout=10
        )
        photos_running = check_running.stdout.strip().lower() == 'true'

        if not photos_running:
            print("WARNING: Photos app is not running. Launching it now (may take a few seconds)...")
            subprocess.run(['open', '-a', 'Photos'], timeout=10)
            import time
            time.sleep(5)  # Give Photos time to open before querying

        # Get ALL filenames in one call (much faster than iterating)
        result = subprocess.run(
            ['osascript', '-e', 'tell application "Photos" to return filename of every media item'],
            capture_output=True,
            text=True,
            timeout=120  # 2 minute timeout
        )

        if result.returncode == 0 and result.stdout.strip():
            # Parse AppleScript list output: "name1, name2, name3"
            names = result.stdout.strip().split(", ")
            # Store as set of lowercase stems for fast lookup
            photos_library_cache = set()
            for name in names:
                name = name.strip()
                if name:
                    # Store both full name and stem (without extension)
                    photos_library_cache.add(name.lower())
                    stem = Path(name).stem.lower()
                    photos_library_cache.add(stem)

            print(f"Indexed {len(names)} items from Photos library ({len(photos_library_cache)} unique entries in cache)")
            print(f"Sample entries: {list(photos_library_cache)[:5]}")
        else:
            photos_library_cache = set()
            stderr = result.stderr.strip() if result.stderr else ''
            print(f"Could not load Photos library (empty or error). returncode={result.returncode} stderr={stderr}")

    except subprocess.TimeoutExpired:
        print("Photos library indexing timed out - skipping")
        photos_library_cache = set()
    except Exception as e:
        print(f"Error loading Photos library: {e}")
        photos_library_cache = set()

    photos_cache_loading = False


def check_photos_library_match(filename, created_date):
    """
    Check if file exists in Photos library by filename.
    Uses cached index for fast lookups.
    """
    global photos_library_cache

    if not filename:
        return False, "No filename"

    # If cache not loaded yet, return uncertain
    if photos_library_cache is None:
        return None, "Photos index loading..."

    # Check against cache
    name_lower = filename.lower()
    stem_lower = Path(filename).stem.lower()

    if name_lower in photos_library_cache or stem_lower in photos_library_cache:
        return True, "Found in Photos library"

    return False, "Not in Photos"


def create_thumbnail_base64(source_path, max_size=150):
    """Create base64 thumbnail for embedding in HTML."""
    if not source_path or not source_path.exists():
        return None

    cache_key = f"{source_path}:{max_size}"
    if cache_key in thumbnail_cache:
        return thumbnail_cache[cache_key]

    # For HEIC files, use macOS sips to convert first
    suffix = source_path.suffix.lower()
    if suffix in ('.heic', '.heif'):
        return create_heic_thumbnail(source_path, max_size)

    try:
        from PIL import Image

        with Image.open(source_path) as img:
            # Handle various image modes
            if img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                if img.mode == 'RGBA':
                    background.paste(img, mask=img.split()[-1])
                else:
                    background.paste(img)
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

            buffer = BytesIO()
            img.save(buffer, format='JPEG', quality=60)
            result = f"data:image/jpeg;base64,{base64.b64encode(buffer.getvalue()).decode()}"
            thumbnail_cache[cache_key] = result
            return result
    except Exception as e:
        # Fallback: try sips for any image macOS can handle
        return create_heic_thumbnail(source_path, max_size)


def create_heic_thumbnail(source_path, max_size=150):
    """Use macOS sips command to create thumbnail from HEIC or other formats."""
    cache_key = f"sips:{source_path}:{max_size}"
    if cache_key in thumbnail_cache:
        return thumbnail_cache[cache_key]

    import tempfile
    tmp_path = None
    try:
        # sips can't write to /dev/stdout, need a real temp file
        fd, tmp_path = tempfile.mkstemp(suffix='.jpg')
        os.close(fd)
        result = subprocess.run(
            ['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '60',
             '-Z', str(max_size), str(source_path), '--out', tmp_path],
            capture_output=True,
            timeout=10
        )
        if result.returncode == 0 and os.path.getsize(tmp_path) > 0:
            with open(tmp_path, 'rb') as f:
                thumb = f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode()}"
            thumbnail_cache[cache_key] = thumb
            return thumb
    except Exception:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    return None


def get_video_thumbnail_base64(source_path, max_size=150):
    """Extract thumbnail from video using ffmpeg."""
    if not source_path or not source_path.exists():
        return None

    cache_key = f"video:{source_path}:{max_size}"
    if cache_key in thumbnail_cache:
        return thumbnail_cache[cache_key]

    try:
        result = subprocess.run(
            ['ffmpeg', '-i', str(source_path), '-vframes', '1', '-vf', f'scale={max_size}:-1',
             '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'],
            capture_output=True,
            timeout=10
        )
        if result.returncode == 0 and result.stdout:
            thumb = f"data:image/jpeg;base64,{base64.b64encode(result.stdout).decode()}"
            thumbnail_cache[cache_key] = thumb
            return thumb
    except:
        pass
    return None


@app.route('/photos_cache_status')
def photos_cache_status():
    """API endpoint to check Photos library cache loading status."""
    if photos_cache_loading:
        return jsonify({'status': 'loading', 'count': 0})
    elif photos_library_cache is None:
        return jsonify({'status': 'loading', 'count': 0})
    else:
        return jsonify({'status': 'ready', 'count': len(photos_library_cache)})


@app.route('/debug_photos')
def debug_photos():
    """Debug endpoint to inspect Photos library cache state."""
    if photos_cache_loading:
        status = 'loading'
        sample = []
        count = 0
    elif photos_library_cache is None:
        status = 'not_started'
        sample = []
        count = 0
    else:
        status = 'ready'
        count = len(photos_library_cache)
        all_entries = list(photos_library_cache)
        sample = all_entries[:20]

    html = f"""
    <html><head><title>Photos Cache Debug</title>
    <style>body{{font-family:monospace;padding:20px;}} pre{{background:#f5f5f5;padding:10px;border-radius:4px;}}</style>
    </head><body>
    <h2>Photos Cache Debug</h2>
    <p><b>Status:</b> {status}</p>
    <p><b>Total entries in cache:</b> {count} (each photo stored twice: full name + stem)</p>
    <p><b>Estimated unique photos:</b> {count // 2 if count > 0 else 0}</p>
    <h3>Sample entries (first 20):</h3>
    <pre>{chr(10).join(sample) if sample else '(none)'}</pre>
    <p><a href="/">Back to home</a></p>
    </body></html>
    """
    return html


@app.route('/')
def index():
    """Main page - list conversations by attachment size."""
    conn = get_db()

    # Get conversations with attachment stats
    query = """
    SELECT
        c.ROWID,
        c.chat_identifier,
        c.display_name,
        COUNT(DISTINCT m.ROWID) as message_count,
        COUNT(DISTINCT a.ROWID) as attachment_count,
        SUM(CASE WHEN a.mime_type LIKE 'image%' THEN 1 ELSE 0 END) as photo_count,
        SUM(CASE WHEN a.mime_type LIKE 'video%' THEN 1 ELSE 0 END) as video_count,
        COALESCE(SUM(a.total_bytes), 0) as total_bytes,
        MAX(m.date) as last_message
    FROM chat c
    LEFT JOIN chat_message_join cmj ON c.ROWID = cmj.chat_id
    LEFT JOIN message m ON cmj.message_id = m.ROWID
    LEFT JOIN message_attachment_join maj ON m.ROWID = maj.message_id
    LEFT JOIN attachment a ON maj.attachment_id = a.ROWID
        AND a.hide_attachment = 0
        AND a.is_sticker = 0
    GROUP BY c.ROWID
    HAVING attachment_count > 0
    ORDER BY total_bytes DESC;
    """

    cursor = conn.execute(query)
    conversations = []
    total_size = 0

    for row in cursor.fetchall():
        chat_id, identifier, display_name, msg_count, att_count, photos, videos, size, last_msg = row
        name = display_name if display_name else identifier
        last_date = apple_timestamp_to_datetime(last_msg)

        conversations.append({
            'id': chat_id,
            'name': name or 'Unknown',
            'messages': msg_count or 0,
            'attachments': att_count or 0,
            'photos': photos or 0,
            'videos': videos or 0,
            'size': size or 0,
            'size_formatted': format_size(size),
            'last_message': last_date.strftime('%Y-%m-%d') if last_date else 'Unknown'
        })
        total_size += size or 0

    conn.close()

    return render_template('index.html',
                         conversations=conversations,
                         total_size=format_size(total_size),
                         total_conversations=len(conversations))


@app.route('/conversation/<int:chat_id>')
def conversation(chat_id):
    """View attachments for a specific conversation."""
    cache_status = f"Photos cache: {len(photos_library_cache)} items" if photos_library_cache is not None else "Photos cache: still loading"
    print(f"[conversation/{chat_id}] {cache_status}")
    page = request.args.get('page', 1, type=int)
    per_page = 50
    filter_type = request.args.get('type', 'all')  # all, photo, video
    year = request.args.get('year', None, type=int)
    photos_filter = request.args.get('photos', '')  # '', 'not_in' to show only items not in Photos
    min_size = request.args.get('min_size', 0, type=int)  # minimum file size in bytes
    dedup = request.args.get('dedup', '')  # 'on' to hide duplicates

    conn = get_db()

    # Get conversation info
    conv_query = """
    SELECT chat_identifier, display_name FROM chat WHERE ROWID = ?
    """
    conv_row = conn.execute(conv_query, (chat_id,)).fetchone()
    if not conv_row:
        conn.close()
        return "Conversation not found", 404

    conv_name = conv_row[1] if conv_row[1] else conv_row[0]

    # Build attachment query with filters
    # Always exclude hidden attachments (link preview blobs) and stickers
    base_filter = "AND a.hide_attachment = 0 AND a.is_sticker = 0"

    type_filter = ""
    if filter_type == 'photo':
        type_filter = "AND a.mime_type LIKE 'image%'"
    elif filter_type == 'video':
        type_filter = "AND a.mime_type LIKE 'video%'"

    size_filter = ""
    if min_size > 0:
        size_filter = f"AND a.total_bytes >= {min_size}"

    # Use message date for year filter (more reliable than attachment created_date)
    year_filter = ""
    if year:
        year_filter = f"AND strftime('%Y', datetime(m.date/1000000000 + {APPLE_EPOCH}, 'unixepoch')) = '{year}'"

    # When filtering by photos status or deduplicating, we need to fetch all rows
    # and process in Python since these checks can't be done in SQL
    needs_python_filter = (photos_filter == 'not_in' and photos_library_cache is not None) or dedup == 'on'

    if not needs_python_filter:
        # Standard path: count and paginate in SQL
        count_query = f"""
        SELECT COUNT(DISTINCT a.ROWID)
        FROM attachment a
        JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
        JOIN message m ON maj.message_id = m.ROWID
        JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
        WHERE cmj.chat_id = ?
        AND a.filename IS NOT NULL
        {base_filter}
        {type_filter}
        {size_filter}
        {year_filter}
        """
        total = conn.execute(count_query, (chat_id,)).fetchone()[0]

    # Get attachments — fetch all rows when filtering in Python, otherwise paginate in SQL
    offset = (page - 1) * per_page
    pagination_clause = "" if needs_python_filter else f"LIMIT {per_page} OFFSET {offset}"
    query = f"""
    SELECT DISTINCT
        a.ROWID,
        a.filename,
        a.mime_type,
        a.transfer_name,
        a.total_bytes,
        COALESCE(NULLIF(a.created_date, 0), m.date) as effective_date,
        m.is_from_me
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    WHERE cmj.chat_id = ?
    AND a.filename IS NOT NULL
    {base_filter}
    {type_filter}
    {size_filter}
    {year_filter}
    ORDER BY effective_date DESC
    {pagination_clause}
    """

    cursor = conn.execute(query, (chat_id,))
    attachments = []

    for row in cursor.fetchall():
        att_id, file_path, mime_type, original_name, size, effective_date, is_from_me = row

        source_path = resolve_attachment_path(file_path)
        exists = source_path and source_path.exists()
        created_dt = apple_timestamp_to_datetime(effective_date)

        is_photo = mime_type and mime_type.startswith('image')
        is_video = mime_type and mime_type.startswith('video')

        # Check if might be in Photos
        in_photos, photos_note = check_photos_library_match(original_name, created_dt)

        # Apply photos filter
        if needs_python_filter and in_photos is not False:
            continue

        attachments.append({
            'id': att_id,
            'path': str(source_path) if source_path else None,
            'exists': exists,
            'name': original_name or Path(file_path).name if file_path else 'Unknown',
            'mime_type': mime_type,
            'is_photo': is_photo,
            'is_video': is_video,
            'size': size or 0,
            'size_formatted': format_size(size),
            'date': created_dt.strftime('%Y-%m-%d %H:%M') if created_dt else 'Unknown',
            'year': created_dt.year if created_dt else None,
            'is_from_me': is_from_me,
            'in_photos': in_photos,
            'photos_note': photos_note
        })

    # Deduplicate by (filename, size) — keeps the first occurrence
    if dedup == 'on':
        seen = set()
        unique = []
        for att in attachments:
            key = (att['name'], att['size'])
            if key not in seen:
                seen.add(key)
                unique.append(att)
        attachments = unique

    # When filtering in Python, paginate the results ourselves
    if needs_python_filter:
        total = len(attachments)
        attachments = attachments[offset:offset + per_page]

    # Compute per-page Photos status counts
    photos_page_stats = {
        'in_photos': sum(1 for a in attachments if a['in_photos'] is True),
        'not_in_photos': sum(1 for a in attachments if a['in_photos'] is False),
        'loading': sum(1 for a in attachments if a['in_photos'] is None),
        'cache_ready': photos_library_cache is not None,
    }

    # Get available years for filtering (use message date, more reliable)
    years_query = f"""
    SELECT DISTINCT strftime('%Y', datetime(m.date/1000000000 + {APPLE_EPOCH}, 'unixepoch')) as year
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    WHERE cmj.chat_id = ?
    AND a.filename IS NOT NULL
    {base_filter}
    AND m.date > 0
    ORDER BY year DESC
    """
    years = [r[0] for r in conn.execute(years_query, (chat_id,)).fetchall() if r[0]]

    # Get summary stats
    stats_query = f"""
    SELECT
        COUNT(DISTINCT a.ROWID) as total,
        SUM(CASE WHEN a.mime_type LIKE 'image%' THEN 1 ELSE 0 END) as photos,
        SUM(CASE WHEN a.mime_type LIKE 'video%' THEN 1 ELSE 0 END) as videos,
        COALESCE(SUM(a.total_bytes), 0) as size
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    WHERE cmj.chat_id = ?
    AND a.filename IS NOT NULL
    {base_filter}
    """
    stats = conn.execute(stats_query, (chat_id,)).fetchone()

    conn.close()

    total_pages = (total + per_page - 1) // per_page

    return render_template('conversation.html',
                         chat_id=chat_id,
                         name=conv_name,
                         attachments=attachments,
                         page=page,
                         total_pages=total_pages,
                         total=total,
                         per_page=per_page,
                         filter_type=filter_type,
                         photos_filter=photos_filter,
                         min_size=min_size,
                         dedup=dedup,
                         year=year,
                         years=years,
                         photos_page_stats=photos_page_stats,
                         stats={
                             'total': stats[0] or 0,
                             'photos': stats[1] or 0,
                             'videos': stats[2] or 0,
                             'size': format_size(stats[3])
                         })


@app.route('/thumbnail/<int:att_id>')
def thumbnail(att_id):
    """Generate and serve thumbnail for an attachment."""
    conn = get_db()
    query = "SELECT filename, mime_type FROM attachment WHERE ROWID = ?"
    row = conn.execute(query, (att_id,)).fetchone()
    conn.close()

    if not row:
        return "", 404

    file_path, mime_type = row
    source_path = resolve_attachment_path(file_path)

    if not source_path or not source_path.exists():
        return "", 404

    is_video = mime_type and mime_type.startswith('video')

    if is_video:
        thumb = get_video_thumbnail_base64(source_path)
    else:
        thumb = create_thumbnail_base64(source_path)

    if thumb:
        return jsonify({'thumbnail': thumb})
    return "", 404


@app.route('/preview/<int:att_id>')
def preview(att_id):
    """Serve full-size preview of an attachment."""
    conn = get_db()
    query = "SELECT filename, mime_type FROM attachment WHERE ROWID = ?"
    row = conn.execute(query, (att_id,)).fetchone()
    conn.close()

    if not row:
        return "Not found", 404

    file_path, mime_type = row
    source_path = resolve_attachment_path(file_path)

    if not source_path or not source_path.exists():
        return "File not found on disk", 404

    return send_file(source_path, mimetype=mime_type)


@app.route('/export', methods=['POST'])
def export_attachments():
    """Export selected attachments to backup folder."""
    data = request.get_json()
    attachment_ids = data.get('ids', [])

    if not attachment_ids:
        return jsonify({'error': 'No attachments selected'}), 400

    # Create export directory
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    export_path = EXPORT_DIR / f"export_{timestamp}"
    export_path.mkdir(parents=True, exist_ok=True)

    conn = get_db()
    exported = 0
    errors = []

    for att_id in attachment_ids:
        # Get attachment with message date as fallback
        query = """
        SELECT a.filename, a.transfer_name, COALESCE(NULLIF(a.created_date, 0), m.date) as eff_date
        FROM attachment a
        JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
        JOIN message m ON maj.message_id = m.ROWID
        WHERE a.ROWID = ?
        LIMIT 1
        """
        row = conn.execute(query, (att_id,)).fetchone()

        if not row:
            errors.append(f"Attachment {att_id} not found in database")
            continue

        file_path, original_name, effective_date = row
        source_path = resolve_attachment_path(file_path)

        if not source_path or not source_path.exists():
            errors.append(f"File not found: {original_name or file_path}")
            continue

        # Create destination filename with date prefix
        created_dt = apple_timestamp_to_datetime(effective_date)
        date_prefix = created_dt.strftime('%Y%m%d_') if created_dt else ''
        dest_name = original_name or source_path.name
        dest_path = export_path / f"{date_prefix}{dest_name}"

        # Handle duplicates
        counter = 1
        while dest_path.exists():
            stem = dest_path.stem
            suffix = dest_path.suffix
            dest_path = export_path / f"{stem}_{counter}{suffix}"
            counter += 1

        try:
            shutil.copy2(source_path, dest_path)
            exported += 1
        except Exception as e:
            errors.append(f"Failed to copy {dest_name}: {str(e)}")

    conn.close()

    return jsonify({
        'exported': exported,
        'errors': errors,
        'path': str(export_path)
    })


@app.route('/export-conversation/<int:chat_id>', methods=['POST'])
def export_conversation(chat_id):
    """Export all attachments from a conversation, honoring all active filters."""
    data = request.get_json() or {}
    filter_type = data.get('type', 'all')
    year = data.get('year', None)
    min_size = data.get('min_size', 0) or 0
    photos_filter = data.get('photos', '')

    conn = get_db()

    # Get conversation name
    conv_row = conn.execute("SELECT display_name, chat_identifier FROM chat WHERE ROWID = ?", (chat_id,)).fetchone()
    conv_name = (conv_row[0] or conv_row[1] or 'unknown').replace('/', '_').replace(':', '_')[:50]

    # Build query with same filters as conversation view
    type_filter = ""
    if filter_type == 'photo':
        type_filter = "AND a.mime_type LIKE 'image%'"
    elif filter_type == 'video':
        type_filter = "AND a.mime_type LIKE 'video%'"

    year_filter = ""
    if year:
        year_filter = f"AND strftime('%Y', datetime(m.date/1000000000 + {APPLE_EPOCH}, 'unixepoch')) = '{year}'"

    size_filter = ""
    if min_size > 0:
        size_filter = f"AND a.total_bytes >= {int(min_size)}"

    query = f"""
    SELECT DISTINCT a.ROWID, a.transfer_name
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    WHERE cmj.chat_id = ?
    AND a.filename IS NOT NULL
    AND a.hide_attachment = 0
    AND a.is_sticker = 0
    {type_filter}
    {year_filter}
    {size_filter}
    """

    rows = conn.execute(query, (chat_id,)).fetchall()
    conn.close()

    # Apply Photos filter in Python (requires cache)
    if photos_filter == 'not_in' and photos_library_cache is not None:
        ids = [r[0] for r in rows if not check_photos_library_match(r[1], None)[0]]
    else:
        ids = [r[0] for r in rows]

    if not ids:
        return jsonify({'error': 'No attachments to export'}), 400

    # Create export directory with conversation name
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    export_path = EXPORT_DIR / f"{conv_name}_{timestamp}"
    export_path.mkdir(parents=True, exist_ok=True)

    # Reuse export logic
    conn = get_db()
    exported = 0
    errors = []

    for att_id in ids:
        # Get attachment with message date as fallback
        query = """
        SELECT a.filename, a.transfer_name, COALESCE(NULLIF(a.created_date, 0), m.date) as eff_date
        FROM attachment a
        JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
        JOIN message m ON maj.message_id = m.ROWID
        WHERE a.ROWID = ?
        LIMIT 1
        """
        row = conn.execute(query, (att_id,)).fetchone()

        if not row:
            continue

        file_path, original_name, effective_date = row
        source_path = resolve_attachment_path(file_path)

        if not source_path or not source_path.exists():
            continue

        created_dt = apple_timestamp_to_datetime(effective_date)
        date_prefix = created_dt.strftime('%Y%m%d_') if created_dt else ''
        dest_name = original_name or source_path.name
        dest_path = export_path / f"{date_prefix}{dest_name}"

        counter = 1
        while dest_path.exists():
            stem = dest_path.stem
            suffix = dest_path.suffix
            dest_path = export_path / f"{stem}_{counter}{suffix}"
            counter += 1

        try:
            shutil.copy2(source_path, dest_path)
            exported += 1
        except Exception as e:
            errors.append(str(e))

    conn.close()

    return jsonify({
        'exported': exported,
        'total': len(ids),
        'errors': errors[:10],  # Limit error messages
        'path': str(export_path)
    })


if __name__ == '__main__':
    import sys
    import threading

    print("=" * 60)
    print("Messages Attachment Browser")
    print("=" * 60)
    print(f"Database: {DB_PATH}")
    print(f"Export folder: {EXPORT_DIR}")
    print()

    # Check database access before starting
    try:
        conn = get_db()
        count = conn.execute("SELECT COUNT(*) FROM chat").fetchone()[0]
        conn.close()
        print(f"Found {count} conversations in database")
    except RuntimeError as e:
        print(f"\nERROR: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\nERROR accessing database: {e}")
        sys.exit(1)

    # Load Photos library cache in background thread
    print()
    print("Loading Photos library index in background...")
    photos_thread = threading.Thread(target=load_photos_library_cache, daemon=True)
    photos_thread.start()

    print()
    print("Open http://127.0.0.1:5000 in your browser")
    print("Press Ctrl+C to stop")
    print("=" * 60)
    app.run(debug=False, port=5000)
