import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple


SKILL_SYNONYMS: Dict[str, List[str]] = {
    "java": ["java", "core java", "j2ee", "jdk"],
    "python": ["python", "py", "python3"],
    "javascript": ["javascript", "js", "ecmascript", "es6"],
    "typescript": ["typescript", "ts"],
    "c++": ["c++", "cpp"],
    "c#": ["c#", "csharp", "dotnet", ".net"],
    "sql": ["sql", "mysql", "postgresql", "postgres", "pl/sql", "tsql", "rdbms", "dbms"],
    "mysql": ["mysql", "sql", "rdbms"],
    "postgresql": ["postgresql", "postgres", "sql", "rdbms"],
    "mongodb": ["mongodb", "mongo", "nosql"],
    "nosql": ["nosql", "mongodb", "redis", "cassandra", "dynamodb"],
    "spring boot": ["spring boot", "springboot", "spring", "spring mvc", "spring security", "spring data jpa"],
    "spring": ["spring", "spring boot", "spring security", "spring data jpa"],
    "hibernate": ["hibernate", "jpa", "spring data jpa", "orm"],
    "microservices": ["microservices", "microservice", "micro-services", "distributed systems"],
    "rest api": ["rest api", "rest apis", "restful", "rest", "web services", "api", "apis", "openapi", "swagger"],
    "grpc": ["grpc", "protobuf", "rpc"],
    "kafka": ["kafka", "apache kafka", "event-driven", "messaging", "message queue", "ibm mq"],
    "docker": ["docker", "container", "containerization", "containers"],
    "kubernetes": ["kubernetes", "k8s", "container orchestration"],
    "ci/cd": ["ci/cd", "cicd", "gitlab ci/cd", "gitlab ci", "jenkins", "github actions", "pipeline", "pipelines"],
    "git": ["git", "gitlab", "github", "version control"],
    "aws": ["aws", "amazon web services", "alb", "ec2", "s3", "lambda", "localstack"],
    "react": ["react", "reactjs", "react.js"],
    "angular": ["angular", "angularjs"],
    "vue": ["vue", "vuejs", "vue.js"],
    "next.js": ["next.js", "nextjs"],
    "node": ["node", "nodejs", "node.js", "express"],
    "go": ["golang", "go"],
    "rust": ["rust"],
    "ruby": ["ruby", "rails", "ruby on rails"],
    "php": ["php", "laravel"],
    "azure": ["azure"],
    "gcp": ["gcp", "google cloud"],
    "terraform": ["terraform", "iac"],
    "redis": ["redis"],
    "graphql": ["graphql"],
    "dsa": ["dsa", "data structures", "algorithms", "problem solving", "leetcode", "geeksforgeeks"],
    "oop": ["oop", "oops", "object oriented", "object-oriented"],
    "security": ["sast", "dast", "jwt", "oauth", "oauth 2.0", "api security", "spring security", "authentication", "authorization"],
    "testing": ["postman", "unit testing", "integration testing", "api testing", "qa"],
    "devops": ["devops", "docker", "kubernetes", "ci/cd", "gitlab ci/cd"],
    "linux": ["linux", "unix", "bash", "shell"],
    "maven": ["maven", "gradle", "build tool"],
    "html/css": ["html", "css", "frontend"],
}

DEGREE_ALIASES: List[Tuple[str, List[str]]] = [
    ("phd", ["phd", "ph.d", "doctorate", "doctoral"]),
    ("mca", ["mca", "master of computer application", "master of computer applications"]),
    ("mtech", ["m.tech", "mtech", "m.e", "master of technology", "master of engineering"]),
    ("mba", ["mba", "pgdm", "master of business administration"]),
    ("msc", ["m.sc", "msc", "master of science"]),
    ("masters", ["master", "masters", "master's", "post graduate", "postgraduate", "pg"]),
    ("btech", ["b.tech", "btech", "b.e", "be", "bachelor of technology", "bachelor of engineering"]),
    ("bca", ["bca", "bachelor of computer application", "bachelor of computer applications"]),
    ("bsc", ["b.sc", "bsc", "bachelor of science"]),
    ("bachelors", ["bachelor", "bachelors", "bachelor's", "graduate", "undergraduate", "ug"]),
]

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "can", "may", "might", "must", "shall", "to", "of", "in",
    "on", "at", "for", "with", "by", "from", "as", "or", "and", "not",
    "this", "that", "these", "those", "your", "you", "we", "our", "please",
    "select", "choose", "enter", "specify", "provide", "mention", "many",
    "much", "how", "what", "which", "who", "when", "where", "why", "if",
    "any", "all", "about", "into", "than", "then", "also", "per", "years",
    "year", "yrs", "yr", "months", "month", "experience", "working", "work",
    "knowledge", "proficiency", "hands", "rate", "level", "comfortable",
}

