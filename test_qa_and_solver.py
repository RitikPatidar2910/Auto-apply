import asyncio
import json
from playwright.async_api import async_playwright

from config import AppSettings, JobSearchConfig, UserProfileConfig
from qa_engine import QuestionAnswerer
from naukri_agent import NaukriAutoAgent


SAMPLE_RESUME = """Mansi Awasthi
+91-7416357382 | mansiawasthi1004@gmail.com | GitHub | LinkedIn
Education
National Institute of Technology, Warangal (2021-2024)
Master of Computer Application
Experience
City Union Bank (Software Engineer) (Oct 2024-Present)
- Developed microservices and 30+ REST APIs using Java and Spring Boot.
- Implemented GitLab CI/CD pipelines across 3+ projects.
Career Naksha (Intern) (June 2024–Aug 2024)
- Developed backend features using Java, Spring Boot, React, and MySQL.
Technical Skills
Programming Languages: Java, C++, SQL
Backend: Spring Boot, Microservices, REST APIs, gRPC
Databases & Messaging: PostgreSQL, MySQL, MongoDB, Apache Kafka
DevOps & Tools: Git, GitLab CI/CD, Docker, Kubernetes"""


def build_test_settings() -> AppSettings:
    return AppSettings(
        search=JobSearchConfig(
            keywords=["Software Engineer", "Java Developer"],
            locations=["Bengaluru", "Remote", "Hyderabad", "Pune"],
        ),
        profile=UserProfileConfig(
            full_name="Mansi Awasthi",
            email="candidate@example.com",
            phone="7416357382",
            total_experience_years=2.5,
            notice_period_days=30,
            current_ctc_lpa=8.0,
            expected_ctc_lpa=15.0,
            current_location="Chennai",
            willing_to_relocate=True,
            resume_text=SAMPLE_RESUME,
        ),
    )


def test_qa_engine():
    print("Running QA Engine tests (Profile -> Resume -> Generic)...")
    settings = build_test_settings()
    qa = QuestionAnswerer(settings.profile, settings.search)

    # 1. Profile + Resume contact fallback + DOB
    assert qa.answer_text_question("What is your email address?") == "mansiawasthi1004@gmail.com"
    assert qa.answer_text_question("Current CTC in LPA") == "8"
    assert qa.answer_text_question("Expected CTC in LPA") == "15"
    assert qa.answer_text_question("What is your notice period in days?") == "30"
    assert qa.answer_text_question("Notice period in months") == "1"
    assert qa.answer_text_question("Current location") == "Chennai"
    assert qa.answer_text_question("Date of Birth") == "15/05/1999"
    assert qa.answer_text_question("Date of Birth", "date") == "1999-05-15"

    # 2. Resume-derived answers
    java_yrs = qa.answer_text_question("How many years of experience do you have in Java?", "number")
    assert float(java_yrs) >= 1.0, f"Expected >= 1.0 years in Java, got {java_yrs}"

    sb_yrs = qa.answer_text_question("Years of experience with Spring Boot", "number")
    assert float(sb_yrs) >= 1.0, f"Expected >= 1.0 years in Spring Boot, got {sb_yrs}"

    unknown_skill_yrs = qa.answer_text_question("How many years of experience in Rust?", "number")
    assert unknown_skill_yrs == "2.3", f"Expected 2.3 fallback for Rust not in resume, got {unknown_skill_yrs}"

    yrs_abbrev = qa.answer_text_question("Angular (in yrs)", "number")
    assert yrs_abbrev == "2.3", f"Expected 2.3 fallback for 'Angular (in yrs)', got {yrs_abbrev}"

    generic_num = qa.answer_text_question("ReactJS", "number")
    assert generic_num == "2.3", f"Expected 2.3 fallback for numeric tech stack field, got {generic_num}"

    qual = qa.answer_text_question("What is your highest educational qualification?")
    assert "MCA" in qual, f"Expected MCA from resume, got {qual}"

    college = qa.answer_text_question("Which university or institute did you graduate from?")
    assert "National Institute of Technology" in college, f"Expected NIT Warangal, got {college}"

    company = qa.answer_text_question("What is your current company?")
    assert "City Union Bank" in company, f"Expected City Union Bank, got {company}"

    kafka_yn = qa.answer_text_question("Do you have experience with Apache Kafka?")
    assert kafka_yn == "Yes"

    pitch = qa.answer_text_question("Why do you think you are a good fit for this role?")
    assert len(pitch) > 30 and ("City Union Bank" in pitch or "Java" in pitch)

    # 3. Generic fallback for unknown questions
    assert qa.answer_text_question("Are you comfortable with background verification?") == "Yes"
    assert qa.answer_text_question("Do you have any active backlogs?") == "No"
    generic_open = qa.answer_text_question("Please share your thoughts on joining a fast-paced startup environment")
    assert len(generic_open) > 10

    # 4. Single-select
    idx_exp = qa.select_single_option(["Select", "0-1 years", "1-3 years", "4-6 years", "7+ years"], "Total years of experience?")
    assert idx_exp == 2, f"Expected '1-3 years' (idx 2), got {idx_exp}"

    idx_deg = qa.select_single_option(["--Select--", "B.Tech", "MCA", "PhD"], "Highest Qualification")
    assert idx_deg == 2, f"Expected 'MCA' (idx 2), got {idx_deg}"

    idx_np = qa.select_single_option(["Immediate", "15 Days", "1 Month", "2 Months", "3 Months"], "Notice Period")
    assert idx_np == 2, f"Expected '1 Month' (idx 2), got {idx_np}"

    idx_generic = qa.select_single_option(["Skip this question", "No", "Yes"], "Are you open to rotational shifts?")
    assert idx_generic == 2, f"Expected 'Yes' (idx 2), got {idx_generic}"

    # 5. Multi-select
    multi_skills = qa.select_multiple_options(
        ["Java", "Ruby", "Spring Boot", "Apache Kafka", "Rust", "Node.js"],
        "Which of the following skills do you have experience with?"
    )
    assert set(multi_skills) == {0, 2, 3}, f"Expected Java, Spring Boot, Apache Kafka ({{0,2,3}}), got {multi_skills}"

    multi_generic = qa.select_multiple_options(
        ["Morning Shift", "General Shift"],
        "Which shifts are you comfortable with?"
    )
    assert len(multi_generic) >= 1, "Multi-select fallback must select at least one option"

    print("✅ All QA Engine unit tests passed!")


