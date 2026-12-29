"""Checks on the wording of the two GitHub workflow files and of auto/save.sh.

GitHub hands a timed run the exact text of the timer that fired it
(github.event.schedule). update.yml compares that text to decide whether to run
the live, slow or daily group, so a single changed space in one place and not the
other would quietly turn the daily run into a live-only run. These tests read the
files as plain text (no YAML library) and pin that, plus the safety settings.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLOWS = os.path.join(ROOT, ".github", "workflows")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def code(text):
    """The text without comment-only lines."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def minutes(field):
    """The minutes of the hour a cron minute field fires on."""
    out = set()
    for part in field.split(","):
        span, _, step = part.partition("/")
        if span == "*":
            lo, hi = 0, 59
        elif "-" in span:
            lo, hi = map(int, span.split("-"))
        else:
            lo = int(span)
            hi = 59 if step else lo
        out.update(range(lo, hi + 1, int(step or 1)))
    return out


@unittest.skipUnless(os.path.isdir(FLOWS), "workflow files are not in this copy")
class UpdateWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = code(read(FLOWS, "update.yml"))
        self.crons = re.findall(r"""^\s*- cron:\s*(["'])(.+?)\1""", self.text, re.M)
        self.crons = [c for _, c in self.crons]
        self.compared = dict(re.findall(r"github\.event\.schedule == '([^']*)' && '(\w+)'", self.text))

    def test_three_timers_each_with_five_fields(self):
        self.assertEqual(len(self.crons), 3)
        for c in self.crons:
            self.assertEqual(len(c.split(" ")), 5, c)       # single spaces, nothing leading or trailing
            self.assertEqual(c, c.strip())

    def test_group_choice_uses_the_exact_timer_text(self):
        # The daily and slow timers are named in the expression; whatever is left over is the live timer.
        self.assertEqual(sorted(self.compared.values()), ["daily", "slow"])
        for text in self.compared:
            self.assertIn(text, self.crons, "the expression names a timer that is not in the schedule list")
        left = [c for c in self.crons if c not in self.compared]
        self.assertEqual(len(left), 1)
        self.assertIn("|| 'live'", self.text)

    def test_timers_mean_what_the_readme_says(self):
        by_group = {g: c for c, g in self.compared.items()}
        live = next(c for c in self.crons if c not in self.compared)
        self.assertEqual(len(minutes(live.split(" ")[0])), 4)                 # every 15 minutes
        self.assertEqual(live.split(" ")[1:], ["*", "*", "*", "*"])
        self.assertEqual(len(by_group["slow"].split(" ")[1].split(",")), 6)   # six times a day
        self.assertEqual(len(minutes(by_group["slow"].split(" ")[0])), 1)
        self.assertRegex(by_group["daily"], r"^\d+ \d+ \* \* \*$")           # once a day

    def test_no_two_timers_fire_in_the_same_minute_and_none_on_the_hour(self):
        seen = set()
        for c in self.crons:
            m = minutes(c.split(" ")[0])
            self.assertFalse(m & seen, f"{c} shares a minute with another timer")
            self.assertNotIn(0, m)      # GitHub is busiest, and latest, at the top of the hour
            seen |= m

    def test_only_timers_and_the_manual_button_start_it(self):
        head = self.text.split("\npermissions:")[0]
        self.assertIn("schedule:", head)
        self.assertIn("workflow_dispatch:", head)
        for trigger in ("pull_request", "push:", "issue", "workflow_run", "repository_dispatch"):
            self.assertNotIn(trigger, self.text)

    def test_manual_group_is_a_fixed_list_and_never_pasted_into_a_command(self):
        self.assertIn("type: choice", self.text)
        self.assertIn("options: [all, live, slow, daily]", self.text)
        for line in self.text.splitlines():
            if line.lstrip().startswith("run:"):
                self.assertNotIn("${{", line)
        self.assertIn('run: bash auto/save.sh "$GROUP"', self.text)

    def test_may_write_file_contents_and_nothing_else(self):
        block = re.search(r"^permissions:\n((?:[ ]+.*\n)+)", self.text, re.M).group(1)
        self.assertEqual(block.split(), ["contents:", "write"])

    def test_one_run_at_a_time_and_a_running_save_is_never_cut_short(self):
        block = re.search(r"^concurrency:\n((?:[ ]+.*\n)+)", self.text, re.M).group(1)
        self.assertIn("group: data-json", block)
        self.assertIn("cancel-in-progress: false", block)
        self.assertNotIn("${{", block)       # one fixed group for every timer

    def test_waiting_runs_queue_up_instead_of_replacing_each_other(self):
        # Without this a late 15-minute run would cancel the once-a-day run waiting in front of it.
        block = re.search(r"^concurrency:\n((?:[ ]+.*\n)+)", self.text, re.M).group(1)
        self.assertEqual([line.strip() for line in block.splitlines()],
                         ["group: data-json", "cancel-in-progress: false", "queue: max"])

    def test_look_only_is_a_tick_box_that_is_off_unless_a_person_ticks_it(self):
        inputs = self.text.split("workflow_dispatch:")[1].split("\npermissions:")[0]
        box = inputs.split("look_only:")[1]
        self.assertIn("type: boolean", box)
        self.assertIn("default: false", box)
        # A timed run never looks only: the tick box counts for a manual run and for nothing else.
        self.assertIn("LOOK_ONLY: ${{ github.event_name == 'workflow_dispatch' && inputs.look_only || false }}", self.text)
        self.assertEqual(self.text.count("look_only"), 2)

    def test_the_health_check_runs_after_the_save_on_the_daily_timer_only(self):
        save, health = self.text.split("- name: Say so if a feed has been failing for over a day")
        self.assertIn('run: bash auto/save.sh "$GROUP"', save)            # it comes after the save
        daily = next(c for c, g in self.compared.items() if g == "daily")
        self.assertIn("if: ${{ github.event.schedule == '%s' }}" % daily, health)   # the exact text of the daily timer
        self.assertIn("run: python3 -m auto.health auto/state.json", health)
        self.assertNotIn("continue-on-error", self.text)                  # a red run is how the owner gets the email
        self.assertNotIn("always()", health)                              # and it is skipped if the save itself failed

    def test_every_step_that_runs_code_names_bash(self):
        # A step with no shell named runs without pipefail; naming bash gives "bash -eo pipefail".
        steps = self.text.split("- name: ")[1:]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("run:", step)
            self.assertIn("shell: bash", step)

    def test_keys_reach_only_the_update_step(self):
        before_step, step = self.text.split("- name: Update and save")
        self.assertNotIn("secrets.", before_step)
        self.assertNotIn("secrets.", step.split("run:", 1)[1])            # nor the health check that follows it
        self.assertTrue(set(re.findall(r"(\w+): \$\{\{ secrets\.(\w+) \}\}", step)))
        for name, secret in re.findall(r"(\w+): \$\{\{ secrets\.(\w+) \}\}", step):
            self.assertEqual(name, secret)

    def test_always_works_on_main(self):
        self.assertRegex(self.text, r"uses: actions/checkout@\S+\n\s+with:\n\s+ref: main\n")
        self.assertIn("timeout-minutes:", self.text)

    def test_checkout_is_a_version_that_runs_on_todays_runners(self):
        # v4 and earlier are Node 20 actions; GitHub's runners no longer have Node 20.
        self.assertEqual(re.findall(r"uses: (\S+)", self.text), ["actions/checkout@v7"])


