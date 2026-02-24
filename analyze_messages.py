#!/usr/bin/env python3
"""
Messages Database Analyzer - Enhanced Version
Analyzes Apple Messages chat.db to identify cleanup opportunities
Includes filesystem verification and iCloud breakdown
Safe read-only analysis - makes no modifications
"""

import sqlite3
import os
from datetime import datetime, timedelta
from pathlib import Path
import sys
import subprocess

# Apple's epoch starts at 2001-01-01
APPLE_EPOCH = 978307200

def apple_timestamp_to_datetime(timestamp):
    """Convert Apple's timestamp to readable datetime"""
    if timestamp is None or timestamp == 0:
        return None
    try:
        # Apple timestamps are in nanoseconds since 2001
        unix_timestamp = (timestamp / 1000000000) + APPLE_EPOCH
        return datetime.fromtimestamp(unix_timestamp)
    except:
        return None

def format_size(bytes_size):
    """Convert bytes to human-readable format"""
    if bytes_size is None:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.2f} {unit}"
        bytes_size /= 1024.0

def get_db_path():
    """Get the Messages database path"""
    home = Path.home()
    db_path = home / "Library" / "Messages" / "chat.db"
    return db_path

def get_directory_size(path):
    """Get total size of directory using du command"""
    try:
        result = subprocess.run(
            ['du', '-sk', str(path)],
            capture_output=True,
            text=True,
            check=True
        )
        # du -sk returns size in KB
        size_kb = int(result.stdout.split()[0])
        return size_kb * 1024  # Convert to bytes
    except:
        return 0

def count_files_in_directory(path):
    """Count total files in directory"""
    try:
        result = subprocess.run(
            ['find', str(path), '-type', 'f'],
            capture_output=True,
            text=True,
            check=True
        )
        lines = result.stdout.strip().split('\n')
        return len([l for l in lines if l])  # Filter empty lines
    except:
        return 0

def analyze_messages_by_year(conn):
    """Analyze message distribution by year"""
    print("\n" + "="*80)
    print("MESSAGE DISTRIBUTION BY YEAR")
    print("="*80)
    
    query = """
    SELECT 
        CASE 
            WHEN date = 0 THEN 'Unknown'
            ELSE strftime('%Y', datetime(date/1000000000 + 978307200, 'unixepoch'))
        END as year,
        COUNT(*) as message_count,
        SUM(CASE WHEN is_from_me = 1 THEN 1 ELSE 0 END) as sent,
        SUM(CASE WHEN is_from_me = 0 THEN 1 ELSE 0 END) as received,
        SUM(CASE WHEN cache_has_attachments = 1 THEN 1 ELSE 0 END) as with_attachments,
        ROUND(COALESCE(SUM(LENGTH(text)), 0)/1024.0/1024.0, 2) as text_mb
    FROM message
    GROUP BY year
    ORDER BY year;
    """
    
    cursor = conn.execute(query)
    rows = cursor.fetchall()
    
    total_messages = 0
    print(f"\n{'Year':<10} {'Messages':>12} {'Sent':>12} {'Received':>12} {'Attachments':>12} {'Text Size':>12}")
    print("-" * 80)
    
    for row in rows:
        year, count, sent, received, attachments, text_mb = row
        total_messages += count
        year_str = str(year) if year else 'Unknown'
        sent_val = sent if sent else 0
        received_val = received if received else 0
        attachments_val = attachments if attachments else 0
        text_mb_val = text_mb if text_mb else 0.0
        
        print(f"{year_str:<10} {count:>12,} {sent_val:>12,} {received_val:>12,} {attachments_val:>12,} {text_mb_val:>10.2f} MB")
    
    print("-" * 80)
    print(f"{'TOTAL':<10} {total_messages:>12,}")
    
    return rows

