"""Offline tests: a fake AI and a fake GitHub stand in for the real ones,
so these are free, need no keys, and need no internet.

Run with:  python -m unittest discover tests -v
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from docx import Document

from autosubresume import ai, engine, github_save, profiles, schemas, server, tailor
from autosubresume.docx_writer import write_cover_letter, write_resume

PROFILE = {
    "name": "Sam Rivera", "headline": "Cabling Technician", "email": "sam@example.com", "phone": "unknown",
    "location": "Alexandria, VA", "links": [], "summary": "Hands-on technician.",
    "skills": ["Cable routing", "Low-voltage installation", "Safety procedures"],
    "experience": [{"title": "Cabling Technician", "organization": "Acme Cabling", "location": "Alexandria, VA",
                    "start": "Jul 2025", "end": "Present", "bullets": ["Installed low-voltage cabling"]}],
    "education": [{"degree": "Electrical Engineering Technology", "institution": "NOVA", "location": "Virginia",
                   "start": "", "end": "Current", "details": []}],
    "certificates": [{"name": "Electrical Installation Training", "issuer": "", "date": ""}],
    "projects": [], "languages": ["English", "French"],
}

JOB = """Job Title: Low Voltage Technician
Company: BrightLine Networks

We install structured cabling for offices across the region.

Responsibilities:
- Install, terminate and test Cat6 cabling
- Route cables through ceilings and walls
- Follow job-site safety procedures

Requirements:
- 2+ years of low-voltage installation experience
- OSHA 10 certification
- Valid driver's license

Preferred:
- Fiber optic splicing

