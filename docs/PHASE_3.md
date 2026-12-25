# Phase 3 desktop sandbox

Start the updated app with `.venv\Scripts\python.exe -m vyronix ui` and select
**Desktop Sandbox**. If the app is already open, close and restart it first.

Select an example or type a command, then press **Run**. For a spoken command,
complete a check in **Voice & Speaker** and select **Review transcript in Desktop
Sandbox**. Review the text before pressing **Run**. The transcript is editable and
treated as user input. It carries no biometric authority.

| Command | Result |
| --- | --- |
| Check CPU | Reads live CPU, RAM, disk and battery telemetry through the existing health tool |
| Show status | Lists simulated files, running apps, volume, mute and power state |
| Organize Downloads | Previews the simulated batch in an approval dialog and applies the approved moves |
| Undo organize | Restores the most recent simulated batch |
| Open Notepad, Close Paint | Changes the simulated list of apps. Calculator is also supported |
| Set volume to 35%, Mute, Unmute | Changes simulated audio settings |
| Sleep, Wake | Requests approval to change simulated power state |

The sample desktop is shared by clients of one backend and resets on restart.
Approval and audit records use the existing local database and log. Leave emergency
stop active to block state changes. The simulator never reads your Downloads folder,
starts processes, or changes Windows power or audio settings.

## Hands-free sandbox

Select **Voice & Speaker → Hands-free sandbox** once. Wait for the listening cue.
Say “Hey Vyronex, can you open notebook?” or “Hey Vyronix, check CPU” in one sentence.
“Notebook” opens the simulated Notepad. Ask “Hey Vyronex, what apps are open?”
to confirm the sandbox state. Other supported wake names include “Hey computer”,
“Hey Jarvis” and “Aniket”. For one request without a wake phrase, choose
**Speak command** and say “Can you open notebook?” after the on-screen cue.
Alternatively say “Hey Vyronix”, wait for “Listening”, then say the command.
Each command requires a fresh speaker match. There is no PIN override for automatic
execution. Only simulated app, audio, status and undo operations and live system
health, local time and date readings are eligible. Power and file organization still
require manual review. Responses use local tools and a fixed set of command patterns.

Say “Hey Vyronix, stop listening”, use **Stop / clear**, or leave the page to end
the session. It also ends after ten utterances or a wake capture timeout of about
30 seconds. This mode does not run in the background at startup.

## Voice and camera modes

The default is **Voice only**. On an older installation run the installation and
model download commands in [Phase 2](PHASE_2.md) to add OpenCV and the
[YuNet and SFace models](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html).

1. Open **Voice & Speaker**. Use your existing four-digit PIN. If your old PIN
   is longer or contains letters, rotate it under **Security & Audit** first.
2. Type the PIN and select **Enroll face**. Look at the integrated camera alone
   in even light. Five samples produce one Windows DPAPI-encrypted reference in
   `data/face_profile.bin`. Camera frames are discarded. Replacing a face
   requires the existing face and PIN.
3. Enter the PIN and select **Voice + face**, or use Hands-free sandbox to say
   “Hey Vyronex, switch on both mode.” After the voice match, enter the PIN
   and select **Confirm switch** within 45 seconds. Look at the camera.
4. Say “Hey Vyronex, switch to voice only” and confirm the same way to return.
   Entering and leaving combined mode require a fresh face match. The selected
   mode persists in Windows Credential Manager. Restart listening after switching.

Combined mode checks the voice first and then three face samples before each
spoken command. A camera failure, missing face, multiple faces or mismatch blocks
execution. There is no PIN override for commands. Stop controls remain available.
Labeled voice trials measure the voice model alone. Manually typed sandbox commands
use the existing desktop session, separate from voice authentication.

This is experimental one-to-one matching. The 0.50 cosine threshold is provisional.
The webcam check has no validated liveness or photo/replay protection. Keep
real Windows automation disconnected pending security evaluation.

## Verification

Run `.venv\Scripts\python.exe -m pytest tests/integration/test_desktop_sandbox.py tests/ui`.
Try rejecting the move plan, then run Show status. The original files should remain.
Approve a fresh plan. Both budget PDFs should be present with distinct names. Run
Undo organize and check the initial state again.

## Remaining gates

[Phase 2 biometric evaluation](PHASE_2.md) requires labeled trials. Unlabeled
decision logs cannot establish a false acceptance rate. Keep OS changes disconnected
until the blueprint's Gate 2 is met. Then implement and test the Windows adapters
and authenticated voice execution separately. Passing a dashboard sandbox test
does not certify live command execution.