def analyze_top_conversations(conn, limit=25):
    """Analyze top conversations by message count"""
    print("\n" + "="*80)
    print(f"TOP {limit} CONVERSATIONS BY MESSAGE COUNT")
    print("="*80)
    
    query = """
    SELECT 
        c.ROWID,
        c.chat_identifier,
        c.display_name,
        COUNT(m.ROWID) as message_count,
        MAX(m.date) as last_message_date,
        SUM(CASE WHEN m.cache_has_attachments = 1 THEN 1 ELSE 0 END) as attachment_count,
        ROUND(COALESCE(SUM(LENGTH(m.text)), 0)/1024.0/1024.0, 2) as text_mb
    FROM message m
    JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
    JOIN chat c ON cmj.chat_id = c.ROWID
    GROUP BY c.ROWID
    ORDER BY message_count DESC
    LIMIT ?;
    """
    
    cursor = conn.execute(query, (limit,))
    rows = cursor.fetchall()
    
    print(f"\n{'#':<4} {'Messages':>10} {'Attachments':>12} {'Text Size':>12} {'Last Message':<20} {'Contact/Group'}")
    print("-" * 120)
    
    for idx, row in enumerate(rows, 1):
        chat_rowid, identifier, display_name, count, last_date, attachments, text_mb = row
        last_msg = apple_timestamp_to_datetime(last_date)
        last_str = last_msg.strftime("%Y-%m-%d %H:%M") if last_msg else "Unknown"
        
        # Clean up identifier for display
        name = display_name if display_name else identifier
        if name is None:
            name = identifier if identifier else "Unknown"
        
        # Truncate long names
        name_str = str(name)
        name_str = name_str[:50] + "..." if len(name_str) > 50 else name_str
        
        attachments_val = attachments if attachments else 0
        text_mb_val = text_mb if text_mb else 0.0
        
        print(f"{idx:<4} {count:>10,} {attachments_val:>12,} {text_mb_val:>10.2f} MB {last_str:<20} {name_str}")
    
    return rows

def analyze_top_conversations_by_attachment_size(conn, limit=25):
    """Analyze top conversations by attachment storage"""
    print("\n" + "="*80)
    print(f"TOP {limit} CONVERSATIONS BY ATTACHMENT SIZE")
    print("="*80)
    
    query = """
    SELECT 
        c.ROWID,
        c.chat_identifier,
        c.display_name,
        COUNT(DISTINCT m.ROWID) as message_count,
        COUNT(DISTINCT a.ROWID) as attachment_count,
        SUM(CASE WHEN a.mime_type LIKE 'image%' THEN 1 ELSE 0 END) as photos,
        SUM(CASE WHEN a.mime_type LIKE 'video%' THEN 1 ELSE 0 END) as videos,
        COALESCE(SUM(a.total_bytes), 0) as total_bytes,
        COALESCE(SUM(CASE WHEN a.mime_type LIKE 'image%' THEN a.total_bytes ELSE 0 END), 0) as photo_bytes,
        COALESCE(SUM(CASE WHEN a.mime_type LIKE 'video%' THEN a.total_bytes ELSE 0 END), 0) as video_bytes
    FROM chat c
    LEFT JOIN chat_message_join cmj ON c.ROWID = cmj.chat_id
    LEFT JOIN message m ON cmj.message_id = m.ROWID
    LEFT JOIN message_attachment_join maj ON m.ROWID = maj.message_id
    LEFT JOIN attachment a ON maj.attachment_id = a.ROWID
    GROUP BY c.ROWID
    HAVING attachment_count > 0
    ORDER BY total_bytes DESC
    LIMIT ?;
    """
    
    cursor = conn.execute(query, (limit,))
    rows = cursor.fetchall()
    
    print(f"\n{'#':<4} {'Messages':>10} {'Photos':>10} {'Videos':>10} {'Total Size':>12} {'Contact/Group'}")
    print("-" * 100)
    
    for idx, row in enumerate(rows, 1):
        chat_rowid, identifier, display_name, msg_count, att_count, photos, videos, total_bytes, photo_bytes, video_bytes = row
        
        name = display_name if display_name else identifier
        if name is None:
            name = identifier if identifier else "Unknown"
        name_str = str(name)[:50]
        
        photos_val = photos if photos else 0
        videos_val = videos if videos else 0
        
        print(f"{idx:<4} {msg_count:>10,} {photos_val:>10,} {videos_val:>10,} {format_size(total_bytes):>12} {name_str}")
    
    print(f"\nNote: Use these conversation identifiers with the extraction script to save attachments.")
    return rows