Benefits:
- Health insurance
"""

GOOD_DRAFT = {"company": "BrightLine Networks", "role": "Low Voltage Technician",
              "headline": "Low-Voltage Cabling Technician",
              "summary": "Hands-on technician focused on low-voltage installation and safety procedures.",
              "experience": [{"id": "exp1", "bullets": ["Performed low-voltage cabling installations",
                                                         "Applied safety procedures on every install"]}],
              "changes": ["Put low-voltage work first"]}

BAD_DRAFT = dict(GOOD_DRAFT, experience=[{"id": "exp1", "bullets": [
    "Installed and terminated Cat6 cabling for 50 offices",   # Cat6 and 50 aren't in the profile
    "Performed low-voltage cabling installations"]}, {"id": "exp9", "bullets": ["Made-up job"]}])


class FakeAI:
    """Answers by schema. By default the first draft contains invented claims, so the
    fact-checker has to send it back once; the fixed draft is clean."""

    def __init__(self, drafts=None):
        self.calls = []
        self.drafts = list(drafts) if drafts is not None else [BAD_DRAFT, GOOD_DRAFT]

    def ask_json(self, system, user, schema, max_tokens=8000):
        self.calls.append((schema, user))
        if schema is schemas.PROFILE:
            return dict(PROFILE)
        if schema is schemas.WRITE:
            return self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]
        if schema is schemas.COVER:
            return {"greeting": "", "paragraphs": ["I want this job.", "I have done this work."]}
        raise AssertionError("unexpected schema")


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"AUTOSUBRESUME_DATA": str(self.tmp / "data")})
        self.env.start()

    def tearDown(self):
        self.env.stop()


class SchemaTests(unittest.TestCase):
    def test_every_object_is_strict(self):
        """Claude/ChatGPT structured outputs need every field required and no extras."""
        def walk(node):
            if node.get("type") == "object":
                self.assertFalse(node["additionalProperties"])
                self.assertEqual(set(node["required"]), set(node["properties"]))
                for child in node["properties"].values():
                    walk(child)
            if node.get("type") == "array":
                walk(node["items"])
        for s in (schemas.PROFILE, schemas.WRITE, schemas.COVER):
            walk(s)

    def test_extract_json_handles_fences(self):
        self.assertEqual(ai.extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        with self.assertRaises(ai.AIError):
            ai.extract_json("no json here")


class ProfileTests(TempData):
    def test_unknown_values_are_dropped(self):
        p = profiles.normalize_profile(PROFILE)
        self.assertEqual(p["phone"], "")  # "unknown" never reaches the resume
        self.assertEqual(p["extra_facts"], [])

    def test_parse_save_load_merge(self):
        p = profiles.parse_profile(FakeAI(), "Sam Rivera, cabling technician...")
        pid = profiles.save_profile("Electrical", p)
        self.assertEqual(pid, "electrical")
        self.assertEqual(profiles.save_profile("Electrical", p), "electrical-2")  # no overwrite
        self.assertEqual([x["name"] for x in profiles.list_profiles()], ["Electrical", "Electrical"])

        new = dict(p, skills=["Fiber splicing", "cable routing"],
                   experience=[dict(p["experience"][0], bullets=["Led a 3-person crew"])])
        merged = profiles.merge_profiles(profiles.load_profile(pid)["profile"], new)
        self.assertEqual(merged["skills"][-1], "Fiber splicing")
        self.assertEqual(len(merged["skills"]), 4)  # "cable routing" not duplicated
        self.assertEqual(len(merged["experience"]), 1)  # same job merged, not repeated
        self.assertEqual(len(merged["experience"][0]["bullets"]), 2)

        profiles.add_extra_facts(pid, ["Has OSHA 10"])
        self.assertEqual(profiles.load_profile(pid)["profile"]["extra_facts"], ["Has OSHA 10"])
        with self.assertRaises(ValueError):
            profiles.load_profile("../settings")  # can't escape the profiles folder


class StandardFormatTests(unittest.TestCase):
    """The profile prompt's format is read by the app itself, with no AI."""

    TEXT = """NAME: Sam Rivera
EMAIL: sam@example.com
PHONE: unknown
LOCATION (city, state/country): Alexandria, VA
LINKS: github.com/sam, linkedin.com/in/sam
SHORT SUMMARY: Hands-on technician.
Safety-focused.

SKILLS: Cable routing, pulling, and termination, Safety procedures, Warehouse support (loading, sorting)

EXPERIENCE (repeat for each job/internship, newest first):
- Title: Cabling Technician
  Organization: Acme Cabling
  Location: Alexandria, VA
  Dates: Jul 2025 – Present
  What I did and achieved:
  • Installed low-voltage cabling
  • Followed safety standards
- Title: Trainee
  Organization: Field Work
  Dates: Before 2025

EDUCATION:
- Degree / program: Electrical Engineering Technology
  Institution: NOVA
  Dates: Current

CERTIFICATES: OSHA 10 – OSHA – 2024; First Aid – Red Cross – 2023
PROJECTS: unknown
LANGUAGES: English, French"""

    def test_reads_every_section(self):
        p = profiles.parse_standard_format(self.TEXT)
        self.assertEqual(p["name"], "Sam Rivera")
        self.assertEqual(p["phone"], "")
        self.assertEqual(p["location"], "Alexandria, VA")
        self.assertEqual(p["summary"], "Hands-on technician. Safety-focused.")
        self.assertEqual(p["links"], ["github.com/sam", "linkedin.com/in/sam"])
        self.assertEqual(p["skills"], ["Cable routing, pulling, and termination", "Safety procedures",
                                       "Warehouse support (loading, sorting)"])
        self.assertEqual(len(p["experience"]), 2)
        self.assertEqual(p["experience"][0]["start"], "Jul 2025")
        self.assertEqual(p["experience"][0]["end"], "Present")
        self.assertEqual(p["experience"][0]["bullets"], ["Installed low-voltage cabling", "Followed safety standards"])
        self.assertEqual(p["experience"][1]["end"], "Before 2025")
        self.assertEqual(p["education"][0]["institution"], "NOVA")
        self.assertEqual(p["certificates"][1], {"name": "First Aid", "issuer": "Red Cross", "date": "2023"})
        self.assertEqual(p["projects"], [])
        self.assertEqual(p["languages"], ["English", "French"])

    def test_unknown_sections_are_kept_as_extra_information(self):
        p = profiles.parse_standard_format(self.TEXT + "\nVOLUNTEERING: Red Cross helper 2024\n"
                                           "AWARDS:\n- Employee of the month\n- Safety award\n"
                                           "Driver's license: yes")
        self.assertEqual(p["languages"], ["English", "French"])  # not polluted
        self.assertEqual(p["extra_facts"], ["Volunteering: Red Cross helper 2024",
                                            "Awards: Employee of the month; Safety award",
                                            "Driver's license: yes"])

    def test_other_text_goes_to_the_ai(self):
        self.assertIsNone(profiles.parse_standard_format("Sam Rivera\nCabling tech at Acme since 2025"))


