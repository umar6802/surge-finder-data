"""Checks on the wording of the two GitHub workflow files and of auto/save.sh.

update.yml keeps time by itself: each run waits about 15 minutes and then starts the
next one, because GitHub's own timers cannot be relied on. A slip in that hand-over
would either stop the updates or set runs off far too often. These tests read the
files as plain text (no YAML library) and pin the hand-over, plus the safety settings.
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
    """update.yml keeps time by itself: each run starts the next one about 15 minutes later."""

    def setUp(self):
        self.text = code(read(FLOWS, "update.yml"))
        self.head, rest = self.text.split("\njobs:\n")
        self.guard, rest = rest.split("\n  update:\n")
        self.update, self.next = rest.split("\n  next:\n")
        self.crons = [c for _, c in re.findall(r"""^\s*- cron:\s*(["'])(.+?)\1""", self.text, re.M)]

    # --- what starts it ---

    def test_one_safety_net_timer_never_on_the_hour(self):
        self.assertEqual(len(self.crons), 1)
        c = self.crons[0]
        self.assertEqual(len(c.split(" ")), 5, c)
        self.assertEqual(c.split(" ")[1:], ["*", "*", "*", "*"])           # every hour
        m = minutes(c.split(" ")[0])
        self.assertEqual(len(m), 1)
        self.assertNotIn(0, m)      # GitHub is busiest, and latest, at the top of the hour

    def test_started_by_the_timer_a_save_of_the_data_file_or_the_button_and_nothing_else(self):
        self.assertIn("schedule:", self.head)
        self.assertIn("workflow_dispatch:", self.head)
        self.assertRegex(self.head, r"push:\n\s+branches: \[main\]\n\s+paths: \[data\.json\]")
        for trigger in ("pull_request", "issue", "workflow_run", "workflow_call", "repository_dispatch", "branches-ignore",
                        "tags", "release", "fork", "watch"):
            self.assertNotIn(trigger, self.head)

    def test_manual_choices_are_a_fixed_list_and_nothing_typed_reaches_a_command(self):
        self.assertIn("type: choice", self.head)
        self.assertIn("options: [all, live, slow, daily, auto]", self.head)
        # No "${{ ... }}" inside any script: values arrive as named settings (env) only.
        scripts = re.findall(r"run: \|\n((?:[ ]{10,}.*\n?)+)", self.text) + re.findall(r"run: (?!\|)(.*)", self.text)
        self.assertEqual(len(scripts), 5)
        for script in scripts:
            self.assertNotIn("${{", script)
        # An unknown group is never passed on, and the typed time only ever goes to auto.due, in quotes.
        self.assertIn("all|live|slow|daily) ;;", self.update)
        self.assertIn("*) GROUP=live ;;", self.update)
        self.assertIn('auto) GROUP="$(python3 -m auto.due "$SINCE" "$NOW")" ;;', self.update)
        self.assertIn('KEEP="$(python3 -m auto.due --again "$SINCE" "$NOW" || true)"', self.update)
        self.assertEqual(self.text.count("$SINCE"), 2)
        self.assertIn('bash auto/save.sh "$GROUP"', self.update)

    def test_a_run_not_started_by_the_button_checks_everything_and_takes_no_typed_values(self):
        self.assertIn("GROUP: ${{ github.event_name == 'workflow_dispatch' && inputs.group || 'all' }}", self.update)
        self.assertIn("SINCE: ${{ github.event_name == 'workflow_dispatch' && inputs.since || '' }}", self.update)

    def test_look_only_is_a_tick_box_that_is_off_unless_a_person_ticks_it(self):
        box = self.head.split("look_only:")[1].split("since:")[0]
        self.assertIn("type: boolean", box)
        self.assertIn("default: false", box)
        # Only a manual run can look only.
        self.assertIn("LOOK_ONLY: ${{ github.event_name == 'workflow_dispatch' && inputs.look_only || false }}", self.update)
        # It is named differently, so the chain never mistakes it for a real run, and it never starts another run.
        self.assertIn("run-name: ${{ github.event_name == 'workflow_dispatch' && (inputs.look_only && 'Look only' || "
                      "((inputs.group == 'live' || inputs.group == 'slow') && 'One-off' || 'Update data')) || 'Update data' }}",
                      self.head)
        self.assertIn("!(github.event_name == 'workflow_dispatch' && (inputs.look_only || inputs.group == 'live' "
                      "|| inputs.group == 'slow'))", self.next)

    def test_a_manual_run_of_the_smaller_checks_is_a_one_off_too(self):
        # Otherwise it would take the chain over, and a bigger check that was about to happen would be skipped.
        # Both places that look for "the chain" go by the name, so a one-off is invisible to them.
        self.assertEqual(self.text.count('.display_title == \\"Update data\\"'), 2)
        self.assertNotIn("One-off", self.guard + self.update + self.next)

    # --- permissions and keys ---

    def test_each_job_is_given_only_what_it_needs(self):
        self.assertIn("\npermissions: {}\n", self.head + "\n")
        grants = {name: re.search(r"permissions:\n((?:[ ]{6}\S.*\n)+)", block).group(1).split()
                  for name, block in (("guard", self.guard), ("update", self.update), ("next", self.next))}
        self.assertEqual(grants, {"guard": ["actions:", "read"], "update": ["contents:", "write"],
                                  "next": ["actions:", "write", "issues:", "write"]})
        self.assertEqual(self.text.count("permissions:"), 4)

    def test_keys_reach_only_the_update_step(self):
        self.assertNotIn("secrets.", self.head + self.guard + self.next)
        before_step, step = self.update.split("- name: Update and save")
        self.assertNotIn("secrets.", before_step)
        self.assertNotIn("secrets.", step.split("run:", 1)[1])            # nor the health check that follows it
        found = re.findall(r"(\w+): \$\{\{ secrets\.(\w+) \}\}", step)
        self.assertTrue(found)
        for name, secret in found:
            self.assertEqual(name, secret)
        # The job that holds the keys never talks to GitHub's API itself.
        self.assertNotIn("github.token", self.update)
        self.assertNotIn("gh ", self.update)

    # --- saving ---

    def test_one_save_at_a_time_and_waiting_runs_queue_up(self):
        block = re.search(r"\n    concurrency:\n((?:[ ]{6}.*\n)+)", self.update).group(1)
        # Without "queue: max" a late run would cancel another one waiting in front of it.
        self.assertEqual([line.strip() for line in block.splitlines()],
                         ["group: data-json", "cancel-in-progress: false", "queue: max"])
        self.assertEqual(self.text.count("concurrency:"), 1)      # the wait before the next run holds nothing up

    def test_always_works_on_main(self):
        self.assertRegex(self.update, r"uses: actions/checkout@\S+\n\s+with:\n\s+ref: main\n")
        self.assertEqual(self.text.count("timeout-minutes:"), 3)

    def test_checkout_is_a_version_that_runs_on_todays_runners(self):
        # v4 and earlier are Node 20 actions; GitHub's runners no longer have Node 20.
        self.assertEqual(re.findall(r"uses: (\S+)", self.text), ["actions/checkout@v7"])

    def test_every_step_that_runs_code_names_bash(self):
        # A step with no shell named runs without pipefail; naming bash gives "bash -eo pipefail".
        steps = [s for s in self.text.split("- name: ")[1:]]
        self.assertEqual(len(steps), 5)
        for step in steps:
            self.assertIn("run:", step)
            self.assertIn("shell: bash", step)

    def test_the_health_check_runs_after_the_save_and_only_with_the_daily_checks(self):
        save, health = self.update.split("- name: Say so if a feed has been failing for over a day")
        self.assertIn('bash auto/save.sh "$GROUP"', save)                 # it comes after the save
        self.assertIn("if: ${{ steps.save.outputs.group == 'daily' }}", health)
        self.assertIn("run: python3 -m auto.health auto/state.json", health)
        self.assertNotIn("continue-on-error", self.text)                  # a red run is how the owner gets the email
        self.assertNotIn("always()", self.text)

    # --- the chain of runs ---

    def test_the_time_handed_on_is_the_one_the_due_check_used(self):
        lines = [line.strip() for line in self.update.splitlines()]
        took, used, saved, failed, stop, told = (lines.index(x) for x in (
            'NOW="$(date -u +%Y-%m-%dT%H:%MZ)"', 'auto) GROUP="$(python3 -m auto.due "$SINCE" "$NOW")" ;;',
            'if ! bash auto/save.sh "$GROUP"; then', 'echo "now=${KEEP:-$NOW}" >> "$GITHUB_OUTPUT"', "exit 1",
            'echo "now=$NOW" >> "$GITHUB_OUTPUT"'))
        self.assertTrue(took < used < saved < failed < stop < told)
        self.assertEqual(lines[stop + 1], "fi")           # a failed save still tells the time, then fails the step
        self.assertEqual(self.update.count("auto/save.sh"), 1)
        self.assertIn("now: ${{ steps.save.outputs.now }}", self.update)
        self.assertIn("NOW: ${{ needs.update.outputs.now || (github.event_name == 'workflow_dispatch' && inputs.since) "
                      "|| needs.guard.outputs.stamp }}", self.next)
        self.assertIn('-f group=auto -f since="$NOW"', self.next)

    def test_only_a_failed_bigger_check_is_tried_again(self):
        block = self.update.split('if ! bash auto/save.sh "$GROUP"; then')[1].split("exit 1")[0]
        self.assertIn('KEEP=""', block)
        self.assertIn('if [ "$GROUP" = slow ] || [ "$GROUP" = daily ]; then', block)

    def test_next_run_is_started_even_after_a_failed_update_but_not_after_a_cancelled_one(self):
        self.assertIn("needs: [guard, update]", self.next)
        self.assertIn("    if: ${{ !cancelled() && needs.guard.outputs.go != 'false' && !(", self.next)
        self.assertIn("if: ${{ !cancelled() && needs.guard.outputs.go != 'false' }}", self.update)

    def test_the_wait_is_done_by_github_with_a_floor_in_case_the_timer_is_missing(self):
        # "deployment: false" stops every run adding a "deployment" to the repository's front page.
        self.assertIn("    environment:\n      name: tick\n      deployment: false\n", self.next)
        self.assertNotIn("environment:", self.guard + self.update)        # nothing holds the update itself back
        self.assertIn("left=$(( STARTED + 840 - $(date -u +%s) ))", self.next)
        self.assertIn('if [ "$left" -gt 900 ]; then left=900; fi', self.next)
        self.assertIn('if [ "$left" -gt 0 ]; then', self.next)
        self.assertIn('sleep "$left"', self.next)
        self.assertEqual(self.text.count("sleep"), 2)                      # this one, and the pause between tries below
        # A start time that is not a plain number is never used in the sum.
        self.assertIn("""case "$STARTED" in ''|*[!0-9]*) STARTED="$(date -u +%s)" ;; esac""", self.next)

    def test_each_run_starts_at_most_one_other_and_a_newer_manual_run_takes_over(self):
        self.assertEqual(self.text.count("gh workflow run"), 1)
        # Always from main: a run started from another branch must not keep the chain on that branch.
        self.assertIn('if gh workflow run update.yml --repo "$GITHUB_REPOSITORY" --ref main -f group=auto -f since="$NOW"; then',
                      self.next)
        self.assertNotIn("GITHUB_REF", self.text)
        check, start = self.next.split("gh workflow run")[0], self.next.split("gh workflow run")[1]
        self.assertIn('select(.status != \\"completed\\" and .event == \\"workflow_dispatch\\" and .display_title == '
                      '\\"Update data\\" and .run_number > $GITHUB_RUN_NUMBER)', check)
        self.assertEqual(self.text.count("actions/workflows/update.yml/runs?per_page=50"), 2)
        self.assertIn('if [ "$newer" -gt 0 ]; then', check)
        self.assertIn("exit 0", check)

    def test_a_bad_moment_at_github_never_stops_the_chain(self):
        loop = self.next.split("for try in 1 2 3 4 5; do")[1].split("\n          done\n")[0]
        # Not being able to ask about newer runs counts as "none": carrying on is the safe side.
        self.assertIn('length")" || newer=0', loop)
        self.assertIn("""case "$newer" in ''|*[!0-9]*) newer=0 ;; esac""", loop)
        # The start itself is tried again after a pause; only five failures in a row fail the step.
        self.assertIn("gh workflow run", loop)
        self.assertIn("sleep 30", loop)
        after = self.next.split("\n          done\n")[1]
        self.assertTrue(after.lstrip().startswith("exit 1"))

    def test_the_owner_hears_about_a_failed_run_through_one_issue(self):
        # Chain runs are started by GitHub's bot, so no failure email is sent. An issue is opened instead.
        step = self.next.split("- name: Open an issue if something failed, so the owner hears about it")[1]
        self.assertIn("if: ${{ !cancelled() && (needs.update.result == 'failure' || steps.start.outcome == 'failure') }}", step)
        self.assertIn("id: start", self.next.split("- name: Open an issue")[0])
        # Never more than one open at a time, however many runs fail.
        check, create = step.split("gh issue create")
        self.assertIn('select(.title == "Update data needs a look")', check)
        self.assertIn('if [ "$open" -gt 0 ]; then echo "An issue is already open."; exit 0; fi', check)
        self.assertIn('--title "Update data needs a look"', create)
        self.assertEqual(self.text.count("gh issue create"), 1)
        # It says nothing but where to look: no data, no key, no feed text.
        self.assertIn('--body "A run of Update data failed: $RUN_URL .', create)
        self.assertIn("RUN_URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}", step)

    def test_a_copy_of_the_repository_never_runs_it(self):
        self.assertIn("IS_COPY: ${{ github.event.repository.fork }}", self.guard)
        tail = self.guard.split('if [ "$IS_COPY" = "true" ]; then')[1]
        self.assertTrue(tail.lstrip().startswith("go=false"))
        self.assertLess(self.guard.index('if [ "$IS_COPY" = "true" ]; then'), self.guard.index('echo "go=$go" >> "$GITHUB_OUTPUT"'))

    def test_safety_net_runs_stand_down_while_the_chain_is_alive(self):
        self.assertIn('if [ "$EVENT" != "workflow_dispatch" ]; then', self.guard)
        self.assertIn('.status != \\"completed\\" and .display_title == \\"Update data\\" and .id != $GITHUB_RUN_ID '
                      'and (.run_number < $GITHUB_RUN_NUMBER or .event == \\"workflow_dispatch\\")', self.guard)
        self.assertEqual((self.guard.count("go=true"), self.guard.count("go=false")), (1, 2))   # stand down; or a copy
        self.assertIn('if [ "$others" -gt 0 ]; then', self.guard)
        self.assertIn("go: ${{ steps.check.outputs.go }}", self.guard)
        # A run started by the button or by the chain never asks: it always goes ahead.
        self.assertEqual(self.guard.count("gh api"), 1)
        self.assertLess(self.guard.index('if [ "$EVENT" != "workflow_dispatch" ]; then'), self.guard.index("gh api"))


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