@unittest.skipUnless(os.path.isdir(FLOWS), "workflow files are not in this copy")
class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = code(read(FLOWS, "test.yml"))

    def test_cannot_write_and_is_given_no_keys(self):
        block = re.search(r"^permissions:\n((?:[ ]+.*\n)+)", self.text, re.M).group(1)
        self.assertEqual(block.split(), ["contents:", "read"])
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("vars.", self.text)
        self.assertNotIn("git push", self.text)
        self.assertNotIn("save.sh", self.text)

    def test_runs_for_branches_of_this_repo_only_never_for_outside_pull_requests(self):
        self.assertIn("branches-ignore: [main]", self.text)
        self.assertNotIn("pull_request", self.text)

    def test_real_run_works_on_copies_outside_the_checkout(self):
        runs = re.findall(r"python3 -m auto\.run (.*)", self.text)
        self.assertEqual(len(runs), 2)                                    # the run, and a second one that must find nothing new
        for run in runs:
            self.assertIn("--data /tmp/data.json", run)
            self.assertIn("--state /tmp/state.json", run)
            self.assertNotIn("--samples", run)

    def test_the_real_run_can_fail(self):
        # A pipe into tee hides the updater's exit code unless pipefail is on.
        step = self.text.split("- name: Real run on a copy of the live data")[1]
        self.assertIn("shell: bash", step)
        self.assertIn("set -o pipefail", step)
        self.assertNotIn("|| true", self.text)
        self.assertNotIn("continue-on-error", self.text)
        # Red if a feed could not be read from GitHub's servers. "!" only counts as the last line of the script.
        self.assertEqual(self.text.rstrip().splitlines()[-1].strip(), '! grep -q "FAILED" /tmp/run.log')

    def test_checkout_is_a_version_that_runs_on_todays_runners(self):
        self.assertEqual(re.findall(r"uses: (\S+)", self.text), ["actions/checkout@v7"])

    def test_every_step_that_runs_code_names_bash(self):
        steps = self.text.split("- name: ")[1:]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("shell: bash", step)