class WriterTests(TempData):
    def test_generate_checks_facts_then_writes_word_files(self):
        fake = FakeAI()
        steps = []
        prof = profiles.normalize_profile(PROFILE)
        r = tailor.generate(fake, prof, JOB, cover=True, cover_notes="Love their safety record", log=steps.append)
        writes = [c for c in fake.calls if c[0] is schemas.WRITE]
        self.assertEqual(len(writes), 2)                      # invented claims -> sent back once
        self.assertIn("PROBLEMS", writes[1][1])
        self.assertIn("cat6", writes[1][1].lower())
        self.assertEqual(r["company"], "BrightLine Networks")  # read by Python from the posting
        self.assertEqual(r["role"], "Low Voltage Technician")
        exp = r["resume"]["experience"][0]
        self.assertEqual((exp["title"], exp["organization"], exp["start"]),  # facts copied from profile
                         ("Cabling Technician", "Acme Cabling", "Jul 2025"))
        self.assertEqual(exp["bullets"], GOOD_DRAFT["experience"][0]["bullets"])
        self.assertEqual(r["resume"]["skills"][0], "Low-voltage installation")  # most relevant first
        self.assertEqual(r["review"]["unsupported"], [])
        self.assertTrue(0 < r["review"]["match_score"] < 100)
        missing = {m["item"]: m for m in r["review"]["missing"]}
        self.assertEqual(missing["OSHA 10 certification"]["kind"], "not_in_profile")
        self.assertTrue(any(m["kind"] == "lacking" for m in r["review"]["missing"]))  # 2+ years asked
        self.assertEqual(r["cover"]["greeting"], "Dear Hiring Manager,")
        self.assertIn("Love their safety record", fake.calls[-1][1])

        path = write_resume(prof, r["resume"], self.tmp / "out" / "BrightLine Networks – Low Voltage Technician.docx")
        text = "\n".join(p.text for p in Document(str(path)).paragraphs)
        self.assertIn("Sam Rivera", text)
        self.assertIn("sam@example.com", text)
        self.assertNotIn("unknown", text)
        self.assertNotIn("Cat6", text)
        self.assertLess(text.index("Professional Summary"), text.index("Work Experience"))
        self.assertLess(text.index("Skills"), text.index("Education"))
        self.assertNotIn("Projects", text)  # empty section skipped

        cover = write_cover_letter(prof, r["cover"], "BrightLine", "Cabling Tech", self.tmp / "out" / "c.docx")
        ctext = "\n".join(p.text for p in Document(str(cover)).paragraphs)
        self.assertIn("Dear Hiring Manager,", ctext)
        self.assertIn("Sincerely,", ctext)

    def test_still_invented_after_retry_falls_back_to_your_own_words(self):
        fake = FakeAI(drafts=[BAD_DRAFT])  # the AI keeps inventing
        r = tailor.generate(fake, profiles.normalize_profile(PROFILE), JOB, log=lambda m: None)
        bullets = r["resume"]["experience"][0]["bullets"]
        self.assertNotIn("Installed and terminated Cat6 cabling for 50 offices", bullets)
        self.assertIn("Performed low-voltage cabling installations", bullets)
        self.assertTrue(any("Cat6" in u for u in r["review"]["unsupported"]))  # reported to the user
        self.assertEqual(len(r["resume"]["experience"]), 1)  # made-up job id "exp9" ignored

    def test_update_with_facts_makes_them_usable(self):
        fake = FakeAI(drafts=[dict(GOOD_DRAFT, experience=[{"id": "exp1", "bullets": [
            "Performed low-voltage installations as an OSHA 10 certified technician"]}])])
        prof = profiles.normalize_profile(PROFILE)
        resume, review, changes = tailor.update_with_facts(fake, prof, JOB, {}, {}, ["OSHA 10: certified 2024"])
        self.assertIn("OSHA 10: certified 2024", fake.calls[0][1])
        self.assertIn("OSHA 10", resume["experience"][0]["bullets"][0])  # allowed now: it's a user fact
        self.assertNotIn("OSHA 10 certification", [m["item"] for m in review["missing"]])