async def test_playwright_chatbot_and_form():
    print("Running Playwright mock Naukri chatbot & multi-field form tests...")
    settings = build_test_settings()
    agent = NaukriAutoAgent(settings=settings)

    chatbot_html = """
    <!DOCTYPE html>
    <html>
    <body>
      <header class="nI-gNb-header">
        <input type="text" placeholder="Search jobs here" id="global-search" />
      </header>
      <button id="apply-button">Apply</button>
      <div class="chatbot_Drawer" id="naukri-chatbot">
        <div class="chatbot_MessageContainer" id="chat-msgs">
          <div class="botMsg" id="q-text">Are you willing to relocate to Bengaluru?</div>
        </div>
        <div class="chatbot_InputContainer" id="input-area"></div>
        <button class="saveBtn" id="save-btn">Save</button>
      </div>
      <script>
        window.__answers = [];
        let step = 0;
        const qEl = document.getElementById('q-text');
        const area = document.getElementById('input-area');
        const saveBtn = document.getElementById('save-btn');
        const drawer = document.getElementById('naukri-chatbot');

        function renderStep() {
          area.innerHTML = '';
          if (step === 0) {
            qEl.innerText = 'Are you willing to relocate to Bengaluru?';
            area.innerHTML = `
              <div class="ssrc__radio-btn-container"><input type="radio" name="reloc" id="r1" value="Yes"><label for="r1">Yes</label></div>
              <div class="ssrc__radio-btn-container"><input type="radio" name="reloc" id="r2" value="No"><label for="r2">No</label></div>
            `;
          } else if (step === 1) {
            qEl.innerText = 'Which of the following skills do you have?';
            area.innerHTML = `
              <div class="mcc__checkbox-btn-container"><input type="checkbox" id="c1" value="Java"><label for="c1">Java</label></div>
              <div class="mcc__checkbox-btn-container"><input type="checkbox" id="c2" value="Ruby"><label for="c2">Ruby</label></div>
              <div class="mcc__checkbox-btn-container"><input type="checkbox" id="c3" value="Spring Boot"><label for="c3">Spring Boot</label></div>
              <div class="mcc__checkbox-btn-container"><input type="checkbox" id="c4" value="Docker"><label for="c4">Docker</label></div>
            `;
          } else if (step === 2) {
            qEl.innerText = 'How many years of experience do you have in Spring Boot?';
            area.innerHTML = `<div class="textArea" contenteditable="true" id="ce-input"></div>`;
          } else if (step === 3) {
            qEl.innerText = 'What is your highest educational qualification?';
            area.innerHTML = `
              <select id="qual-sel">
                <option value="">Select</option>
                <option value="BTech">B.Tech</option>
                <option value="MCA">MCA</option>
                <option value="PhD">PhD</option>
              </select>
            `;
          } else if (step === 4) {
            qEl.innerText = 'Are you comfortable with rotational shift timings?';
            area.innerHTML = `
              <div class="chip" role="radio" tabindex="0">Skip this question</div>
              <div class="chip" role="radio" tabindex="0">No</div>
              <div class="chip" role="radio" tabindex="0">Yes</div>
            `;
            area.querySelectorAll('.chip').forEach(ch => {
              ch.addEventListener('click', () => {
                window.__selectedChip = ch.innerText;
              });
            });
          } else if (step === 5) {
            qEl.innerText = 'Why do you think you are a good fit for this role?';
            area.innerHTML = `<textarea id="fit-ta" placeholder="Write your answer"></textarea>`;
          }
        }

        saveBtn.addEventListener('click', () => {
          if (step === 0) {
            const sel = area.querySelector('input[type="radio"]:checked');
            window.__answers.push({step, val: sel ? sel.value : null});
          } else if (step === 1) {
            const sels = Array.from(area.querySelectorAll('input[type="checkbox"]:checked')).map(x => x.value);
            window.__answers.push({step, val: sels});
          } else if (step === 2) {
            window.__answers.push({step, val: document.getElementById('ce-input').innerText.trim()});
          } else if (step === 3) {
            window.__answers.push({step, val: document.getElementById('qual-sel').value});
          } else if (step === 4) {
            window.__answers.push({step, val: window.__selectedChip || null});
          } else if (step === 5) {
            window.__answers.push({step, val: document.getElementById('fit-ta').value.trim()});
            drawer.innerHTML = '<div class="botMsg">You have successfully applied for this job!</div>';
            return;
          }
          step++;
          renderStep();
        });
        renderStep();
      </script>
    </body>
    </html>
    """

    popup_form_html = """
    <!DOCTYPE html>
    <html>
    <body>
      <header class="nI-gNb-header">
        <input type="text" placeholder="Search jobs here" id="header-search" />
      </header>
      <form id="apply-form">
        <div class="form-group">
          <label for="email-inp">Email Address</label>
          <input type="email" id="email-inp" />
        </div>
        <div class="form-group">
          <label for="np-inp">Notice Period (in days)</label>
          <input type="number" id="np-inp" />
        </div>
        <div class="form-group">
          <p>Which databases do you know?</p>
          <label><input type="checkbox" value="PostgreSQL"> PostgreSQL</label>
          <label><input type="checkbox" value="Oracle"> Oracle</label>
          <label><input type="checkbox" value="MySQL"> MySQL</label>
        </div>
        <button type="submit" id="submit-btn">Submit</button>
      </form>
      <script>
        document.getElementById('apply-form').addEventListener('submit', (e) => {
          e.preventDefault();
          window.__formResult = {
            headerSearch: document.getElementById('header-search').value,
            email: document.getElementById('email-inp').value,
            notice: document.getElementById('np-inp').value,
            dbs: Array.from(document.querySelectorAll('input[type="checkbox"]:checked')).map(c => c.value)
          };
          document.body.innerHTML = '<div class="success-message">Application submitted successfully</div>';
        });
      </script>
    </body>
    </html>
    """

    stuck_html = """
    <!DOCTYPE html>
    <html>
    <body>
      <div class="chatbot_Drawer">
        <div class="botMsg">Please upload a custom portfolio video link</div>
        <button class="saveBtn disabled" disabled>Save</button>
      </div>
    </body>
    </html>
    """

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        # Test 1: Multi-step Chatbot Drawer
        await page.set_content(chatbot_html)
        status, notes = await agent.solve_questionnaire_on_page(page, is_popup=False)
        answers = await page.evaluate("() => window.__answers")
        header_val = await page.evaluate("() => document.getElementById('global-search').value")
        print("Chatbot status:", status, notes)
        print("Chatbot answers:", json.dumps(answers))
        assert status == "APPLIED", f"Expected APPLIED, got {status}: {notes}"
        assert header_val == "", f"Header search bar should not be touched, got {header_val!r}"
        assert answers[0]["val"] == "Yes"
        assert set(answers[1]["val"]) == {"Java", "Spring Boot", "Docker"}
        assert float(answers[2]["val"]) >= 1.0
        assert answers[3]["val"] == "MCA"
        assert answers[4]["val"] == "Yes"
        assert len(answers[5]["val"]) > 20

        # Test 2: Popup Form
        page2 = await browser.new_page()
        await page2.set_content(popup_form_html)
        status2, notes2 = await agent.solve_questionnaire_on_page(page2, is_popup=True)
        form_res = await page2.evaluate("() => window.__formResult")
        print("Popup form status:", status2, form_res)
        assert status2 == "APPLIED", f"Expected APPLIED, got {status2}: {notes2}"
        assert form_res["headerSearch"] == "", "Header search bar must stay untouched"
        assert form_res["email"] == "mansiawasthi1004@gmail.com"
        assert form_res["notice"] == "30"
        assert set(form_res["dbs"]) == {"PostgreSQL", "MySQL"}

        # Test 3: Stuck Form (must NOT falsely report APPLIED)
        page3 = await browser.new_page()
        await page3.set_content(stuck_html)
        status3, notes3 = await agent.solve_questionnaire_on_page(page3, is_popup=False)
        print("Stuck form status:", status3, notes3)
        assert status3 == "SKIPPED_QUESTION", f"Expected SKIPPED_QUESTION, got {status3}: {notes3}"

        await browser.close()
    print("✅ All Playwright mock chatbot & form integration tests passed!")


