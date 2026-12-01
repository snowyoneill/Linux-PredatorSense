from PyQt5.QtCore import QObject, QProcess, pyqtSignal


class CommandRunner(QObject):
    """Small wrapper around QProcess that accumulates stdout+stderr and emits
    it when the process finishes. Ported from Linux-NitroSense (PyQt6 -> PyQt5).

    stderr is merged into stdout because the helpers we shell out to (undervolt,
    amdctl) report failures on stderr via logging - without merging, a failed
    run looked like a successful one with empty output."""

    finished = pyqtSignal(str)  # Emits the full output when done

    def __init__(self):
        super().__init__()
        self.process = QProcess()
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._handle_output)
        self.process.finished.connect(self._on_finished)
        self.output = ""  # Store output here
        self.exitCode = None  # None until the process has run

    def run(self, cmd, args):
        self.output = ""  # Reset output
        self.exitCode = None
        self.process.start(cmd, args)
        self.process.waitForFinished()
        self.exitCode = self.process.exitCode()

    def _handle_output(self):
        new_output = bytes(self.process.readAllStandardOutput()).decode()
        self.output += new_output  # Append to stored output

    def _on_finished(self):
        self.exitCode = self.process.exitCode()
        self.finished.emit(self.output)  # Emit the full output

    def close(self):
        self.process.close()