class EngineTests(unittest.TestCase):
    def test_reads_the_job(self):
        job = engine.analyze_job(JOB)
        self.assertEqual(job["role"], "Low Voltage Technician")
        self.assertEqual(job["company"], "BrightLine Networks")
        self.assertIn("OSHA 10 certification", job["required"])
        self.assertEqual(job["preferred"], ["Fiber optic splicing"])
        self.assertIn("Route cables through ceilings and walls", job["duties"])
        self.assertEqual(job["years_required"], 2)
        self.assertFalse(any("Health" in x for x in job["required"] + job["duties"]))  # benefits ignored

    def test_score_rises_with_matching_text(self):
        job = engine.analyze_job(JOB)
        weak = engine.score(job, "Warehouse associate. Loading and sorting.")
        strong = engine.score(job, "Low-voltage installation, Cat6 termination and testing, routing cables "
                                   "through ceilings, OSHA 10 certified, driver's license, fiber optic splicing, "
                                   "safety procedures")
        self.assertLess(weak, 30)
        self.assertGreater(strong, 85)

    def test_years_of_experience(self):
        p = {"experience": [{"start": "Jan 2020", "end": "Dec 2021"}, {"start": "Jun 2021", "end": "Dec 2022"},
                            {"start": "", "end": "Before 2019"}]}
        self.assertEqual(engine.years_of_experience(p), 3.0)  # overlap counted once, unreadable skipped

    def test_validation_flags_only_invented_things(self):
        prof = profiles.normalize_profile(PROFILE)
        job = engine.analyze_job(JOB)
        self.assertEqual(engine.validate_text("Led low-voltage cabling installs with a safety-first approach",
                                              prof, job), [])  # stronger wording is fine
        probs = engine.validate_text("OSHA 10 certified; spliced fiber optic lines for 30 clients", prof, job)
        joined = " ".join(probs)
        for word in ("30", "OSHA", "fiber"):
            self.assertIn(word, joined)

    def test_ranking_puts_relevant_jobs_first(self):
        prof = dict(profiles.normalize_profile(PROFILE), experience=[
            {"title": "Warehouse Associate", "organization": "Amazon", "location": "", "start": "May 2025",
             "end": "Present", "bullets": ["Loading and sorting"]},
            PROFILE["experience"][0]])
        ranked = engine.rank_experience(prof, engine.analyze_job(JOB))
        self.assertEqual(ranked[0]["organization"], "Acme Cabling")
        self.assertEqual(ranked[0]["id"], "exp2")  # id still points to its place in the profile


