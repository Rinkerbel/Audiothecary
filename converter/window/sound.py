"""Plays a book from any place, and knows exactly where it is."""

from PySide6.QtCore import QObject, QTimer, Signal

from converter.audio.stream import Stream

try:
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
except ImportError:             # Linux without the sound library of the system
    QAudioSink = None

BUFFER = 0.4        # seconds that the system gets ahead, so that a busy window does not make the sound stutter
NOTHING = "No device that plays sound was found."
MISSING = "PySide6-Addons or a sound library of the system is missing."


def open_sink():
    """(sink, rate, channels), or None if there is nothing that plays sound."""
    if QAudioSink is None:
        return None
    device = QMediaDevices.defaultAudioOutput()
    if device.isNull():
        return None
    form = device.preferredFormat()
    form.setSampleFormat(QAudioFormat.Int16)
    if form.channelCount() > 2:
        form.setChannelCount(2)
    if not device.isFormatSupported(form):
        return None
    sink = QAudioSink(device, form)
    sink.setBufferSize(form.bytesForDuration(round(BUFFER * 1e6)))
    return sink, form.sampleRate(), form.channelCount()


class Sound(QObject):
    """moved gives the place in seconds, a few times a second. ended comes with a problem or an empty text, but not
    after stop()."""

    moved = Signal(float)
    ended = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sink = self.stream = self.device = None
        self.start, self.written = 0, 0
        self.timer = QTimer(self, interval=40, timeout=self._feed)

    @property
    def playing(self):
        return self.stream is not None

    @property
    def place(self):
        """What is heard now: what the system got, without what still waits there."""
        if not self.stream:
            return self.start
        waiting = max(0, self.sink.bufferSize() - self.sink.bytesFree())
        return self.start + max(0, self.written - waiting) / self.stream.second

    def play(self, book, tools, start, until=None):
        self.stop()
        found = open_sink()
        if not found:
            self.ended.emit(NOTHING if QAudioSink else MISSING)
            return
        self.sink, rate, channels = found
        self.start, self.written = start, 0
        self.stream = Stream(book, start, tools, rate, channels, until)
        self.device = self.sink.start()
        self.timer.start()

    def _feed(self):
        # The names, because in some versions of Qt these are not the same enums as those of QAudio.
        if not self.stream:
            return
        if self.device is None or self.sink.error().name not in ("NoError", "UnderrunError"):
            self._end("The sound device stopped.")
            return
        if (free := self.sink.bytesFree()) > 0 and (piece := self.stream.read(free)):
            self.written += max(0, self.device.write(piece))
        self.moved.emit(self.place)
        if self.stream and self.stream.finished and (
                self.stream.problem or self.sink.bytesFree() >= self.sink.bufferSize()
                or self.sink.state().name == "IdleState"):
            self._end(self.stream.problem)

    def _end(self, problem):
        self.stop()
        self.ended.emit(problem)

    def stop(self):
        """Gives the place where it stopped."""
        place = self.place
        self.timer.stop()
        if self.stream:
            self.stream.stop()
        if self.sink:
            self.sink.reset()
        self.sink = self.stream = self.device = None
        self.start = place
        return place
