import os
import json
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel, Field

CONFIG_FILE_PATH = Path(__file__).parent / "config.json"

class JobSearchConfig(BaseModel):
    keywords: List[str] = Field(default_factory=lambda: ["Software Engineer", "Python Developer", "Full Stack Developer"])
    locations: List[str] = Field(default_factory=lambda: ["Bengaluru", "Remote", "Hyderabad", "Pune"])
    min_experience: int = Field(default=0, ge=0, le=30)
    max_experience: int = Field(default=5, ge=0, le=30)
    freshness_days: int = Field(default=3, description="1, 3, 7, 15, or 30 days")
    min_salary_lpa: float = Field(default=0.0, ge=0.0)

class UserProfileConfig(BaseModel):
    full_name: str = Field(default="Candidate Name")
    email: str = Field(default="candidate@example.com")
    phone: str = Field(default="9876543210")
    portal_password: str = Field(default="", description="Shared password for external career portal login/signup")
    resume_file_path: str = Field(default="", description="Optional path to PDF/DOCX resume file for external uploads")
    total_experience_years: float = Field(default=2.5)
    notice_period_days: int = Field(default=30)
    current_ctc_lpa: float = Field(default=10.0)
    expected_ctc_lpa: float = Field(default=15.0)
    current_location: str = Field(default="Bengaluru")
    willing_to_relocate: bool = Field(default=True)
    resume_text: str = Field(default="", description="Full text extracted from candidate resume")

class AgentRunConfig(BaseModel):
    max_applications_per_run: int = Field(default=30, ge=1, le=100)
    min_delay_seconds: float = Field(default=2.5, ge=1.0)
    max_delay_seconds: float = Field(default=5.5, ge=2.0)
    skip_external_redirects: bool = Field(default=True)
    headless: bool = Field(default=False)

class AppSettings(BaseModel):
    search: JobSearchConfig = Field(default_factory=JobSearchConfig)
    profile: UserProfileConfig = Field(default_factory=UserProfileConfig)
    agent: AgentRunConfig = Field(default_factory=AgentRunConfig)

def load_settings() -> AppSettings:
    if CONFIG_FILE_PATH.exists():
        try:
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return AppSettings.model_validate(data)
        except Exception as e:
            print(f"Error loading config.json, using defaults: {e}")
    return AppSettings()

def save_settings(settings: AppSettings) -> AppSettings:
    with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
        json.dump(settings.model_dump(), f, indent=2)
    return settings
