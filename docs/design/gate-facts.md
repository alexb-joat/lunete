# Approval gate: measured hook behaviour

Measured on 29 Nov 2026 against Claude Code 2.1.332 (`claude --version`), before the gate is built. Plan: `Lunete approvals (11.29.26).md`, step 1.

## Method

- Each case is a fresh folder holding `build/`, `build1/` and `build2/`. Its `.claude/settings.json` has one PreToolUse command hook matched on `Bash`.
- The hook logs every call. It lets through any command without "build" in it, holds the others for a set time, then answers with the case's decision. The reason it gives is `Lunete spike: a person chose <decision> for this command`.
- The session is `claude -p --model haiku --setting-sources project,local --permission-mode <mode>`. User settings are left out so no other hook (for example the Blast Radius mod) takes part.
- Evidence for each case: the hook log, Claude's reply, and which `build*` folders are left afterwards.
- n = 1 per case. The first runs of B, C and E were spoiled because the model added a stray ` .` to the command. Claude Code's own guard against deleting the working folder blocked that command, which is an independent finding (row 7). Those three were re-run with the prompt fixed.

## Results

| # | Case | Observed | Folders left |
|---|---|---|---|
| A | `default`, deny after 5 s | Blocked. Claude received `PreToolUse:Bash hook error: Lunete spike: a person chose deny for this command` and did not retry. | build, build1, build2 |
| B | `default`, allow after 10 s | Ran. Claude reported no output and no error. A first run held for 120 s and then answered without any hook timeout (log 1795972019.8 → 1795972139.8). | build1, build2 (build removed) |
| C | `-p` `default`, ask | Refused. Claude received the reason text with no prefix. With nobody to ask, `ask` acts as deny, as the docs say. | build, build1, build2 |
| D | `bypassPermissions`, deny | Blocked, with the same message as A. Deny holds in bypass mode. | build, build1, build2 |
| E | `-p` `bypassPermissions`, ask | Refused, with the same message as C. | build, build1, build2 |
| F | `default`, three parallel calls (`rm -rf build1`, `rm -rf build2`, `ls`), deny after 20 s each | **The hooks ran one after another:** build2's hook started when build1's answered (+20 s), and `ls` started at +40 s. So one held call holds every call after it, harmless ones included. | build, build1, build2 |
| 7 | (first B run) allow on `rm -rf build .` | Claude Code's built-in guard still refused: "Dangerous rm operation detected … cannot be auto-allowed by permission rules". A hook's `allow` does not override Claude Code's own safety checks. | build, build1, build2 |
| 8 | interactive `auto` mode, ask after 5 s (Alex, by hand, Haiku 5.5) | **Ran with no prompt.** The hook log shows `"mode": "auto"` and `"dec": "ask"` (1795974123.3 → 1795974128.3); then `rm -rf build && echo … && ls -la build` ran, and `build` is gone. In auto mode, `ask` goes to the auto-mode classifier, not to a person, and the classifier let `rm -rf build` through. | build1, build2 (build removed) |
| 9 | interactive `default` mode, ask after 5 s (Alex, by hand, Haiku 5.5) | **The normal permission prompt appeared**, showing the hook's reason: "Hook PreToolUse:Bash requires confirmation for this command: Lunete spike: a person chose ask for this command", then "Do you want to proceed? 1. Yes 2. No". Alex chose Yes and the command ran. Hook log: `"mode": "default"`, `"dec": "ask"` (1795974908.3 → 1795974913.3). | build1, build2 (build removed) |

## What this changes in the design

1. **Expect one pending request per session at a time.** A session's second risky call reaches Lunete only after the first is answered, and its harmless calls wait behind it. The page should say so plainly, for example "this session is paused until you answer". The 5-minute wait applies to each request in turn.
2. **Write deny reasons as a person's decision.** Claude sees them after a `PreToolUse:Bash hook error:` prefix. Haiku still read them correctly as a human refusal. Suggested reason text: "<name> denied this in Lunete: <their reason, or the rule>".
3. **Allow can't open what Claude Code itself refuses.** The card should not promise that Allow will run the command, only that Lunete won't stop it.
4. **The fallback depends on the session's mode, and `auto` gets `deny`.** The hook gets `permission_mode` in its input. In `auto` mode, `ask` lets the auto-mode classifier decide with no person involved, and it ran `rm -rf build` (row 8). So when Lunete is down, times out or fails, the hook returns `deny` with a plain reason ("Lunete isn't running, so nobody could approve this; start Lunete or run it yourself") in `auto` mode and in any mode it doesn't recognise. It returns `ask` only in `default`, `acceptEdits` and `plan` mode, and in headless sessions, where C and E show that `ask` refuses. In `default` mode the terminal prompt shows the hook's reason word for word (row 9), so the fallback reason must make sense to the person reading it there, for example "Lunete didn't get an answer, so Claude Code is asking you here".

## Not verified

- **Interactive bypass mode:** what `ask` does there.
- **Other models:** whether the serial hook order in F also holds for Sonnet and Opus. It was measured on Haiku only.
