"""This repo is public. Checks that the files the updaters add hold nothing private.

Looks at every file under auto/ and .github/ plus the two README files and .gitignore:
no personal mail address, no path from somebody's own computer, nothing shaped like a
key, no author details inside the spreadsheet sample, no sample too big to read on
GitHub, and a workflow that only hands keys to the one step that needs them.

No network and no clock.
"""
import os
import re
import unittest
import zipfile

from . import base

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BINARY = (".xlsx", ".pyc", ".zip", ".png", ".jpg")

# Built in pieces so that this file does not trip over its own patterns.
HOME_PATHS = re.compile("/" + r"Users/[A-Za-z]|/" + r"home/(?!runner\b)[a-z]|[A-Z]:\\" + r"Users\\|/private/" + "tmp/|/var/" + "folders/")
PERSONAL_MAIL = re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|googlemail|outlook|hotmail|live|yahoo|icloud|me|proton|protonmail|aol)\.[a-z.]{2,}", re.I)
ANY_MAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
KEY_SHAPES = re.compile(
    "AKIA" + r"[0-9A-Z]{16}|gh[pousr]_" + r"[A-Za-z0-9]{30,}|github_" + r"pat_[A-Za-z0-9_]{30,}|AIza" + r"[0-9A-Za-z_-]{30,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE " + r"KEY-----|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.|"
    r"X-Amz-" + r"Signature=|[?&](?:sig|signature|token|access_token)=[A-Za-z0-9%._-]{16,}")


