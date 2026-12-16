import re
import traceback

from twisted.internet import defer
from twisted.python import log

from buildbot.reporters.generators.build import BuildStatusGenerator
from buildbot.reporters.github import GitHubCommentPush
from buildbot.reporters.mail import MailNotifier
from buildbot.reporters.message import MessageFormatter, MessageFormatterBase
from buildbot.reporters.utils import getDetailsForBuild

from buildbot.process.results import CANCELLED
from buildbot.process.results import EXCEPTION
from buildbot.process.results import FAILURE
from buildbot.process.results import RETRY
from buildbot.process.results import SKIPPED
from buildbot.process.results import SUCCESS
from buildbot.process.results import WARNINGS
from buildbot.process.results import statusToString

from zorg.buildbot.commands.LitTestCommand import LitLogObserver

def get_log_details(build):
    failed_step = None
    text = ""
    try:
        for step in build['steps']:
            results = step['results']
            if results != FAILURE:
                continue

            text += f"Step {step['number']} ({step['name']}) {statusToString(results)}: {step['state_string']}\n"

            if failed_step is None:
                failed_step = f"{step['number']} \"{step['name']}\""

            logs = step['logs']
            if logs:
                log_index = -1
                log_priority = 0
                for i, _log in enumerate(logs):
                    # Use only first logchunk "FAIL: "
                    if log_priority < 4 and _log['name'].startswith("FAIL: "):
                        log_priority = 4
                        log_index = i
                    # Use lower priority for 'preamble'. Note the type is stdio too.
                    elif log_priority < 2 and _log['name'] == "preamble":
                        log_priority = 2
                        log_index = i
                    elif log_priority < 3 and _log['type'] == "s":  # stdio
                        log_priority = 3
                        log_index = i
                    elif log_priority < 1 and _log['name'].startswith("warnings "):
                        log_priority = 1
                        log_index = i

                if log_index < 0:
                    continue

                log_text = logs[log_index]['content']['content']
                if logs[log_index]['type'] == "s":
                    # Parse stdio
                    raw_lines = log_text.splitlines()
                    lines = []
                    fail_index = -1
                    for line in raw_lines:
                        if line.startswith("h"): # header
                            line = line[1:]
                            if fail_index == -1:
                                # Check for "command timed out:"
                                if LitLogObserver.kTestLineKill.match(line):
                                    fail_index = len(lines)
                                else:
                                    # Drop this header line
                                    continue
                        elif line.startswith("o") or line.startswith("e"):
                            # Adjust stdout or stderr line
                            line = line[1:]
                        lines.append(line)
                    for j, line in enumerate(lines):
                        if fail_index != -1 and fail_index < j:
                            break
                        if line.startswith("FAIL:") or line.find("FAILED") != -1:
                            fail_index = j
                            break
                    if fail_index >= 0:
                        if fail_index > 10:
                            del lines[:fail_index-10] # Start 10 lines before FAIL
                            lines = ["..."] + lines
                        del lines[50:] # Keep up to 50 lines around FAIL
                    elif len(lines) > 50:
                        # Otherwise keep last 50 lines
                        del lines[:len(lines)-50]
                        lines = ["..."] + lines

                    log_text = "\n".join(lines)

                elif logs[log_index]['num_lines'] > 50:
                    # Keep first 50 lines
                    lines = log_text.splitlines()
                    del lines[50:]
                    log_text = "\n".join(lines + ["..."])

                text += log_text + "\n"

    except Exception as err:
        log.msg(
            f"Exception in LLVMMessageFormatter.get_log_details(): {err}\n{traceback.format_exc()}"
        )

    return {"failed_step": failed_step if failed_step else "?", "details": text}


# TODO: Add build reason if we have that valid and available
#Build Reason: {{ build['properties'].get('reason', ["<unknown>"])[0] }}

MAIL_TEMPLATE = """\
The Buildbot has detected a {{ status_detected }} on builder {{ buildername }} while building {{ projects }}.

Full details are available at:
    {{ build_url }}

Worker for this Build: {{ workername }}
Blamelist:
    {{ ",\n    ".join(blamelist) }}

{{ summary }}

{{ details }}
Sincerely,
LLVM Buildbot
"""

COMMENT_TEMPLATE = """\
LLVM Buildbot has detected a new failure on builder `{{ buildername }}` running on `{{ workername }}` while building `{{ projects }}` at step {{ failed_step }}.

Full details are available at: {{ build_url }}

<details>
<summary>Here is the relevant piece of the build log for the reference</summary>

```
{{ details }}
```

</details>
"""


