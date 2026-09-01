import asyncio
import os
import sys
from config import load_settings, save_settings, AppSettings
from db import init_db, record_application, is_job_applied, get_summary_stats, get_applications

def test_config_and_db():
    print("Testing config and database integration...")
    settings = load_settings()
    assert settings.search.keywords is not None, "Keywords should not be None"
    print("✅ Config loaded successfully:", settings.search.keywords)
    
    init_db()
    test_job_id = "test_job_123456"
    record_application(test_job_id, "Test Python Engineer", "TestCorp", "Bengaluru", "http://example.com", "APPLIED", "Test run")
    
    assert is_job_applied(test_job_id) == True, "Job should be recorded as applied"
    stats = get_summary_stats()
    print("✅ DB Summary Stats:", stats)
    assert stats["total_records"] > 0, "DB records should be > 0"
    print("✅ Config & Database unit tests passed!")

async def test_playwright_launch():
    print("Testing Playwright browser launch capabilities...")
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto("https://example.com")
        title = await page.title()
        assert "Example Domain" in title, f"Unexpected page title: {title}"
        await browser.close()
    print("✅ Playwright browser launch test passed!")

if __name__ == "__main__":
    test_config_and_db()
    asyncio.run(test_playwright_launch())
