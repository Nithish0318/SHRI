"""On-device application management. Only native file pickers grant new paths."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from shri.core.apps import ApplicationCatalog, key


class ApplicationManager(QDialog):
    def __init__(self, index: ApplicationCatalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.setWindowTitle("SHRI · Application Manager")
        self.resize(880, 580)
        self.setMinimumSize(660, 420)
        self.setStyleSheet("""
        QDialog {background:#111522;color:#edf2ff}
        QLabel {color:#b9c4db}
        QLineEdit,QTreeWidget {background:#181f30;color:#edf2ff;border:1px solid #35405a;
            border-radius:7px;padding:8px;selection-background-color:#354c79}
        QHeaderView::section {background:#212a40;color:#bac9e6;padding:8px;border:none}
        QTreeWidget::item {padding:6px}
        QPushButton {padding:8px 12px;background:#28354f;color:#eff4ff;border-radius:6px}
        QPushButton:hover {background:#3c5079}
        QPushButton:disabled {color:#8591a9;background:#20273a}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        heading = QLabel("Application Manager")
        heading.setStyleSheet("font-size:21px;font-weight:600;color:#f6f8ff")
        layout.addWidget(heading)
        self.status = QLabel()
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search applications")
        self.search.setPlaceholderText("Search names, publishers or aliases")
        bar.addWidget(self.search)
        for label, callback in (
            ("Refresh index", index.refresh),
            ("Add application", self.add),
            ("App folders", self.folders),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            bar.addWidget(button)
        layout.addLayout(bar)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["Application", "Publisher", "Source", "Aliases"])
        self.table.setColumnWidth(0, 235)
        self.table.setColumnWidth(1, 180)
        self.table.setColumnWidth(2, 125)
        self.table.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.details = QLabel("Select an application to see its target.")
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        bottom = QHBoxLayout()
        self.edit = QPushButton("Edit aliases")
        self.edit.clicked.connect(self.aliases)
        self.remove = QPushButton("Remove custom app")
        self.remove.clicked.connect(self.remove_custom)
        bottom.addWidget(self.edit)
        bottom.addWidget(self.remove)
        bottom.addStretch()
        done = QPushButton("Done")
        done.clicked.connect(self.accept)
        bottom.addWidget(done)
        layout.addLayout(bottom)
        self.last = -1.0
        self.search.textChanged.connect(self.populate)
        self.table.itemSelectionChanged.connect(self.select)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(400)
        if not index.updated:
            index.refresh()
        self.tick()

    def tick(self) -> None:
        if self.last != self.index.updated:
            self.populate()
        self.status.setText(
            self.index.error
            or (
                "Scanning installed apps…"
                if self.index.busy
                else f"{self.table.topLevelItemCount()} of {len(self.index.apps)} apps on this PC"
            )
        )

    def populate(self) -> None:
        self.last = self.index.updated
        query = key(self.search.text())
        self.table.clear()
        for app in sorted(self.index.apps.values(), key=lambda a: a.name.casefold()):
            if query and not any(query in key(s) for s in [app.name, app.publisher, *app.aliases]):
                continue
            item = QTreeWidgetItem(
                [
                    app.name,
                    app.publisher or "—",
                    "Custom" if app.custom else app.source,
                    ", ".join(app.aliases),
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, app.id)
            self.table.addTopLevelItem(item)
        self.select()

    def selected_id(self) -> str:
        item = self.table.currentItem()
        return str(item.data(0, Qt.ItemDataRole.UserRole)) if item else ""

    def select(self) -> None:
        app = self.index.apps.get(self.selected_id())
        self.edit.setEnabled(bool(app))
        self.remove.setEnabled(bool(app and app.custom))
        self.details.setText(
            ("Trusted launch" if app.trusted else "Requires approval")
            + "  ·  "
            + app.target
            + ("\n" + app.shortcut if app.shortcut else "")
            if app
            else "Select an application to see its target."
        )

    def change(self, action: str, value: str, aliases: str = "") -> None:
        try:
            self.index.change(action, value, aliases)
            self.tick()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Application Manager", str(exc))

    def add(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a trusted application", "", "Applications (*.exe)"
        )
        if (
            path
            and QMessageBox.question(
                self,
                "Trust application",
                f"Allow silent launch of this executable without arguments?\n{path}",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.change("add", path)

    def folders(self) -> None:
        add = "Add a folder…"
        choice, ok = QInputDialog.getItem(
            self,
            "Application folders",
            "Add a source or choose one to stop indexing it",
            [add, *self.index.folders],
            0,
            False,
        )
        if ok and choice == add:
            path = QFileDialog.getExistingDirectory(self, "Select an application folder to scan")
            if path:
                self.change("folder", path)
        elif ok and choice:
            self.change("forget", choice)

    def aliases(self) -> None:
        ident = self.selected_id()
        names, ok = QInputDialog.getText(
            self,
            "Edit aliases",
            "Custom names, separated by commas",
            text=", ".join(self.index.aliases.get(ident, [])),
        )
        if ok:
            self.change("aliases", ident, names)

    def remove_custom(self) -> None:
        app = self.index.apps.get(self.selected_id())
        if app and app.custom:
            self.change("remove", app.target)