class LLVMMessageFormatter(MessageFormatter):
    def buildAdditionalContext(self, master, ctx):
        ctx.update(self.context)
        ctx.update(get_log_details(ctx["build"]))

LLVMInformativeMailFormatter = LLVMMessageFormatter(
    template=MAIL_TEMPLATE,
    template_type="plain",
    want_logs=True,
    want_logs_content=True,
    want_properties=True,
    want_steps=True,
)

LLVMInformativeCommentFormatter = LLVMMessageFormatter(
    template=COMMENT_TEMPLATE,
    template_type="plain",
    want_logs=True,
    want_logs_content=True,
    want_properties=True,
    want_steps=True,
)


class LLVMInformativeMailGenerator(BuildStatusGenerator):
    def __init__(
        self,
        mode=("problem",),
        message_formatter=LLVMInformativeMailFormatter,
        **kwargs,
    ):
        super().__init__(mode=mode, message_formatter=message_formatter, **kwargs)


class LLVMDefaultBuildStatusGenerator(BuildStatusGenerator):
    def __init__(self, mode=("failing",), recipients=None, subject=None, **kwargs):
        if subject is None:
            subject = "Build Failure: {{ buildername }}"
        super().__init__(
            mode=mode,
            message_formatter=MessageFormatter(subject=subject),
            **kwargs,
        )
        self.recipients = recipients
        assert recipients and isinstance(recipients, list), f"'{recipients}' must be non empty list."

    @defer.inlineCallbacks
    def build_message(self, formatter, master, reporter, build):  # override
        report = yield super().build_message(formatter, master, reporter, build)
        report["users"] = self.recipients
        return report


class LLVMMailNotifier(MailNotifier):
    def __init__(self, config = None, **kwargs):
        # relayhost=localhost
        # port=25
        # usetls=False
        # user=
        # password=
        # fromaddr=llvm.buildmaster@lab.llvm.org
        # Note: alias for `dumpMailsToLog` parameter. 
        # logmail=False

        if config is not None:
            for cp, ar in [("relayhost", "relayhost"), ("port", "smtpPort"),
                           ("usetls", "useTls"), ("user", "smtpUser"), ("password", "smtpPassword"),
                           ("fromaddr", "fromaddr"), ("logmail", "dumpMailsToLog")]:
                if cp in config and ar not in kwargs:
                    if cp in ["port"]:
                        kwargs[ar] = int(config[cp])
                    elif cp in ["usetls", "logmail"]:
                        kwargs[ar] = config[cp].lower() in ["true", "1", "yes"]
                    else:
                        kwargs[ar] = config[cp]

        super().__init__(**kwargs)

class LLVMDefaultMailNotifier(LLVMMailNotifier):
    @defer.inlineCallbacks
    def getResponsibleUsersForBuild(self, master, buildid):
        # Do not request changes and properties by buildid
        if False:
            yield  # To make twisted happy because of @defer.inlineCallbacks
        return set()

    @defer.inlineCallbacks
    def findInterrestedUsersEmails(self, users):
        # Ignore self.sendToInterestedUsers
        if False:
            yield  # To make twisted happy because of @defer.inlineCallbacks
        return users

    def processRecipients(self, users, m):
        to_recipients = set(users)
        m["To"] = ", ".join(
            [self.formatAddress(addr) for addr in sorted(to_recipients)]
        )
        return list(to_recipients)

    @defer.inlineCallbacks
    def sendMessage(self, reports):
        # Note MailNotifier.sendMessage(reports) merges all reports to single e-mail
        for report in reports:
            yield super().sendMessage([report])


