# Phase 2 voice checks on Windows

The Voice & Speaker page runs a single local session. It cannot execute tools or issue
an authorization token. Keep Phase 3 disconnected until real speaker trials pass.

## Set up

From the repository root in PowerShell, using the project environment (tested with Python 3.13):

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev,voice]"
.venv\Scripts\python.exe -m vyronix.voice.models
.venv\Scripts\python.exe -m vyronix ui
```

The second command downloads and checks about 354 MB under the configured data
directory. Run it again to verify or repair the files. Runtime uses local files.
The engines use CPU inference and default Windows audio devices.

## Enroll and test

1. Set a PIN in **Security & Audit** if you have none. Supply the current PIN to rotate it.
2. Open **Voice & Speaker**. If it says **Voice profile saved on this PC**, skip enrollment.
   Otherwise enter your PIN and select **Enroll voice**. Wait for model loading.
   After each spoken prompt, read the sentence on screen. Use your normal speaking voice
   in quiet and typical room conditions. Only a successful fifth sample replaces the profile.
3. Start with **Test my voice**. Wait for **Speak now**, then say a complete sentence
   for 3–5 seconds using the enrollment microphone. This checks the saved profile
   without requiring a wake phrase. If playback fails, follow the visual prompts.
   To test wake recognition separately select **Hey Vyronix** for local English
   phrase recognition or **Hey Jarvis** for the
   dedicated openWakeWord model. Wait for the on-screen cue, say just the wake phrase,
   pause, then wait for the spoken listening cue before saying a complete sentence.
4. Check the similarity score and transcript. The default match threshold is 0.78.
   Between 0.65 and 0.78 (exclusive at the upper end), wait for **Speak now** and
   repeat the new sentence shown. Both samples must reach 0.65 and agree with each
   other. The app checks the prompted words and compares the normalized average of
   the two speaker vectors to the saved profile using the same 0.78 threshold.
   If still uncertain, retry with a new sentence. The PIN cannot override a
   failed voice check. See the [Phase 3 mode controls](PHASE_3.md).
   Scores below 0.65 are rejected. The thresholds remain provisional.
5. Use **Stop / clear** to cancel and clear the transcript. Leaving the page also
   cancels the session. Emergency stop blocks new sessions until reset.

The microphone opens only during capture. The wake detector listens for at most 30
seconds and ordinary speech capture for about 15 seconds. Audio remains in memory.
Before extracting a speaker vector the app removes long pauses, checks for at least
one second of usable speech, rejects clipped or extremely quiet input, and normalizes
levels. Profiles from earlier builds remain readable. If results stay borderline,
re-enroll once with the same microphone and distance used for commands so enrollment
uses the same speech processing. Speak naturally and use complete sentences.

The profile in `data/voice_profile.bin` contains a Windows DPAPI-protected centroid
bound to the current Windows account. The database stores scores and decisions.
The transcript is available to authenticated local clients until cleared or replaced.
Use a trusted Windows account. This is an experimental similarity check with no
validated replay or synthetic voice defense.

## Evaluate the biometric gate

For live checks, choose **Owner trial** before the enrolled person speaks or
**Other speaker trial** before a consenting non-owner speaks. Use new sentences
and the same microphone. Each click collects one trial. The dashboard reports
observed errors over trials for this profile and acceptance threshold. Uncertain
owner results count as rejects. No commands run during trials. Scores, decisions
and trial labels persist locally. Audio is discarded. These labels are self-reported
and the results do not automatically enable Windows automation. A few successful
checks cannot establish accuracy. Use diverse speakers and recording conditions.

Live counts are separated by profile, scoring version and thresholds. Earlier scores
remain in the database. The offline benchmark below measures first-pass matching
only and cannot evaluate interactive follow-up phrases.

Use separate, consented WAV recordings under `data/trials/owner/` and
`data/trials/other/`. Use mono 16 kHz clips of 1–12 seconds, one utterance per file.
Keep enrollment and calibration recordings out of the trial set. Include a diversity of
other speakers, noise conditions, sessions and spoken content. Avoid counting repeated
recordings of one speaker as independent evidence of generalization.

```powershell
.venv\Scripts\python.exe -m pytest -ra
.venv\Scripts\python.exe -m vyronix.voice.benchmark data/trials
```

The benchmark evaluates the speaker model on segmented commands. It reports the
owner rejection rate (FRR) and other-speaker acceptance rate (FAR), plus one-sided
95% exact binomial upper bounds assuming independent trials. The blueprint targets
FAR below 1% and FRR below 5%. With zero errors, 299 independent other-speaker
trials put the FAR upper bound below 1%. Test wake detection, playback, cancellation
and replay separately. The automated suite uses simulated audio devices.

## Model sources

- [SpeechBrain ECAPA-TDNN](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb)
- [Whisper base.en](https://huggingface.co/Systran/faster-whisper-base.en)
- [openWakeWord](https://github.com/dscripka/openWakeWord/releases/tag/v0.5.1)
- [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0)

Review each model's license before distribution, especially the openWakeWord pretrained models.
