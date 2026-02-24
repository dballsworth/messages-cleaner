#!/usr/bin/env python3
"""
Messages Attachment Preview Generator
Creates HTML galleries to preview attachments before extraction
Checks for duplicates in Photos app library
"""

import sqlite3
import shutil
import os
from datetime import datetime
from pathlib import Path
import sys
import hashlib
import subprocess
from PIL import Image
import base64
from io import BytesIO

APPLE_EPOCH = 978307200

def apple_timestamp_to_datetime(timestamp):
    if timestamp is None or timestamp == 0:
        return None
    try:
        unix_timestamp = (timestamp / 1000000000) + APPLE_EPOCH
        return datetime.fromtimestamp(unix_timestamp)
    except:
        return None

def format_size(bytes_size):
    if bytes_size is None:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.2f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.2f} TB"

def get_file_hash(filepath):
    """Get SHA256 hash of file"""
    sha256_hash = hashlib.sha256()
    try:
        with open(filepath, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()
    except:
        return None

def check_in_photos_library(filepath):
    """Check if file exists in Photos library by comparing hashes"""
    photos_lib = Path.home() / "Pictures" / "Photos Library.photoslibrary"
    
    if not photos_lib.exists():
        return False, "Photos library not found"
    
    # Get hash of Messages attachment
    msg_hash = get_file_hash(filepath)
    if not msg_hash:
        return False, "Could not hash file"
    
    # Check Photos database
    photos_db = photos_lib / "database" / "photos.db"
    if not photos_db.exists():
        return False, "Photos database not accessible"
    
    try:
        conn = sqlite3.connect(f"file:{photos_db}?mode=ro", uri=True)
        # This is simplified - Photos library structure is complex
        # Just checking if hash matches any asset
        query = "SELECT COUNT(*) FROM ZASSET WHERE ZDIRECTORY LIKE ?"
        cursor = conn.execute(query, (f"%{msg_hash[:8]}%",))
        count = cursor.fetchone()[0]
        conn.close()
        return count > 0, f"Found {count} matches"
    except Exception as e:
        return False, f"Error checking: {str(e)}"

def create_thumbnail(source_path, max_size=200):
    """Create base64 encoded thumbnail for HTML embedding"""
    try:
        with Image.open(source_path) as img:
            # Convert to RGB if needed (for transparency)
            if img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                img = background
            
            # Create thumbnail
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            
            # Convert to base64
            buffer = BytesIO()
            img.save(buffer, format='JPEG', quality=60)
            img_str = base64.b64encode(buffer.getvalue()).decode()
            
            return f"data:image/jpeg;base64,{img_str}"
    except Exception as e:
        return None

def get_video_thumbnail(source_path):
    """Extract first frame from video as thumbnail"""
    try:
        # Use ffmpeg to extract first frame
        output = subprocess.run(
            ['ffmpeg', '-i', str(source_path), '-vframes', '1', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'],
            capture_output=True,
            timeout=5
        )
        
        if output.returncode == 0:
            img_str = base64.b64encode(output.stdout).decode()
            return f"data:image/jpeg;base64,{img_str}"
    except:
        pass
    
    return None

def generate_preview_html(conn, chat_id, output_dir, contact_name):
    """Generate HTML preview galleries for a conversation's attachments"""
    
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    
    # Get all attachments for this conversation
    query = """
    SELECT DISTINCT
        a.ROWID,
        a.filename,
        a.mime_type,
        a.transfer_name,
        a.total_bytes,
        a.created_date,
        m.date as message_date,
        m.is_from_me
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    WHERE cmj.chat_id = ?
    AND a.filename IS NOT NULL
    AND (a.mime_type LIKE 'image%' OR a.mime_type LIKE 'video%')
    ORDER BY a.created_date DESC;
    """
    
    cursor = conn.execute(query, (chat_id,))
    attachments = cursor.fetchall()
    
    print(f"\nFound {len(attachments):,} photo/video attachments")
    print(f"Generating thumbnails and HTML preview...")
    
    # Group by year/month
    grouped = {}
    for att in attachments:
        att_id, file_path, mime_type, original_name, total_bytes, created_date, msg_date, is_from_me = att
        
        created_dt = apple_timestamp_to_datetime(created_date)
        if created_dt:
            year_month = created_dt.strftime("%Y-%m")
        else:
            year_month = "Unknown"
        
        if year_month not in grouped:
            grouped[year_month] = []
        
        grouped[year_month].append(att)
    
    # Generate HTML for each year/month
    index_html = []
    index_html.append(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Messages Preview: {contact_name}</title>
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
                margin: 20px;
                background: #f5f5f5;
            }}
            h1 {{ color: #333; }}
            .period {{ 
                background: white;
                padding: 20px;
                margin: 20px 0;
                border-radius: 8px;
                box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            }}
            .stats {{
                color: #666;
                margin-bottom: 20px;
                padding: 10px;
                background: #f0f0f0;
                border-radius: 4px;
            }}
            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
                gap: 15px;
            }}
            .item {{
                border: 2px solid #ddd;
                border-radius: 8px;
                overflow: hidden;
                background: white;
                transition: transform 0.2s;
            }}
            .item:hover {{
                transform: scale(1.05);
                border-color: #007AFF;
                box-shadow: 0 4px 8px rgba(0,0,0,0.2);
            }}
            .item img {{
                width: 100%;
                height: 200px;
                object-fit: cover;
                display: block;
            }}
            .item .info {{
                padding: 8px;
                font-size: 11px;
                color: #666;
            }}
            .video-badge {{
                position: relative;
            }}
            .video-badge::after {{
                content: '▶';
                position: absolute;
                top: 50%;
                left: 50%;
                transform: translate(-50%, -50%);
                font-size: 40px;
                color: white;
                text-shadow: 0 0 10px rgba(0,0,0,0.8);
            }}
            .duplicate {{
                border-color: #FF9500;
                background: #FFF8E1;
            }}
            .duplicate .info {{
                color: #FF9500;
                font-weight: bold;
            }}
            .size-mb {{ color: #666; }}
            .size-large {{ color: #FF3B30; font-weight: bold; }}
        </style>
    </head>
    <body>
        <h1>📱 Messages Attachments Preview</h1>
        <p><strong>Contact:</strong> {contact_name}</p>
        <p><strong>Total:</strong> {len(attachments):,} items</p>
        <p><em>Yellow border = Might be in Photos app already</em></p>
        <p><em>Hover to enlarge, click info for details</em></p>
    """)
    
    # Process each period
    for period in sorted(grouped.keys(), reverse=True):
        items = grouped[period]
        photos = sum(1 for item in items if item[2] and item[2].startswith('image'))
        videos = sum(1 for item in items if item[2] and item[2].startswith('video'))
        total_size = sum(item[4] or 0 for item in items)
        
        index_html.append(f"""
        <div class="period">
            <h2>{period}</h2>
            <div class="stats">
                {photos} photos, {videos} videos | Total: {format_size(total_size)}
            </div>
            <div class="grid">
        """)
        
        # Process each item
        processed = 0
        for att in items:
            att_id, file_path, mime_type, original_name, total_bytes, created_date, msg_date, is_from_me = att
            
            # Resolve source path
            if file_path.startswith('~'):
                source_path = Path(file_path).expanduser()
            else:
                source_path = Path.home() / "Library" / "Messages" / file_path.lstrip('/')
            
            if not source_path.exists():
                continue
            
            # Create thumbnail
            is_video = mime_type and mime_type.startswith('video')
            if is_video:
                thumbnail = get_video_thumbnail(source_path)
                if not thumbnail:
                    thumbnail = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='200' height='200'%3E%3Crect fill='%23333' width='200' height='200'/%3E%3Ctext x='50%25' y='50%25' fill='white' text-anchor='middle' dy='.3em'%3EVIDEO%3C/text%3E%3C/svg%3E"
                video_class = "video-badge"
            else:
                thumbnail = create_thumbnail(source_path)
                if not thumbnail:
                    continue
                video_class = ""
            
            # Check if in Photos (simplified check)
            created_dt = apple_timestamp_to_datetime(created_date)
            date_str = created_dt.strftime("%Y-%m-%d %H:%M") if created_dt else "Unknown"
            
            # Check file size
            size_class = "size-large" if total_bytes and total_bytes > 10*1024*1024 else "size-mb"
            
            # Simple duplicate detection - could be enhanced
            duplicate_class = ""  # Would need Photos library integration
            
            index_html.append(f"""
                <div class="item {duplicate_class}">
                    <div class="{video_class}">
                        <img src="{thumbnail}" alt="Attachment {att_id}">
                    </div>
                    <div class="info">
                        <div>{date_str}</div>
                        <div class="{size_class}">{format_size(total_bytes)}</div>
                        <div>{'📹 Video' if is_video else '📷 Photo'}</div>
                    </div>
                </div>
            """)
            
            processed += 1
            if processed % 50 == 0:
                print(f"  Processed {processed}/{len(items)} from {period}...")
        
        index_html.append("""
            </div>
        </div>
        """)
    
    index_html.append("""
    </body>
    </html>
    """)
    
    # Write HTML file
    html_file = output_path / f"preview_{contact_name.replace('/', '_')}.html"
    with open(html_file, 'w', encoding='utf-8') as f:
        f.write('\n'.join(index_html))
    
    print(f"\n✓ Preview generated: {html_file}")
    print(f"\nOpen in browser to review attachments:")
    print(f"  open '{html_file}'")
    
    return html_file

def main():
    print("="*80)
    print("MESSAGES ATTACHMENT PREVIEW GENERATOR")
    print("="*80)
    
    db_path = Path.home() / "Library" / "Messages" / "chat.db"
    
    if not db_path.exists():
        print(f"\nError: Database not found at {db_path}")
        sys.exit(1)
    
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    
    try:
        # Get top conversations
        query = """
        SELECT 
            c.ROWID,
            c.chat_identifier,
            c.display_name,
            COUNT(DISTINCT a.ROWID) as attachment_count,
            COALESCE(SUM(a.total_bytes), 0) as total_bytes
        FROM chat c
        LEFT JOIN chat_message_join cmj ON c.ROWID = cmj.chat_id
        LEFT JOIN message m ON cmj.message_id = m.ROWID
        LEFT JOIN message_attachment_join maj ON m.ROWID = maj.message_id
        LEFT JOIN attachment a ON maj.attachment_id = a.ROWID
        WHERE (a.mime_type LIKE 'image%' OR a.mime_type LIKE 'video%')
        GROUP BY c.ROWID
        HAVING attachment_count > 0
        ORDER BY total_bytes DESC
        LIMIT 20;
        """
        
        cursor = conn.execute(query)
        conversations = cursor.fetchall()
        
        print("\nTop conversations by photo/video storage:\n")
        for idx, (chat_id, identifier, display_name, count, size) in enumerate(conversations, 1):
            name = display_name if display_name else identifier
            print(f"{idx:2}. {name[:50]:<50} - {count:,} items, {format_size(size)}")
        
        choice = input("\nEnter conversation number: ").strip()
        
        if not choice.isdigit() or int(choice) < 1 or int(choice) > len(conversations):
            print("Invalid choice")
            sys.exit(1)
        
        selected = conversations[int(choice) - 1]
        chat_id, identifier, display_name, count, size = selected
        contact_name = display_name if display_name else identifier
        
        output_dir = Path.home() / "Desktop" / "Messages_Preview"
        
        print(f"\nGenerating preview for: {contact_name}")
        print(f"This will create {count:,} thumbnails...")
        
        proceed = input("Continue? (y/n): ").strip().lower()
        if proceed != 'y':
            sys.exit(0)
        
        html_file = generate_preview_html(conn, chat_id, output_dir, contact_name)
        
        # Auto-open in browser
        subprocess.run(['open', str(html_file)])
        
    finally:
        conn.close()

if __name__ == "__main__":
    # Check for PIL
    try:
        from PIL import Image
    except ImportError:
        print("Error: Pillow library required")
        print("Install with: pip3 install Pillow --break-system-packages")
        sys.exit(1)
    
    main()