class LLVMFailBuildGenerator(BuildStatusGenerator):
    def __init__(
        self,
        tags=None,
        builders=None,
        schedulers=None,
        branches=None,
        add_patch=False,
        message_formatter=LLVMInformativeCommentFormatter,
        is_message_needed_filter=None,
    ):
        super().__init__(
            mode=("problem",),
            tags=tags,
            builders=builders,
            schedulers=schedulers,
            branches=branches,
            add_patch=add_patch,
        )
        self.formatter = message_formatter
        self.is_message_needed_filter = is_message_needed_filter

    def is_message_needed_by_results(
        self, build
    ):  # override, the code may be moved to generate()
        results = build["results"]
        # Check for mode == "problem" only.
        if results == FAILURE:
            prev_build = build.get("prev_build")
            if (
                prev_build and prev_build["results"] in [SUCCESS, WARNINGS]
            ):  # Note != FAILURE in base
                return True
        return False

    @defer.inlineCallbacks
    def generate(self, master, reporter, key, build):  # override
        yield getDetailsForBuild(
            master,
            build,
            want_properties=True,
            want_steps=self.formatter.want_steps,
            want_previous_build=True,
            want_logs=self.formatter.want_logs,
            want_logs_content=self.formatter.want_logs_content,
        )
        buildid = build["buildid"]

        if not self.is_message_needed_by_props(build):
            # log.msg(f"LLVMFailBuildGenerator.generate(buildid={buildid}): INFO: Not is_message_needed_by_props. Ignore.")
            return None
        if not self.is_message_needed_by_results(build):
            # log.msg(f"LLVMFailBuildGenerator.generate: INFO(buildid={buildid}): INFO: Not is_message_needed_by_results. Ignore.")
            return None
        if self.is_message_needed_filter:
            filtered = self.is_message_needed_filter(build)
            log.msg(f"LLVMFailBuildGenerator.generate(buildid={buildid}): INFO: is_message_needed_filter() returned {filtered}")
            if not filtered:
                return None

        changes = yield master.data.get(("builds", buildid, "changes"))

        # This logging generates a massive log lines (up to 100Kb each) that are not required during the regular usage.
        # Uncomment for the debug purposes when necessary.
        # log.msg(f"LLVMFailBuildGenerator.generate(buildid={buildid}): INFO: changes={changes}")

        len_changes = len(changes)
        if len_changes < 1:
            log.msg(
                f"LLVMFailBuildGenerator.generate(buildid={buildid}): WARNING: No changes (unknown). Ignore."
            )
            return None
        elif len_changes > 1:
            log.msg(
                f"LLVMFailBuildGenerator.generate(buildid={buildid}): WARNING: Number of changes ({len_changes}) must be 1. Ignore."
            )
            return None

        change = changes[0]
        # Get the first line of the commit description.
        title = change["comments"].split("\n")[0]

        # Search for PR# in the first line of the commit description, which looks like 'Some text (#123)'.
        m = re.search(r"^.* \(#(\d+)\)$", title)
        if not m:
            log.msg(
                f"LLVMFailBuildGenerator.generate(buildid={buildid}): WARNING: Cannot extract PR# from the title '{title}'."
            )
            return None

        issue = m.group(1)

        # To play it safe for further processing we want a snapshot:
        # a local shallow copy of build information,
        # along with a copy of build properties.
        build_info = build.copy()
        build_info["properties"] = build["properties"].copy()

        build_info["properties"]["issue"] = (
            issue,
            None,
        )

        # log.msg(f"LLVMFailBuildGenerator.generate(buildid={buildid}): INFO: calling  yield self.build_message build_info={build_info}")
        report = yield self.build_message(self.formatter, master, reporter, build_info)
        # log.msg(f"LLVMFailBuildGenerator.generate(buildid={buildid}): INFO: report={report}")
        return report


