"""Native controls for workflows, document search, jobs, form review and integrations."""

import json
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from vyronix.ui.client import VyronixApiClient


class Workspace(QWidget):
    def __init__(self, client: VyronixApiClient, approve: Callable[..., None]) -> None:
        super().__init__()
        self.client = client
        self.approve = approve
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job: Future[Any] | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.tabs = QTabWidget()
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Choose a task above. Results appear here.")
        self.notice = QLabel("Ready")
        self.notice.setObjectName("SubTitle")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        title = QLabel("Workspace")
        title.setObjectName("SectionHeading")
        layout.addWidget(title)
        layout.addWidget(self.tabs, 2)
        layout.addWidget(self.notice)
        layout.addWidget(self.output, 3)
        self.plan_commands: list[str] = []
        self.tab_url = ""
        self.build()
        self.tabs.currentChanged.connect(self.reset_view)

    def reset_view(self) -> None:
        self.output.clear()
        self.notice.setText("Ready")
        self.invalidate()

    def invalidate(self) -> None:
        self.plan_commands = []
        self.run_button.setEnabled(False)

    def page(self, title: str, note: str) -> QVBoxLayout:
        widget = QWidget()
        self.tabs.addTab(widget, title)
        layout = QVBoxLayout(widget)
        label = QLabel(note)
        label.setWordWrap(True)
        layout.addWidget(label)
        return layout

    def line(self, hint: str, value: str = "") -> QLineEdit:
        entry = QLineEdit(value)
        entry.setPlaceholderText(hint)
        entry.setAccessibleName(hint)
        entry.setMaxLength(500)
        return entry

    def row(self, layout: QVBoxLayout, *items: Any) -> None:
        row = QHBoxLayout()
        for item in items:
            if isinstance(item, tuple):
                button = QPushButton(item[0])
                button.clicked.connect(item[1])
                row.addWidget(button)
            else:
                row.addWidget(item)
        layout.addLayout(row)

    def build(self) -> None:
        page = self.page(
            "Workflows",
            "Preview up to eight steps before running. "
            "Desktop changes are simulated. Use ‘then’ to separate commands.",
        )
        self.prompt = self.line("Command sequence", "Prepare development environment")
        self.ollama = QCheckBox("Use local Ollama for unrecognized requests")
        self.run_button = QPushButton("Run reviewed steps")
        self.run_button.setObjectName("PrimaryButton")
        self.run_button.clicked.connect(self.execute)
        self.invalidate()
        self.prompt.textChanged.connect(self.invalidate)
        self.ollama.toggled.connect(self.invalidate)
        self.row(page, self.prompt)
        self.row(page, self.ollama, ("Preview", self.preview), self.run_button)
        self.row(
            page,
            ("Morning briefing", lambda: self.prompt.setText("Morning briefing")),
            ("Network summary", lambda: self.tool("network.summary")),
            ("Check audit", lambda: self.tool("security.verify_audit_integrity")),
        )
        page.addStretch()

        page = self.page(
            "Documents",
            "Index a selected PDF, DOCX, Markdown or "
            "text file from an allowed folder. Source passages and vectors are stored locally.",
        )
        self.path = self.line("Document path")
        self.pdf_page = QSpinBox()
        self.pdf_page.setRange(1, 200)
        self.pdf_page.setPrefix("Page ")
        self.row(
            page,
            ("Python outline", lambda: self.tool("code.outline", path=self.path.text())),
            self.pdf_page,
            (
                "Read PDF page",
                lambda: self.tool(
                    "documents.pdf_page", path=self.path.text(), page=self.pdf_page.value()
                ),
            ),
        )
        self.question = self.line("Question or specific skill")
        self.resume_id = QSpinBox()
        self.resume_id.setRange(1, 1000000)
        self.resume_id.setPrefix("Document ID ")
        self.role = self.line("Role requirements or keywords")
        self.row(
            page,
            self.path,
            ("Browse", self.browse),
            ("Index", lambda: self.tool("documents.ingest", path=self.path.text())),
        )
        self.row(
            page,
            self.question,
            ("Find passages", lambda: self.tool("documents.search", query=self.question.text())),
        )
        self.row(
            page,
            self.resume_id,
            self.role,
            (
                "Extract resume highlights",
                lambda: self.tool(
                    "resume.tailor", document_id=self.resume_id.value(), role=self.role.text()
                ),
            ),
        )
        page.addStretch()

        page = self.page(
            "Jobs",
            "Search LinkedIn and Indeed. Only the search "
            "criteria go to the portals. "
            "Saved jobs are deduplicated by title, company and location.",
        )
        self.query = self.line("Role", "Python developer")
        self.location = self.line("Location", "India")
        self.country = self.line("Country for Indeed", "India")
        self.keyword = self.line("Optional keyword")
        self.row(page, self.query, self.location, self.country)
        self.row(
            page,
            self.keyword,
            (
                "Search portals",
                lambda: self.tool(
                    "jobs.search",
                    query=self.query.text(),
                    location=self.location.text(),
                    country=self.country.text(),
                    keyword=self.keyword.text(),
                ),
            ),
            ("Saved jobs", lambda: self.tool("jobs.saved", keyword=self.keyword.text())),
        )
        page.addStretch()

        page = self.page(
            "Form review",
            "Pair the Chrome extension, share the selected "
            "form, then inspect it here. Enter answers as JSON. Release requires approval. "
            "Fill and submit manually in Chrome.",
        )
        self.answers = self.line('Example: {"name":"Your name","email":"Your email"}')
        self.row(
            page,
            ("Pair extension", lambda: self.tool("browser.pair")),
            ("Inspect shared tab", lambda: self.tool("browser.tab")),
            ("Offline form demo", lambda: self.tool("browser.demo")),
        )
        self.row(page, self.answers, ("Review answers", self.stage))
        page.addStretch()

        page = self.page(
            "Agenda & MCP",
            "Reminders are stored locally. External queries "
            "use read-only tools on your configured MCP servers.",
        )
        self.reminder = self.line("Reminder title")
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 525600)
        self.minutes.setValue(30)
        self.minutes.setSuffix(" minutes")
        self.done = QSpinBox()
        self.done.setRange(1, 1000000)
        self.done.setPrefix("ID ")
        self.row(
            page,
            self.reminder,
            self.minutes,
            (
                "Add reminder",
                lambda: self.tool(
                    "tasks.remind", title=self.reminder.text(), minutes=self.minutes.value()
                ),
            ),
        )
        self.row(
            page,
            ("Show agenda", lambda: self.tool("tasks.agenda")),
            self.done,
            ("Complete", lambda: self.tool("tasks.agenda", complete_id=self.done.value())),
        )
        self.row(
            page,
            *[
                (label, lambda checked=False, s=service: self.tool("mcp.read", service=s))
                for label, service in [
                    ("Recruiter email", "gmail"),
                    ("GitHub issues", "github"),
                    ("Calendar", "calendar"),
                ]
            ],
        )
        page.addStretch()

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose document", "", "Documents and source (*.pdf *.docx *.txt *.md *.py)"
        )
        if path:
            self.path.setText(path)

    def preview(self) -> None:
        self.invalidate()
        request = {"prompt": self.prompt.text(), "use_ollama": self.ollama.isChecked()}
        self.start("Preview", lambda: self.client.plan("preview", request))

    def execute(self) -> None:
        commands = self.plan_commands.copy()
        self.invalidate()
        if commands:
            self.start("Workflow", lambda: self.client.plan("run", {"commands": commands}))

    def tool(self, name: str, **params: Any) -> None:
        self.invalidate()
        self.start(name, lambda: self.client.execute_tool(tool_name=name, parameters=params))

    def start(self, title: str, fn: Callable[[], Any]) -> None:
        if self.job:
            return
        self.action = title
        self.tabs.setDisabled(True)
        self.notice.setText(f"Running {title}…")
        self.output.clear()
        self.job = self.pool.submit(fn)
        self.timer.start(120)

    def stage(self) -> None:
        try:
            answers = json.loads(self.answers.text())
            if not self.tab_url or not isinstance(answers, dict):
                raise ValueError("Inspect a shared tab and enter a JSON object first.")
        except ValueError as exc:
            self.notice.setText(str(exc))
            return
        self.approve("browser.stage", {"url": self.tab_url, "answers": answers}, self.output)

    def poll(self) -> None:
        if not self.job or not self.job.done():
            return
        self.timer.stop()
        self.tabs.setEnabled(True)
        try:
            result = self.job.result()
            if result.get("error_message"):
                raise ValueError(result["error_message"])
            data = result.get("result_data", result)
            if self.action == "Preview":
                self.plan_commands = [s["command"] for s in data["steps"]]
                self.run_button.setEnabled(True)
                text = (
                    data["source"]
                    + "\n\n"
                    + "\n".join(
                        f"{s['id']}.  {s['command']}    •    {s['tool']}    •    Level {s['risk']}"
                        for s in data["steps"]
                    )
                )
            elif self.action == "Workflow" and data["retry"]:
                self.prompt.setText(" then ".join(data["retry"]))
                text = "Stopped. Preview the remaining steps to retry.\n" + json.dumps(
                    data, indent=2
                )
            elif self.action == "documents.search":
                text = (
                    "\n\n".join(
                        f"{m['source']} • passage {m['chunk']}\n{m['quote']}"
                        for m in data["matches"]
                    )
                    or "UNKNOWN — No supporting passage found."
                )
            elif self.action in {"jobs.search", "jobs.saved"}:
                text = (
                    "\n\n".join(
                        f"{j['title']} · {j['company']} · {j['location']}\n{j['source']} "
                        f" {j['url']}\n{j['summary']}"
                        for j in data["jobs"]
                    )
                    or "No results returned."
                )
            else:
                text = json.dumps(data, indent=2, ensure_ascii=False)
            if self.action == "documents.ingest":
                self.resume_id.setValue(data["id"])
            if self.action == "browser.tab":
                self.tab_url = data.get("url", "")
            if self.action == "browser.pair":
                self.tab_url = ""
                text = data["extension_token"]
            self.notice.setText(self.action + " · " + str(data.get("status", "Done")))
            self.output.setPlainText(text)
        except Exception as exc:
            self.notice.setText("Could not complete this task")
            self.output.setPlainText(str(exc))
        finally:
            self.job = None
