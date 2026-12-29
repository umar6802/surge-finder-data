"""Runs the real auto/save.sh against a throwaway git "origin" on this machine.

No network and no feeds: `python3` is replaced by a small stand-in that plays the
part of `python3 -m auto.run` (change the files, change nothing, or fail), and can
push a competing hand-made commit at the worst moment, between the script's fetch
and its push. `sleep` is replaced too, so the retries do not slow the tests down.

What is pinned here:
- only data.json and auto/state.json are ever committed, as github-actions[bot];
- a save that loses the race starts again from the other person's version, so their
  commit is kept and ours lands on top (never a forced push);
- after five lost races it gives up with exit code 1 and has overwritten nothing;
- if the updater fails, or changes nothing, nothing is committed;
- with LOOK_ONLY=true (the "Look only" tick box) the updater is asked for a dry run and git is never used.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SAVE_SH = os.path.join(HERE, "save.sh")

STAND_IN = r'''
import json, os, subprocess, sys

sim = os.environ["SYS_SIM"]
args = sys.argv[1:]
if args[:1] == ["-c"]:                      # the script's own "is it still valid JSON" check
    exec(compile(args[1], "<check>", "exec"))
    sys.exit(0)
assert args[:2] == ["-m", "auto.run"], args
with open(os.path.join(sim, "groups"), "a") as f:
    f.write(args[args.index("--group") + 1] + "\n")
if "--dry-run" in args:                     # the "Look only" tick box
    open(os.path.join(sim, "dry"), "a").write(" ".join(args) + "\n")
    if os.path.exists(os.path.join(sim, "mode")) and open(os.path.join(sim, "mode")).read().strip() == "fail":
        print("STOP, nothing written: simulated")
        sys.exit(1)
    print("Would write. Auto update: Test feed: 1 added, 0 removed")
    sys.exit(0)
assert "--group" in args and "--cache-dir" in args and "--message-file" in args, args
count_path = os.path.join(sim, "count")
n = int(open(count_path).read()) + 1 if os.path.exists(count_path) else 1
open(count_path, "w").write(str(n))


def read(name, default=""):
    p = os.path.join(sim, name)
    return open(p).read().strip() if os.path.exists(p) else default


if str(n) in read("race_on_runs").split():   # somebody else saves while we are working
    other = os.path.join(sim, "other")
    def git(*a):
        subprocess.run(["git", "-C", other] + list(a), check=True, stdout=subprocess.DEVNULL)
    git("fetch", "-q", "origin", "main")
    git("checkout", "-q", "-B", "main", "FETCH_HEAD")
    p = os.path.join(other, "data.json")
    d = json.load(open(p))
    d["HAND"] = d.get("HAND", []) + ["hand-made row %d" % n]
    open(p, "w").write(json.dumps(d))
    git("commit", "-q", "-am", "Daily check: hand-made change %d" % n)
    git("push", "-q", "origin", "main")

mode = read("mode", "change")
if mode == "fail":
    print("STOP, nothing written: simulated")
    sys.exit(1)
if mode == "nochange":
    print("No change.")
    sys.exit(0)
msg = "Auto update: status only"
if mode == "change":
    d = json.load(open("data.json"))
    if d.get("AUTO") != ["automatic row"]:
        d["AUTO"] = ["automatic row"]
        open("data.json", "w").write(json.dumps(d))
        msg = "Auto update: Test feed: 1 added, 0 removed"
s = json.load(open("auto/state.json"))
if s["sources"].get("test_feed") != {"health": "ok"}:
    s["sources"]["test_feed"] = {"health": "ok"}
    open("auto/state.json", "w").write(json.dumps(s))
open("stray.txt", "w").write("must never be committed\n")          # things a run might leave lying about
open(os.path.join("auto", "stray.tmp"), "w").write("nor this\n")
open(args[args.index("--message-file") + 1], "w").write(msg + "\n")
'''


@unittest.skipUnless(shutil.which("git") and shutil.which("bash"), "needs git and bash")
class SaveScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="save-sh-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        t = self.tmp
        bin_dir = os.path.join(t, "bin")
        os.mkdir(bin_dir)
        with open(os.path.join(t, "stand_in.py"), "w") as f:
            f.write(STAND_IN)
        self._script(os.path.join(bin_dir, "python3"), '#!/bin/sh\nexec "$SYS_REAL_PY" "$SYS_SIM/stand_in.py" "$@"\n')
        self._script(os.path.join(bin_dir, "sleep"), "#!/bin/sh\nexit 0\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update({
            "PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""), "HOME": t, "SYS_SIM": t,
            "SYS_REAL_PY": sys.executable, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
        })
        self.origin = os.path.join(t, "origin.git")
        url = "file://" + self.origin
        self.git(t, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(self.origin, "config", "core.logAllRefUpdates", "always")   # so every change of main can be inspected

        seed = os.path.join(t, "seed")
        self.git(t, "init", "-q", "-b", "main", seed)
        os.mkdir(os.path.join(seed, "auto"))
        shutil.copy(SAVE_SH, os.path.join(seed, "auto", "save.sh"))
        with open(os.path.join(seed, "data.json"), "w") as f:
            json.dump({"FOUND": ["a hand-made row"]}, f)
        with open(os.path.join(seed, "auto", "state.json"), "w") as f:
            json.dump({"version": 1, "sources": {}}, f)
        with open(os.path.join(seed, "README.md"), "w") as f:
            f.write("seed\n")
        self.git(seed, "add", "-A")
        self.git(seed, "-c", "user.name=Owner", "-c", "user.email=owner@example.invalid", "commit", "-q", "-m", "seed")
        self.git(seed, "push", "-q", url, "main")

        self.other = os.path.join(t, "other")            # stands for the daily check, or the owner
        self.git(t, "clone", "-q", url, self.other)
        self.git(self.other, "config", "user.name", "Daily Check")
        self.git(self.other, "config", "user.email", "daily@example.invalid")

        self.runner = os.path.join(t, "runner")          # a checkout the way actions/checkout leaves it: one commit deep
        self.git(t, "init", "-q", "-b", "main", self.runner)
        self.git(self.runner, "remote", "add", "origin", url)
        self.git(self.runner, "fetch", "-q", "--no-tags", "--depth=1", "origin", "+refs/heads/main*:refs/remotes/origin/main*")
        self.git(self.runner, "checkout", "-q", "--force", "-B", "main", "refs/remotes/origin/main")

    @staticmethod
    def _script(path, text):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def git(self, cwd, *args):
        r = subprocess.run(["git"] + list(args), cwd=cwd, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"git {' '.join(args)}: {r.stderr}")
        return r.stdout.strip()

    def setting(self, name, value):
        with open(os.path.join(self.tmp, name), "w") as f:
            f.write(value)

    def save(self, group="live"):
        return subprocess.run(["bash", "auto/save.sh", group], cwd=self.runner, env=self.env, capture_output=True, text=True)

    def note(self, name):
        """What the stand-in wrote down in the scratch folder ('' if nothing)."""
        p = os.path.join(self.tmp, name)
        if not os.path.exists(p):
            return ""
        with open(p) as f:
            return f.read()

    def python_runs(self):
        return int(self.note("count") or 0)

    def log(self):
        """Commits on the origin's main, oldest first, as (author, subject)."""
        out = self.git(self.origin, "log", "--reverse", "--format=%an <%ae>|%s", "main")
        return [tuple(line.split("|", 1)) for line in out.splitlines()]

    def live(self, path="data.json"):
        return json.loads(self.git(self.origin, "show", "main:" + path))

    def assert_only_fast_forwards(self):
        """Every time main moved on the origin, the old commit was kept underneath the new one."""
        shas = self.git(self.origin, "reflog", "show", "--format=%H", "main").splitlines()[::-1]
        for old, new in zip(shas, shas[1:]):
            r = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=self.origin, env=self.env)
            self.assertEqual(r.returncode, 0, f"main was moved from {old[:7]} to {new[:7]} without keeping it")

    # ---- the tests ----

    def test_a_change_is_saved_as_the_bot_and_only_the_two_data_files(self):
        r = self.save("slow")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Saved.", r.stdout)
        self.assertEqual(self.note("groups").split(), ["slow"])
        self.assertEqual(self.log(), [
            ("Owner <owner@example.invalid>", "seed"),
            ("github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>",
             "Auto update: Test feed: 1 added, 0 removed"),
        ])
        changed = self.git(self.origin, "show", "--name-only", "--format=", "main").split()
        self.assertEqual(sorted(changed), ["auto/state.json", "data.json"])
        files = self.git(self.origin, "ls-tree", "-r", "--name-only", "main").split()
        self.assertEqual(sorted(files), ["README.md", "auto/save.sh", "auto/state.json", "data.json"])
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row"], "AUTO": ["automatic row"]})
        self.assert_only_fast_forwards()

    def test_nothing_changed_means_no_commit(self):
        self.setting("mode", "nochange")
        before = self.git(self.origin, "rev-parse", "main")
        r = self.save()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Nothing to save.", r.stdout)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)

    def test_a_second_run_with_the_same_feeds_saves_nothing_more(self):
        self.assertEqual(self.save().returncode, 0)
        after_first = self.git(self.origin, "rev-parse", "main")
        r = self.save()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Nothing to save.", r.stdout)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), after_first)

    def test_updater_failure_stops_at_once_and_saves_nothing(self):
        self.setting("mode", "fail")
        before = self.git(self.origin, "rev-parse", "main")
        r = self.save()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("STOP, nothing written", r.stdout)
        self.assertNotIn("Saved.", r.stdout)
        self.assertEqual(self.python_runs(), 1)                      # no pointless retries
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)

    def test_only_the_status_file_changed_is_still_saved(self):
        self.setting("mode", "stateonly")
        r = self.save()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.git(self.origin, "show", "--name-only", "--format=", "main").split(), ["auto/state.json"])
        self.assertEqual(self.log()[-1][1], "Auto update: status only")
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row"]})

    def test_someone_saving_between_fetch_and_push_is_kept_and_the_update_lands_on_top(self):
        self.setting("race_on_runs", "1")
        r = self.save()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The save was not accepted", r.stdout)
        self.assertIn("Starting again from the newest version.", r.stdout)
        self.assertEqual(self.python_runs(), 2)
        self.assertEqual([s for _, s in self.log()],
                         ["seed", "Daily check: hand-made change 1", "Auto update: Test feed: 1 added, 0 removed"])
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row"], "HAND": ["hand-made row 1"], "AUTO": ["automatic row"]})
        self.assertEqual(self.live("auto/state.json")["sources"], {"test_feed": {"health": "ok"}})
        self.assert_only_fast_forwards()

    def test_five_lost_races_give_up_with_an_error_and_overwrite_nothing(self):
        self.setting("race_on_runs", "1 2 3 4 5")
        r = self.save()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Could not save after 5 tries.", r.stdout)
        self.assertEqual(self.python_runs(), 5)
        self.assertEqual([s for _, s in self.log()], ["seed"] + [f"Daily check: hand-made change {n}" for n in range(1, 6)])
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row"], "HAND": [f"hand-made row {n}" for n in range(1, 6)]})
        self.assert_only_fast_forwards()

    def look(self, value, group="all"):
        env = dict(self.env, LOOK_ONLY=value)
        return subprocess.run(["bash", "auto/save.sh", group], cwd=self.runner, env=env, capture_output=True, text=True)

    def test_look_only_asks_for_a_dry_run_and_saves_nothing(self):
        before = self.git(self.origin, "rev-parse", "main")
        head = self.git(self.runner, "rev-parse", "HEAD")
        r = self.look("true", "daily")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Look only", r.stdout)
        self.assertIn("Would write.", r.stdout)
        self.assertNotIn("Saved.", r.stdout)
        self.assertEqual(self.note("dry").split(), ["-m", "auto.run", "--group", "daily", "--dry-run"])
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)
        self.assertEqual(self.git(self.runner, "rev-parse", "HEAD"), head)             # no commit in the checkout either
        self.assertEqual(self.git(self.runner, "status", "--porcelain"), "")
        cfg = subprocess.run(["git", "config", "--local", "--get", "user.name"], cwd=self.runner, env=self.env, capture_output=True, text=True)
        self.assertEqual(cfg.stdout.strip(), "")                                      # it did not even set a committer
        self.assert_only_fast_forwards()

    def test_look_only_still_goes_red_if_the_file_would_be_refused(self):
        self.setting("mode", "fail")
        r = self.look("true")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("STOP, nothing written", r.stdout)

    def test_anything_but_the_word_true_saves_as_usual(self):
        for value in ("false", "", "True", "1"):
            r = self.look(value, "live")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.note("dry"), "", repr(value))
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row"], "AUTO": ["automatic row"]})

    def test_a_checkout_that_is_already_out_of_date_starts_from_the_newest_main(self):
        with open(os.path.join(self.other, "data.json"), "w") as f:
            json.dump({"FOUND": ["a hand-made row", "added after the job checked out"]}, f)
        self.git(self.other, "commit", "-q", "-am", "Daily check: saved after the job started")
        self.git(self.other, "push", "-q", "origin", "main")
        r = self.save()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.python_runs(), 1)                      # no lost race: it fetched before working
        self.assertEqual(self.live(), {"FOUND": ["a hand-made row", "added after the job checked out"], "AUTO": ["automatic row"]})
        self.assert_only_fast_forwards()


if __name__ == "__main__":
    unittest.main()