def analyze_attachments(conn):
    """Analyze attachment storage with photo/video breakdown"""
    print("\n" + "="*80)
    print("ATTACHMENT ANALYSIS")
    print("="*80)
    
    # Overall stats
    query = """
    SELECT 
        COUNT(*) as total_attachments,
        COALESCE(SUM(total_bytes), 0) as total_bytes,
        COALESCE(AVG(total_bytes), 0) as avg_bytes,
        COALESCE(MAX(total_bytes), 0) as max_bytes
    FROM attachment
    WHERE total_bytes IS NOT NULL;
    """
    
    cursor = conn.execute(query)
    row = cursor.fetchone()
    total_count, total_bytes, avg_bytes, max_bytes = row
    
    print(f"\nTotal Attachments (in database): {total_count:,}")
    print(f"Total Storage (per database): {format_size(total_bytes)}")
    print(f"Average Size: {format_size(avg_bytes)}")
    print(f"Largest File: {format_size(max_bytes)}")
    
    # By type with detailed photo/video breakdown
    query = """
    SELECT 
        CASE 
            WHEN mime_type LIKE 'image%' THEN 'Photos'
            WHEN mime_type LIKE 'video%' THEN 'Videos'
            WHEN mime_type LIKE 'audio%' THEN 'Audio'
            WHEN mime_type LIKE 'application/pdf%' THEN 'PDFs'
            ELSE 'Other'
        END as type,
        COUNT(*) as count,
        COALESCE(SUM(total_bytes), 0) as total_bytes,
        COALESCE(AVG(total_bytes), 0) as avg_bytes
    FROM attachment
    WHERE total_bytes IS NOT NULL
    GROUP BY type
    ORDER BY total_bytes DESC;
    """
    
    cursor = conn.execute(query)
    rows = cursor.fetchall()
    
    print(f"\n{'Type':<15} {'Count':>12} {'Total Size':>15} {'Avg Size':>12}")
    print("-" * 60)
    for row in rows:
        type_name, count, size, avg_size = row
        print(f"{type_name:<15} {count:>12,} {format_size(size):>15} {format_size(avg_size):>12}")

def verify_attachments_directory():
    """Check actual attachments directory vs database records"""
    print("\n" + "="*80)
    print("FILESYSTEM VERIFICATION")
    print("="*80)
    
    attachments_dir = Path.home() / "Library" / "Messages" / "Attachments"
    
    if attachments_dir.exists():
        print(f"\nAttachments Directory: {attachments_dir}")
        print(f"Calculating actual disk usage (this may take a moment)...")
        
        actual_size = get_directory_size(attachments_dir)
        actual_count = count_files_in_directory(attachments_dir)
        
        print(f"Actual Size on Disk: {format_size(actual_size)}")
        print(f"Actual File Count: {actual_count:,}")
    else:
        print(f"\nAttachments directory not found: {attachments_dir}")
        actual_size = 0
        actual_count = 0
    
    return actual_size, actual_count

def analyze_attachment_discrepancy(conn, actual_size, actual_count):
    """Compare database records to actual filesystem"""
    print("\n" + "="*80)
    print("DATABASE vs FILESYSTEM COMPARISON")
    print("="*80)
    
    # Get database stats
    query = """
    SELECT 
        COUNT(*) as db_count,
        COALESCE(SUM(total_bytes), 0) as db_size
    FROM attachment
    WHERE total_bytes IS NOT NULL;
    """
    
    cursor = conn.execute(query)
    db_count, db_size = cursor.fetchone()
    
    print(f"\n{'Source':<30} {'Files':>15} {'Size':>15}")
    print("-" * 65)
    print(f"{'Database Records':<30} {db_count:>15,} {format_size(db_size):>15}")
    print(f"{'Actual Filesystem':<30} {actual_count:>15,} {format_size(actual_size):>15}")
    print("-" * 65)
    
    file_diff = actual_count - db_count
    size_diff = actual_size - db_size
    
    print(f"{'Difference':<30} {file_diff:>15,} {format_size(size_diff):>15}")
    
    if file_diff > 0:
        print(f"\n⚠️  {file_diff:,} files on disk are NOT tracked in database!")
        print(f"   These are likely orphaned attachments from deleted messages.")
        print(f"   Orphaned storage: {format_size(size_diff)}")
    elif file_diff < 0:
        print(f"\n⚠️  Database references {abs(file_diff):,} files that don't exist on disk!")
        print(f"   This suggests incomplete iCloud downloads or deleted files.")
    
    if abs(size_diff) > 1024*1024*1024:  # More than 1GB difference
        print(f"\n⚠️  Significant size discrepancy: {format_size(abs(size_diff))}")