class OllamaTests(unittest.TestCase):
    """Local AI: a fake Ollama server answers instead of the real one."""

    def fake_urlopen(self, routes):
        def opener(req, timeout=None, context=None):
            path = req.full_url.split("11434", 1)[1]
            self.seen.append((path, json.loads(req.data) if req.data else None))
            answer = routes.get(path)
            if isinstance(answer, Exception):
                raise answer
            if answer is None:
                raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b'{"error":"not found"}'))

            class R:
                def __enter__(s): return s
                def __exit__(s, *a): pass
                def read(s): return json.dumps(answer).encode()
            return R()
        return opener

    def setUp(self):
        self.seen = []
        self.tags = {"models": [
            {"name": "qwen3:8b", "size": 5_200_000_000, "details": {"parameter_size": "8.2B", "family": "qwen3"}},
            {"name": "nomic-embed-text:latest", "size": 270_000_000, "details": {"family": "nomic-bert"}}]}

    def test_status_lists_only_writing_models(self):
        routes = {"/api/version": {"version": "0.40.26"}, "/api/tags": self.tags}
        with mock.patch.object(ai.urllib.request, "urlopen", self.fake_urlopen(routes)):
            st = ai.check("ollama")
        self.assertTrue(st["running"])
        self.assertEqual(st["models"], ["qwen3:8b"])  # embedding model filtered out
        self.assertIn("0.40.26", st["message"])

    def test_not_running_or_not_installed(self):
        down = urllib.error.URLError(ConnectionRefusedError())
        routes = {"/api/version": down, "/api/tags": down, "/api/chat": down}
        with mock.patch.object(ai.urllib.request, "urlopen", self.fake_urlopen(routes)):
            with mock.patch.object(ai, "ollama_installed", lambda: False):
                st = ai.check("ollama")
                self.assertFalse(st["running"])
                self.assertIn("isn't installed", st["message"])
                with self.assertRaises(ai.AIError) as e:
                    ai.AIClient("ollama", model="qwen3:8b").ask_json("s", "u", {})
                self.assertIn("ollama.com", str(e.exception))
            with mock.patch.object(ai, "ollama_installed", lambda: True):
                self.assertIn("not running", ai.check("ollama")["message"])

    def test_generation_sends_schema_and_parses_answer(self):
        routes = {"/api/chat": {"message": {"content": '<think>hmm</think>{"ok": true}'}, "done_reason": "stop"}}
        with mock.patch.object(ai.urllib.request, "urlopen", self.fake_urlopen(routes)):
            out = ai.AIClient("ollama", model="qwen3:8b").ask_json("sys", "user", schemas.COVER)
        self.assertEqual(out, {"ok": True})
        path, body = self.seen[-1]
        self.assertEqual(body["model"], "qwen3:8b")
        self.assertEqual(body["format"], schemas.COVER)  # structured output requested
        self.assertFalse(body["stream"])

    def test_invalid_json_and_missing_model(self):
        routes = {"/api/chat": {"message": {"content": "Sure! Here is your resume:"}, "done_reason": "stop"}}
        with mock.patch.object(ai.urllib.request, "urlopen", self.fake_urlopen(routes)):
            with self.assertRaises(ai.AIError) as e:
                ai.AIClient("ollama", model="qwen3:8b").ask_json("s", "u", {})
            self.assertIn("expected format", str(e.exception))
        with mock.patch.object(ai.urllib.request, "urlopen", self.fake_urlopen({})):  # every path 404
            with self.assertRaises(ai.AIError) as e:
                ai.AIClient("ollama", model="qwen9:99b").ask_json("s", "u", {})
            self.assertIn("ollama pull qwen9:99b", str(e.exception))
        with self.assertRaises(ai.AIError):
            ai.AIClient("ollama")  # no model chosen yet -> clear message on use
            ai.AIClient("ollama").ask_json("s", "u", {})

    def test_only_local_addresses(self):
        with self.assertRaises(ai.AIError):
            ai.AIClient("ollama", model="x", base_url="http://example.com:11434")
        self.assertEqual(ai.local_url("localhost:11434"), "http://localhost:11434")


