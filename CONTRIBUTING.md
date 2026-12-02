# Contributing to Jarvis

## Propose a feature

Search [open issues](https://github.com/tomihq/jarvis/issues) before starting.
For a new capability or a change to an existing workflow, open a
[feature proposal](https://github.com/tomihq/jarvis/issues/new?template=feature.md)
so maintainers can discuss the behavior before you implement it.

Include these details in your proposal.

- **Who needs it and why.** Describe the task the user is trying to complete,
  where the current workflow falls short, and why the existing workaround is
  insufficient.
- **What should happen.** Give a concrete example from the user's perspective.
  Say which modes it affects, such as Chat, Voice, or both.
- **How we'll verify it.** State the expected result and any failure or boundary
  case that matters. Identify what can be covered by an automated test.

For example, a first-run improvement could propose showing the next command for
the selected mode. Someone who chooses Chat needs a path to their first
conversation. An automated test can check that chat-only setup shows
`make chat` and that voice-only setup shows `make start` and the wake phrase.

For a bug, use the [bug report](https://github.com/tomihq/jarvis/issues/new?template=bug.md)
and include reproduction steps, expected and actual behavior, and relevant
environment details. For small documentation fixes, a pull request is enough.

## Set up your development environment

1. Fork the repository, clone your fork, and create a branch, for example
   `git switch -c feature/first-run-guidance`.
2. Follow the [quick start](README.md#quick-start). Choose **Chat** unless you
   need to exercise the microphone or voice enrollment.
3. For Python tests, install pytest in the environment created by setup.

   ```bash
   .venv/bin/python -m pip install pytest
   ```

## Test your change

Every feature PR must include automated tests for the behavior it adds. For
a bug fix, add a regression test where the behavior can be reproduced reliably.
Use test doubles for live services or hardware when testing their surrounding
logic. For microphone, GPU, or device behavior that requires a real setup,
also provide manual verification steps and record whether you ran them.

Run the checks for the parts you changed.

| Change | Commands from the repository root |
| --- | --- |
| Python, one area | `make test-profiles`, `make test-session`, or the matching domain under [tests/](tests/) |
| Python, areas detected from the Git diff | `make test-changed` |
| Python, broad or cross-cutting changes | `make test-all` |
| Go setup wizard | `(cd clients/jarvis-setup && go test ./...)` |
| Go terminal chat | `(cd clients/jarvis-chat && go test ./...)` |
| Shared Go terminal styles | `(cd clients/design && go test ./...)` |
| [React client](clients/jarvis-web/README.md) | `npm --prefix clients/jarvis-web ci`, then `npm --prefix clients/jarvis-web test` and `npm --prefix clients/jarvis-web run build` |
| Docs or onboarding | Follow the affected instructions from the documented starting point and check the links |

`make test-changed` selects Python test domains. Run the Go or JavaScript
checks directly for client changes. Set up voice dependencies when running
checks that need the audio stack.

## Open a pull request

Keep each PR focused on one problem. Update the README or configuration guide
when the change affects what a user needs to do. In the pull request template,
link the issue if there is one and summarize the user need, the behavior you
changed, the tests you added, and the commands and results from your checks.
Record any checks you couldn't run and why. For a visible interface change,
include a screenshot or a short before-and-after recording when practical.

Treat other contributors respectfully and keep feedback focused on the work.
Remove tokens, credentials, voice samples, transcripts, and personal paths from
anything you attach. Report vulnerabilities through the [security
instructions](SECURITY.md).