def analyze_icloud_breakdown():
    """Try to explain iCloud usage breakdown"""
    print("\n" + "="*80)
    print("LOCAL STORAGE BREAKDOWN")
    print("="*80)
    
    db_path = Path.home() / "Library" / "Messages" / "chat.db"
    attachments_dir = Path.home() / "Library" / "Messages" / "Attachments"
    messages_dir = Path.home() / "Library" / "Messages"
    
    print(f"\nCalculating directory sizes...")
    
    db_size = os.path.getsize(db_path) if db_path.exists() else 0
    att_size = get_directory_size(attachments_dir) if attachments_dir.exists() else 0
    total_messages_size = get_directory_size(messages_dir) if messages_dir.exists() else 0
    
    other_size = total_messages_size - db_size - att_size
    
    print(f"\n{'Component':<40} {'Size':>15}")
    print("-" * 60)
    print(f"{'chat.db (database)':<40} {format_size(db_size):>15}")
    print(f"{'Attachments directory':<40} {format_size(att_size):>15}")
    print(f"{'Other (cache, stickers, etc.)':<40} {format_size(other_size):>15}")
    print("-" * 60)
    print(f"{'Total Local Messages Storage':<40} {format_size(total_messages_size):>15}")
    
    print(f"\n📱 iCloud Usage Note:")
    print(f"   If iCloud shows higher usage than local storage, this is because:")
    print(f"   • Server-side indexing, metadata, and sync state")
    print(f"   • Files stored in iCloud but not downloaded locally")
    print(f"   • Multiple versions during sync conflicts")
    print(f"   • Deleted messages not yet purged from iCloud")

def analyze_old_messages(conn, years_old=3):
    """Analyze messages older than N years"""
    print("\n" + "="*80)
    print(f"MESSAGES OLDER THAN {years_old} YEARS (CLEANUP CANDIDATES)")
    print("="*80)
    
    cutoff_date = datetime.now() - timedelta(days=years_old*365)
    apple_cutoff = (cutoff_date.timestamp() - APPLE_EPOCH) * 1000000000
    
    query = """
    SELECT 
        COUNT(*) as old_messages,
        SUM(CASE WHEN cache_has_attachments = 1 THEN 1 ELSE 0 END) as with_attachments,
        ROUND(COALESCE(SUM(LENGTH(text)), 0)/1024.0/1024.0, 2) as text_mb,
        MIN(date) as oldest_date,
        MAX(date) as newest_in_range
    FROM message
    WHERE date > 0 AND date < ?;
    """
    
    cursor = conn.execute(query, (apple_cutoff,))
    row = cursor.fetchone()
    old_count, attachments, text_mb, oldest, newest = row
    
    oldest_dt = apple_timestamp_to_datetime(oldest)
    newest_dt = apple_timestamp_to_datetime(newest)
    
    attachments_val = attachments if attachments else 0
    text_mb_val = text_mb if text_mb else 0.0
    
    print(f"\nMessages older than {years_old} years: {old_count:,}")
    print(f"With attachments: {attachments_val:,}")
    print(f"Text storage: {text_mb_val:.2f} MB")
    print(f"Date range: {oldest_dt.strftime('%Y-%m-%d') if oldest_dt else 'Unknown'} to {newest_dt.strftime('%Y-%m-%d') if newest_dt else 'Unknown'}")
    
    # Get total for comparison
    total_query = "SELECT COUNT(*) FROM message WHERE date > 0;"
    total = conn.execute(total_query).fetchone()[0]
    percentage = (old_count / total * 100) if total > 0 else 0
    
    print(f"\nPercentage of total: {percentage:.1f}%")
    print(f"Potential messages to remove: {old_count:,}")
    
    # Get attachment storage for old messages
    att_query = """
    SELECT 
        COUNT(DISTINCT a.ROWID) as old_attachments,
        COALESCE(SUM(a.total_bytes), 0) as old_att_bytes
    FROM attachment a
    JOIN message_attachment_join maj ON a.ROWID = maj.attachment_id
    JOIN message m ON maj.message_id = m.ROWID
    WHERE m.date > 0 AND m.date < ?;
    """
    
    cursor = conn.execute(att_query, (apple_cutoff,))
    old_att_count, old_att_bytes = cursor.fetchone()
    
    if old_att_count:
        print(f"Old attachments: {old_att_count:,} files, {format_size(old_att_bytes)} storage")

