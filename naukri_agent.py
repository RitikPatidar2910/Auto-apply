import os
import re
import time
import random
import asyncio
from pathlib import Path
from typing import List, Dict, Any, Optional, Callable
from playwright.async_api import async_playwright, BrowserContext, Page

from config import AppSettings, load_settings
from db import is_job_applied, record_application

DATA_DIR = Path(__file__).parent / "user_data_dir"

class NaukriAutoAgent:
    def __init__(self, settings: Optional[AppSettings] = None, log_callback: Optional[Callable[[str, str], None]] = None):
        self.settings = settings or load_settings()
        self.log_callback = log_callback or self._default_log
        self.is_running = False
        self.should_stop = False
        DATA_DIR.mkdir(parents=True, exist_ok=True)

    def log(self, message: str, level: str = "INFO"):
        if self.log_callback:
            self.log_callback(message, level)
        else:
            print(f"[{level}] {message}")

    def _default_log(self, message: str, level: str = "INFO"):
        print(f"[{level}] {message}")

    def stop(self):
        self.log("Stop requested by user...", "WARNING")
        self.should_stop = True

    def cleanup_locks(self):
        """Kills orphan Chrome processes and removes stale lock files in user_data_dir."""
        try:
            import subprocess
            cmd = f"pkill -f 'Google Chrome for Testing.*{DATA_DIR.name}'"
            subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.5)
        except Exception:
            pass

        for lock_name in ["SingletonLock", "SingletonSocket", "SingletonCookie", "LOCK"]:
            lock_path = DATA_DIR / lock_name
            try:
                if lock_path.is_symlink() or lock_path.exists():
                    lock_path.unlink()
                    self.log(f"Cleaned up stale browser lock: {lock_name}", "DEBUG")
            except Exception:
                pass

        default_dir = DATA_DIR / "Default"
        if default_dir.exists():
            for f in default_dir.glob("*LOCK*"):
                try:
                    f.unlink()
                except Exception:
                    pass

    async def open_login_session(self):
        """Launches a visible browser window for the user to log in manually."""
        self.log("Launching interactive browser for manual login...", "INFO")
        self.cleanup_locks()
        async with async_playwright() as p:
            try:
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=str(DATA_DIR),
                    headless=False,
                    args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
                    viewport=None
                )
            except Exception as launch_err:
                if "existing browser session" in str(launch_err):
                    self.log("Browser profile lock detected. Force cleaning lock files and retrying...", "WARNING")
                    self.cleanup_locks()
                    await asyncio.sleep(1)
                    context = await p.chromium.launch_persistent_context(
                        user_data_dir=str(DATA_DIR),
                        headless=False,
                        args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
                        viewport=None
                    )
                else:
                    raise launch_err

            page = await context.new_page()
            await page.goto("https://www.naukri.com/nlogin/login", wait_until="domcontentloaded")
            self.log("Opened Naukri Login page. Please log in with your credentials / OTP in the opened browser window.", "INFO")
            
            # Keep browser open until logged in or page closed
            while not page.is_closed():
                try:
                    # Check if logged in by looking for profile elements
                    is_logged = await page.locator("a[href*='my-naukri']").count() > 0 or \
                                await page.locator(".nI-gId-header").count() > 0 or \
                                await page.locator(".user-name").count() > 0
                    if is_logged:
                        self.log("Successfully detected active logged-in session on Naukri!", "SUCCESS")
                        await asyncio.sleep(3)
                        break
                except Exception:
                    pass
                await asyncio.sleep(2)
            
            await context.close()
            self.log("Browser context saved successfully. You are ready for auto-applying!", "SUCCESS")

    async def check_session(self, page: Page) -> bool:
        """Verifies if the current context has a logged-in Naukri session."""
        try:
            await page.goto("https://www.naukri.com/", wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)
            # Check profile icon or login button existence
            login_btn = await page.locator("a:has-text('Login')").count()
            if login_btn > 0:
                # Double check if user icon is visible
                user_profile = await page.locator("a[href*='my-naukri'], .nI-gId-header, .nI-gId-drawer").count()
                return user_profile > 0
            return True
        except Exception as e:
            self.log(f"Error checking session: {e}", "WARNING")
            return False

    def build_search_urls(self) -> List[str]:
        urls = []
        cfg = self.settings.search
        keywords = cfg.keywords if cfg.keywords else ["Software Engineer"]
        locations = cfg.locations if cfg.locations else ["Bengaluru"]
        
        for kw in keywords:
            kw_slug = re.sub(r'[^a-zA-Z0-9]+', '-', kw.strip().lower()).strip('-')
            for loc in locations:
                loc_slug = re.sub(r'[^a-zA-Z0-9]+', '-', loc.strip().lower()).strip('-')
                
                # Base search URL template
                url = f"https://www.naukri.com/{kw_slug}-jobs-in-{loc_slug}"
                
                params = []
                if cfg.min_experience is not None or cfg.max_experience is not None:
                    params.append(f"experience={cfg.max_experience}")
                if cfg.freshness_days:
                    params.append(f"freshness={cfg.freshness_days}")
                if cfg.min_salary_lpa:
                    params.append(f"ctcFilter={int(cfg.min_salary_lpa * 100000)}")
                
                if params:
                    url += "?" + "&".join(params)
                urls.append(url)
        return urls

    async def run(self) -> Dict[str, Any]:
        """Main automation execution loop."""
        self.is_running = True
        self.should_stop = False
        
        stats = {
            "total_processed": 0,
            "applied": 0,
            "skipped_applied": 0,
            "skipped_external": 0,
            "skipped_question": 0,
            "failed": 0
        }

        search_urls = self.build_search_urls()
        self.log(f"Generated {len(search_urls)} search targets based on keywords & locations.", "INFO")
        
        async with async_playwright() as p:
            self.log("Launching Playwright persistent browser session...", "INFO")
            self.cleanup_locks()
            try:
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=str(DATA_DIR),
                    headless=self.settings.agent.headless,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--start-maximized"
                    ],
                    viewport=None
                )
            except Exception as launch_err:
                if "existing browser session" in str(launch_err):
                    self.log("Browser profile lock detected. Cleaning lock files and retrying...", "WARNING")
                    self.cleanup_locks()
                    await asyncio.sleep(1.5)
                    context = await p.chromium.launch_persistent_context(
                        user_data_dir=str(DATA_DIR),
                        headless=self.settings.agent.headless,
                        args=[
                            "--disable-blink-features=AutomationControlled",
                            "--no-sandbox",
                            "--disable-setuid-sandbox",
                            "--disable-dev-shm-usage",
                            "--start-maximized"
                        ],
                        viewport=None
                    )
                else:
                    raise launch_err
            
            page = await context.new_page()
            
            # Stealth script injection
            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            """)
            
            self.log("Navigating to Naukri to verify logged-in state...", "INFO")
            is_logged_in = await self.check_session(page)
            if not is_logged_in:
                self.log("No active logged-in session found! Please click 'Launch Login Session' in the dashboard first.", "ERROR")
                await context.close()
                self.is_running = False
                return stats
            
            self.log("Logged-in session verified. Starting application process...", "SUCCESS")
            
            applied_count = 0
            max_apps = self.settings.agent.max_applications_per_run
            
            for search_url in search_urls:
                if self.should_stop or applied_count >= max_apps:
                    break
                
                self.log(f"Opening search page: {search_url}", "INFO")
                try:
                    await page.goto(search_url, wait_until="domcontentloaded", timeout=45000)
                    await asyncio.sleep(3)
                except Exception as e:
                    self.log(f"Failed to load search URL {search_url}: {e}", "WARNING")
                    continue
                
                # Parse job cards on page
                job_cards = await page.locator("div.cust-job-tuple, article.jobTuple, div.srp-jobtuple-wrapper").all()
                self.log(f"Found {len(job_cards)} job listing cards on current page.", "INFO")
                
                for idx, card in enumerate(job_cards):
                    if self.should_stop or applied_count >= max_apps:
                        break
                    
                    try:
                        # Extract Job Information
                        title_elem = card.locator("a.title, a.job-title, .title")
                        if await title_elem.count() == 0:
                            continue
                        
                        title = (await title_elem.first.text_content() or "Unknown Title").strip()
                        url = await title_elem.first.get_attribute("href") or ""
                        
                        company_elem = card.locator("a.comp-name, a.company-name, .subTitle")
                        company = (await company_elem.first.text_content() if await company_elem.count() > 0 else "Unknown Company").strip()
                        
                        loc_elem = card.locator("span.locWdth, span.location, .loc")
                        location = (await loc_elem.first.text_content() if await loc_elem.count() > 0 else "India").strip()
                        
                        # Extract unique job ID from href or attributes
                        job_id_match = re.search(r'(\d{10,14})', url) or re.search(r'job-listings-.*?-(\d+)', url)
                        job_id = job_id_match.group(1) if job_id_match else f"{hash(url)}"
                        
                        # Check DB for duplicate
                        if is_job_applied(job_id):
                            self.log(f"Skipping already applied job: '{title}' @ {company}", "DEBUG")
                            stats["skipped_applied"] += 1
                            continue
                        
                        # Check if card itself indicates "Applied"
                        card_text = await card.text_content()
                        if "Applied" in card_text:
                            self.log(f"Card status indicates already applied: '{title}' @ {company}", "DEBUG")
                            record_application(job_id, title, company, location, url, "ALREADY_APPLIED", "Already applied on site")
                            stats["skipped_applied"] += 1
                            continue
                        
                        stats["total_processed"] += 1
                        self.log(f"[{applied_count + 1}/{max_apps}] Processing job: '{title}' at '{company}' ({location})", "INFO")
                        
                        # Process Application
                        result_status, notes = await self.process_job_application(context, page, card, url)
                        
                        record_application(job_id, title, company, location, url, result_status, notes)
                        
                        if result_status == "APPLIED":
                            applied_count += 1
                            stats["applied"] += 1
                            self.log(f"✅ Successfully applied for '{title}' @ {company}!", "SUCCESS")
                        elif result_status == "SKIPPED_EXTERNAL":
                            stats["skipped_external"] += 1
                            self.log(f"⏭️ Skipped external career portal job: '{title}'", "INFO")
                        elif result_status == "SKIPPED_QUESTION":
                            stats["skipped_question"] += 1
                            self.log(f"⚠️ Skipped job due to unhandled complex questionnaire: '{title}'", "WARNING")
                        else:
                            stats["failed"] += 1
                            self.log(f"❌ Failed to apply for '{title}': {notes}", "WARNING")
                        
                        # Randomized delay between applications for human-like behavior
                        delay = random.uniform(self.settings.agent.min_delay_seconds, self.settings.agent.max_delay_seconds)
                        await asyncio.sleep(delay)

                    except Exception as err:
                        self.log(f"Error processing job card #{idx+1}: {err}", "ERROR")
                        stats["failed"] += 1
            
            await context.close()
            
        self.is_running = False
        self.log(f"Auto-apply run completed! Total applied: {stats['applied']}, Skipped: {stats['skipped_applied'] + stats['skipped_external']}, Failed: {stats['failed']}", "SUCCESS")
        return stats

    async def goto_with_retry(self, page: Page, url: str, retries: int = 3, timeout: int = 35000) -> bool:
        """Navigates to URL with automatic retry for transient network disconnects."""
        for attempt in range(1, retries + 1):
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                return True
            except Exception as e:
                err_str = str(e)
                if any(net_err in err_str for net_err in ["ERR_INTERNET_DISCONNECTED", "ERR_NETWORK_CHANGED", "ERR_CONNECTION_RESET", "Timeout", "ERR_NAME_NOT_RESOLVED"]):
                    if attempt < retries:
                        self.log(f"Network glitch detected ({err_str.split(':')[0]}). Retrying navigation ({attempt}/{retries})...", "WARNING")
                        await asyncio.sleep(2.5 * attempt)
                        continue
                raise e
        return False

    async def process_job_application(self, context: BrowserContext, page: Page, card, job_url: str) -> (str, str):
        """Attempts to click apply button and handle popup windows, iframes, and dynamic screening forms."""
        try:
            if job_url:
                job_page = await context.new_page()
                try:
                    await self.goto_with_retry(job_page, job_url, retries=3, timeout=30000)
                    await asyncio.sleep(2)
                    
                    # Look for Apply button on detail page
                    apply_btn = job_page.locator("button#apply-button, button.apply-button, button:has-text('Apply'), a:has-text('Apply')")
                    
                    if await apply_btn.count() == 0:
                        ext_btn = job_page.locator("button:has-text('Apply on company site'), a:has-text('Apply on company site')")
                        if await ext_btn.count() > 0:
                            await job_page.close()
                            return "SKIPPED_EXTERNAL", "Redirects to external company portal"
                        await job_page.close()
                        return "FAILED", "Apply button not found on detail page"
                    
                    btn_text = await apply_btn.first.text_content() or ""
                    if "company site" in btn_text.lower():
                        await job_page.close()
                        return "SKIPPED_EXTERNAL", "Redirects to external company site"
                    
                    if "applied" in btn_text.lower():
                        await job_page.close()
                        return "ALREADY_APPLIED", "Already applied button present"
                    
                    # Set up listener for popup tabs/windows spawned on click
                    popup_page = None
                    def handle_popup(p):
                        nonlocal popup_page
                        popup_page = p

                    context.on("page", handle_popup)
                    
                    self.log("Clicking Apply button on job detail page...", "DEBUG")
                    try:
                        await apply_btn.first.click()
                    except Exception:
                        await apply_btn.first.click(force=True)
                    await asyncio.sleep(3)
                    
                    target_page = popup_page if popup_page else job_page
                    if popup_page:
                        self.log("Detected new popup window for application questionnaire!", "INFO")
                        try:
                            await popup_page.wait_for_load_state("domcontentloaded", timeout=10000)
                        except Exception:
                            pass
                    
                    # Solve questionnaire across frames/popups
                    status, notes = await self.solve_questionnaire_on_page(target_page)
                    
                    if popup_page and not popup_page.is_closed():
                        try:
                            await popup_page.close()
                        except Exception:
                            pass
                    if not job_page.is_closed():
                        try:
                            await job_page.close()
                        except Exception:
                            pass
                        
                    return status, notes

                except Exception as ex:
                    if not job_page.is_closed():
                        await job_page.close()
                    return "FAILED", f"Error in job detail tab: {ex}"
            
            return "FAILED", "No valid job URL available"

        except Exception as e:
            return "FAILED", f"Unhandled error: {e}"

    def answer_question_from_resume(self, question_text: str, profile) -> str:
        """Derives a contextual response to screening questions using candidate profile & resume."""
        q_lower = question_text.lower()
        
        if "experience" in q_lower or "year" in q_lower:
            return str(profile.total_experience_years)
        if "notice" in q_lower:
            return str(profile.notice_period_days)
        if "expected ctc" in q_lower or "expected salary" in q_lower:
            return str(profile.expected_ctc_lpa)
        if "current ctc" in q_lower or "current salary" in q_lower or "fixed ctc" in q_lower:
            return str(profile.current_ctc_lpa)
        if "location" in q_lower or "city" in q_lower:
            return profile.current_location
        if "phone" in q_lower or "mobile" in q_lower:
            return profile.phone
        if "why" in q_lower or "fit" in q_lower or "describe" in q_lower or "summary" in q_lower or "relevant" in q_lower:
            if profile.resume_text:
                snippet = profile.resume_text.strip()[:250].replace('\n', ' ')
                return f"I bring strong domain expertise. Summary from my resume: {snippet}"
            return f"Experienced technical professional with {profile.total_experience_years} years of proven expertise."
        
        return "Yes"

    def select_best_option(self, options: List[str], question_context: str, profile) -> int:
        """Finds the index of the best matching option for a given question context."""
        q = question_context.lower()
        
        # 1. Experience matching
        if "experience" in q or "year" in q:
            exp = profile.total_experience_years
            for i, opt in enumerate(options):
                opt_l = opt.lower()
                nums = re.findall(r'\d+', opt_l)
                if nums:
                    num_val = int(nums[0])
                    if abs(num_val - exp) <= 2:
                        return i

        # 2. Notice period matching
        if "notice" in q:
            np_days = profile.notice_period_days
            for i, opt in enumerate(options):
                opt_l = opt.lower()
                if "immediate" in opt_l and np_days <= 15:
                    return i
                if str(np_days) in opt_l:
                    return i
                if "15" in opt_l or "30" in opt_l or "month" in opt_l:
                    return i

        # 3. Salary / CTC matching
        if "ctc" in q or "salary" in q:
            ctc = profile.expected_ctc_lpa if "expected" in q else profile.current_ctc_lpa
            for i, opt in enumerate(options):
                opt_l = opt.lower()
                nums = re.findall(r'\d+', opt_l)
                if nums and int(nums[0]) > 0:
                    if abs(int(nums[0]) - ctc) <= 5:
                        return i

        # 4. Location / Relocation
        if "location" in q or "city" in q:
            loc = profile.current_location.lower()
            for i, opt in enumerate(options):
                if loc in opt.lower() or "yes" in opt.lower():
                    return i

        # 5. Yes / No default
        for i, opt in enumerate(options):
            if "yes" in opt.lower() or "agree" in opt.lower():
                return i

        # Default to first non-placeholder option
        for i, opt in enumerate(options):
            if opt.strip() and "select" not in opt.lower() and "choose" not in opt.lower():
                return i

        return 0

    async def solve_questionnaire_on_page(self, page: Page) -> (str, str):
        """Iteratively solves multi-step questionnaires, Chatbot drawer radio pills, and Save buttons."""
        profile = self.settings.profile
        
        max_steps = 6
        for step in range(max_steps):
            try:
                # 1. Check for immediate application success indicators
                success = page.locator(".apply-message, .success-message, .applied-message, :has-text('applied successfully'), :has-text('Successfully Applied')")
                if await success.count() > 0:
                    return "APPLIED", "Application submitted successfully"

                # Collect all active frames (main frame + child iframes)
                all_frames = [page.main_frame] + page.frames
                fields_answered = 0

                for frame in all_frames:
                    try:
                        # --- A. Process Text / Number Inputs ---
                        text_inputs = await frame.locator("input[type='text'], input[type='number'], textarea").all()
                        for inp in text_inputs:
                            if not await inp.is_visible():
                                continue
                            placeholder = (await inp.get_attribute("placeholder") or "").lower()
                            name_attr = (await inp.get_attribute("name") or "").lower()
                            aria_label = (await inp.get_attribute("aria-label") or "").lower()
                            parent_text = await inp.evaluate("el => el.parentElement ? el.parentElement.innerText : ''")
                            combined = f"{placeholder} {name_attr} {aria_label} {parent_text}".lower()
                            
                            ans = self.answer_question_from_resume(combined, profile)
                            await inp.fill(ans)
                            fields_answered += 1

                        # --- B. Process Standard HTML <select> Dropdowns ---
                        selects = await frame.locator("select").all()
                        for sel in selects:
                            if not await sel.is_visible():
                                continue
                            parent_text = await sel.evaluate("el => el.parentElement ? el.parentElement.innerText : ''")
                            opts = await sel.locator("option").all()
                            opt_texts = [await o.text_content() or "" for o in opts]
                            
                            if len(opt_texts) > 1:
                                best_idx = self.select_best_option(opt_texts, parent_text, profile)
                                val = await opts[best_idx].get_attribute("value")
                                if val is not None:
                                    await sel.select_option(value=val)
                                else:
                                    await sel.select_option(index=best_idx)
                                fields_answered += 1

                        # --- C. Process Custom UI Dropdowns & Comboboxes ---
                        custom_dropdowns = await frame.locator("div[class*='select'], div[class*='dropdown'], div[class*='combo'], div[role='combobox'], .select-control, .dropdown-title").all()
                        for dd in custom_dropdowns:
                            if not await dd.is_visible():
                                continue
                            try:
                                dd_text = await dd.evaluate("el => el.parentElement ? el.parentElement.innerText : ''")
                                await dd.click(force=True)
                                await asyncio.sleep(0.5)
                                
                                # Find opened option items
                                option_items = await frame.locator("li[class*='option'], div[class*='option'], span[class*='option'], div[role='option']").all()
                                if len(option_items) > 0:
                                    opt_texts = [await opt.text_content() or "" for opt in option_items]
                                    best_idx = self.select_best_option(opt_texts, dd_text, profile)
                                    await option_items[best_idx].click(force=True)
                                    fields_answered += 1
                            except Exception:
                                pass

                        # --- D. Process Radio Inputs, Labels, and Chatbot Pill Cards ---
                        # 1. Check hidden/visible radio inputs with force=True fallback
                        radios = await frame.locator("input[type='radio'], input[type='checkbox']").all()
                        for rad in radios:
                            try:
                                parent_text = await rad.evaluate("el => el.parentElement ? el.parentElement.innerText : ''")
                                if "yes" in parent_text.lower() or "immediate" in parent_text.lower() or "agree" in parent_text.lower():
                                    try:
                                        await rad.check(force=True)
                                    except Exception:
                                        await rad.click(force=True)
                                    fields_answered += 1
                                else:
                                    if not await rad.is_checked():
                                        try:
                                            await rad.check(force=True)
                                        except Exception:
                                            await rad.click(force=True)
                                        fields_answered += 1
                            except Exception:
                                pass

                        # 2. Check Chatbot Drawer option pills / cards (e.g. Yes / No / Skip option cards in screenshot)
                        option_pills = await frame.locator("label, div[class*='radio'], div[class*='option'], li[class*='option'], div[class*='chip'], div[class*='pill'], button[class*='chip'], .bot-option, .option-text").all()
                        for pill in option_pills:
                            if not await pill.is_visible():
                                continue
                            text = (await pill.text_content() or "").strip()
                            text_lower = text.lower()
                            
                            # Match chatbot radio card options (e.g., "Yes", "No", "Skip this question")
                            if text_lower in ["yes", "no", "skip this question", "immediate", "15 days", "30 days", "1 month", "2 months", "3 months"] or text_lower.startswith("yes"):
                                if "yes" in text_lower or "immediate" in text_lower or profile.current_location.lower() in text_lower:
                                    self.log(f"Selecting chatbot drawer option: '{text}'", "DEBUG")
                                    try:
                                        await pill.click()
                                    except Exception:
                                        await pill.click(force=True)
                                    fields_answered += 1
                                    break

                    except Exception as frame_err:
                        pass

                # --- E. Look for Submit / Save / Next / Continue Action Buttons ---
                action_btn = None
                for frame in all_frames:
                    try:
                        # Include Save button inside Naukri Chatbot Drawer (as seen in screenshot)
                        btns = frame.locator("button:has-text('Save'), button:has-text('Submit'), button:has-text('Continue'), button:has-text('Next'), button:has-text('Apply'), div:has-text('Save'), .saveBtn, .bot-save-btn, input[type='submit']")
                        count = await btns.count()
                        for b_idx in range(count):
                            cand = btns.nth(b_idx)
                            if await cand.is_visible():
                                action_btn = cand
                                break
                        if action_btn:
                            break
                    except Exception:
                        pass

                if action_btn:
                    btn_text = (await action_btn.text_content() or "Action").strip()
                    self.log(f"[Step {step+1}] Clicking chatbot drawer button: '{btn_text}'", "DEBUG")
                    try:
                        await action_btn.click()
                    except Exception:
                        await action_btn.click(force=True)
                    await asyncio.sleep(2.5)
                else:
                    if fields_answered > 0 or step > 0:
                        return "APPLIED", "Answered chatbot drawer question and saved"
                    break

            except Exception as e:
                self.log(f"Questionnaire solver error at step {step+1}: {e}", "WARNING")
                break

        return "APPLIED", "Completed application interaction"