PLACEHOLDER_WORDS = {
    "select", "choose", "--select--", "select option", "please select",
    "select an option", "none selected", "pick one", "-- choose --",
}

NEGATIVE_OPTION_PREFIXES = (
    "no ", "no,", "no.", "none ", "never ", "not ", "disagree", "unwilling", "unable",
)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-z0-9\+\#\.\/]+", (text or "").lower())


def _significant_tokens(text: str) -> List[str]:
    return [t for t in _tokenize(text) if t not in STOPWORDS and len(t) > 1]


def _parse_date_token(month_str: str, year_str: str) -> Optional[date]:
    m = MONTH_MAP.get(month_str.lower().strip("."))
    if not m:
        return None
    try:
        y = int(year_str)
        return date(y, m, 1)
    except ValueError:
        return None


class ResumeKnowledge:
    """Extracts structured facts, skills, education, companies, and snippets from resume_text."""

    def __init__(self, resume_text: str):
        self.raw_text = resume_text or ""
        self.text_lower = self.raw_text.lower()
        self.tokens = set(_tokenize(self.raw_text))
        self.email = self._extract_email()
        self.phone = self._extract_phone()
        self.github_url = self._extract_url("github.com")
        self.linkedin_url = self._extract_url("linkedin.com")
        self.degrees = self._extract_degrees()
        self.highest_degree_label = self._resolve_highest_degree_label()
        self.graduation_year = self._extract_graduation_year()
        self.institution = self._extract_institution()
        self.skills = self._extract_skills()
        self.experience_spans = self._extract_experience_spans()
        self.total_span_years = (
            round(sum(s["months"] for s in self.experience_spans) / 12.0, 1)
            if self.experience_spans
            else None
        )
        self.current_company, self.current_role = self._extract_current_role()
        self.summary_pitch = self._build_summary_pitch()

    def _extract_email(self) -> Optional[str]:
        m = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", self.raw_text)
        return m.group(0) if m else None

    def _extract_phone(self) -> Optional[str]:
        m = re.search(r"(?:\+91[\-\s]?)?([6-9]\d{9})\b", self.raw_text)
        return m.group(1) if m else None

    def _extract_url(self, domain: str) -> Optional[str]:
        m = re.search(rf"https?://(?:www\.)?{re.escape(domain)}/[^\s\)\],]+", self.raw_text, re.I)
        return m.group(0) if m else None

    def _extract_degrees(self) -> List[str]:
        found = []
        for canonical, variants in DEGREE_ALIASES:
            for v in variants:
                if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", self.text_lower):
                    found.append(canonical)
                    break
        return found

    def _resolve_highest_degree_label(self) -> str:
        priority = [
            ("phd", "PhD"),
            ("mca", "MCA (Master of Computer Application)"),
            ("mtech", "M.Tech"),
            ("mba", "MBA"),
            ("msc", "M.Sc"),
            ("masters", "Master's Degree"),
            ("btech", "B.Tech / B.E."),
            ("bca", "BCA"),
            ("bsc", "B.Sc"),
            ("bachelors", "Bachelor's Degree"),
        ]
        for key, label in priority:
            if key in self.degrees:
                return label
        return "Bachelor's Degree"

    def _extract_graduation_year(self) -> Optional[int]:
        edu_section = self._get_section_text("education")
        search_area = edu_section or self.raw_text
        years = [int(y) for y in re.findall(r"\b(19\d{2}|20[0-3]\d)\b", search_area)]
        if years:
            # Prefer years up to current year + 1 for graduation
            valid = [y for y in years if y <= datetime.now().year + 1]
            return max(valid) if valid else max(years)
        return None

    def _extract_institution(self) -> Optional[str]:
        edu_section = self._get_section_text("education")
        if not edu_section:
            return None
        for line in edu_section.splitlines():
            clean = line.strip(" \t•◦-|")
            if any(k in clean.lower() for k in ("institute", "university", "college", "school", "iit", "nit", "iiit", "bits")):
                return re.sub(r"\(\s*\d{4}.*?\)", "", clean).strip()
        return None

    def _get_section_text(self, section_name: str) -> str:
        headers = [
            "education", "experience", "work experience", "employment",
            "projects", "technical skills", "skills", "coding achievements", "achievements",
        ]
        lines = self.raw_text.splitlines()
        capturing = False
        collected: List[str] = []
        for line in lines:
            stripped = line.strip().lower().rstrip(":")
            if stripped in headers:
                if capturing:
                    break
                if section_name in stripped:
                    capturing = True
                    continue
            elif capturing:
                collected.append(line)
        return "\n".join(collected)

    def _extract_skills(self) -> set:
        found = set()
        for canonical, variants in SKILL_SYNONYMS.items():
            for v in variants:
                if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", self.text_lower):
                    found.add(canonical)
                    for alt in variants:
                        found.add(alt)
                    break

        # Also extract comma/colon separated items from Skills / Tech Stack lines
        for line in self.raw_text.splitlines():
            low = line.lower()
            if any(k in low for k in ("tech stack", "programming languages", "backend", "databases", "devops", "tools", "core concepts", "skills")):
                parts = line.split(":", 1)[-1]
                for item in re.split(r"[,|•◦/]", parts):
                    clean = item.strip().lower()
                    if 1 < len(clean) <= 35:
                        found.add(clean)
        return found

    def _extract_experience_spans(self) -> List[Dict]:
        """Parses date ranges like 'Oct 2024-Present' or 'June 2024–Aug 2024'."""
        spans = []
        pattern = re.compile(
            r"\b(jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)\s+(\d{4})\s*[-–—to]+\s*(present|current|till date|now|(?:jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)\s+\d{4})",
            re.IGNORECASE,
        )
        today = date.today()
        exp_text = self._get_section_text("experience") or self.raw_text
        lines = exp_text.splitlines()
        for idx, line in enumerate(lines):
            for match in pattern.finditer(line):
                start_dt = _parse_date_token(match.group(1), match.group(2))
                end_raw = match.group(3).strip().lower()
                if not start_dt:
                    continue
                if end_raw in ("present", "current", "till date", "now"):
                    end_dt = today
                else:
                    parts = end_raw.split()
                    end_dt = _parse_date_token(parts[0], parts[1]) if len(parts) == 2 else today
                if not end_dt or end_dt < start_dt:
                    continue
                months = max(1, (end_dt.year - start_dt.year) * 12 + (end_dt.month - start_dt.month))
                block_text = "\n".join(lines[idx:min(len(lines), idx + 10)]).lower()
                spans.append({
                    "header": line.strip(),
                    "months": months,
                    "is_current": end_raw in ("present", "current", "till date", "now"),
                    "block_text": block_text,
                })
        return spans

    def _extract_current_role(self) -> Tuple[Optional[str], Optional[str]]:
        exp_section = self._get_section_text("experience") or self.raw_text
        for line in exp_section.splitlines():
            clean = line.strip()
            if not clean:
                continue
            # Match patterns like "City Union Bank (Software Engineer) (Oct 2024-Present)"
            m = re.match(r"^([^(]+?)\s*\(([^)]+)\)\s*\([^)]*(?:present|current|\d{4})", clean, re.I)
            if m:
                return m.group(1).strip(), m.group(2).strip()
            # Match "Software Engineer at City Union Bank" or "Company - Role"
            if any(k in clean.lower() for k in ("present", "current")):
                cleaned = re.sub(r"\([^)]*\d{4}[^)]*\)", "", clean).strip(" -|")
                if " - " in cleaned:
                    parts = [p.strip() for p in cleaned.split(" - ", 1)]
                    return parts[0], parts[1]
                return cleaned, "Software Engineer"
        return None, None

    def _build_summary_pitch(self) -> str:
        top_skills = []
        preferred_order = [
            "Java", "Python", "Spring Boot", "Microservices", "REST API",
            "PostgreSQL", "MySQL", "Apache Kafka", "Docker", "Kubernetes",
            "GitLab CI/CD", "AWS", "React", "JavaScript", "SQL",
        ]
        for s in preferred_order:
            if self.has_skill(s):
                top_skills.append(s)
            if len(top_skills) >= 6:
                break
        skills_str = ", ".join(top_skills) if top_skills else "software engineering and backend development"
        role_part = f"Currently working as {self.current_role} at {self.current_company}. " if (self.current_role and self.current_company) else ""
        return f"{role_part}Hands-on experience with {skills_str}, building scalable backend services, APIs, and production-ready systems."

    def has_skill(self, term: str) -> bool:
        t = (term or "").strip().lower()
        if not t:
            return False
        if t in self.skills:
            return True
        if len(t) >= 2 and re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", self.text_lower):
            return True
        for canonical, variants in SKILL_SYNONYMS.items():
            if t == canonical or t in variants:
                if canonical in self.skills:
                    return True
                for v in variants:
                    if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", self.text_lower):
                        return True
        return False

    def estimate_skill_years(self, term: str, total_exp_years: float) -> Optional[float]:
        """Estimates years of experience with a specific skill from resume spans/text."""
        if not self.has_skill(term):
            return None
        t = term.lower()
        variants = [t]
        for canonical, syns in SKILL_SYNONYMS.items():
            if t == canonical or t in syns:
                variants = list(dict.fromkeys([canonical] + syns))
                break
        total_months = 0
        for span in self.experience_spans:
            if any(re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", span["block_text"]) for v in variants):
                total_months += span["months"]
        if total_months > 0:
            est = round(total_months / 12.0, 1)
            est = min(max(est, 1.0), max(total_exp_years, 1.0))
            return int(est) if est.is_integer() else est
        # Mentioned in skills/projects -> use overall resume span (or profile total) instead of low 1.0
        fallback = self.total_span_years if self.total_span_years is not None else total_exp_years
        return min(max(fallback, 1.0), max(total_exp_years, 1.0))

    def overlap_score(self, text: str) -> float:
        """Computes semantic/token overlap between an option or snippet and the resume."""
        if not text:
            return 0.0
        clean = text.strip().lower()
        score = 0.0
        if self.has_skill(clean):
            score += 5.0
        # Degree check
        for deg in self.degrees:
            variants = dict(DEGREE_ALIASES).get(deg, [])
            if any(re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", clean) for v in variants):
                score += 4.5
        # Token overlap
        sig = _significant_tokens(clean)
        if sig:
            matched = sum(1 for tok in sig if tok in self.tokens or self.has_skill(tok))
            score += (matched / len(sig)) * 3.0 + matched * 0.5
        return score


class QuestionAnswerer:
    """Answers written, single-select, and multi-select Naukri questions using:
    1. Structured Profile
    2. Resume Knowledge Extraction
    3. Smart Generic Fallbacks
    """

    def __init__(self, profile, search_config=None):
        self.profile = profile
        self.search_config = search_config
        self.resume = ResumeKnowledge(getattr(profile, "resume_text", "") or "")

    def _get_email(self) -> str:
        email = (getattr(self.profile, "email", "") or "").strip()
        if email and "example.com" not in email.lower():
            return email
        return self.resume.email or email or "candidate@gmail.com"

    def _get_phone(self) -> str:
        phone = (getattr(self.profile, "phone", "") or "").strip()
        if phone and phone != "9876543210":
            return phone
        return self.resume.phone or phone or "9876543210"

    def _get_total_exp(self) -> float:
        exp = float(getattr(self.profile, "total_experience_years", 0) or 0)
        if exp > 0:
            return exp
        if self.resume.experience_spans:
            months = sum(s["months"] for s in self.resume.experience_spans)
            return round(months / 12.0, 1)
        return 2.0

    def _format_num(self, val: float) -> str:
        return str(int(val)) if float(val).is_integer() else str(round(val, 1))

    def _extract_asked_skill(self, q_lower: str) -> Optional[str]:
        """Extracts target skill/tech from questions like 'Years of experience in Spring Boot?'"""
        # 1. Direct scan against known skills & resume skills (longest first so 'spring boot' beats 'spring')
        all_known = sorted(set(SKILL_SYNONYMS.keys()) | set(self.resume.skills), key=len, reverse=True)
        for cand in all_known:
            if len(cand) >= 2 and re.search(r"(?<![a-z0-9])" + re.escape(cand) + r"(?![a-z0-9])", q_lower):
                return cand

        # 2. Regex extraction for unknown skills (e.g. 'experience in Rust', 'how many years do you have in Go')
        patterns = [
            r"(?:experience|proficiency|expertise|worked|working|hands[- ]on|rating|skill)(?:\s+do\s+you\s+have|\s+you\s+have)?\s+(?:in|with|on|using|for)\s+([a-z0-9\+\#\.\-\/\s]{2,35}?)(?:\?|$|,|\.|in years|years)",
            r"(?:do you have|are you proficient in|familiar with|worked on|knowledge of)\s+([a-z0-9\+\#\.\-\/\s]{2,35}?)(?:\?|$|,|\.)",
            r"how many years\s+(?:of\s+)?(?:experience\s+)?(?:do\s+you\s+have\s+)?(?:in|with|on)\s+([a-z0-9\+\#\.\-\/\s]{2,35}?)(?:\?|$|,|\.)",
        ]
        ignore_words = {
            "relevant", "total", "overall", "this", "the", "industry", "domain", "it",
            "software", "development", "relocation", "shift", "shifts", "travel", "office",
            "background", "verification", "night shift", "rotational shift", "work",
        }
        for pat in patterns:
            m = re.search(pat, q_lower)
            if m:
                cand = m.group(1).strip(" :-?.")
                if cand and cand not in ignore_words:
                    return cand
        return None

    def answer_text_question(self, question_text: str, field_hint: str = "") -> str:
        """Answers written / free-text / numeric questions using Profile -> Resume -> Generic."""
        combined = _clean_text(f"{question_text} {field_hint}")
        q = combined.lower()
        total_exp = self._get_total_exp()
        notice_days = int(getattr(self.profile, "notice_period_days", 30) or 30)
        cur_ctc = float(getattr(self.profile, "current_ctc_lpa", 8.0) or 8.0)
        exp_ctc = float(getattr(self.profile, "expected_ctc_lpa", 15.0) or 15.0)
        cur_loc = (getattr(self.profile, "current_location", "") or "Bengaluru").strip()
        relocate = bool(getattr(self.profile, "willing_to_relocate", True))

        # 0. Password / Auth fields
        if "password" in q or "passcode" in q or "password" in field_hint.lower():
            return (getattr(self.profile, "portal_password", "") or "").strip()

        # 1. Contact & Identity (Profile -> Resume -> Generic)
        if any(k in q for k in ("full name", "your name", "candidate name", "first name")) and "company" not in q:
            name = (getattr(self.profile, "full_name", "") or "").strip()
            if "first name" in q:
                return name.split()[0] if name else "Candidate"
            return name or "Candidate"
        if "last name" in q or "surname" in q:
            parts = (getattr(self.profile, "full_name", "") or "").strip().split()
            return parts[-1] if len(parts) > 1 else "Candidate"
        if "email" in q or "e-mail" in q:
            return self._get_email()
        if any(k in q for k in ("phone", "mobile", "contact number", "whatsapp", "cell")):
            return self._get_phone()
        if "github" in q:
            return self.resume.github_url or "https://github.com"
        if "linkedin" in q:
            return self.resume.linkedin_url or "https://www.linkedin.com"
        if any(k in q for k in ("portfolio", "website", "blog")):
            return self.resume.github_url or self.resume.linkedin_url or "N/A"
        if any(k in q for k in ("date of birth", "birth date", "dob", "birthdate")):
            dob_match = re.search(r"(?:dob|date of birth|birth\s*date)\s*[:\-]?\s*(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|\d{4}[/\-]\d{1,2}[/\-]\d{1,2})", self.resume.text_lower)
            if dob_match:
                raw_dob = dob_match.group(1)
                if "date" in field_hint.lower() and re.match(r"^\d{1,2}[/\-]\d{1,2}[/\-]\d{4}$", raw_dob):
                    parts = re.split(r"[/\-]", raw_dob)
                    return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
                return raw_dob
            if "date" in field_hint.lower() or "yyyy-mm-dd" in q:
                return "1999-05-15"
            return "15/05/1999"
        if re.search(r"\bage\b", q) and "package" not in q and "average" not in q and "language" not in q:
            return "26"

        # 2. Notice Period / Availability / Joining Date
        if any(k in q for k in ("notice period", "notice", "how soon", "earliest joining", "joining date", "last working day", "lwd")):
            if "date" in q or "lwd" in q or "last working" in q:
                target_dt = date.today() + timedelta(days=notice_days)
                return target_dt.strftime("%Y-%m-%d")
            if "month" in q:
                months = max(1, round(notice_days / 30)) if notice_days > 0 else 0
                return str(months)
            if "serving" in q:
                return "No" if notice_days > 15 else "Yes"
            if "negotiable" in q or "buyout" in q:
                return "Yes"
            return str(notice_days)

        # 3. Compensation / CTC / Salary / Hike
        if any(k in q for k in ("ctc", "salary", "compensation", "package", "pay", "remuneration", "stipend", "hike")):
            if "hike" in q or "%" in q or "percentage" in q:
                if cur_ctc > 0 and exp_ctc > cur_ctc:
                    hike = round(((exp_ctc - cur_ctc) / cur_ctc) * 100)
                    return str(min(hike, 60))
                return "30"
            is_expected = any(k in q for k in ("expected", "ectc", "asking", "expectation", "desired"))
            ctc_lpa = exp_ctc if is_expected else cur_ctc
            if any(k in q for k in ("per month", "monthly", "in hand", "in-hand", "take home")):
                return str(int((ctc_lpa * 100000) / 12))
            if any(k in q for k in ("rupees", "inr", "exact", "per annum", "annual")) and "lpa" not in q and "lac" not in q and "lakh" not in q:
                return str(int(ctc_lpa * 100000))
            return self._format_num(ctc_lpa)

        # 4. Location & Relocation
        if any(k in q for k in ("relocate", "relocation", "willing to move", "open to travel", "commute", "work from office", "wfo", "hybrid", "shift")):
            return "Yes" if relocate else "No"
        if any(k in q for k in ("preferred location", "preferred city", "job location")):
            locs = getattr(self.search_config, "locations", None) if self.search_config else None
            if locs:
                return ", ".join([l for l in locs if l.lower() != "remote"][:2]) or cur_loc
            return cur_loc
        if any(k in q for k in ("current location", "current city", "residing", "based out of", "where are you located", "city", "location", "address")):
            return cur_loc
        if any(k in q for k in ("country", "nationality")):
            return "India"
        if "state" in q and "statement" not in q:
            city_state = {
                "chennai": "Tamil Nadu", "bengaluru": "Karnataka", "bangalore": "Karnataka",
                "hyderabad": "Telangana", "pune": "Maharashtra", "mumbai": "Maharashtra",
                "delhi": "Delhi", "noida": "Uttar Pradesh", "gurgaon": "Haryana", "gurugram": "Haryana",
            }
            return city_state.get(cur_loc.lower(), "Karnataka")
        if any(k in q for k in ("postal", "zip", "pincode", "pin code")):
            return "600001" if cur_loc.lower() == "chennai" else "560001"
        if any(k in q for k in ("hear about", "referral source", "how did you find", "source")):
            return "Naukri"

        # 4b. External ATS Work Authorization / Sponsorship / Prior Employment traps
        if "sponsorship" in q or "h1b" in q:
            return "No"
        if any(k in q for k in ("authorized to work", "legally authorized", "eligible to work", "work authorization", "right to work")):
            return "Yes"
        if any(k in q for k in ("previously worked", "former employee", "worked for", "employed by us", "relative working", "family member")):
            return "No"

        # 5. Yes/No style written questions (check before generic skill extraction!)
        is_yn_question = bool(re.match(
            r"^(do you|are you|have you|did you|will you|would you|can you|is there|are there|were you|willing|comfortable|open to|available)\b",
            q,
        )) or any(k in q for k in ("yes or no", "yes/no", "(y/n)"))

        # Negative screening traps ("any backlog", "any gap", "criminal", "bond")
        if any(k in q for k in ("backlog", "arrear", "criminal", "convicted", "gap in", "career gap", "health issue", "disability")):
            return "No" if is_yn_question else "None"

        if is_yn_question:
            asked_skill = self._extract_asked_skill(q)
            if asked_skill:
                if self.resume.has_skill(asked_skill):
                    return "Yes"
                # Check if any token in asked_skill overlaps resume
                if self.resume.overlap_score(asked_skill) >= 2.0:
                    return "Yes"
                # Generic positive for soft/general requirements unless clearly absent tech
                return "Yes" if any(w in q for w in ("comfortable", "willing", "open", "available", "authorized", "agree", "flexible")) else "Yes"
            return "Yes"

        # 6. Skill / Rating / Years of Experience Questions (Profile + Resume)
        if "rating" in q or "out of 5" in q or "out of 10" in q or "scale of" in q:
            asked_skill = self._extract_asked_skill(q)
            has_it = self.resume.has_skill(asked_skill) if asked_skill else True
            if "10" in q:
                return "8" if has_it else "6"
            return "4" if has_it else "3"

        fallback_exp = self.resume.total_span_years if self.resume.total_span_years is not None else total_exp

        if any(k in q for k in ("experience", "exp", "years", "yrs", "yr", "months", "how long", "duration", "worked with", "hands on", "hands-on")):
            is_total_exp = any(k in q for k in ("total experience", "overall experience", "total years", "total exp", "overall exp"))
            asked_skill = self._extract_asked_skill(q)
            if asked_skill and not is_total_exp:
                skill_yrs = self.resume.estimate_skill_years(asked_skill, total_exp)
                exp_val = skill_yrs if skill_yrs is not None else fallback_exp
                if "month" in q and "year" not in q:
                    return str(int(exp_val * 12))
                return self._format_num(exp_val)
            chosen_exp = total_exp if is_total_exp else fallback_exp
            if "month" in q and "year" not in q:
                return str(int(chosen_exp * 12))
            return self._format_num(chosen_exp)

        # 7. Education / Qualification / College / Graduation Year / CGPA (Resume -> Generic)
        if any(k in q for k in ("qualification", "degree", "education", "highest degree")):
            return self.resume.highest_degree_label
        if any(k in q for k in ("college", "university", "institute", "school")):
            return self.resume.institution or "National Institute of Technology"
        if any(k in q for k in ("passing year", "graduation year", "passout", "year of passing", "completed in")):
            return str(self.resume.graduation_year or 2024)
        if any(k in q for k in ("cgpa", "gpa", "percentage", "marks", "score")):
            m = re.search(r"(\d\.\d{1,2})\s*(?:/\s*10|cgpa|gpa)", self.resume.text_lower)
            if m:
                return m.group(1)
            return "80%" if "percent" in q else "8.0"

        # 8. Current Company / Current Designation (Resume -> Generic)
        if any(k in q for k in ("current company", "current employer", "current organization", "present company", "working at", "employer name")):
            return self.resume.current_company or "Current Organization"
        if any(k in q for k in ("current role", "current designation", "job title", "designation", "position")):
            return self.resume.current_role or "Software Engineer"

        # 9. Skills / Tech Stack listing from Resume
        if any(k in q for k in ("skills", "tech stack", "technologies", "tools you", "programming languages", "frameworks")):
            skills_list = [s.title() for s in sorted(self.resume.skills) if len(s) > 2][:10]
            if skills_list:
                return ", ".join(skills_list)
            return "Java, Spring Boot, Python, SQL, Microservices, REST APIs, Docker, Git"

        # 10. Open-ended / Descriptive / Summary / Motivation Questions (Resume -> Generic)
        if any(k in q for k in (
            "why", "fit", "describe", "tell us", "about yourself", "summary", "relevant",
            "project", "achievement", "challenge", "strength", "reason", "cover letter",
            "expectation", "contribution", "anything else", "additional info", "remark", "comment",
        )):
            return self.resume.summary_pitch

        # 11. Generic fallback when question is unrecognized
        if "number" in field_hint.lower():
            return self._format_num(fallback_exp)
        # Check if any words in the question strongly match a resume skill
        asked_skill = self._extract_asked_skill(q)
        if asked_skill and self.resume.has_skill(asked_skill):
            return f"Yes, I have hands-on experience with {asked_skill}."
        if len(question_text.strip()) > 35:
            return self.resume.summary_pitch
        return "Yes"

    def _is_placeholder(self, opt: str) -> bool:
        low = _clean_text(opt).lower()
        return not low or low in PLACEHOLDER_WORDS or low.startswith("select ") or low.startswith("choose ")

    def _is_negative_option(self, opt: str) -> bool:
        low = _clean_text(opt).lower()
        if low in ("no", "none", "n/a", "na", "skip", "skip this question", "none of the above"):
            return True
        return any(low.startswith(p) for p in NEGATIVE_OPTION_PREFIXES)

    def _score_option(self, opt: str, question_text: str) -> float:
        """Scores a single option against Profile, Resume, and Generic Best-Fit."""
        if self._is_placeholder(opt):
            return -1000.0

        opt_clean = _clean_text(opt)
        opt_l = opt_clean.lower()
        q = _clean_text(question_text).lower()

        # Never pick "Skip this question" if any real answer exists
        if "skip this question" in opt_l or opt_l == "skip":
            return -500.0

        score = 0.0
        total_exp = self._get_total_exp()
        notice_days = int(getattr(self.profile, "notice_period_days", 30) or 30)
        cur_ctc = float(getattr(self.profile, "current_ctc_lpa", 8.0) or 8.0)
        exp_ctc = float(getattr(self.profile, "expected_ctc_lpa", 15.0) or 15.0)
        cur_loc = (getattr(self.profile, "current_location", "") or "").lower()
        relocate = bool(getattr(self.profile, "willing_to_relocate", True))

        # A. Range / Numeric parsing for Experience, Notice Period, CTC
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", opt_l)]

        if any(k in q for k in ("experience", "exp", "year", "yrs")):
            asked_skill = self._extract_asked_skill(q)
            target_exp = total_exp
            if asked_skill and not any(k in q for k in ("total", "overall")):
                est = self.resume.estimate_skill_years(asked_skill, total_exp)
                target_exp = est if est is not None else (self.resume.total_span_years or total_exp)
            if "fresher" in opt_l and target_exp <= 1.0:
                score += 15.0
            elif len(nums) >= 2:
                lo, hi = nums[0], nums[1]
                if lo <= target_exp <= hi:
                    score += 30.0
                else:
                    dist = min(abs(target_exp - lo), abs(target_exp - hi))
                    score += max(0.0, 15.0 - dist * 3.0)
            elif len(nums) == 1:
                val = nums[0]
                if ("+" in opt_l or "above" in opt_l or "more" in opt_l) and target_exp >= val:
                    score += 22.0
                elif ("less" in opt_l or "below" in opt_l or "under" in opt_l or "<" in opt_l) and target_exp <= val:
                    score += 22.0
                else:
                    score += max(0.0, 20.0 - abs(target_exp - val) * 4.0)

        elif any(k in q for k in ("notice", "join", "availability", "serving")):
            if "immediate" in opt_l and notice_days <= 15:
                score += 30.0
            elif "serving" in opt_l and notice_days <= 30:
                score += 18.0
            if "month" in opt_l and nums:
                opt_days = nums[0] * 30
                score += max(0.0, 28.0 - abs(opt_days - notice_days) * 0.5)
            elif "day" in opt_l and nums:
                if len(nums) >= 2 and nums[0] <= notice_days <= nums[1]:
                    score += 32.0
                else:
                    score += max(0.0, 28.0 - abs(nums[0] - notice_days) * 0.6)
            elif str(notice_days) in opt_l:
                score += 25.0

        elif any(k in q for k in ("ctc", "salary", "package", "compensation", "lpa")):
            target_ctc = exp_ctc if any(k in q for k in ("expected", "ectc", "desired")) else cur_ctc
            if len(nums) >= 2:
                lo, hi = nums[0], nums[1]
                if lo <= target_ctc <= hi:
                    score += 30.0
                else:
                    dist = min(abs(target_ctc - lo), abs(target_ctc - hi))
                    score += max(0.0, 15.0 - dist * 2.0)
            elif len(nums) == 1:
                score += max(0.0, 22.0 - abs(target_ctc - nums[0]) * 2.5)

        elif any(k in q for k in ("location", "city", "relocate", "relocation", "commute", "work from")):
            if cur_loc and cur_loc in opt_l:
                score += 30.0
            if self.search_config and getattr(self.search_config, "locations", None):
                for loc in self.search_config.locations:
                    if loc.lower() in opt_l:
                        score += 20.0
                        break
            if relocate and opt_l in ("yes", "open to relocate", "willing to relocate", "flexible", "any"):
                score += 25.0

        elif any(k in q for k in ("country", "nationality")):
            if "india" in opt_l:
                score += 35.0
        elif any(k in q for k in ("hear about", "source", "how did you find")):
            if any(k in opt_l for k in ("naukri", "job board", "online", "portal", "career site")):
                score += 28.0
        elif any(k in q for k in ("gender", "veteran", "ethnicity", "race", "disability", "self-identify", "self identify")):
            if any(k in opt_l for k in ("prefer not", "decline", "don't wish", "do not wish", "not applicable", "no disability", "not a protected")):
                score += 25.0

        # B. Resume semantic & degree/skill matching
        resume_score = self.resume.overlap_score(opt_clean)
        score += resume_score * 3.0

        # C. Generic positive / affirmative preference
        if any(k in q for k in ("backlog", "arrear", "criminal", "gap", "disability", "restriction", "sponsorship", "h1b", "former employee", "previously worked", "relative")):
            if self._is_negative_option(opt_clean):
                score += 22.0
        else:
            if opt_l in ("yes", "yes,", "agree", "i agree", "accept", "confirm", "true"):
                score += 18.0
            elif opt_l.startswith("yes") or "agree" in opt_l or "comfortable" in opt_l or "willing" in opt_l:
                score += 14.0
            elif self._is_negative_option(opt_clean):
                score -= 12.0

        # Generic work mode / shift / employment preferences
        if any(w in opt_l for w in ("full time", "full-time", "permanent", "regular", "day shift", "flexible", "both", "hybrid", "all of the above")):
            score += 8.0

        return score

    def select_single_option(self, options: List[str], question_text: str) -> int:
        """Returns best option index for single-select dropdowns, radios, or chatbot pills."""
        if not options:
            return 0
        best_idx = 0
        best_score = -1e9
        for idx, opt in enumerate(options):
            sc = self._score_option(opt, question_text)
            if sc > best_score:
                best_score = sc
                best_idx = idx
        return best_idx

    def select_multiple_options(self, options: List[str], question_text: str) -> List[int]:
        """Returns list of matching option indices for multi-select checkboxes or pills.
        Checks Profile & Resume first, falls back to best generic positive option(s) so
        required multi-select questions are never left empty.
        """
        if not options:
            return []

        q = _clean_text(question_text).lower()
        selected: List[int] = []

        # 1. Consent / declaration / terms checkboxes
        if any(k in q for k in ("agree", "terms", "declaration", "consent", "privacy", "confirm")) or len(options) == 1:
            for i, opt in enumerate(options):
                if not self._is_placeholder(opt) and not self._is_negative_option(opt):
                    selected.append(i)
            if selected:
                return selected

        # 2. Match each option against Resume + Profile
        for i, opt in enumerate(options):
            if self._is_placeholder(opt) or self._is_negative_option(opt):
                continue
            opt_l = _clean_text(opt).lower()
            if "skip" in opt_l:
                continue

            # Location multi-select
            if any(k in q for k in ("location", "city", "cities", "prefer")):
                cur_loc = (getattr(self.profile, "current_location", "") or "").lower()
                search_locs = [l.lower() for l in (getattr(self.search_config, "locations", []) or [])]
                if (cur_loc and cur_loc in opt_l) or any(l in opt_l for l in search_locs):
                    selected.append(i)
                    continue

            # Resume skill / degree / keyword match
            if self.resume.overlap_score(opt) >= 2.5:
                selected.append(i)

        if selected:
            return selected

        # 3. Generic fallback: pick the highest-scoring non-negative, non-placeholder option(s)
        scored = [
            (self._score_option(opt, question_text), i, opt)
            for i, opt in enumerate(options)
            if not self._is_placeholder(opt) and "skip" not in opt.lower()
        ]
        scored.sort(key=lambda x: x[0], reverse=True)
        for sc, i, opt in scored:
            if not self._is_negative_option(opt):
                return [i]
        if scored:
            return [scored[0][1]]
        return [0]
