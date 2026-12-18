import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Optional, List
from fastapi import FastAPI, BackgroundTasks, Query, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel

from config import AppSettings, load_settings, save_settings
from db import get_applications, get_summary_stats
from naukri_agent import NaukriAutoAgent

app = FastAPI(title="Naukri Auto-Apply Agent Dashboard", version="1.0.0")

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Shared state
current_agent: Optional[NaukriAutoAgent] = None
agent_task: Optional[asyncio.Task] = None
log_listeners: List[asyncio.Queue] = []

def broadcast_log(message: str, level: str = "INFO"):
    log_entry = {
        "timestamp": asyncio.get_event_loop().time() if asyncio.get_event_loop().is_running() else 0,
        "level": level,
        "message": message
    }
    # Send to all connected SSE clients
    for q in list(log_listeners):
        try:
            q.put_nowait(log_entry)
        except Exception:
            pass

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>Naukri Auto-Apply Agent API Server</h1>")

@app.get("/api/config")
async def get_config():
    settings = load_settings()
    return settings.model_dump()

class ResumePayload(BaseModel):
    resume_text: str

@app.post("/api/resume")
async def process_resume(payload: ResumePayload):
    resume_text = payload.resume_text.strip()
    if not resume_text:
        raise HTTPException(status_code=400, detail="Resume text cannot be empty.")
    
    settings = load_settings()
    settings.profile.resume_text = resume_text
    
    # Auto-extract tech skills
    common_skills = [
        "Python", "Java", "JavaScript", "TypeScript", "React", "Node.js", "Angular", "Vue",
        "FastAPI", "Django", "Flask", "Spring Boot", "AWS", "Azure", "GCP", "Docker", "Kubernetes",
        "SQL", "PostgreSQL", "MongoDB", "Redis", "Machine Learning", "Data Scientist", "Data Engineer",
        "DevOps", "Full Stack Developer", "Backend Developer", "Frontend Developer", "Software Engineer",
        "System Architect", "Microservices", "REST API", "GraphQL", "CI/CD", "Git"
    ]
    found_skills = []
    text_upper = resume_text.upper()
    for skill in common_skills:
        if re.search(r'\b' + re.escape(skill.upper()) + r'\b', text_upper):
            found_skills.append(skill)
    
    if found_skills:
        settings.search.keywords = found_skills[:5]
    
    save_settings(settings)
    broadcast_log(f"Processed resume! Auto-extracted skills & set search keywords to: {settings.search.keywords}", "SUCCESS")
    return {
        "status": "success",
        "extracted_skills": found_skills,
        "search_keywords": settings.search.keywords
    }

class ResumeFileUploadPayload(BaseModel):
    filename: str
    content_base64: str


@app.post("/api/resume/upload")
async def upload_resume_file(payload: ResumeFileUploadPayload):
    safe_name = Path(payload.filename).name
    if not safe_name or not safe_name.lower().endswith((".pdf", ".doc", ".docx")):
        raise HTTPException(status_code=400, detail="Only .pdf, .doc, or .docx resume files are supported.")
    try:
        raw_bytes = base64.b64decode(payload.content_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 file content.")

    uploads_dir = Path(__file__).parent / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    dest = uploads_dir / safe_name
    dest.write_bytes(raw_bytes)

    settings = load_settings()
    settings.profile.resume_file_path = str(dest)
    save_settings(settings)
    broadcast_log(f"Uploaded resume file '{safe_name}' for external portal applications.", "SUCCESS")
    return {"status": "success", "resume_file_path": str(dest), "filename": safe_name}


@app.post("/api/config")
async def update_config(settings: AppSettings):
    saved = save_settings(settings)
    broadcast_log("Updated agent settings and preferences successfully.", "INFO")
    return {"status": "success", "settings": saved.model_dump()}

@app.get("/api/stats")
async def get_stats():
    return get_summary_stats()

@app.get("/api/applications")
async def list_applications(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: Optional[str] = Query(None)
):
    apps = get_applications(limit=limit, offset=offset, status_filter=status)
    return {"applications": apps, "count": len(apps)}

@app.post("/api/session/login")
async def trigger_login_session():
    global current_agent
    if current_agent and current_agent.is_running:
        raise HTTPException(status_code=400, detail="Auto-apply agent is currently running. Stop it before opening login session.")
    
    agent = NaukriAutoAgent(log_callback=broadcast_log)
    # Run login session in background task
    asyncio.create_task(agent.open_login_session())
    return {"status": "success", "message": "Launched interactive login browser window. Please complete login in the opened browser window."}

@app.post("/api/agent/start")
async def start_agent():
    global current_agent, agent_task
    if current_agent and current_agent.is_running:
        return {"status": "warning", "message": "Agent is already running."}
    
    settings = load_settings()
    current_agent = NaukriAutoAgent(settings=settings, log_callback=broadcast_log)
    
    async def run_wrapper():
        try:
            broadcast_log("Starting Naukri Auto-Apply Agent background execution...", "INFO")
            await current_agent.run()
        except Exception as e:
            broadcast_log(f"Agent execution error: {e}", "ERROR")

    agent_task = asyncio.create_task(run_wrapper())
    return {"status": "success", "message": "Auto-apply agent started."}

@app.post("/api/agent/stop")
async def stop_agent():
    global current_agent
    if current_agent and current_agent.is_running:
        current_agent.stop()
        return {"status": "success", "message": "Stop signal sent to agent."}
    return {"status": "info", "message": "Agent is not currently running."}

@app.post("/api/agent/reset")
async def reset_agent():
    global current_agent
    if current_agent:
        try:
            current_agent.stop()
            current_agent.cleanup_locks()
        except Exception:
            pass
    else:
        try:
            dummy = NaukriAutoAgent()
            dummy.cleanup_locks()
        except Exception:
            pass
    
    current_agent = None
    broadcast_log("Force reset browser locks and cleared agent state successfully.", "SUCCESS")
    return {"status": "success", "message": "Browser locks cleaned and agent state reset."}

@app.get("/api/agent/status")
async def agent_status():
    global current_agent
    is_running = current_agent.is_running if current_agent else False
    return {
        "is_running": is_running,
        "stats": get_summary_stats()
    }

@app.get("/api/logs/stream")
async def stream_logs(request: Request):
    async def event_generator():
        q = asyncio.Queue()
        log_listeners.append(q)
        try:
            # Yield initial connect log
            init_msg = json.dumps({"level": "INFO", "message": "Connected to Naukri Agent live log stream."})
            yield f"data: {init_msg}\n\n"
            
            while True:
                if await request.is_disconnected():
                    break
                try:
                    log_data = await asyncio.wait_for(q.get(), timeout=2.0)
                    yield f"data: {json.dumps(log_data)}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive heartbeat
                    yield ": keep-alive\n\n"
        finally:
            if q in log_listeners:
                log_listeners.remove(q)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