def get_database_size(db_path):
    """Get actual database file size"""
    size = os.path.getsize(db_path)
    return format_size(size)

def main():
    print("="*80)
    print("APPLE MESSAGES DATABASE ANALYZER - ENHANCED VERSION")
    print("="*80)
    
    # Get database path
    db_path = get_db_path()
    
    if not db_path.exists():
        print(f"\nError: Database not found at {db_path}")
        print("Make sure Messages app is installed and has been used.")
        sys.exit(1)
    
    print(f"\nDatabase: {db_path}")
    print(f"Database Size: {get_database_size(db_path)}")
    print(f"Analysis Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Connect read-only
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    
    try:
        # Run analyses
        analyze_messages_by_year(conn)
        analyze_top_conversations(conn)
        analyze_top_conversations_by_attachment_size(conn)
        analyze_attachments(conn)
        
        # Filesystem verification
        actual_size, actual_count = verify_attachments_directory()
        analyze_attachment_discrepancy(conn, actual_size, actual_count)
        analyze_icloud_breakdown()
        
        # Old message analysis
        analyze_old_messages(conn, years_old=1)
        analyze_old_messages(conn, years_old=3)
        analyze_old_messages(conn, years_old=5)
        analyze_old_messages(conn, years_old=7)
        
        # Recommendations
        print("\n" + "="*80)
        print("RECOMMENDATIONS")
        print("="*80)
        print("""
1. CHANGE RETENTION POLICY (Safest, Recommended):
   System Settings > Apple ID > iCloud > Messages > Keep Messages
   Change from "Forever" to "1 Year" 
   • Apple will automatically clean up messages older than 1 year
   • Syncs across all devices automatically
   • Gradual, safe cleanup over 24-48 hours

2. EXTRACT IMPORTANT ATTACHMENTS FIRST (Optional):
   • Use the extraction script for specific conversations (see top attachment list above)
   • Save photos/videos from important contacts before retention change
   • Check if photos are already in Photos app

3. DELETE OLD CONVERSATIONS MANUALLY:
   • Review the top conversations list above
   • Manually delete old group chats or conversations you don't need
   • In Messages app: Right-click conversation > Delete Conversation

4. CLEAN UP ORPHANED ATTACHMENTS:
   • After retention policy runs, orphaned files may remain on disk
   • These can be cleaned up manually if needed
   
5. NUCLEAR OPTION (if desperate):
   • Disable iCloud Messages temporarily
   • Delete local database
   • Re-enable iCloud Messages (downloads only recent messages)
   ⚠️  WARNING: This deletes ALL message history!

NEXT STEPS:
✓ Make a Time Machine backup FIRST
✓ Extract any important photos/videos from key conversations
✓ Change retention policy to 1 Year
✓ Wait 24-48 hours for sync to complete across all devices
✓ Monitor performance improvement
✓ Consider manual deletion of large old conversations if needed
        """)
        
    finally:
        conn.close()
    
    print("\n" + "="*80)
    print("Analysis complete! No changes were made to your database.")
    print("="*80)

if __name__ == "__main__":
    main()