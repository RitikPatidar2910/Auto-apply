document.addEventListener("DOMContentLoaded", () => {
  // Elements
  const tabBtns = document.querySelectorAll(".tab-btn");
  const tabContents = document.querySelectorAll(".tab-content");
  const statusBadge = document.getElementById("agent-status-badge");
  const statusText = statusBadge.querySelector(".status-text");
  const btnToggleAgent = document.getElementById("btn-toggle-agent");
  const btnLoginSession = document.getElementById("btn-login-session");
  const logTerminal = document.getElementById("log-terminal");
  const btnClearLogs = document.getElementById("btn-clear-logs");
  const configForm = document.getElementById("config-form");
  
  const filterStatus = document.getElementById("filter-status");
  const btnRefreshHistory = document.getElementById("btn-refresh-history");
  const historyTbody = document.getElementById("history-tbody");

  // Metrics
  const statTotal = document.getElementById("stat-total");
  const statApplied = document.getElementById("stat-applied");
  const statToday = document.getElementById("stat-today");
  const statSkipped = document.getElementById("stat-skipped");

  let isAgentRunning = false;
  let eventSource = null;

  // Tab Navigation
  tabBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      tabBtns.forEach(b => b.classList.remove("active"));
      tabContents.forEach(c => c.classList.remove("active"));
      
      btn.classList.add("active");
      const tabId = btn.getAttribute("data-tab");
      document.getElementById(tabId).classList.add("active");

      if (tabId === "tab-history") {
        loadHistory();
      }
    });
  });

  // Log append
  function appendLog(message, level = "INFO") {
    const div = document.createElement("div");
    const lvlClass = level.toLowerCase();
    div.className = `log-line ${lvlClass}`;
    
    const timeStr = new Date().toLocaleTimeString();
    div.innerHTML = `<span class="log-time">[${timeStr}]</span> ${escapeHtml(message)}`;
    
    logTerminal.appendChild(div);
    logTerminal.scrollTop = logTerminal.scrollHeight;
  }

  function escapeHtml(text) {
    const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
    return text.replace(/[&<>"']/g, m => map[m]);
  }

  btnClearLogs.addEventListener("click", () => {
    logTerminal.innerHTML = '';
  });

  // SSE Logs Stream
  function connectLogStream() {
    if (eventSource) return;
    eventSource = new EventSource("/api/logs/stream");

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        appendLog(data.message, data.level);
        // Refresh stats periodically when receiving logs
        fetchStats();
      } catch (e) {
        // Heartbeat or raw string
      }
    };

    eventSource.onerror = () => {
      eventSource.close();
      eventSource = null;
      setTimeout(connectLogStream, 5000);
    };
  }

  // Fetch Agent Status & Stats
  async function fetchStats() {
    try {
      const res = await fetch("/api/agent/status");
      const data = await res.json();
      
      isAgentRunning = data.is_running;
      updateAgentStatusUI(isAgentRunning);

      if (data.stats) {
        statTotal.textContent = data.stats.total_records || 0;
        statApplied.textContent = data.stats.total_applied || 0;
        statToday.textContent = data.stats.applied_today || 0;
        statSkipped.textContent = data.stats.total_skipped || 0;
      }
    } catch (err) {
      console.error("Error fetching stats:", err);
    }
  }

  function updateAgentStatusUI(running) {
    if (running) {
      statusBadge.className = "status-badge status-running";
      statusText.textContent = "Agent Active & Running";
      btnToggleAgent.innerHTML = "⏹️ Stop Agent";
      btnToggleAgent.className = "btn btn-danger";
    } else {
      statusBadge.className = "status-badge status-idle";
      statusText.textContent = "Agent Idle";
      btnToggleAgent.innerHTML = "▶️ Start Auto-Apply";
      btnToggleAgent.className = "btn btn-primary";
    }
  }

  // Toggle Agent
  btnToggleAgent.addEventListener("click", async () => {
    const endpoint = isAgentRunning ? "/api/agent/stop" : "/api/agent/start";
    try {
      btnToggleAgent.disabled = true;
      const res = await fetch(endpoint, { method: "POST" });
      const data = await res.json();
      const msg = data.message || data.detail || "Agent toggle action executed.";
      appendLog(msg, res.ok ? "INFO" : "ERROR");
      await fetchStats();
    } catch (err) {
      appendLog(`Failed to toggle agent: ${err.message || err}`, "ERROR");
    } finally {
      btnToggleAgent.disabled = false;
    }
  });

  // Launch Login Session
  btnLoginSession.addEventListener("click", async () => {
    try {
      btnLoginSession.disabled = true;
      appendLog("Requesting login browser launch...", "INFO");
      const res = await fetch("/api/session/login", { method: "POST" });
      const data = await res.json();
      const msg = data.message || data.detail || "Login launch action executed.";
      appendLog(msg, res.ok ? "SUCCESS" : "ERROR");
    } catch (err) {
      appendLog(`Login launch error: ${err.message || err}`, "ERROR");
    } finally {
      btnLoginSession.disabled = false;
    }
  });

  // Reset Locks Button
  const btnResetLocks = document.getElementById("btn-reset-locks");
  if (btnResetLocks) {
    btnResetLocks.addEventListener("click", async () => {
      try {
        btnResetLocks.disabled = true;
        appendLog("Requesting force reset of browser locks...", "INFO");
        const res = await fetch("/api/agent/reset", { method: "POST" });
        const data = await res.json();
        const msg = data.message || data.detail || "Browser locks reset.";
        appendLog(msg, res.ok ? "SUCCESS" : "ERROR");
        await fetchStats();
      } catch (err) {
        appendLog(`Reset locks error: ${err.message || err}`, "ERROR");
      } finally {
        btnResetLocks.disabled = false;
      }
    });
  }

  // Load Config
  async function loadConfig() {
    try {
      const res = await fetch("/api/config");
      const cfg = await res.json();
      
      const s = cfg.search || {};
      document.getElementById("keywords").value = (s.keywords || []).join(", ");
      document.getElementById("locations").value = (s.locations || []).join(", ");
      document.getElementById("min_experience").value = s.min_experience ?? 0;
      document.getElementById("max_experience").value = s.max_experience ?? 5;
      document.getElementById("freshness_days").value = s.freshness_days ?? 3;
      document.getElementById("min_salary_lpa").value = s.min_salary_lpa ?? 0;

      const p = cfg.profile || {};
      document.getElementById("full_name").value = p.full_name || "";
      document.getElementById("email").value = p.email || "";
      document.getElementById("portal_password").value = p.portal_password || "";
      document.getElementById("resume_file_path").value = p.resume_file_path || "";
      document.getElementById("phone").value = p.phone || "";
      document.getElementById("total_experience_years").value = p.total_experience_years ?? 2.5;
      document.getElementById("notice_period_days").value = p.notice_period_days ?? 30;
      document.getElementById("current_ctc_lpa").value = p.current_ctc_lpa ?? 10;
      document.getElementById("expected_ctc_lpa").value = p.expected_ctc_lpa ?? 15;
      document.getElementById("current_location").value = p.current_location || "";
      document.getElementById("willing_to_relocate").checked = p.willing_to_relocate ?? true;
      document.getElementById("resume_text").value = p.resume_text || "";

      const a = cfg.agent || {};
      document.getElementById("max_applications_per_run").value = a.max_applications_per_run ?? 30;
      document.getElementById("min_delay_seconds").value = a.min_delay_seconds ?? 2.5;
      document.getElementById("max_delay_seconds").value = a.max_delay_seconds ?? 5.5;
      document.getElementById("skip_external_redirects").checked = a.skip_external_redirects ?? true;
      document.getElementById("headless").checked = a.headless ?? false;

    } catch (err) {
      appendLog(`Failed to load config: ${err}`, "ERROR");
    }
  }

  // Parse Resume Button
  const btnParseResume = document.getElementById("btn-parse-resume");
  if (btnParseResume) {
    btnParseResume.addEventListener("click", async () => {
      const text = document.getElementById("resume_text").value.trim();
      if (!text) {
        alert("Please paste your resume text first!");
        return;
      }
      try {
        btnParseResume.disabled = true;
        appendLog("Parsing resume and auto-extracting technical skills...", "INFO");
        const res = await fetch("/api/resume", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ resume_text: text })
        });
        const data = await res.json();
        if (data.status === "success") {
          appendLog(`Extracted skills: ${data.extracted_skills.join(", ")}`, "SUCCESS");
          await loadConfig();
        }
      } catch (err) {
        appendLog(`Error parsing resume: ${err}`, "ERROR");
      } finally {
        btnParseResume.disabled = false;
      }
    });
  }

  // Upload Resume PDF/DOCX for External Portals
  const resumeFileUpload = document.getElementById("resume_file_upload");
  if (resumeFileUpload) {
    resumeFileUpload.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        const reader = new FileReader();
        reader.onload = async () => {
          const base64 = String(reader.result).split(",")[1] || "";
          const res = await fetch("/api/resume/upload", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filename: file.name, content_base64: base64 })
          });
          const data = await res.json();
          if (res.ok && data.status === "success") {
            document.getElementById("resume_file_path").value = data.resume_file_path;
            appendLog(`Resume file '${data.filename}' uploaded for external portals!`, "SUCCESS");
          } else {
            appendLog(`Resume upload failed: ${data.detail || "Unknown error"}`, "ERROR");
          }
        };
        reader.readAsDataURL(file);
      } catch (err) {
        appendLog(`Resume upload error: ${err}`, "ERROR");
      }
    });
  }

  // Save Config
  configForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      search: {
        keywords: document.getElementById("keywords").value.split(",").map(s => s.trim()).filter(Boolean),
        locations: document.getElementById("locations").value.split(",").map(s => s.trim()).filter(Boolean),
        min_experience: parseInt(document.getElementById("min_experience").value) || 0,
        max_experience: parseInt(document.getElementById("max_experience").value) || 5,
        freshness_days: parseInt(document.getElementById("freshness_days").value) || 3,
        min_salary_lpa: parseFloat(document.getElementById("min_salary_lpa").value) || 0
      },
      profile: {
        full_name: document.getElementById("full_name").value,
        email: document.getElementById("email").value || "candidate@example.com",
        portal_password: document.getElementById("portal_password").value || "",
        resume_file_path: document.getElementById("resume_file_path").value || "",
        phone: document.getElementById("phone").value,
        total_experience_years: parseFloat(document.getElementById("total_experience_years").value) || 0,
        notice_period_days: parseInt(document.getElementById("notice_period_days").value) || 30,
        current_ctc_lpa: parseFloat(document.getElementById("current_ctc_lpa").value) || 0,
        expected_ctc_lpa: parseFloat(document.getElementById("expected_ctc_lpa").value) || 0,
        current_location: document.getElementById("current_location").value,
        willing_to_relocate: document.getElementById("willing_to_relocate").checked,
        resume_text: document.getElementById("resume_text").value
      },
      agent: {
        max_applications_per_run: parseInt(document.getElementById("max_applications_per_run").value) || 30,
        min_delay_seconds: parseFloat(document.getElementById("min_delay_seconds").value) || 2.5,
        max_delay_seconds: parseFloat(document.getElementById("max_delay_seconds").value) || 5.5,
        skip_external_redirects: document.getElementById("skip_external_redirects").checked,
        headless: document.getElementById("headless").checked
      }
    };

    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.status === "success") {
        appendLog("Settings saved successfully!", "SUCCESS");
      }
    } catch (err) {
      appendLog(`Error saving config: ${err}`, "ERROR");
    }
  });

  // History Table
  async function loadHistory() {
    const statusVal = filterStatus.value;
    const url = `/api/applications?limit=100${statusVal ? `&status=${statusVal}` : ''}`;
    
    try {
      historyTbody.innerHTML = '<tr><td colspan="6" class="text-center">Loading history...</td></tr>';
      const res = await fetch(url);
      const data = await res.json();
      
      const apps = data.applications || [];
      if (apps.length === 0) {
        historyTbody.innerHTML = '<tr><td colspan="6" class="text-center">No applications found matching filter.</td></tr>';
        return;
      }

      historyTbody.innerHTML = apps.map(app => {
        let badgeClass = "badge-applied";
        if (app.status.startsWith("SKIPPED") || app.status === "ALREADY_APPLIED") badgeClass = "badge-skipped";
        if (app.status === "FAILED") badgeClass = "badge-failed";

        const titleHtml = app.url ? `<a href="${escapeHtml(app.url)}" target="_blank" class="job-link">${escapeHtml(app.title)}</a>` : escapeHtml(app.title);

        return `
          <tr>
            <td>${escapeHtml(app.applied_at || '-')}</td>
            <td><strong>${titleHtml}</strong></td>
            <td>${escapeHtml(app.company || '-')}</td>
            <td>${escapeHtml(app.location || '-')}</td>
            <td><span class="badge ${badgeClass}">${escapeHtml(app.status)}</span></td>
            <td>${escapeHtml(app.notes || '-')}</td>
          </tr>
        `;
      }).join("");

    } catch (err) {
      historyTbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger">Failed to load history: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  btnRefreshHistory.addEventListener("click", loadHistory);
  filterStatus.addEventListener("change", loadHistory);

  // Init
  loadConfig();
  fetchStats();
  connectLogStream();
  setInterval(fetchStats, 5000);
});