class LLVMFailGitHubReporter(GitHubCommentPush):
    name = "LLVMFailGitHubReporter"

    @defer.inlineCallbacks
    def reconfigService(self, token, **kwargs,):
        self.token = token # buildbot 3.x compatibility
        yield super().reconfigService(token=token, **kwargs)

    @defer.inlineCallbacks
    def _get_auth_header_uni(self, props):
        if hasattr(self, '_get_auth_header') and props is not None:
            # buildbot 4.x
            ret = yield self._get_auth_header(props)
            return ret
        else:
            # buildbot 3.x
            token = yield self.renderSecrets(self.token)
            return {'Authorization': f"token {token}"}

    def _extract_issue(self, props):  # override
        # This logging generates a massive log lines (up to 100Kb each) that are not required during the regular usage.
        # Uncomment for the debug purposes when necessary.
        # log.msg(f"{self.name}._extract_issue: INFO: props={props}")
        issue = props.getProperty("issue")
        # log.msg(f"{self.name}._extract_issue: INFO: issue={issue}")
        return issue

    @defer.inlineCallbacks
    def is_wrong_issue(self, repo_user, repo_name, sha, issue, props=None):
        # Users could reference wrong PRs in commit messages.
        # So, to make sure we are commenting the correct one we need to check
        # if the given commit is actually corresponding to the PR we parsed
        # from the commit message.

        wrong_issue = True

        if issue is None:
            log.msg(
                f"{self.name}.is_wrong_issue: WARNING: Skipped adding the comment for repo {repo_name}, issue is not specified."
            )
            yield
            return wrong_issue

        headers = yield self._get_auth_header_uni(props)

        page = 1
        while wrong_issue:
            url = "/".join(["/repos", repo_user, repo_name, "issues", issue, "events"]) + f"?per_page=100&page={page}"
            events_response = yield self._http.get(url, headers=headers)
            if events_response.code not in (200,):
                log.msg(
                    f"{self.name}.is_wrong_issue: WARNING: Cannot get events for PR#{issue}. Do not comment this PR."
                )
                return wrong_issue

            events = yield events_response.json()

            # Empty events array signals that there is no more.
            if not events:
                log.msg(
                    f"{self.name}.is_wrong_issue: WARNING: Got empty events list for PR#{issue}."
                )
                break

            # This logging generates a massive log lines (up to 100Kb each) that are not required during the regular usage.
            # Uncomment for the debug purposes when necessary.
            # log.msg(f"{self.name}.is_wrong_issue: INFO: Got events list for PR#{issue} (page {page}): {events}.")

            for event in events:
                if event["event"] == "merged":
                    if event["commit_id"] == sha:
                        wrong_issue = False
                        break
                    else:
                        log.msg(
                            f"{self.name}.is_wrong_issue: WARNING: Event 'merged' in PR#{issue} contains commit_id {event['commit_id']}, but revision is {sha}."
                        )
            page += 1

        if wrong_issue:
            log.msg(
                f"{self.name}.is_wrong_issue: WARNING: Given commit {sha} is not related to PR#{issue}. Do not comment this PR."
            )
        return wrong_issue

    @defer.inlineCallbacks
    def sendMessage(self, reports):
        # Note GitHubCommentPush.sendMessage(reports) uses only reports[0]
        for report in reports:
            yield super().sendMessage([report])

    @defer.inlineCallbacks
    def createStatus(
        self,
        repo_user,
        repo_name,
        sha,
        state,
        props=None, # 4.x
        target_url=None,
        context=None,
        issue=None,
        description=None,
    ):  # override
        wrong_issue = yield self.is_wrong_issue(repo_user, repo_name, sha, issue, props)
        if wrong_issue:
            return None

        # This is the right issue to comment.
        payload = {"body": description}
        log.msg(f"{self.name}.createStatus: INFO:\n{description}")

        url = "/".join(["/repos", repo_user, repo_name, "issues", issue, "comments"])
        log.msg(f"{self.name}.createStatus: INFO: http.post({url})")

        headers = yield self._get_auth_header_uni(props)
        ret = yield self._http.post(url, json=payload, headers=headers)
        return ret


class LLVMLabelFormatter(MessageFormatterBase):
    def __init__(self, label=None):
        self.label = label
        super().__init__(
            want_logs=True,
            want_logs_content=True,
            want_properties=True,
            want_steps=True,
        )

    def format_message_for_build(self, master, build, **kwargs):
        return {
            "body": self.label,
            "type": "plain",
            "subject": None,
            "extra_info": None
        }

    def format_message_for_buildset(self, master, buildset, builds, **kwargs):
        return {
            "body": self.label,
            "type": "plain",
            "subject": None
        }


class LLVMFailGitHubLabeler(LLVMFailGitHubReporter):
    name = "LLVMFailGitHubLabeler"

    @defer.inlineCallbacks
    def createStatus(
        self,
        repo_user,
        repo_name,
        sha,
        state,
        props=None, # 4.x
        target_url=None,
        context=None,
        issue=None,
        description=None,
    ):  # override
        wrong_issue = yield self.is_wrong_issue(repo_user, repo_name, sha, issue, props)
        if wrong_issue:
            return None

        # This is the right issue to label.
        if description is None:
            log.msg(
                f"{self.name}.createStatus: WARNING: label is None."
            )
            return None

        payload = {"labels": [description] }

        url = "/".join(["/repos", repo_user, repo_name, "issues", issue, "labels"])
        log.msg(f"{self.name}.createStatus: INFO: http.post({url}), label={description}")

        headers = yield self._get_auth_header_uni(props)
        ret = yield self._http.post(url, json=payload, headers=headers)
        return ret