async def test_external_portal_solver():
    print("Running External Career Portal (Sign In -> Sign Up -> Resume Upload -> Submit & Gates) tests...")
    from external_portal import ExternalPortalSolver

    settings = build_test_settings()
    settings.profile.portal_password = "TestPortal#Password99"
    settings.agent.skip_external_redirects = False
    qa = QuestionAnswerer(settings.profile, settings.search)
    solver = ExternalPortalSolver(qa, settings)

    external_ats_html = """
    <!DOCTYPE html>
    <html>
    <body>
      <div id="app"></div>
      <script>
        const app = document.getElementById('app');
        window.__extLog = {};
        let stage = 'landing';

        function render() {
          if (stage === 'landing') {
            app.innerHTML = `
              <h1>Senior Software Engineer - External Corp</h1>
              <button id="apply-now">Apply Now</button>
            `;
            document.getElementById('apply-now').onclick = () => { stage = 'signin'; render(); };
          } else if (stage === 'signin') {
            app.innerHTML = `
              <h2>Sign In</h2>
              <div id="err" style="color:red"></div>
              <label for="si-email">Email</label><input type="email" id="si-email" />
              <label for="si-pwd">Password</label><input type="password" id="si-pwd" />
              <button id="si-btn">Sign In</button>
              <a href="#" id="go-signup">Create Account</a>
            `;
            document.getElementById('si-btn').onclick = () => {
              window.__extLog.triedSignIn = true;
              document.getElementById('err').innerText = 'Account not found for this email.';
            };
            document.getElementById('go-signup').onclick = (e) => { e.preventDefault(); stage = 'signup'; render(); };
          } else if (stage === 'signup') {
            app.innerHTML = `
              <h2>Create Account</h2>
              <label for="su-email">Email</label><input type="email" id="su-email" />
              <label for="su-pwd">Password</label><input type="password" id="su-pwd" />
              <label for="su-pwd2">Confirm Password</label><input type="password" id="su-pwd2" />
              <label><input type="checkbox" id="su-agree"> I agree to Terms & Privacy</label>
              <button id="su-btn">Create Account</button>
            `;
            document.getElementById('su-btn').onclick = () => {
              window.__extLog.signupEmail = document.getElementById('su-email').value;
              window.__extLog.signupPwdMatch = document.getElementById('su-pwd').value === document.getElementById('su-pwd2').value;
              window.__extLog.signupAgreed = document.getElementById('su-agree').checked;
              stage = 'form1';
              render();
            };
          } else if (stage === 'form1') {
            app.innerHTML = `
              <h2>Application Step 1</h2>
              <form id="f1">
                <label for="f-name">Full Name</label><input type="text" id="f-name" />
                <label for="f-country">Country</label>
                <select id="f-country"><option value="">Select</option><option value="USA">USA</option><option value="India">India</option></select>
                <label for="f-resume">Upload Resume</label><input type="file" id="f-resume" />
                <button type="button" id="next-btn">Save and Continue</button>
              </form>
            `;
            document.getElementById('next-btn').onclick = () => {
              const fileInp = document.getElementById('f-resume');
              window.__extLog.fullName = document.getElementById('f-name').value;
              window.__extLog.country = document.getElementById('f-country').value;
              window.__extLog.resumeFile = fileInp.files.length > 0 ? fileInp.files[0].name : null;
              stage = 'form2';
              render();
            };
          } else if (stage === 'form2') {
            app.innerHTML = `
              <h2>Application Step 2</h2>
              <form id="f2">
                <p>Will you require visa sponsorship now or in the future?</p>
                <label><input type="radio" name="spons" value="Yes"> Yes</label>
                <label><input type="radio" name="spons" value="No"> No</label>
                <button type="button" id="sub-btn">Submit Application</button>
              </form>
            `;
            document.getElementById('sub-btn').onclick = () => {
              const r = document.querySelector('input[name="spons"]:checked');
              window.__extLog.sponsorship = r ? r.value : null;
              app.innerHTML = '<h1>Thank you for applying! Your application has been submitted.</h1>';
            };
          }
        }
        render();
      </script>
    </body>
    </html>
    """

    captcha_html = """
    <!DOCTYPE html>
    <html><body>
      <h2>Verify you are human</h2>
      <div class="g-recaptcha" style="width:300px;height:80px;">reCAPTCHA</div>
    </body></html>
    """

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        p1 = await browser.new_page()
        await p1.set_content(external_ats_html)
        st1, notes1 = await solver.solve(p1)
        log1 = await p1.evaluate("() => window.__extLog")
        print("External ATS status:", st1, notes1, log1)
        assert st1 == "APPLIED", f"Expected APPLIED, got {st1}: {notes1}"
        assert log1["triedSignIn"] is True
        assert log1["signupEmail"] == "mansiawasthi1004@gmail.com"
        assert log1["signupPwdMatch"] is True
        assert log1["signupAgreed"] is True
        assert log1["fullName"] == "Mansi Awasthi"
        assert log1["country"] == "India"
        assert log1["resumeFile"] == "auto_resume.pdf"
        assert log1["sponsorship"] == "No"

        p2 = await browser.new_page()
        await p2.set_content(captcha_html)
        st2, notes2 = await solver.solve(p2)
        print("CAPTCHA gate status:", st2, notes2)
        assert st2 == "SKIPPED_EXTERNAL" and ("CAPTCHA" in notes2 or "verification" in notes2.lower())

        await browser.close()
    print("✅ All External Portal tests passed!")


