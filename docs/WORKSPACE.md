# VYRONIX 0.2.0 testing guide

Use **Workspace** in the Windows dashboard. Keep one instance running on 127.0.0.1 port 28491. The development copy and the installed app have separate data folders and Windows Credential Manager entries.

## Workflows

Start with **Prepare development environment**. Select **Preview**, inspect all four steps, then choose **Run reviewed steps**. Check CPU uses live telemetry. The editor, service and browser appear in the sandbox's running apps. Try **Open notebook then minimize notepad then restore notepad** or **Morning briefing**. Failed steps stop execution. Preview the remaining steps again before retrying. Commands requiring explicit approval must run individually.

For voice testing, use **Voice & Speaker** and wait for the listening indicator. Say “Hey Vyronex, can you open notebook?” in one utterance. Use **Speak command** to omit the wake name. A combined-mode command needs a voice match and a camera check. Enrollment and mode changes require the four-digit PIN. The development threshold is set locally. A clean installation defaults to 0.78. A similarity score is not a probability of identity.

Optional local [Ollama structured output](https://docs.ollama.com/capabilities/structured-outputs) is used for unknown prompts only when selected. Install the model configured in VYRONIX_OLLAMA_MODEL (default qwen2.5:1.5b) in a local Ollama server on port 11434. Model output must pass the same command validation. Ollama and its model are separate installations.

## Personal documents

Choose a TXT, Markdown, text PDF or DOCX in Documents, Downloads or the project folder. Click **Index** and record the document ID. Search for a skill or a specific fact. The answer is a matching passage or UNKNOWN. Verify the source before relying on it. Similarity and word overlap can miss relevant passages or retrieve irrelevant ones. Scanned pages need OCR elsewhere. Resume highlights select lines from the chosen document and flag unmatched terms. They are a draft for review.

**Python outline** parses definitions without running the selected source. **Read PDF page** extracts text from one page. Use trusted files. The local database retains indexed text, filenames, paths, resume excerpts, job listings, reminders and approval parameters including reviewed form answers. Embeddings are stored in data/vectors. Protect this directory with your Windows account. Removing an original file does not erase indexed copies.

## Jobs and forms

Search portals sends the role and location to LinkedIn and Indeed through JobSpy. Availability depends on portal access. Saved results are local. Title, company and location determine duplicates. The offline demo uses a separate headless browser with sample values.

1. In Chrome open chrome://extensions, enable Developer mode, and choose **Load unpacked**. Select the extension folder from the project or the installed application.
2. In **Workspace → Form review**, select **Pair extension**. Paste the temporary token into the extension on an HTTPS job form. Pairing expires after 15 minutes, a restart, a new pairing or an emergency stop.
3. Inspect the tab in the extension. Return to **Inspect shared tab** in VYRONIX. Confirm the URL and recognized fields. Enter only the fields you want to release, for example `{"name":"Example Applicant"}`. Select **Review answers**. Read the approval dialog and approve or reject.
4. Return to the extension, retrieve the answers, review them and fill. The extension skips existing values, ambiguous fields and unsupported inputs. Supported keys are name, email, phone, linkedin, github, city and website. Review all fields, attachments and terms on the site yourself. Submission is manual. Sites may save fields as soon as you type or fill them.

## Agenda and services

Reminders appear in **Show agenda** until marked complete. No background notifications are scheduled. External reads require trusted Streamable HTTP MCP servers with provider access. Set VYRONIX_MCP_SERVERS in a local .env file using a JSON map, for example `{"gmail":"http://127.0.0.1:8000/mcp"}`. Use HTTPS outside loopback. Use only read-scoped credentials. For a bearer token run `python -m vyronix connect --service gmail` interactively from the application directory using its Python executable. The other service names are github and calendar. Restart after configuration.

| Service | Default MCP tool | Arguments |
| --- | --- | --- |
| gmail | search_messages | query for unread recruiting messages |
| github | search_issues | query for open issues involving the owner |
| calendar | list_events | timeMin and timeMax covering seven days |

VYRONIX_MCP_TOOLS can override names for compatible schemas. Provider-specific OAuth and server operation remain with the configured MCP provider. Results are displayed as text.

## Release checks

Run `python -m pytest -ra` from the repository root. Run `python -m vyronix.voice.models` for model-backed tests. Install Playwright Chromium or Chrome for the browser test. The dashboard test uses an isolated backend and offscreen Qt. The MCP test uses a real SDK session against a local test service. The Ollama response is mocked.

To rebuild, use a clean Windows checkout with a dedicated Python 3.13 x64 virtual environment in .venv, the official Python 3.13.14 x64 embedded runtime in build/runtime, and Inno Setup in build/inno. Run `packaging\build.ps1`. The archive includes the build environment's runtime libraries. Keep unrelated packages, credentials and personal files out of build inputs. The installer uses [per-user setup](https://jrsoftware.org/ishelp/topic_setup_privilegesrequired.htm). Check third-party model and dependency licenses before redistribution.

The project blueprint's Gate 2 requires a measured false acceptance rate below 1% before connecting desktop automation to Windows. Use owner and other-speaker trials with consent across rooms and microphones. Track false rejects against the 5% target. Repeat after any threshold or enrollment change. Test acoustic replay and camera spoof resistance separately. The sandbox stays enabled until those results are reviewed. A passing software test suite alone cannot certify identity verification.