def committed_files():
    """Every file the updaters add to the repo (not data.json, which the site owns)."""
    out = [os.path.join(ROOT, n) for n in ("README.md", ".gitignore")]
    for top in ("auto", ".github"):
        for folder, dirs, names in os.walk(os.path.join(ROOT, top)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            out += [os.path.join(folder, n) for n in names if not n.endswith(".pyc")]
    return sorted(p for p in out if os.path.isfile(p))


def text_of(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace")


class NothingPrivate(unittest.TestCase):
    def test_there_are_files_to_check(self):
        names = {os.path.relpath(p, ROOT) for p in committed_files()}
        for must in ("README.md", ".gitignore", os.path.join("auto", "run.py"), os.path.join("auto", "save.sh"),
                     os.path.join(".github", "workflows", "update.yml")):
            self.assertIn(must, names)
        self.assertGreater(len(names), 60)

    def test_no_path_from_anyones_own_computer(self):
        for path in committed_files():
            if path.endswith(BINARY):
                continue
            found = HOME_PATHS.search(text_of(path))
            self.assertIsNone(found, f"{os.path.relpath(path, ROOT)}: {found and found.group(0)}")

    def test_no_personal_mail_address(self):
        for path in committed_files():
            if path.endswith(BINARY):
                continue
            text = text_of(path)
            found = PERSONAL_MAIL.search(text)
            self.assertIsNone(found, f"{os.path.relpath(path, ROOT)}: {found and found.group(0)}")
            # Code, workflow and README carry no mail address at all. (Samples may hold a box office's.)
            # Names ending .example or .invalid are reserved for made-up addresses in tests.
            if os.sep + "samples" + os.sep not in path:
                found = [m for m in ANY_MAIL.findall(text) if not m.endswith((".example", ".invalid"))]
                self.assertEqual(found, [], os.path.relpath(path, ROOT))

    def test_nothing_shaped_like_a_key_or_a_signed_address(self):
        for path in committed_files():
            if path.endswith(BINARY):
                continue
            found = KEY_SHAPES.search(text_of(path))
            self.assertIsNone(found, f"{os.path.relpath(path, ROOT)}: {found and found.group(0)[:12]}...")

    def test_spreadsheet_sample_has_no_author_details(self):
        with zipfile.ZipFile(os.path.join(HERE, "samples", "nh_planned.xlsx")) as z:
            names = z.namelist()
            self.assertFalse([n for n in names if n.startswith("docProps/") or "person" in n.lower() or "comments" in n.lower()])
            inside = b"".join(z.read(n) for n in names).decode("utf-8", "replace")
            self.assertEqual(z.comment, b"")
        for word in ("lastModifiedBy", "dc:creator", "<author>", "userName="):
            self.assertNotIn(word, inside)
        mails = {m.lower() for m in ANY_MAIL.findall(inside)}
        self.assertLessEqual(mails, {"info@" + "nationalhighways.co.uk"})   # the publisher's own feedback address

    def test_no_sample_is_too_big(self):
        folder = os.path.join(HERE, "samples")
        for name in sorted(os.listdir(folder)):
            self.assertLess(os.path.getsize(os.path.join(folder, name)), 150_000, name)

    def test_the_whole_addition_stays_small(self):
        total = sum(os.path.getsize(p) for p in committed_files())
        self.assertLess(total, 4_000_000)

    def test_gitignore_keeps_python_leftovers_out(self):
        lines = text_of(os.path.join(ROOT, ".gitignore")).split()
        self.assertIn("__pycache__/", lines)
        self.assertIn("*.pyc", lines)
        # Saved raw replies (--cache-dir) could hold a key a server repeated back; a Mac's folder files list names.
        for line in ("*.pickle", "/raw/", ".DS_Store"):
            self.assertIn(line, lines)

    def test_no_stray_copies(self):
        odd = [os.path.relpath(p, ROOT) for p in committed_files()
               if re.search(r"\.(?:orig|bak|rej|swp|pickle|log|tmp)$|before_review|\.DS_Store|~$|(?:^|/)\.env", p)]
        self.assertEqual(odd, [])


class TheRequestsSayWhoTheyAre(unittest.TestCase):
    def test_user_agent_is_plain_and_holds_nothing_personal(self):
        self.assertRegex(base.AGENT, r"^[\x20-\x7e]{10,200}$")
        self.assertNotIn("@", base.AGENT)
        self.assertNotRegex(base.AGENT, r"(?i)mozilla|chrome|safari|firefox|curl|python-urllib")   # does not pose as a browser
        self.assertIsNone(HOME_PATHS.search(base.AGENT))


class WorkflowAndSaveScript(unittest.TestCase):
    def setUp(self):
        self.yml = text_of(os.path.join(ROOT, ".github", "workflows", "update.yml"))
        self.sh = text_of(os.path.join(HERE, "save.sh"))

    def test_keys_come_only_from_github_secrets_into_the_one_step(self):
        used = re.findall(r"secrets\.([A-Za-z0-9_]+)", self.yml)
        self.assertTrue(used)
        for name in used:
            # Each secret appears once, as "NAME: ${{ secrets.NAME }}" in the step's env block.
            self.assertEqual(len(re.findall(r"(?m)^\s+%s: \$\{\{ secrets\.%s \}\}\s*$" % (name, name), self.yml)), 1, name)
        self.assertEqual(self.yml.count("secrets."), len(used))
        # Every key sits in the env block of the one step that runs the updater: after "Update and save"
        # and before that step's own script. No other job or step is given one.
        before, rest = self.yml.split("      - name: Update and save\n")
        env_block, after = rest.split("        run: |\n", 1)
        self.assertNotIn("secrets.", before)
        self.assertIn("secrets.", env_block)
        for word in ("secrets.", "vars."):
            self.assertNotIn(word, after)
        self.assertIn('bash auto/save.sh "$GROUP"', after)
        self.assertIn("run: python3 -m auto.health auto/state.json", after)
        # The step holding the keys is never handed GitHub's own token; the two small jobs that are hold no keys.
        self.assertNotIn("github.token", env_block)
        self.assertEqual(self.yml.count("GH_TOKEN: ${{ github.token }}"), 3)
        self.assertEqual(self.yml.count("github.token"), 3)

    def test_every_key_a_source_reads_is_handed_over_and_no_other(self):
        from .sources import SOURCES
        from .src_bods_trams import KEY_NAME as BODS_KEY
        from .src_football import KEY_NAME as FOOTBALL_KEY
        wanted = {k for s in SOURCES for k in s.needs} | {BODS_KEY, FOOTBALL_KEY}
        self.assertEqual(set(re.findall(r"secrets\.([A-Za-z0-9_]+)", self.yml)), wanted)

    def test_outsiders_cannot_start_it_and_it_can_only_write_files(self):
        triggers = self.yml.split("\njobs:\n")[0]
        self.assertNotRegex(triggers, r"pull_request|issue_comment|workflow_run|workflow_call|repository_dispatch")
        # A save of data.json on main (which only someone with write access can make) may start it; no other push can.
        self.assertRegex(triggers, r"(?m)^  push:\n    branches: \[main\]\n    paths: \[data\.json\]")
        # Nothing is allowed by default; the only job that may write files is the update itself.
        self.assertRegex(self.yml, r"(?m)^permissions: \{\}\n\n")
        self.assertEqual(re.findall(r"(?m)^      (\w+): (read|write)$", self.yml),
                         [("actions", "read"), ("contents", "write"), ("actions", "write"), ("issues", "write")])

    def test_save_script_prints_no_commands_and_adds_only_the_two_files(self):
        self.assertNotRegex(self.sh, r"(?m)set -[a-z]*x|xtrace|^\s*(?:env|printenv|export -p|declare -p)\b")
        self.assertEqual(re.findall(r"(?m)^\s*git add .*$", self.sh), ["  git add data.json auto/state.json"])
        self.assertNotRegex(self.sh, r"--force|push -f|\+HEAD|add -A|add \.")
        # Saved replies (which could hold a key the server repeated back) go to a throwaway folder outside the repo.
        self.assertIn('TMP="$(mktemp -d)"', self.sh)
        self.assertIn('--cache-dir "$TMP/raw"', self.sh)


if __name__ == "__main__":
    unittest.main()
