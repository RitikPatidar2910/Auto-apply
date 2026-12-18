import os
import re
import time
import random
import asyncio
from pathlib import Path
from typing import List, Dict, Any, Optional, Callable, Tuple
from playwright.async_api import async_playwright, BrowserContext, Page, Frame, Locator

from config import AppSettings, load_settings
from db import get_job_status, is_job_applied, record_application
from external_portal import ExternalPortalSolver
from qa_engine import QuestionAnswerer

DATA_DIR = Path(__file__).parent / "user_data_dir"


class NaukriAutoAgent:
    def __init__(self, settings: Optional[AppSettings] = None, log_callback: Optional[Callable[[str, str], None]] = None):
        self.settings = settings or load_settings()
        self.log_callback = log_callback or self._default_log
        self.is_running = False
        self.should_stop = False
        self.qa = QuestionAnswerer(self.settings.profile, self.settings.search)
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

            while not page.is_closed():
                try:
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
            login_btn = await page.locator("a:has-text('Login')").count()
            if login_btn > 0:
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

        # Match Naukri search experience closer to candidate's actual experience (bounded by min..max)
        profile_exp = int(round(float(getattr(self.settings.profile, "total_experience_years", 0) or 0)))
        min_exp = cfg.min_experience if cfg.min_experience is not None else 0
        max_exp = cfg.max_experience if cfg.max_experience is not None else 5
        search_exp = max(min_exp, min(profile_exp, max_exp))

        for kw in keywords:
            kw_slug = re.sub(r'[^a-zA-Z0-9]+', '-', kw.strip().lower()).strip('-')
            for loc in locations:
                loc_slug = re.sub(r'[^a-zA-Z0-9]+', '-', loc.strip().lower()).strip('-')
                url = f"https://www.naukri.com/{kw_slug}-jobs-in-{loc_slug}"

                params = [f"experience={search_exp}"]
                if cfg.freshness_days:
                    params.append(f"freshness={cfg.freshness_days}")
                if cfg.min_salary_lpa:
                    params.append(f"ctcFilter={int(cfg.min_salary_lpa * 100000)}")

                if params:
                    url += "?" + "&".join(params)
                urls.append(url)
        return urls

    @staticmethod
    def build_paginated_url(base_url: str, page_num: int) -> str:
        """Builds Naukri page N URL (page 1 = base_url, page 2+ appends '-N' before '?')."""
        if page_num <= 1:
            return base_url
        if "?" in base_url:
            path_part, query_part = base_url.split("?", 1)
            return f"{path_part}-{page_num}?{query_part}"
        return f"{base_url}-{page_num}"

    async def _card_is_already_applied(self, card: Locator) -> bool:
        """Checks whether a Naukri search card actually shows an 'Applied' status badge (avoids matching job titles like 'Applied AI')."""
        try:
            return bool(await card.evaluate("""(el) => {
                const badgeSelectors = [
                    'span.applied', '.applied-job', '.applied-badge',
                    '[class*="applied" i]:not(a.title):not(.title)',
                    'div[class*="tuple-footer"] span', 'div[class*="job-post-day"]'
                ];
                for (const sel of badgeSelectors) {
                    for (const node of el.querySelectorAll(sel)) {
                        const t = (node.innerText || '').trim().toLowerCase();
                        if (t === 'applied' || t === 'already applied') return true;
                    }
                }
                return false;
            }"""))
        except Exception:
            return False

    async def run(self) -> Dict[str, Any]:
        """Main automation execution loop with round-robin search pagination."""
        self.is_running = True
        self.should_stop = False
        self.qa = QuestionAnswerer(self.settings.profile, self.settings.search)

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
            max_pages_per_target = 10
            exhausted_targets = set()
            prev_page_ids: Dict[str, tuple] = {}
            seen_in_run = set()

            for page_num in range(1, max_pages_per_target + 1):
                if self.should_stop or applied_count >= max_apps:
                    break
                if len(exhausted_targets) >= len(search_urls):
                    break

                for base_url in search_urls:
                    if self.should_stop or applied_count >= max_apps:
                        break
                    if base_url in exhausted_targets:
                        continue

                    paged_url = self.build_paginated_url(base_url, page_num)
                    self.log(f"Opening search page {page_num}: {paged_url}", "INFO")
                    try:
                        await page.goto(paged_url, wait_until="domcontentloaded", timeout=45000)
                        try:
                            await page.locator("div.cust-job-tuple, article.jobTuple, div.srp-jobtuple-wrapper").first.wait_for(state="visible", timeout=10000)
                        except Exception:
                            await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                            await asyncio.sleep(2)
                    except Exception as e:
                        self.log(f"Failed to load search URL {paged_url}: {e}", "WARNING")
                        continue

                    job_cards = await page.locator("div.cust-job-tuple, article.jobTuple, div.srp-jobtuple-wrapper").all()
                    if not job_cards:
                        job_cards = await page.locator("[data-job-id]").all()

                    self.log(f"Found {len(job_cards)} job listing cards on page {page_num}.", "INFO")
                    if not job_cards:
                        exhausted_targets.add(base_url)
                        continue

                    current_page_ids = []
                    for idx, card in enumerate(job_cards):
                        if self.should_stop or applied_count >= max_apps:
                            break

                        try:
                            title_elem = card.locator("a.title, a.job-title, .title")
                            if await title_elem.count() == 0:
                                continue

                            title = (await title_elem.first.text_content() or "Unknown Title").strip()
                            url = await title_elem.first.get_attribute("href") or ""
                            if url.startswith("/"):
                                url = f"https://www.naukri.com{url}"

                            company_elem = card.locator("a.comp-name, a.company-name, .subTitle")
                            company = (await company_elem.first.text_content() if await company_elem.count() > 0 else "Unknown Company").strip()

                            loc_elem = card.locator("span.locWdth, span.location, .loc")
                            location = (await loc_elem.first.text_content() if await loc_elem.count() > 0 else "India").strip()

                            attr_job_id = await card.get_attribute("data-job-id")
                            job_id_match = re.search(r'(\d{10,14})', url) or re.search(r'job-listings-.*?-(\d+)', url)
                            job_id = (attr_job_id or (job_id_match.group(1) if job_id_match else f"{hash(url)}")).strip()
                            current_page_ids.append(job_id)

                            if job_id in seen_in_run:
                                continue
                            seen_in_run.add(job_id)

                            prev_status = get_job_status(job_id)
                            if prev_status in ("APPLIED", "ALREADY_APPLIED"):
                                self.log(f"Skipping already applied job: '{title}' @ {company}", "DEBUG")
                                stats["skipped_applied"] += 1
                                continue
                            if prev_status == "SKIPPED_EXTERNAL" and self.settings.agent.skip_external_redirects:
                                self.log(f"Skipping previously marked external job: '{title}' @ {company}", "DEBUG")
                                stats["skipped_external"] += 1
                                continue

                            if await self._card_is_already_applied(card):
                                self.log(f"Card status indicates already applied: '{title}' @ {company}", "DEBUG")
                                record_application(job_id, title, company, location, url, "ALREADY_APPLIED", "Already applied on site")
                                stats["skipped_applied"] += 1
                                continue

                            stats["total_processed"] += 1
                            self.log(f"[{applied_count + 1}/{max_apps}] Processing job: '{title}' at '{company}' ({location})", "INFO")

                            result_status, notes = await self.process_job_application(context, page, card, url)
                            record_application(job_id, title, company, location, url, result_status, notes)

                            if result_status == "APPLIED":
                                applied_count += 1
                                stats["applied"] += 1
                                self.log(f"✅ Successfully applied for '{title}' @ {company}! ({notes})", "SUCCESS")
                            elif result_status == "ALREADY_APPLIED":
                                stats["skipped_applied"] += 1
                                self.log(f"⏭️ Already applied to '{title}' @ {company}", "INFO")
                            elif result_status == "SKIPPED_EXTERNAL":
                                stats["skipped_external"] += 1
                                self.log(f"⏭️ Skipped external career portal job: '{title}' ({notes})", "INFO")
                            elif result_status == "SKIPPED_QUESTION":
                                stats["skipped_question"] += 1
                                self.log(f"⚠️ Skipped job due to unhandled questionnaire: '{title}' ({notes})", "WARNING")
                            else:
                                stats["failed"] += 1
                                self.log(f"❌ Failed to apply for '{title}': {notes}", "WARNING")

                            delay = random.uniform(self.settings.agent.min_delay_seconds, self.settings.agent.max_delay_seconds)
                            await asyncio.sleep(delay)

                        except Exception as err:
                            self.log(f"Error processing job card #{idx+1}: {err}", "ERROR")
                            stats["failed"] += 1

                    # Detect if Naukri looped/redirected back to same results on page N
                    page_sig = tuple(current_page_ids)
                    if page_sig and prev_page_ids.get(base_url) == page_sig:
                        exhausted_targets.add(base_url)
                    elif page_sig:
                        prev_page_ids[base_url] = page_sig

            await context.close()

        self.is_running = False
        self.log(
            f"Auto-apply run completed! Total applied: {stats['applied']}, "
            f"Skipped: {stats['skipped_applied'] + stats['skipped_external'] + stats['skipped_question']}, "
            f"Failed: {stats['failed']}",
            "SUCCESS",
        )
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

    async def _find_primary_apply_button(self, job_page: Page) -> Tuple[Optional[Locator], str]:
        """Finds the actual visible Apply / Applied / External button on a job detail page."""
        selectors = [
            "button#apply-button",
            "#apply-button",
            "button.apply-button",
            "button[class*='apply-button']",
            "button#company-site-button",
            "button[class*='company-site']",
            "button:has-text('Apply on company site')",
            "a:has-text('Apply on company site')",
            "button:text-is('Apply')",
            "button:text-is('Applied')",
            "button:has-text('Apply')",
        ]
        for sel in selectors:
            loc = job_page.locator(sel)
            cnt = await loc.count()
            for i in range(cnt):
                cand = loc.nth(i)
                try:
                    if not await cand.is_visible():
                        continue
                    txt = (await cand.text_content() or "").strip()
                    low = txt.lower()
                    if "filter" in low or "login to apply" in low:
                        if "login to apply" in low:
                            return cand, txt
                        continue
                    if "apply" in low:
                        return cand, txt
                except Exception:
                    continue
        return None, ""

    async def process_job_application(self, context: BrowserContext, page: Page, card, job_url: str) -> Tuple[str, str]:
        """Clicks Apply and handles direct apply, chatbot drawers, popup tabs, and dynamic screening forms."""
        if not job_url:
            return "FAILED", "No valid job URL available"

        job_page = await context.new_page()
        popup_page: Optional[Page] = None

        def handle_popup(p: Page):
            nonlocal popup_page
            popup_page = p

        context.on("page", handle_popup)
        try:
            await self.goto_with_retry(job_page, job_url, retries=3, timeout=30000)
            try:
                await job_page.locator("button#apply-button, button.apply-button, button#company-site-button, button:has-text('Apply'), a:has-text('Apply on company site')").first.wait_for(state="visible", timeout=7000)
            except Exception:
                await asyncio.sleep(2)

            apply_btn, btn_text = await self._find_primary_apply_button(job_page)
            if not apply_btn:
                return "FAILED", "Apply button not found on detail page"

            btn_lower = btn_text.lower()
            if "login" in btn_lower:
                return "FAILED", "Session expired (Login to apply shown)"
            if "company site" in btn_lower and self.settings.agent.skip_external_redirects:
                return "SKIPPED_EXTERNAL", "Redirects to external company site"
            if "applied" in btn_lower:
                return "ALREADY_APPLIED", "Already applied button present"

            self.log("Clicking Apply button on job detail page...", "DEBUG")
            try:
                await apply_btn.click()
            except Exception:
                await apply_btn.click(force=True)
            await asyncio.sleep(2.5)

            target_page = popup_page if popup_page else job_page
            is_popup = popup_page is not None
            if popup_page:
                self.log("Detected new popup window for application questionnaire!", "INFO")
                try:
                    await popup_page.wait_for_load_state("domcontentloaded", timeout=12000)
                except Exception:
                    pass
                await asyncio.sleep(1.5)

            target_url_lower = (target_page.url or "").lower()
            is_external_domain = bool(target_url_lower and "naukri.com" not in target_url_lower and not target_url_lower.startswith("about:"))
            if "company site" in btn_lower or is_external_domain:
                if self.settings.agent.skip_external_redirects:
                    return "SKIPPED_EXTERNAL", f"Redirects to external site ({target_page.url[:60]})"
                self.log(f"Navigating external career portal: {target_page.url}", "INFO")
                solver = ExternalPortalSolver(self.qa, self.settings, log_callback=self.log)
                return await solver.solve(target_page)

            return await self.solve_questionnaire_on_page(target_page, is_popup=is_popup)

        except Exception as ex:
            return "FAILED", f"Error in job detail tab: {ex}"
        finally:
            try:
                context.remove_listener("page", handle_popup)
            except Exception:
                pass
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

    def answer_question_from_resume(self, question_text: str, profile=None) -> str:
        """Derives a contextual response using Profile -> Resume -> Generic fallback."""
        if profile is not None and profile is not self.settings.profile:
            return QuestionAnswerer(profile, self.settings.search).answer_text_question(question_text)
        return self.qa.answer_text_question(question_text)

    def select_best_option(self, options: List[str], question_context: str, profile=None) -> int:
        """Finds the best matching option index for single-select questions."""
        if profile is not None and profile is not self.settings.profile:
            return QuestionAnswerer(profile, self.settings.search).select_single_option(options, question_context)
        return self.qa.select_single_option(options, question_context)

    def select_multiple_options(self, options: List[str], question_context: str) -> List[int]:
        """Finds matching option indices for multi-select checkboxes/pills."""
        return self.qa.select_multiple_options(options, question_context)

    async def _check_application_success(self, page: Page) -> Optional[str]:
        """Checks for genuine Naukri application success indicators without false-matching whole document."""
        try:
            url_lower = (page.url or "").lower()
            result = await page.evaluate("""() => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };

                const successPhrases = [
                    'you have successfully applied',
                    'applied successfully',
                    'successfully applied',
                    'application submitted',
                    'your application has been submitted',
                    'thank you for applying',
                    'thanks for applying'
                ];

                // 1. Check dedicated status/toast/message selectors
                const statusSelectors = [
                    '.apply-message', '.success-message', '.applied-message',
                    '.apply-status-header', '[class*="applyStatus"]', '[class*="applied-msg"]',
                    '[class*="apply-msg"]', '.toast', '[role="alert"]',
                    '[class*="botMsg"]', 'li[class*="botItem"]', '.chatbot_MessageContainer'
                ];
                for (const sel of statusSelectors) {
                    const els = document.querySelectorAll(sel);
                    for (const el of els) {
                        if (!isVisible(el)) continue;
                        const txt = (el.innerText || '').toLowerCase();
                        for (const p of successPhrases) {
                            if (txt.includes(p)) return txt.trim().slice(0, 120);
                        }
                    }
                }

                // 2. Check if Apply button transitioned to "Applied" and no questionnaire drawer is open
                const drawerSelectors = [
                    '.chatbot_Drawer', '[class*="chatbot_Drawer"]', '[role="dialog"]',
                    '.apply-modal', '.questionnaire-modal'
                ];
                const hasOpenDrawer = drawerSelectors.some(sel => {
                    const el = document.querySelector(sel);
                    return el && isVisible(el);
                });

                if (!hasOpenDrawer) {
                    const applyBtns = document.querySelectorAll('#apply-button, button.apply-button, button[class*="apply-button"], [class*="apply-button"]');
                    for (const btn of applyBtns) {
                        if (!isVisible(btn)) continue;
                        const t = (btn.innerText || '').trim().toLowerCase();
                        if (t === 'applied' || t.includes('already applied')) {
                            return 'Apply button changed to Applied';
                        }
                    }
                }

                // 3. Check short leaf nodes for explicit confirmation
                const leaves = document.querySelectorAll('h1, h2, h3, p, span, div.msg');
                for (const el of leaves) {
                    if (!isVisible(el) || el.children.length > 2) continue;
                    const txt = (el.innerText || '').trim().toLowerCase();
                    if (txt.length > 180) continue;
                    for (const p of successPhrases) {
                        if (txt.includes(p)) return txt;
                    }
                }

                return null;
            }""")
            if result:
                return str(result)
            if any(k in url_lower for k in ("apply-success", "application-submitted", "/myapply")):
                return "Redirected to application confirmation page"
        except Exception:
            pass
        return None

    async def _find_questionnaire_root(self, frame: Frame, is_popup: bool = False) -> Optional[Locator]:
        """Locates the active questionnaire / chatbot drawer / modal container inside a frame."""
        container_selectors = [
            "div.chatbot_Drawer",
            "div[class*='chatbot_Drawer']",
            "div[id*='chatbot']",
            "div[class*='chatbot']",
            "div[role='dialog']",
            "div.apply-modal",
            "div.questionnaire-modal",
            "div[class*='questionnaire']",
            "div.modal-content",
            "div.drawer-wrapper",
            "form[class*='apply']",
            "form[class*='question']",
        ]
        for sel in container_selectors:
            loc = frame.locator(sel)
            cnt = await loc.count()
            for i in range(cnt):
                cand = loc.nth(i)
                try:
                    if await cand.is_visible():
                        return cand
                except Exception:
                    continue

        if is_popup or "apply" in (frame.url or "").lower():
            for sel in ["form", "main", "body"]:
                loc = frame.locator(sel)
                if await loc.count() > 0:
                    return loc.first
        return None

    async def _extract_chatbot_question(self, root: Locator) -> str:
        """Extracts the latest active bot/question text inside a chatbot drawer or form."""
        try:
            txt = await root.evaluate("""(rootEl) => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const s = window.getComputedStyle(el);
                    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity) > 0;
                };
                const qSelectors = [
                    '.botMsg', 'div[class*="botMsg"]', 'li[class*="botItem"]',
                    'div[class*="botItem"]', '.msg-txt', '[class*="questionText"]',
                    '[class*="question-title"]', 'legend', 'h3', 'h4'
                ];
                let candidates = [];
                for (const sel of qSelectors) {
                    rootEl.querySelectorAll(sel).forEach(el => {
                        if (isVisible(el)) {
                            const t = (el.innerText || '').trim();
                            if (t && t.length > 2) candidates.push(t);
                        }
                    });
                    if (candidates.length > 0) break;
                }
                if (candidates.length > 0) {
                    return candidates[candidates.length - 1];
                }
                return '';
            }""")
            return (txt or "").strip()
        except Exception:
            return ""

    async def _extract_element_question(self, el: Locator, root: Locator, fallback_question: str = "") -> str:
        """Finds the closest question/label text associated with a specific input, select, or group."""
        try:
            q = await el.evaluate("""(node, rootEl) => {
                const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const parts = [];

                // 1. Explicit <label for="id">
                if (node.id) {
                    const lbl = (rootEl || document).querySelector('label[for="' + CSS.escape(node.id) + '"]');
                    if (lbl) parts.push(clean(lbl.innerText));
                }
                // 2. aria-labelledby / aria-label / placeholder / name
                const ariaLblBy = node.getAttribute('aria-labelledby');
                if (ariaLblBy) {
                    const ref = document.getElementById(ariaLblBy);
                    if (ref) parts.push(clean(ref.innerText));
                }
                if (node.getAttribute('aria-label')) parts.push(clean(node.getAttribute('aria-label')));
                if (node.getAttribute('placeholder')) parts.push(clean(node.getAttribute('placeholder')));

                // 3. Walk up ancestors looking for this field's own question container / label
                let curr = node;
                for (let depth = 0; depth < 4 && curr && curr !== rootEl; depth++) {
                    const parent = curr.parentElement;
                    if (!parent) break;

                    // Only inspect immediate preceding sibling at depth 0 (when sibling is a label/heading, not another field block)
                    if (depth === 0) {
                        let prev = curr.previousElementSibling;
                        if (prev && !prev.querySelector('input, select, textarea')) {
                            const pt = clean(prev.innerText);
                            if (pt && pt.length > 2 && pt.length < 250) parts.push(pt);
                        }
                    }

                    // Stop if parent wraps multiple independent inputs (unless it's a radio/checkbox group)
                    const fieldCount = parent.querySelectorAll('input:not([type="radio"]):not([type="checkbox"]), select, textarea').length;
                    if (depth > 0 && fieldCount > 1) break;

                    // Label or heading directly inside this field's parent
                    const qEl = parent.querySelector(':scope > label, :scope > .label, :scope > legend, :scope > [class*="question"], :scope > [class*="title"], :scope > p, :scope > span');
                    if (qEl && qEl !== node && !qEl.contains(node) && !qEl.querySelector('input, select, textarea')) {
                        const qt = clean(qEl.innerText);
                        if (qt && qt.length > 2 && qt.length < 250) parts.push(qt);
                    }
                    curr = parent;
                }
                return parts.filter(Boolean).join(' | ');
            }""", await root.element_handle())
            combined = f"{fallback_question} | {q}".strip(" |")
            return combined if combined else fallback_question
        except Exception:
            return fallback_question

    async def _solve_frame_root(self, root: Locator, is_chatbot: bool = False) -> Tuple[int, str]:
        """Solves text inputs, selects, custom dropdowns, radio groups, checkboxes, and chatbot pills inside root."""
        fields_answered = 0
        latest_q = await self._extract_chatbot_question(root) if is_chatbot else ""

        # --- 1. Written Inputs (input text/number/tel/email/date/untyped, textarea, contenteditable) ---
        text_selectors = (
            "input[type='text'], input[type='number'], input[type='tel'], input[type='email'], "
            "input[type='date'], input:not([type]), textarea, div[contenteditable='true'], [contenteditable='true']"
        )
        text_inputs = await root.locator(text_selectors).all()
        for inp in text_inputs:
            try:
                if not await inp.is_visible():
                    continue
                is_disabled = await inp.evaluate("""el => {
                    if (el.disabled || el.readOnly) return true;
                    if (el.closest('header, nav, [class*="nI-gNb"], [class*="suggestor"]')) return true;
                    const ph = (el.getAttribute('placeholder') || '').toLowerCase();
                    if (ph.includes('search jobs') || ph.includes('enter skills') || ph.includes('enter keyword')) return true;
                    return false;
                }""")
                if is_disabled:
                    continue

                is_ce = await inp.evaluate("el => el.isContentEditable === true")
                current_val = (await inp.inner_text() if is_ce else await inp.input_value()).strip()
                placeholder = (await inp.get_attribute("placeholder") or "").strip()
                input_type = (await inp.get_attribute("type") or "text").lower()
                name_attr = (await inp.get_attribute("name") or "").strip()

                # In multi-field static forms, skip already-filled inputs unless they hold placeholder text
                if current_val and not is_chatbot and current_val.lower() != placeholder.lower():
                    continue
                if current_val and is_chatbot and current_val.lower() != placeholder.lower():
                    # Already filled during this step
                    continue

                q_text = await self._extract_element_question(inp, root, latest_q)
                hint = f"{input_type} {placeholder} {name_attr}"
                ans = self.qa.answer_question_from_resume(q_text, hint) if hasattr(self.qa, "answer_question_from_resume") else self.qa.answer_text_question(q_text, hint)

                # If input type=number, guarantee numeric output
                if input_type == "number" and not re.match(r"^-?\d+(?:\.\d+)?$", ans.strip()):
                    nums = re.findall(r"\d+(?:\.\d+)?", ans)
                    ans = nums[0] if nums else str(int(self.settings.profile.total_experience_years))

                masked_ans = "***" if input_type == "password" or "password" in q_text.lower() else ans[:60]
                self.log(f"Answering written question '{q_text[:70]}' -> '{masked_ans}'", "DEBUG")
                if is_ce:
                    await inp.click()
                    await inp.evaluate("el => { el.innerText = ''; }")
                    await inp.press_sequentially(ans, delay=15)
                else:
                    await inp.click()
                    await inp.fill(ans)
                    await inp.evaluate("el => { el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }")
                fields_answered += 1
            except Exception as e:
                self.log(f"Text input handling skipped: {e}", "DEBUG")

        # --- 2. Standard HTML <select> Dropdowns ---
        selects = await root.locator("select").all()
        for sel in selects:
            try:
                if not await sel.is_visible() or await sel.is_disabled():
                    continue
                q_text = await self._extract_element_question(sel, root, latest_q)
                opts = await sel.locator("option").all()
                opt_texts = [(await o.text_content() or "").strip() for o in opts]
                if len(opt_texts) > 1:
                    best_idx = self.qa.select_single_option(opt_texts, q_text)
                    val = await opts[best_idx].get_attribute("value")
                    self.log(f"Selecting dropdown option '{opt_texts[best_idx]}' for '{q_text[:60]}'", "DEBUG")
                    if val is not None:
                        await sel.select_option(value=val)
                    else:
                        await sel.select_option(index=best_idx)
                    fields_answered += 1
            except Exception:
                pass

        # --- 3. Custom UI Dropdowns & Comboboxes ---
        custom_dds = await root.locator("div[role='combobox'], .select-control, .dropdown-title, div[class*='select__control'], div[class*='dropdown-trigger']").all()
        for dd in custom_dds:
            try:
                if not await dd.is_visible():
                    continue
                q_text = await self._extract_element_question(dd, root, latest_q)
                await dd.click(force=True)
                await asyncio.sleep(0.4)
                option_items = await root.locator("div[role='option'], li[role='option'], li[class*='option'], div[class*='option']:not([class*='options']), span[class*='option']").all()
                visible_opts = []
                for item in option_items:
                    if await item.is_visible():
                        visible_opts.append(item)
                if visible_opts:
                    opt_texts = [(await o.text_content() or "").strip() for o in visible_opts]
                    best_idx = self.qa.select_single_option(opt_texts, q_text)
                    self.log(f"Selecting custom dropdown '{opt_texts[best_idx]}' for '{q_text[:60]}'", "DEBUG")
                    await visible_opts[best_idx].click(force=True)
                    fields_answered += 1
            except Exception:
                pass

        # --- 4. Radio Button Groups (Single-Select) ---
        radios_handled = await self._handle_radio_groups(root, latest_q)
        fields_answered += radios_handled

        # --- 5. Checkbox Groups (Multi-Select) ---
        checks_handled = await self._handle_checkbox_groups(root, latest_q)
        fields_answered += checks_handled

        # --- 6. Chatbot Option Pills / Chips (when not backed by native radio/checkbox inputs) ---
        if radios_handled == 0 and checks_handled == 0:
            pills_handled = await self._handle_chatbot_pills(root, latest_q)
            fields_answered += pills_handled

        return fields_answered, latest_q

    async def _handle_radio_groups(self, root: Locator, latest_q: str) -> int:
        """Groups radio buttons by name/container and selects the single best option per group."""
        radios = await root.locator("input[type='radio']").all()
        if not radios:
            return 0

        groups: Dict[str, List[Tuple[Locator, str, str]]] = {}
        for idx, rad in enumerate(radios):
            try:
                info = await rad.evaluate("""(el, rootEl) => {
                    if (el.disabled) return null;
                    const s = window.getComputedStyle(el.parentElement || el);
                    if (s.display === 'none' || s.visibility === 'hidden') return null;

                    let lblText = '';
                    if (el.id) {
                        const lbl = (rootEl || document).querySelector('label[for="' + CSS.escape(el.id) + '"]');
                        if (lbl) lblText = (lbl.innerText || '').trim();
                    }
                    if (!lblText) {
                        const wrapLbl = el.closest('label');
                        if (wrapLbl) lblText = (wrapLbl.innerText || '').trim();
                    }
                    if (!lblText && el.parentElement) {
                        lblText = (el.parentElement.innerText || '').trim();
                    }
                    const name = el.getAttribute('name') || '';
                    const grpEl = el.closest('fieldset, [role="radiogroup"], [class*="InputContainer"], [class*="radio-group"], [class*="question"], [class*="form-group"], ul, form') || el.parentElement?.parentElement;
                    const grpKey = name ? ('name:' + name) : ('grp:' + (grpEl ? Array.from(document.querySelectorAll('*')).indexOf(grpEl) : '0'));
                    return { lblText, grpKey, checked: !!el.checked };
                }""", await root.element_handle())
                if not info or not info["lblText"]:
                    continue
                groups.setdefault(info["grpKey"], []).append((rad, info["lblText"], info["checked"]))
            except Exception:
                continue

        answered = 0
        for grp_key, items in groups.items():
            # Skip if an option in this radio group is already selected (unless chatbot active group)
            if any(checked for _, _, checked in items):
                continue
            opt_texts = [lbl for _, lbl, _ in items]
            q_text = await self._extract_element_question(items[0][0], root, latest_q)
            best_idx = self.qa.select_single_option(opt_texts, q_text)
            chosen_rad, chosen_lbl, _ = items[best_idx]
            self.log(f"Single-select radio '{chosen_lbl}' for '{q_text[:60]}'", "DEBUG")
            try:
                # Try clicking associated label first (handles custom CSS hidden inputs cleanly)
                rad_id = await chosen_rad.get_attribute("id")
                clicked = False
                if rad_id:
                    lbl_loc = root.locator(f"label[for='{rad_id}']")
                    if await lbl_loc.count() > 0 and await lbl_loc.first.is_visible():
                        await lbl_loc.first.click(force=True)
                        clicked = True
                if not clicked:
                    await chosen_rad.check(force=True)
                answered += 1
            except Exception:
                try:
                    await chosen_rad.click(force=True)
                    answered += 1
                except Exception:
                    pass
        return answered

    async def _handle_checkbox_groups(self, root: Locator, latest_q: str) -> int:
        """Groups checkboxes by question container and selects all matching options (Multi-Select)."""
        checks = await root.locator("input[type='checkbox']").all()
        if not checks:
            return 0

        groups: Dict[str, List[Tuple[Locator, str, bool]]] = {}
        for chk in checks:
            try:
                info = await chk.evaluate("""(el, rootEl) => {
                    if (el.disabled) return null;
                    const s = window.getComputedStyle(el.parentElement || el);
                    if (s.display === 'none' || s.visibility === 'hidden') return null;

                    let lblText = '';
                    if (el.id) {
                        const lbl = (rootEl || document).querySelector('label[for="' + CSS.escape(el.id) + '"]');
                        if (lbl) lblText = (lbl.innerText || '').trim();
                    }
                    if (!lblText) {
                        const wrapLbl = el.closest('label');
                        if (wrapLbl) lblText = (wrapLbl.innerText || '').trim();
                    }
                    if (!lblText && el.parentElement) {
                        lblText = (el.parentElement.innerText || '').trim();
                    }
                    const grpEl = el.closest('fieldset, [role="group"], [class*="InputContainer"], [class*="checkbox-group"], [class*="question"], [class*="form-group"], ul, form') || el.parentElement?.parentElement;
                    const grpKey = 'chk:' + (grpEl ? Array.from(document.querySelectorAll('*')).indexOf(grpEl) : '0');
                    return { lblText, grpKey, checked: !!el.checked };
                }""", await root.element_handle())
                if not info or not info["lblText"]:
                    continue
                groups.setdefault(info["grpKey"], []).append((chk, info["lblText"], info["checked"]))
            except Exception:
                continue

        answered = 0
        for grp_key, items in groups.items():
            if any(checked for _, _, checked in items):
                continue
            opt_texts = [lbl for _, lbl, _ in items]
            q_text = await self._extract_element_question(items[0][0], root, latest_q)
            chosen_indices = self.qa.select_multiple_options(opt_texts, q_text)
            for idx in chosen_indices:
                chosen_chk, chosen_lbl, _ = items[idx]
                self.log(f"Multi-select checkbox '{chosen_lbl}' for '{q_text[:60]}'", "DEBUG")
                try:
                    chk_id = await chosen_chk.get_attribute("id")
                    clicked = False
                    if chk_id:
                        lbl_loc = root.locator(f"label[for='{chk_id}']")
                        if await lbl_loc.count() > 0 and await lbl_loc.first.is_visible():
                            await lbl_loc.first.click(force=True)
                            clicked = True
                    if not clicked:
                        await chosen_chk.check(force=True)
                    answered += 1
                except Exception:
                    try:
                        await chosen_chk.click(force=True)
                        answered += 1
                    except Exception:
                        pass
        return answered

    async def _handle_chatbot_pills(self, root: Locator, latest_q: str) -> int:
        """Handles Naukri chatbot clickable option pills/chips (both single-select and multi-select)."""
        pill_selector = (
            "[role='radio'], [role='checkbox'], [role='option'], "
            "div[class*='ssrc__radio'], div[class*='mcc__'], "
            "div[class*='chip'], button[class*='chip'], li[class*='option'], "
            ".bot-option, .option-text, div[class*='optionPill']"
        )
        pills = await root.locator(pill_selector).all()
        visible_pills: List[Tuple[Locator, str, bool]] = []
        seen_texts = set()

        for pill in pills:
            try:
                if not await pill.is_visible():
                    continue
                txt = (await pill.text_content() or "").strip()
                if not txt or len(txt) > 80 or txt in seen_texts:
                    continue
                # Skip action buttons disguised as pills
                if txt.lower() in ("save", "submit", "next", "continue", "send", "close", "cancel"):
                    continue
                role = (await pill.get_attribute("role") or "").lower()
                cls = (await pill.get_attribute("class") or "").lower()
                is_multi_pill = (role == "checkbox") or any(k in cls for k in ("mcc__", "multi", "checkbox"))
                seen_texts.add(txt)
                visible_pills.append((pill, txt, is_multi_pill))
            except Exception:
                continue

        if not visible_pills:
            return 0

        opt_texts = [t for _, t, _ in visible_pills]
        q_lower = latest_q.lower()
        is_multi = any(m for _, _, m in visible_pills) or any(
            k in q_lower for k in ("select all", "multiple", "which of the following", "skills you have", "technologies")
        )

        answered = 0
        if is_multi:
            indices = self.qa.select_multiple_options(opt_texts, latest_q)
            for idx in indices:
                pill, txt, _ = visible_pills[idx]
                self.log(f"Selecting multi-select chatbot pill: '{txt}'", "DEBUG")
                try:
                    await pill.click()
                except Exception:
                    await pill.click(force=True)
                answered += 1
        else:
            best_idx = self.qa.select_single_option(opt_texts, latest_q)
            pill, txt, _ = visible_pills[best_idx]
            self.log(f"Selecting single-select chatbot pill: '{txt}'", "DEBUG")
            try:
                await pill.click()
            except Exception:
                await pill.click(force=True)
            answered += 1

        return answered

    async def _find_action_button(self, root: Locator) -> Optional[Locator]:
        """Finds the genuine Save / Submit / Next / Send button inside the questionnaire container."""
        selectors = [
            "button:has-text('Save')",
            "button:has-text('Submit')",
            "button:has-text('Continue')",
            "button:has-text('Next')",
            "button:has-text('Send')",
            "button:has-text('Apply')",
            "input[type='submit']",
            ".saveBtn",
            ".bot-save-btn",
            "div.sendMsg",
            "button.sendMsg",
            "[class*='sendMsg']",
            "[class*='saveBtn']",
            "[role='button']:has-text('Save')",
            "[role='button']:has-text('Submit')",
        ]
        for sel in selectors:
            btns = root.locator(sel)
            cnt = await btns.count()
            for i in range(cnt):
                cand = btns.nth(i)
                try:
                    if not await cand.is_visible():
                        continue
                    is_disabled = await cand.evaluate("""el => {
                        if (el.disabled) return true;
                        const ariaDis = el.getAttribute('aria-disabled');
                        if (ariaDis === 'true') return true;
                        const cls = (el.className || '').toString().toLowerCase();
                        if (cls.includes('disabled')) return true;
                        const s = window.getComputedStyle(el);
                        if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0 || s.pointerEvents === 'none') return true;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) return true;
                        return false;
                    }""")
                    if is_disabled:
                        continue
                    txt = (await cand.text_content() or "").strip().lower()
                    if any(bad in txt for bad in ("skip", "cancel", "close", "dismiss")):
                        continue
                    return cand
                except Exception:
                    continue
        return None

    async def solve_questionnaire_on_page(self, page: Page, is_popup: bool = False) -> Tuple[str, str]:
        """Iteratively solves Naukri chatbot drawers, single/multi-selects, written inputs, and forms."""
        max_steps = 15
        last_signature = None
        stagnant_steps = 0

        for step in range(max_steps):
            try:
                # 1. Check for genuine success confirmation
                success_msg = await self._check_application_success(page)
                if success_msg:
                    return "APPLIED", f"Application submitted ({success_msg})"

                all_frames = list(dict.fromkeys(page.frames))
                fields_answered = 0
                clicked_action = False
                current_question = ""
                found_any_root = False

                for frame in all_frames:
                    root = await self._find_questionnaire_root(frame, is_popup=is_popup)
                    if not root:
                        continue
                    found_any_root = True

                    root_cls = (await root.get_attribute("class") or "").lower()
                    root_id = (await root.get_attribute("id") or "").lower()
                    is_chatbot = "chatbot" in root_cls or "chatbot" in root_id or (await root.locator(".botMsg, div[class*='botMsg'], li[class*='botItem']").count() > 0)

                    answered, q_text = await self._solve_frame_root(root, is_chatbot=is_chatbot)
                    fields_answered += answered
                    if q_text:
                        current_question = q_text

                    # Try clicking Save / Submit / Send / Next inside this root
                    action_btn = await self._find_action_button(root)
                    if action_btn:
                        btn_text = (await action_btn.text_content() or "Submit").strip()
                        self.log(f"[Step {step+1}] Clicking action button: '{btn_text}'", "DEBUG")
                        try:
                            await action_btn.click(timeout=5000)
                            clicked_action = True
                        except Exception:
                            try:
                                if await action_btn.is_visible():
                                    await action_btn.click(force=True, timeout=4000)
                                    clicked_action = True
                                else:
                                    clicked_action = True
                            except Exception as click_err:
                                self.log(f"[Step {step+1}] Action button click skipped after transition: {click_err}", "DEBUG")
                        await asyncio.sleep(2.0)
                        break
                    elif answered > 0 and is_chatbot:
                        # Some chatbot text fields submit on Enter key
                        try:
                            await page.keyboard.press("Enter")
                            clicked_action = True
                            await asyncio.sleep(2.0)
                            break
                        except Exception:
                            pass

                # Check again right after clicking action
                success_msg = await self._check_application_success(page)
                if success_msg:
                    return "APPLIED", f"Application submitted ({success_msg})"

                if not found_any_root:
                    if step == 0:
                        # Give page one more brief moment for toast or drawer animation
                        await asyncio.sleep(1.5)
                        success_msg = await self._check_application_success(page)
                        if success_msg:
                            return "APPLIED", f"Application submitted ({success_msg})"
                        return "FAILED", "No confirmation or questionnaire appeared after clicking Apply"
                    # Drawer closed cleanly after answering/submitting previous step!
                    return "APPLIED", "Questionnaire completed and drawer closed"

                sig = (current_question, fields_answered, clicked_action)
                if sig == last_signature and fields_answered == 0 and not clicked_action:
                    stagnant_steps += 1
                    if stagnant_steps >= 2:
                        note = f"Stuck on question: '{current_question[:80]}'" if current_question else "No actionable controls found in questionnaire"
                        return "SKIPPED_QUESTION", note
                elif sig == last_signature and current_question:
                    stagnant_steps += 1
                    if stagnant_steps >= 3:
                        return "SKIPPED_QUESTION", f"Could not advance past: '{current_question[:80]}'"
                else:
                    stagnant_steps = 0
                last_signature = sig

                if not clicked_action and fields_answered == 0:
                    await asyncio.sleep(1.0)

            except Exception as e:
                self.log(f"Questionnaire solver error at step {step+1}: {e}", "WARNING")
                return "FAILED", f"Questionnaire error at step {step+1}: {e}"

        # If loop finished without explicit confirmation, verify once more before deciding
        success_msg = await self._check_application_success(page)
        if success_msg:
            return "APPLIED", f"Application submitted ({success_msg})"
        return "SKIPPED_QUESTION", "Reached max questionnaire steps without submission confirmation"
