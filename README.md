# VYRONIX

VYRONIX is a Windows desktop assistant with local speaker verification, optional face verification and a human approval dialog for sensitive actions. The 0.2.0 test build combines live system readings with simulated desktop changes.

## Start from source

Run these commands from the project root with Python 3.13 x64 in PowerShell.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[voice,dev]"
.venv\Scripts\python.exe -m vyronix.voice.models
.venv\Scripts\python.exe -m vyronix ui
```

Set a four-digit PIN in **Security**, then enroll in **Voice & Speaker**. To test without a microphone, open **Workspace → Workflows**, choose **Preview**, then **Run reviewed steps**. Running **Prepare development environment** checks CPU usage and opens simulated tools.

## Guides

- [Workspace, Chrome extension, MCP setup, tests and packaging](docs/WORKSPACE.md)
- [Voice setup](docs/PHASE_2.md)
- [Desktop sandbox](docs/PHASE_3.md)
- [Technical blueprint and release gates](docs/VYRONIX_TECHNICAL_BLUEPRINT.md)

The desktop sandbox remains in place pending biometric validation. Job searches and configured MCP reads use the network. Application submission stays manual. Keep .env, logs, databases and biometric profiles private.