class GitHubTests(unittest.TestCase):
    def test_save_makes_one_commit(self):
        calls = []

        def fake_req(token, method, path, body=None):
            calls.append((method, path))
            if path == "/user":
                return 200, {"login": "sam"}
            if method == "GET" and path == "/repos/sam/my-apps":
                return 200, {"private": True, "default_branch": "main"}
            if path.endswith("/git/ref/heads/main"):
                return 200, {"object": {"sha": "c1"}}
            if path.endswith("/git/commits/c1"):
                return 200, {"tree": {"sha": "t1"}}
            if path.endswith("/git/blobs"):
                return 201, {"sha": f"b{len(calls)}"}
            if path.endswith("/git/trees"):
                self.assertEqual(body["base_tree"], "t1")
                self.assertTrue(all(e["path"].startswith("2026-12-25 BrightLine/") for e in body["tree"]))
                return 201, {"sha": "t2"}
            if path.endswith("/git/commits"):
                self.assertIn("My note: applied", body["message"])
                return 201, {"sha": "c2"}
            if method == "PATCH":
                self.assertEqual(body, {"sha": "c2"})
                return 200, {}
            raise AssertionError(path)

        msg = github_save.commit_message("BrightLine", "Tech", {"match_score": 88, "missing": []}, ["x"], True, "applied")
        with mock.patch.object(github_save, "_req", fake_req):
            url = github_save.save_application("tok", "my-apps", "2026-12-25 BrightLine",
                                               {"resume.docx": b"x", "job_description.md": b"y"}, msg)
        self.assertTrue(url.startswith("https://github.com/sam/my-apps/tree/main/"))
        self.assertEqual(sum(1 for m, p in calls if p.endswith("/git/commits")), 1)

    def test_public_repo_is_refused(self):
        def fake_req(token, method, path, body=None):
            return (200, {"login": "sam"}) if path == "/user" else (200, {"private": False})
        with mock.patch.object(github_save, "_req", fake_req):
            with self.assertRaises(github_save.GitHubError):
                github_save.save_application("tok", "my-apps", "f", {"a": b"x"}, "m")


class ServerTests(TempData):
    def setUp(self):
        super().setUp()
        self.httpd, self.url, self.app = server.serve(18765)
        import threading
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.fake = FakeAI()
        self.patch = mock.patch.object(server.ai, "from_settings", lambda s: self.fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def call(self, path, body=None, key=True, host=None):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["X-App-Key"] = self.app.key
        if host:
            headers["Host"] = host
        req = urllib.request.Request(self.url.rstrip("/") + path, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait(self, job):
        for _ in range(100):
            status, j = self.call(f"/api/jobs/{job}")
            if j["status"] != "running":
                return j
            time.sleep(0.05)
        self.fail("job never finished")

    def test_security_checks(self):
        self.assertEqual(self.call("/api/state", key=False)[0], 403)  # no secret key
        self.assertEqual(self.call("/api/state", host="evil.example:18765")[0], 403)  # wrong host
        status, page = 200, urllib.request.urlopen(self.url).read().decode()
        self.assertIn(self.app.key, page)

    def test_full_flow(self):
        out = self.tmp / "My Resumes"
        status, st = self.call("/api/settings", {"provider": "gemini", "keys": {"gemini": "secret-key-1234"},
                                                 "output_dir": str(out)})
        self.assertEqual(status, 200)
        self.assertEqual(st["settings"]["keys"]["gemini"], "••••1234")  # key never sent back in full
        self.assertNotIn("secret-key-1234", json.dumps(st))

        j = self.wait(self.call("/api/profiles/read", {"text": "my profile"})[1]["job"])
        self.assertEqual(j["status"], "done")
        status, saved = self.call("/api/profiles/save", {"name": "Electrical", "profile": j["result"]["profile"]})
        pid = saved["id"]

        status, started = self.call("/api/generate", {"profile_id": pid, "job_text": JOB, "cover": True})
        j = self.wait(started["job"])
        self.assertEqual(j["status"], "done", j.get("error"))
        r = j["result"]
        self.assertEqual(r["files"]["resume"], "BrightLine Networks – Low Voltage Technician.docx")
        self.assertTrue((out / "BrightLine Networks – Low Voltage Technician.docx").exists())
        self.assertTrue((out / "BrightLine Networks – Low Voltage Technician – Cover Letter.docx").exists())

        j = self.wait(self.call("/api/update", {"run": r["run"], "facts": ["OSHA 10: yes, 2024"],
                                                "remember": True})[1]["job"])
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertEqual(j["result"]["files"]["resume"], "BrightLine Networks – Low Voltage Technician.docx")  # same file updated
        self.assertEqual(profiles.load_profile(pid)["profile"]["extra_facts"], ["OSHA 10: yes, 2024"])

        status, err = self.call("/api/generate", {"profile_id": pid, "job_text": ""})
        self.assertEqual(status, 400)
        self.assertIn("job description", err["error"])


if __name__ == "__main__":
    unittest.main()
