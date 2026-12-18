import asyncio
import re
import textwrap
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple
from playwright.async_api import Frame, Locator, Page

from config import AppSettings
from qa_engine import QuestionAnswerer

UPLOADS_DIR = Path(__file__).parent / "uploads"


def _escape_pdf_text(s: str) -> str:
    ascii_s = s.encode("latin-1", "replace").decode("latin-1")
    return ascii_s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def generate_resume_pdf(resume_text: str, full_name: str, out_path: Path) -> Path:
    """Generates a valid minimal single/multi-line PDF from resume_text using pure Python."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = (resume_text or f"{full_name}\nSoftware Engineer").strip()
    lines: List[str] = []
    for para in raw.splitlines():
        clean = para.strip()
        if not clean:
            lines.append("")
        else:
            lines.extend(textwrap.wrap(clean, width=90) or [""])
    lines = lines[:55]

    content_cmds = ["BT", "/F1 10 Tf", "50 760 Td", "13 TL"]
    for line in lines:
        content_cmds.append(f"({_escape_pdf_text(line)}) Tj T*")
    content_cmds.append("ET")
    stream_bytes = "\n".join(content_cmds).encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1") + stream_bytes + b"\nendstream\nendobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    out_path.write_bytes(bytes(pdf))
    return out_path


def ensure_resume_file(settings: AppSettings) -> Optional[Path]:
    """Returns configured resume file path if valid, otherwise generates a PDF from resume_text."""
    configured = (getattr(settings.profile, "resume_file_path", "") or "").strip()
    if configured:
        p = Path(configured)
        if p.exists() and p.is_file():
            return p
    if (settings.profile.resume_text or "").strip():
        return generate_resume_pdf(
            settings.profile.resume_text,
            settings.profile.full_name,
            UPLOADS_DIR / "auto_resume.pdf",
        )
    return None


class ExternalPortalSolver:
    """Handles external career sites & ATS portals (Landing CTA, Sign In / Sign Up, Resume Upload, Multi-step Forms)."""

    def __init__(
        self,
        qa: QuestionAnswerer,
        settings: AppSettings,
        log_callback: Optional[Callable[[str, str], None]] = None,
    ):
        self.qa = qa
        self.settings = settings
        self.log = log_callback or (lambda msg, lvl="INFO": print(f"[{lvl}] {msg}"))

    async def _detect_human_gate(self, page: Page) -> Optional[str]:
        """Detects CAPTCHA / anti-bot / OTP gates without attempting to bypass them."""
        try:
            gate = await page.evaluate("""() => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden') return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const captchaSelectors = [
                    'iframe[src*="recaptcha"]',
                    'iframe[src*="hcaptcha"]',
                    'iframe[src*="challenges.cloudflare.com"]',
                    '.g-recaptcha', '.h-captcha', '.cf-turnstile'
                ];
                for (const sel of captchaSelectors) {
                    const el = document.querySelector(sel);
                    if (el && isVisible(el)) return 'CAPTCHA challenge detected';
                }
                const bodyText = (document.body ? document.body.innerText : '').toLowerCase();
                if (bodyText.includes('verify you are human') || bodyText.includes('complete the security check')) {
                    return 'Human verification gate detected';
                }
                const otpHints = ['verification code sent', 'enter the otp', 'enter verification code', 'check your email for a code'];
                for (const h of otpHints) {
                    if (bodyText.includes(h)) return 'Email OTP / verification code required';
                }
                return null;
            }""")
            if gate:
                return str(gate)
        except Exception:
            pass
        return None

    async def _check_external_success(self, page: Page) -> Optional[str]:
        """Checks visible banners/headings on external ATS sites for genuine submission confirmation."""
        try:
            msg = await page.evaluate("""() => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const phrases = [
                    'thank you for applying',
                    'thanks for applying',
                    'application submitted',
                    'your application has been submitted',
                    'application has been received',
                    'we have received your application',
                    'successfully applied',
                    'you have already applied',
                    'already applied for this'
                ];
                const nodes = document.querySelectorAll('h1, h2, h3, p, [role="alert"], [role="status"], .success, .confirmation, .alert-success');
                for (const el of nodes) {
                    if (!isVisible(el)) continue;
                    const t = (el.innerText || '').trim().toLowerCase();
                    if (!t || t.length > 260) continue;
                    for (const p of phrases) {
                        if (t.includes(p)) return t.slice(0, 120);
                    }
                }
                return null;
            }""")
            return str(msg) if msg else None
        except Exception:
            return None

    async def _extract_field_label(self, el: Locator) -> str:
        try:
            lbl = await el.evaluate("""(node) => {
                const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const parts = [];
                if (node.id) {
                    const l = document.querySelector('label[for="' + CSS.escape(node.id) + '"]');
                    if (l) parts.push(clean(l.innerText));
                }
                const ariaLblBy = node.getAttribute('aria-labelledby');
                if (ariaLblBy) {
                    const ref = document.getElementById(ariaLblBy);
                    if (ref) parts.push(clean(ref.innerText));
                }
                if (node.getAttribute('aria-label')) parts.push(clean(node.getAttribute('aria-label')));
                if (node.getAttribute('placeholder')) parts.push(clean(node.getAttribute('placeholder')));
                if (node.getAttribute('name')) parts.push(clean(node.getAttribute('name').replace(/[_\\-]+/g, ' ')));

                let curr = node;
                for (let d = 0; d < 4 && curr; d++) {
                    const p = curr.parentElement;
                    if (!p) break;
                    if (d === 0 && curr.previousElementSibling && !curr.previousElementSibling.querySelector('input, select, textarea')) {
                        const pt = clean(curr.previousElementSibling.innerText);
                        if (pt && pt.length < 220) parts.push(pt);
                    }
                    const multi = p.querySelectorAll('input:not([type="radio"]):not([type="checkbox"]), select, textarea').length > 1;
                    if (d > 0 && multi) break;
                    const qEl = p.querySelector(':scope > label, :scope > .label, :scope > legend, :scope > [class*="label"], :scope > [class*="question"], :scope > p, :scope > span');
                    if (qEl && qEl !== node && !qEl.contains(node) && !qEl.querySelector('input, select, textarea')) {
                        const qt = clean(qEl.innerText);
                        if (qt && qt.length < 220) parts.push(qt);
                    }
                    curr = p;
                }
                return parts.filter(Boolean).join(' | ');
            }""")
            return (lbl or "").strip()
        except Exception:
            return ""

    async def _dismiss_cookie_banner(self, page: Page):
        for sel in (
            "#onetrust-accept-btn-handler",
            "button:has-text('Accept All')",
            "button:has-text('Accept Cookies')",
        ):
            try:
                loc = page.locator(sel)
                if await loc.count() > 0 and await loc.first.is_visible():
                    await loc.first.click(timeout=2000)
                    await asyncio.sleep(0.3)
                    break
            except Exception:
                pass

    async def _upload_resumes(self, frame: Frame) -> int:
        resume_path = ensure_resume_file(self.settings)
        if not resume_path:
            return 0
        uploaded = 0
        file_inputs = await frame.locator("input[type='file']").all()
        for idx, finp in enumerate(file_inputs):
            try:
                has_files = await finp.evaluate("el => el.files && el.files.length > 0")
                if has_files:
                    continue
                lbl = (await self._extract_field_label(finp)).lower()
                # Skip explicit cover-letter-only inputs when multiple file inputs exist
                if len(file_inputs) > 1 and "cover" in lbl and "resume" not in lbl and "cv" not in lbl:
                    continue
                await finp.set_input_files(str(resume_path))
                self.log(f"Uploaded resume file '{resume_path.name}' to external portal input", "INFO")
                uploaded += 1
            except Exception as e:
                self.log(f"File upload skipped on input #{idx+1}: {e}", "DEBUG")
        return uploaded

    async def _handle_auth_gate(self, page: Page, tried_modes: Set[str]) -> Tuple[Optional[str], Optional[str]]:
        """Handles Sign In / Create Account / Sign Up gates using configured email + portal_password.
        Returns (terminal_status_or_None, message_or_action_taken).
        """
        pwd_inputs = page.locator("input[type='password']:visible")
        pwd_count = await pwd_inputs.count()

        # Check for auth landing screen without password input yet
        if pwd_count == 0:
            # Prefer guest/manual apply if offered
            for guest_sel in (
                "button:has-text('Apply Manually')",
                "a:has-text('Apply Manually')",
                "button:has-text('Continue as Guest')",
                "a:has-text('Continue as Guest')",
                "button:has-text('Apply without')",
            ):
                loc = page.locator(guest_sel)
                if await loc.count() > 0 and await loc.first.is_visible():
                    await loc.first.click(timeout=4000)
                    await asyncio.sleep(1.5)
                    return None, "clicked_guest_or_manual"
            return None, None

        portal_pwd = (getattr(self.settings.profile, "portal_password", "") or "").strip()
        if not portal_pwd:
            return "FAILED", "External portal requires login/signup; set Portal Password in Preferences"

        body_low = (await page.evaluate("() => document.body ? document.body.innerText.toLowerCase() : ''")) or ""

        # Check if an auth error occurred on the previous attempt -> switch mode
        signin_err = any(k in body_low for k in (
            "invalid email", "invalid credentials", "incorrect password", "user not found",
            "account not found", "no account", "does not exist", "doesn't exist",
        ))
        signup_err = any(k in body_low for k in (
            "already exists", "already registered", "email is already", "account already", "already in use",
        ))

        if signin_err and "signin" in tried_modes and "signup" not in tried_modes:
            for sw in ("a:has-text('Create Account')", "button:has-text('Create Account')", "a:has-text('Sign Up')", "button:has-text('Sign Up')", "a:has-text('Register')"):
                loc = page.locator(sw)
                if await loc.count() > 0 and await loc.first.is_visible():
                    self.log("Sign-in failed on external portal; switching to Create Account / Sign Up...", "INFO")
                    await loc.first.click(timeout=4000)
                    await asyncio.sleep(1.5)
                    return None, "switched_to_signup"

        if signup_err and "signup" in tried_modes and "signin" not in tried_modes:
            for sw in ("a:has-text('Sign In')", "button:has-text('Sign In')", "a:has-text('Log In')", "button:has-text('Log In')", "a:has-text('Login')"):
                loc = page.locator(sw)
                if await loc.count() > 0 and await loc.first.is_visible():
                    self.log("Account already exists on external portal; switching to Sign In...", "INFO")
                    await loc.first.click(timeout=4000)
                    await asyncio.sleep(1.5)
                    return None, "switched_to_signin"

        auth_heading = (await page.evaluate("""() => {
            const els = document.querySelectorAll('h1, h2, h3, legend');
            for (const el of els) {
                const s = window.getComputedStyle(el);
                if (s.display !== 'none' && s.visibility !== 'hidden') {
                    return (el.innerText || '').trim().toLowerCase();
                }
            }
            return '';
        }""")) or ""

        if pwd_count >= 2:
            is_signup = True
        elif any(k in auth_heading for k in ("create account", "sign up", "create your account", "register")):
            is_signup = True
        elif any(k in auth_heading for k in ("sign in", "log in", "login")):
            is_signup = False
        else:
            is_signup = await page.locator("button:has-text('Create Account'):visible, button:has-text('Sign Up'):visible, button:has-text('Register'):visible").count() > 0 and \
                        await page.locator("button:has-text('Sign In'):visible, button:has-text('Log In'):visible").count() == 0

        mode = "signup" if is_signup else "signin"
        if mode in tried_modes and len(tried_modes) >= 2:
            return "FAILED", "External portal authentication failed for both Sign In and Sign Up"
        if mode in tried_modes and (signin_err or signup_err):
            return "FAILED", f"External portal {mode} rejected configured credentials"

        self.log(f"Handling external portal {mode} with configured email and portal password...", "INFO")
        tried_modes.add(mode)

        # Fill visible email/text/name fields on the auth form
        inputs = await page.locator("input[type='email'], input[type='text'], input:not([type]), input[type='password']").all()
        for inp in inputs:
            try:
                if not await inp.is_visible() or await inp.is_disabled():
                    continue
                itype = (await inp.get_attribute("type") or "text").lower()
                lbl = await self._extract_field_label(inp)
                if itype == "password" or "password" in lbl.lower():
                    await inp.fill(portal_pwd)
                else:
                    ans = self.qa.answer_text_question(lbl or "email", f"{itype} {lbl}")
                    await inp.fill(ans)
            except Exception:
                pass

        # Check terms/privacy consent checkboxes if present on signup
        checks = await page.locator("input[type='checkbox']").all()
        for chk in checks:
            try:
                if await chk.is_visible() and not await chk.is_checked():
                    lbl = (await self._extract_field_label(chk)).lower()
                    if any(k in lbl for k in ("agree", "terms", "privacy", "policy", "consent", "remember", "")):
                        await chk.check(force=True)
            except Exception:
                pass

        # Click the matching auth submit button for the active mode
        if mode == "signup":
            btn_selectors = (
                "button:has-text('Create Account')", "button:has-text('Sign Up')", "button:has-text('Register')",
                "button[type='submit']", "input[type='submit']",
            )
        else:
            btn_selectors = (
                "button:has-text('Sign In')", "button:has-text('Log In')", "button:has-text('Login')",
                "button[type='submit']", "input[type='submit']",
            )
        for sel in btn_selectors:
            btns = page.locator(sel)
            cnt = await btns.count()
            for i in range(cnt):
                cand = btns.nth(i)
                try:
                    if await cand.is_visible() and not await cand.is_disabled():
                        await cand.click(timeout=5000)
                        await asyncio.sleep(2.5)
                        return None, f"submitted_{mode}"
                except Exception:
                    continue
        return None, None

    async def _click_external_apply_cta(self, page: Page) -> bool:
        """Clicks landing-page Apply CTA on an external job description page when no form is shown yet."""
        cta_selectors = [
            "button:has-text('Apply Manually')",
            "a:has-text('Apply Manually')",
            "button:has-text('Apply for this job')",
            "a:has-text('Apply for this job')",
            "button:has-text('Apply for this position')",
            "a:has-text('Apply for this position')",
            "button:has-text('Apply Now')",
            "a:has-text('Apply Now')",
            "button:has-text(\"I'm Interested\")",
            "a:has-text(\"I'm Interested\")",
            "button:has-text('Start Application')",
            "button:text-is('Apply')",
            "a:text-is('Apply')",
        ]
        for sel in cta_selectors:
            loc = page.locator(sel)
            cnt = await loc.count()
            for i in range(cnt):
                cand = loc.nth(i)
                try:
                    if not await cand.is_visible():
                        continue
                    txt = (await cand.text_content() or "").strip().lower()
                    if "filter" in txt or "linkedin" in txt or "google" in txt:
                        continue
                    self.log(f"Clicking external portal CTA: '{txt}'", "INFO")
                    await cand.click(timeout=5000)
                    await asyncio.sleep(2.5)
                    return True
                except Exception:
                    continue
        return False

    async def _fill_form_in_frame(self, frame: Frame) -> int:
        """Fills visible application fields in a frame (text, select, custom dropdowns, radios, checkboxes, file)."""
        answered = 0
        answered += await self._upload_resumes(frame)

        # 1. Written / Numeric / Email / Date / Password fields
        text_sel = (
            "input[type='text'], input[type='email'], input[type='tel'], input[type='number'], "
            "input[type='url'], input[type='date'], input[type='password'], input:not([type]), "
            "textarea, [contenteditable='true']"
        )
        for inp in await frame.locator(text_sel).all():
            try:
                if not await inp.is_visible() or await inp.is_disabled():
                    continue
                is_readonly = await inp.evaluate("el => !!el.readOnly || !!el.closest('header, nav')")
                if is_readonly:
                    continue
                is_ce = await inp.evaluate("el => el.isContentEditable === true")
                curr = (await inp.inner_text() if is_ce else await inp.input_value()).strip()
                if curr:
                    continue
                itype = (await inp.get_attribute("type") or "text").lower()
                ph = (await inp.get_attribute("placeholder") or "").strip()
                if "search" in ph.lower():
                    continue
                lbl = await self._extract_field_label(inp)
                ans = self.qa.answer_text_question(lbl or ph or itype, f"{itype} {ph} {lbl}")
                if not ans:
                    continue
                if itype == "number" and not re.match(r"^-?\d+(?:\.\d+)?$", ans):
                    nums = re.findall(r"\d+(?:\.\d+)?", ans)
                    ans = nums[0] if nums else str(int(self.qa._get_total_exp()))
                masked = "***" if itype == "password" or "password" in lbl.lower() else ans[:50]
                self.log(f"External field '{(lbl or ph or itype)[:55]}' -> '{masked}'", "DEBUG")
                if is_ce:
                    await inp.click()
                    await inp.press_sequentially(ans, delay=10)
                else:
                    await inp.fill(ans)
                    await inp.evaluate("el => { el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); }")
                answered += 1
            except Exception:
                continue

        # 2. Native <select>
        for sel in await frame.locator("select").all():
            try:
                if not await sel.is_visible() or await sel.is_disabled():
                    continue
                cur_val = (await sel.input_value() or "").strip()
                opts = await sel.locator("option").all()
                opt_texts = [(await o.text_content() or "").strip() for o in opts]
                if len(opt_texts) <= 1:
                    continue
                # Skip if already has a non-placeholder selection
                if cur_val and not self.qa._is_placeholder(cur_val):
                    continue
                lbl = await self._extract_field_label(sel)
                best_idx = self.qa.select_single_option(opt_texts, lbl)
                val = await opts[best_idx].get_attribute("value")
                if val is not None:
                    await sel.select_option(value=val)
                else:
                    await sel.select_option(index=best_idx)
                answered += 1
            except Exception:
                continue

        # 3. Custom Combobox / Listbox buttons
        for dd in await frame.locator("[role='combobox'], button[aria-haspopup='listbox']").all():
            try:
                if not await dd.is_visible():
                    continue
                cur_txt = (await dd.text_content() or "").strip()
                if cur_txt and not self.qa._is_placeholder(cur_txt):
                    continue
                lbl = await self._extract_field_label(dd)
                await dd.click(timeout=3000)
                await asyncio.sleep(0.4)
                opts = [o for o in await frame.locator("[role='option']").all() if await o.is_visible()]
                if opts:
                    opt_texts = [(await o.text_content() or "").strip() for o in opts]
                    best_idx = self.qa.select_single_option(opt_texts, lbl)
                    await opts[best_idx].click(timeout=3000)
                    answered += 1
            except Exception:
                continue

        # 4. Radio groups
        radio_groups: Dict[str, List[Tuple[Locator, str, bool]]] = {}
        for rad in await frame.locator("input[type='radio']").all():
            try:
                info = await rad.evaluate("""el => {
                    if (el.disabled) return null;
                    const s = window.getComputedStyle(el.parentElement || el);
                    if (s.display === 'none' || s.visibility === 'hidden') return null;
                    let lbl = '';
                    if (el.id) {
                        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
                        if (l) lbl = (l.innerText || '').trim();
                    }
                    if (!lbl) lbl = (el.closest('label')?.innerText || el.parentElement?.innerText || '').trim();
                    const key = el.name || ('r:' + (el.closest('fieldset,[role="radiogroup"],form')?.id || '0'));
                    return { lbl, key, checked: !!el.checked };
                }""")
                if info and info["lbl"]:
                    radio_groups.setdefault(info["key"], []).append((rad, info["lbl"], info["checked"]))
            except Exception:
                continue

        for items in radio_groups.values():
            if any(c for _, _, c in items):
                continue
            q = await self._extract_field_label(items[0][0])
            idx = self.qa.select_single_option([lbl for _, lbl, _ in items], q)
            try:
                await items[idx][0].check(force=True)
                answered += 1
            except Exception:
                pass

        # 5. Checkbox groups
        chk_groups: Dict[str, List[Tuple[Locator, str, bool]]] = {}
        for chk in await frame.locator("input[type='checkbox']").all():
            try:
                info = await chk.evaluate("""el => {
                    if (el.disabled) return null;
                    const s = window.getComputedStyle(el.parentElement || el);
                    if (s.display === 'none' || s.visibility === 'hidden') return null;
                    let lbl = '';
                    if (el.id) {
                        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
                        if (l) lbl = (l.innerText || '').trim();
                    }
                    if (!lbl) lbl = (el.closest('label')?.innerText || el.parentElement?.innerText || '').trim();
                    const grp = el.closest('fieldset,[role="group"],[class*="form-group"],[class*="question"],ul,form') || el.parentElement?.parentElement;
                    const key = 'c:' + (grp ? Array.from(document.querySelectorAll('*')).indexOf(grp) : '0');
                    return { lbl, key, checked: !!el.checked };
                }""")
                if info and info["lbl"]:
                    chk_groups.setdefault(info["key"], []).append((chk, info["lbl"], info["checked"]))
            except Exception:
                continue

        for items in chk_groups.values():
            if any(c for _, _, c in items):
                continue
            q = await self._extract_field_label(items[0][0])
            idxs = self.qa.select_multiple_options([lbl for _, lbl, _ in items], q)
            for idx in idxs:
                try:
                    await items[idx][0].check(force=True)
                    answered += 1
                except Exception:
                    pass

        return answered

    async def _click_form_next_or_submit(self, page: Page) -> Optional[str]:
        """Clicks final Submit or Next / Save & Continue button on external ATS form."""
        selectors = [
            "button:has-text('Submit Application')",
            "button:has-text('Submit application')",
            "button:has-text('Complete Application')",
            "button:has-text('Save and Continue')",
            "button:has-text('Save & Continue')",
            "button:has-text('Continue')",
            "button:has-text('Next')",
            "button:has-text('Review')",
            "button:has-text('Submit')",
            "input[type='submit']",
            "button[type='submit']",
        ]
        for sel in selectors:
            btns = page.locator(sel)
            cnt = await btns.count()
            for i in range(cnt):
                cand = btns.nth(i)
                try:
                    if not await cand.is_visible():
                        continue
                    bad = await cand.evaluate("""el => {
                        if (el.disabled || el.getAttribute('aria-disabled') === 'true') return true;
                        if (el.closest('header, nav')) return true;
                        const s = window.getComputedStyle(el);
                        return s.pointerEvents === 'none' || s.opacity === '0';
                    }""")
                    if bad:
                        continue
                    txt = (await cand.text_content() or "Submit").strip()
                    if any(w in txt.lower() for w in ("search", "cancel", "back", "previous", "sign out", "logout")):
                        continue
                    self.log(f"Clicking external portal button: '{txt}'", "DEBUG")
                    await cand.click(timeout=5000)
                    await asyncio.sleep(2.5)
                    return txt
                except Exception:
                    continue
        return None

    async def solve(self, page: Page) -> Tuple[str, str]:
        """Autonomously drives an external career site application up to submission or safe skip."""
        tried_auth_modes: Set[str] = set()
        stagnant = 0
        last_url_and_title = ""

        await self._dismiss_cookie_banner(page)

        for step in range(16):
            gate = await self._detect_human_gate(page)
            if gate:
                return "SKIPPED_EXTERNAL", gate

            success = await self._check_external_success(page)
            if success:
                return "APPLIED", f"External portal submitted ({success})"

            # 1. Handle Sign In / Create Account walls if present
            term_status, auth_action = await self._handle_auth_gate(page, tried_auth_modes)
            if term_status:
                return term_status, auth_action or "External authentication failed"
            if auth_action:
                stagnant = 0
                continue

            # 2. Fill visible form fields across frames
            total_filled = 0
            for frame in list(dict.fromkeys(page.frames)):
                total_filled += await self._fill_form_in_frame(frame)

            # 3. If no inputs were filled and no form controls exist yet, try clicking landing Apply CTA
            if total_filled == 0:
                has_form_inputs = await page.locator("form input:visible, form select:visible, form textarea:visible").count() > 0
                if not has_form_inputs and await self._click_external_apply_cta(page):
                    stagnant = 0
                    continue

            # 4. Advance multi-step wizard or submit
            clicked = await self._click_form_next_or_submit(page)

            success = await self._check_external_success(page)
            if success:
                return "APPLIED", f"External portal submitted ({success})"

            sig = f"{page.url}|{await page.title()}|{total_filled}|{clicked}"
            if total_filled == 0 and not clicked:
                stagnant += 1
                if stagnant >= 2:
                    return "SKIPPED_EXTERNAL", f"External portal form requires manual input or unsupported layout ({page.url[:80]})"
            elif sig == last_url_and_title:
                stagnant += 1
                if stagnant >= 3:
                    return "SKIPPED_EXTERNAL", f"Could not advance external portal step ({page.url[:80]})"
            else:
                stagnant = 0
            last_url_and_title = sig

        success = await self._check_external_success(page)
        if success:
            return "APPLIED", f"External portal submitted ({success})"
        return "SKIPPED_EXTERNAL", "Reached max steps on external career portal"