async def test_search_pagination_and_card_matching():
    print("Running Search URL, Pagination & Card Badge tests...")
    settings = build_test_settings()
    agent = NaukriAutoAgent(settings=settings)

    urls = agent.build_search_urls()
    assert len(urls) == 8
    assert "experience=2" in urls[0], f"Expected experience=2 for 2.5 yrs, got {urls[0]}"
    p1 = agent.build_paginated_url("https://www.naukri.com/software-engineer-jobs-in-bengaluru?experience=2&freshness=7", 1)
    p2 = agent.build_paginated_url("https://www.naukri.com/software-engineer-jobs-in-bengaluru?experience=2&freshness=7", 2)
    p3 = agent.build_paginated_url("https://www.naukri.com/software-engineer-jobs-in-bengaluru", 3)
    assert p1.endswith("bengaluru?experience=2&freshness=7")
    assert p2 == "https://www.naukri.com/software-engineer-jobs-in-bengaluru-2?experience=2&freshness=7"
    assert p3 == "https://www.naukri.com/software-engineer-jobs-in-bengaluru-3"

    cards_html = """
    <html><body>
      <div class="srp-jobtuple-wrapper" id="c1">
        <a class="title" href="/job-1">Applied AI Engineer</a>
        <a class="comp-name">Applied Materials</a>
      </div>
      <div class="srp-jobtuple-wrapper" id="c2">
        <a class="title" href="/job-2">Backend Engineer</a>
        <span class="applied">Applied</span>
      </div>
    </body></html>
    """
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(cards_html)
        assert await agent._card_is_already_applied(page.locator("#c1")) is False, "Job title 'Applied AI Engineer' must not false-match!"
        assert await agent._card_is_already_applied(page.locator("#c2")) is True, "Real Applied badge must match!"
        await browser.close()
    print("✅ Search URL, Pagination & Card Badge tests passed!")


if __name__ == "__main__":
    test_qa_engine()
    asyncio.run(test_playwright_chatbot_and_form())
    asyncio.run(test_external_portal_solver())
    asyncio.run(test_search_pagination_and_card_matching())