class SaveScriptWording(unittest.TestCase):
    def setUp(self):
        self.text = code(read(ROOT, "auto", "save.sh"))

    def test_never_forces_a_push(self):
        pushes = [line.strip() for line in self.text.splitlines() if "git push" in line]
        self.assertEqual(pushes, ["if git push --quiet origin HEAD:main; then"])
        git_lines = "\n".join(line + " " for line in self.text.splitlines() if "git " in line)
        for word in ("--force", "--mirror", " -f ", ":+", " +HEAD", "+refs", "filter-branch", "rebase"):
            self.assertNotIn(word, git_lines)

    def test_stops_on_any_error_and_never_echoes_its_commands(self):
        self.assertIn("set -euo pipefail", self.text)
        self.assertNotIn("set -x", self.text)
        self.assertNotIn("xtrace", self.text)
        self.assertNotIn("printenv", self.text)
        self.assertNotRegex(self.text, r"\benv\b")

    def test_commits_only_the_two_data_files(self):
        adds = [line.strip() for line in self.text.splitlines() if "git add" in line]
        self.assertEqual(adds, ["git add data.json auto/state.json"])
        self.assertNotIn("commit -a", self.text)
        self.assertNotIn("git add -A", self.text)
        self.assertNotIn("git add .", self.text)

    def test_scratch_files_live_outside_the_repo(self):
        self.assertIn('TMP="$(mktemp -d)"', self.text)
        self.assertIn('--cache-dir "$TMP/raw"', self.text)
        self.assertIn('--message-file "$TMP/msg"', self.text)

    def test_look_only_shows_what_would_change_and_stops_before_any_git_command(self):
        lines = [line.strip() for line in self.text.splitlines()]
        start = lines.index('if [ "${LOOK_ONLY:-false}" = "true" ]; then')
        block = lines[start + 1:lines.index("fi", start)]
        self.assertEqual(block[-2:], ['python3 -m auto.run --group "$GROUP" --dry-run', "exit 0"])
        self.assertFalse([line for line in lines[:start] + block if line.startswith("git ")])
        # Only the exact word "true" switches saving off: an empty or odd value saves as usual.
        self.assertEqual(self.text.count("LOOK_ONLY"), 1)

    def test_a_refused_save_says_what_happened_without_guessing_too_much(self):
        self.assertIn("The save was not accepted (most likely someone else saved first). Starting again from the newest version.",
                      self.text)
        self.assertIn('echo "Could not save after 5 tries."', self.text)

    def test_commits_as_the_github_bot_not_as_a_person(self):
        self.assertIn('git config user.name "github-actions[bot]"', self.text)
        self.assertIn('git config user.email "41898282+github-actions[bot]@users.noreply.github.com"', self.text)


if __name__ == "__main__":
    unittest.main()
