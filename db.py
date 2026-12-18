import sqlite3
from pathlib import Path
from datetime import datetime, date
from typing import List, Dict, Any, Optional

DB_PATH = Path(__file__).parent / "naukri_jobs.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS applications (
            job_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            company TEXT,
            location TEXT,
            url TEXT,
            status TEXT NOT NULL,
            notes TEXT,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

def get_job_status(job_id: str) -> Optional[str]:
    if not job_id:
        return None
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM applications WHERE job_id = ?", (job_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

def is_job_applied(job_id: str) -> bool:
    return get_job_status(job_id) is not None

def record_application(job_id: str, title: str, company: str, location: str, url: str, status: str, notes: str = ""):
    if not job_id:
        return
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT OR REPLACE INTO applications (job_id, title, company, location, url, status, notes, applied_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (job_id, title, company, location, url, status, notes, now_str))
    conn.commit()
    conn.close()

def get_applications(limit: int = 100, offset: int = 0, status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    if status_filter and status_filter.strip():
        cursor.execute(
            "SELECT * FROM applications WHERE status = ? ORDER BY applied_at DESC LIMIT ? OFFSET ?",
            (status_filter.strip(), limit, offset)
        )
    else:
        cursor.execute(
            "SELECT * FROM applications ORDER BY applied_at DESC LIMIT ? OFFSET ?",
            (limit, offset)
        )
    
    rows = cursor.fetchall()
    results = [dict(row) for row in rows]
    conn.close()
    return results

def get_summary_stats() -> Dict[str, Any]:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    today_str = date.today().strftime("%Y-%m-%d")
    
    cursor.execute("SELECT COUNT(*) FROM applications")
    total_records = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(*) FROM applications WHERE status = 'APPLIED'")
    total_applied = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(*) FROM applications WHERE status = 'APPLIED' AND applied_at LIKE ?", (f"{today_str}%",))
    applied_today = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(*) FROM applications WHERE status LIKE 'SKIPPED%'")
    total_skipped = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(*) FROM applications WHERE status = 'FAILED'")
    total_failed = cursor.fetchone()[0] or 0
    
    conn.close()
    
    return {
        "total_records": total_records,
        "total_applied": total_applied,
        "applied_today": applied_today,
        "total_skipped": total_skipped,
        "total_failed": total_failed
    }

# Initialize DB upon module load
init_db()
