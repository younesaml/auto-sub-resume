"""Offline tests: a fake AI and a fake GitHub stand in for the real ones,
so these are free, need no keys, and need no internet.

Run with:  python -m unittest discover tests -v
"""

from __future__ import annotations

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

from autosubresume import ai, github_save, profiles, schemas, server, tailor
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

RESUME = {"headline": "Low-Voltage Cabling Technician", "summary": "Technician focused on low-voltage work.",
          "section_order": ["summary", "experience", "skills", "education", "certificates", "bogus"],
          "skills": ["Low-voltage installation", "Cable routing"], "experience": PROFILE["experience"],
          "education": PROFILE["education"], "certificates": PROFILE["certificates"], "projects": [],
          "languages": []}


class FakeAI:
    """Answers by schema. The first review scores low, so the writer has to improve once."""

    def __init__(self):
        self.calls = []
        self.reviews = 0

    def ask_json(self, system, user, schema, max_tokens=16000):
        self.calls.append((schema, user))
        if schema is schemas.PROFILE:
            return dict(PROFILE)
        if schema is schemas.TAILOR:
            return {"company": "BrightLine", "role": "Cabling Tech", "resume": RESUME,
                    "changes": ["Put low-voltage work first"]}
        if schema is schemas.REVISE:
            return {"resume": RESUME, "changes": ["Removed an unsupported claim"]}
        if schema is schemas.REVIEW:
            self.reviews += 1
            low = self.reviews == 1
            return {"match_score": 60 if low else 88,
                    "missing": [{"item": "OSHA 10", "importance": "required"}, "Fiber splicing"],
                    "unsupported": ["Claims 5 years of experience"] if low else [],
                    "strengths": ["Low-voltage experience"]}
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
        for s in (schemas.PROFILE, schemas.TAILOR, schemas.REVISE, schemas.REVIEW, schemas.COVER):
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
    def test_generate_improves_then_writes_word_files(self):
        fake = FakeAI()
        steps = []
        r = tailor.generate(fake, profiles.normalize_profile(PROFILE), "Cabling tech, OSHA 10 required.",
                            cover=True, cover_notes="Love their safety record", log=steps.append)
        self.assertEqual(r["history"], [60, 88])  # low first score -> one improvement
        self.assertEqual(r["company"], "BrightLine")
        self.assertNotIn("bogus", r["resume"]["section_order"])
        self.assertEqual(r["review"]["missing"][1], {"item": "Fiber splicing", "importance": "nice to have"})
        self.assertEqual(r["cover"]["greeting"], "Dear Hiring Manager,")
        self.assertIn("Love their safety record", fake.calls[-1][1])
        self.assertEqual(len(steps), 5)

        prof = profiles.normalize_profile(PROFILE)
        path = write_resume(prof, r["resume"], self.tmp / "out" / "BrightLine – Cabling Tech.docx")
        text = "\n".join(p.text for p in Document(str(path)).paragraphs)
        self.assertIn("Sam Rivera", text)
        self.assertIn("sam@example.com", text)
        self.assertNotIn("unknown", text)
        self.assertLess(text.index("Professional Summary"), text.index("Work Experience"))
        self.assertLess(text.index("Skills"), text.index("Education"))
        self.assertNotIn("Projects", text)  # empty section skipped

        cover = write_cover_letter(prof, r["cover"], "BrightLine", "Cabling Tech", self.tmp / "out" / "c.docx")
        ctext = "\n".join(p.text for p in Document(str(cover)).paragraphs)
        self.assertIn("Dear Hiring Manager,", ctext)
        self.assertIn("Sincerely,", ctext)

    def test_update_with_facts_passes_facts_to_ai(self):
        fake = FakeAI()
        fake.reviews = 1  # next review scores high
        resume, review, changes = tailor.update_with_facts(
            fake, profiles.normalize_profile(PROFILE), "job", RESUME, {"missing": []}, ["OSHA 10: certified 2024"])
        self.assertIn("NEW FACTS", fake.calls[0][1])
        self.assertIn("OSHA 10: certified 2024", fake.calls[0][1])
        self.assertEqual(review["match_score"], 88)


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

        status, started = self.call("/api/generate", {"profile_id": pid, "job_text": "Cabling tech job",
                                                      "cover": True})
        j = self.wait(started["job"])
        self.assertEqual(j["status"], "done", j.get("error"))
        r = j["result"]
        self.assertEqual(r["files"]["resume"], "BrightLine – Cabling Tech.docx")
        self.assertTrue((out / "BrightLine – Cabling Tech.docx").exists())
        self.assertTrue((out / "BrightLine – Cabling Tech – Cover Letter.docx").exists())

        self.fake.reviews = 1
        j = self.wait(self.call("/api/update", {"run": r["run"], "facts": ["OSHA 10: yes, 2024"],
                                                "remember": True})[1]["job"])
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertEqual(j["result"]["files"]["resume"], "BrightLine – Cabling Tech.docx")  # same file updated
        self.assertEqual(profiles.load_profile(pid)["profile"]["extra_facts"], ["OSHA 10: yes, 2024"])

        status, err = self.call("/api/generate", {"profile_id": pid, "job_text": ""})
        self.assertEqual(status, 400)
        self.assertIn("job description", err["error"])


if __name__ == "__main__":
    unittest.main()
