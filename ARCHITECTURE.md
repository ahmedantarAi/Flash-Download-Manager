> **Archival Notice (v1.0 Historical Specification):** This document is the original v1.0 ("IDM For Me") implementation blueprint retained for historical reference. The current **v3.0.0 Flash Download Manager (FlashDM)** codebase has evolved beyond this spec and includes the authenticated local HTTP bridge (`idm/core/bridge.py`), Chrome Manifest V3 extension (`extension/`), 16x Turbo `aria2c` segmented engine (`idm/core/segmented_engine.py`), and additional UI widgets (`queue_panel.py`, `sidebar.py`, `playlist_dialog.py`, `shutdown_dialog.py`). YouTube engine tests live at `tests/unit/test_youtube_engine.py` (rather than `tests/integration/test_youtube_engine.py`). See [README.md](README.md) for current usage and build instructions.

# IDM For Me — Implementation Specification (`ARCHITECTURE.md`)

> **Audience:** the Senior Software Engineer / coding agent building this application from scratch.
> **Status:** Authoritative. If something is specified here, implement it exactly. If something is *not* specified, choose the simplest option consistent with the rules in §0.
> **Target host (verified):** Windows, Python 3.13.7. `ffmpeg` is **not** on `PATH` yet, so the ffmpeg-missing code paths have to work from day one.

---

## 0. Architectural Principles (non-negotiable)

| # | Principle | Consequence |
|---|-----------|-------------|
| P1 | **Layered, one-directional dependencies** | `gui → core → utils`. `core` never imports `gui` or `tkinter`. `utils` imports nothing from the project except `utils`. |
| P2 | **Tk is single-threaded** | Only the Tk main thread touches widgets. Workers never call any Tk/CTk API, not even `after()`. |
| P3 | **One event contract** | Both engines emit the same immutable `DownloadEvent` objects. The GUI never knows which engine is running. |
| P4 | **Engines are pure and synchronous** | An engine's `run()` blocks, reports through a callback, and raises typed `DownloadError`s. Threading belongs to `DownloadManager` and nothing else. |
| P5 | **Fail loud, fail typed** | Every failure is mapped to an `ErrorCode` plus a human-readable message. No raw tracebacks reach the UI. |
| P6 | **Testable without a GUI or network** | Format selection, filename resolution, error classification, speed math and ffmpeg discovery are pure functions with unit tests. |

---

## A. Modular Project Layout

```
IDM For Me/
├── main.py                       # Entry point: bootstraps logging, settings, tool discovery, launches GUI
├── requirements.txt              # Runtime deps (pinned)
├── requirements-dev.txt          # Test/lint deps
├── pyproject.toml                # Tool config only (pytest, ruff); not a packaged distribution
├── README.md                     # User-facing install/run instructions (incl. ffmpeg + Deno install)
├── ARCHITECTURE.md               # This document
├── bin/                          # OPTIONAL: user may drop ffmpeg.exe / ffprobe.exe / deno.exe here (git-ignored)
├── idm/
│   ├── __init__.py               # __version__ = "1.0.0"
│   ├── config.py                 # Immutable constants (chunk sizes, timeouts, retry policy, UI tick)
│   ├── core/
│   │   ├── __init__.py
│   │   ├── models.py             # Enums + frozen dataclasses: DownloadRequest, DownloadEvent, ProgressSnapshot, ...
│   │   ├── errors.py             # ErrorCode enum, DownloadError exception hierarchy
│   │   ├── cancellation.py       # CancelToken (wraps threading.Event)
│   │   ├── progress.py           # ProgressTracker (speed/ETA math) + EventThrottler
│   │   ├── engine_base.py        # BaseEngine ABC + EventSink type alias
│   │   ├── format_selector.py    # Pure: VideoOptions/AudioOptions -> yt-dlp format/format_sort/postprocessors
│   │   ├── ytdlp_errors.py       # Pure: yt-dlp exception -> DownloadError classification
│   │   ├── youtube_engine.py     # YouTubeEngine(BaseEngine) — yt-dlp + ffmpeg
│   │   ├── direct_engine.py      # DirectEngine(BaseEngine) — requests streaming, resume, retry
│   │   └── manager.py            # DownloadManager: worker thread, job queue, event queue, cancellation
│   ├── gui/
│   │   ├── __init__.py
│   │   ├── theme.py              # Colours, fonts, paddings, status severity colours
│   │   ├── app_window.py         # AppWindow(ctk.CTk): composes panels, owns the event pump
│   │   ├── controller.py         # AppController: UI state machine, translates UI intent <-> manager calls/events
│   │   ├── view_models.py        # UiState enum, ProgressViewModel (pre-formatted strings for widgets)
│   │   └── widgets/
│   │       ├── __init__.py
│   │       ├── url_panel.py      # URL entry + Paste + Clear
│   │       ├── destination_panel.py  # Read-only path entry + Browse + Open folder
│   │       ├── mode_panel.py     # Segmented: Video | Audio (MP3) | Direct Link
│   │       ├── options_panel.py  # Quality, FPS, Container, MP3 bitrate (mode-dependent visibility)
│   │       ├── progress_panel.py # Progress bar, percent, size, speed, ETA, stage
│   │       └── status_bar.py     # Status label (severity coloured) + tool status badges (ffmpeg / JS runtime)
│   └── utils/
│       ├── __init__.py
│       ├── tool_locator.py       # ffmpeg / ffprobe / JS-runtime discovery + validation
│       ├── filenames.py          # Content-Disposition parsing, sanitisation, unique path allocation
│       ├── formatting.py         # human_bytes, human_speed, human_eta
│       ├── url_tools.py          # URL validation, YouTube detection, direct-file heuristics
│       ├── settings_store.py     # JSON-persisted user settings (platformdirs)
│       └── logging_setup.py      # Rotating file log + console
└── tests/
    ├── conftest.py
    ├── unit/
    │   ├── test_format_selector.py
    │   ├── test_filenames.py
    │   ├── test_formatting.py
    │   ├── test_progress.py
    │   ├── test_tool_locator.py
    │   ├── test_ytdlp_errors.py
    │   ├── test_url_tools.py
    │   ├── test_settings_store.py
    │   └── test_youtube_engine.py   # unit & mocked tests (+ @pytest.mark.network test)
    └── integration/
        ├── local_http_server.py  # Fixture: threaded HTTP server supporting Range / no-Content-Length / drop-after-N
        ├── test_direct_engine.py
        └── test_manager.py
```

### A.1 Module Responsibilities & Interfaces

Every signature below is the required public interface. Private helpers are up to the implementer.

#### `idm/config.py` — constants (no logic)

```python
APP_NAME: Final = "IDM For Me"
APP_AUTHOR: Final = "IDMForMe"
DEFAULT_CHUNK_SIZE: Final = 1 * 1024 * 1024        # 1 MiB
MAX_CHUNK_SIZE: Final = 4 * 1024 * 1024            # 4 MiB (upper bound, adaptive)
HTTP_CONNECT_TIMEOUT_S: Final = 10.0
HTTP_READ_TIMEOUT_S: Final = 30.0
DIRECT_MAX_RETRIES: Final = 5
YTDLP_ENGINE_MAX_ATTEMPTS: Final = 3               # outer retry wrapper (network errors only)
BACKOFF_BASE_S: Final = 1.0
BACKOFF_CAP_S: Final = 30.0
PROGRESS_EMIT_INTERVAL_S: Final = 0.1              # max 10 PROGRESS events/s per task
SPEED_WINDOW_S: Final = 3.0                        # sliding window for speed calc
UI_POLL_INTERVAL_MS: Final = 50
UI_MAX_EVENTS_PER_TICK: Final = 200
TOOL_PROBE_TIMEOUT_S: Final = 5.0
SHUTDOWN_JOIN_TIMEOUT_S: Final = 5.0
MAX_FILENAME_LEN: Final = 180                      # chars, before extension handling
USER_AGENT: Final = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 IDMForMe/1.0"
```

#### `idm/core/models.py` — data contracts

```python
class DownloadMode(StrEnum):   VIDEO = "video"; AUDIO = "audio"; DIRECT = "direct"
class Resolution(IntEnum):     P360 = 360; P480 = 480; P720 = 720; P1080 = 1080; P1440 = 1440; P2160 = 2160
class FrameRate(IntEnum):      FPS30 = 30; FPS60 = 60
class Container(StrEnum):      MP4 = "mp4"; MKV = "mkv"
class Mp3Bitrate(IntEnum):     K128 = 128; K192 = 192; K256 = 256; K320 = 320

class TaskState(StrEnum):
    QUEUED = "queued"; RESOLVING = "resolving"; DOWNLOADING = "downloading"
    POSTPROCESSING = "postprocessing"; COMPLETED = "completed"; FAILED = "failed"; CANCELLED = "cancelled"

class Stage(StrEnum):           # finer-grained, human-facing sub-state
    RESOLVING = "Resolving…"            # metadata extraction / HTTP probe
    DOWNLOADING = "Downloading"         # direct, or single-stream yt-dlp
    DOWNLOADING_VIDEO = "Downloading video stream"
    DOWNLOADING_AUDIO = "Downloading audio stream"
    MERGING = "Merging streams (ffmpeg)"
    CONVERTING = "Converting to MP3 (ffmpeg)"
    EMBEDDING = "Embedding metadata"
    FINALIZING = "Finalizing"
    RETRYING = "Retrying"

class EventKind(StrEnum):
    STATE = "state"         # TaskState transition (carries state + stage)
    PROGRESS = "progress"   # throttled telemetry
    METADATA = "metadata"   # title / resolved filename / selected format known
    WARNING = "warning"     # non-fatal (e.g. resolution fallback)
    LOG = "log"             # debug text; GUI ignores unless debug enabled

@dataclass(frozen=True, slots=True)
class VideoOptions:
    resolution: Resolution = Resolution.P1080
    fps: FrameRate = FrameRate.FPS30
    container: Container = Container.MP4

@dataclass(frozen=True, slots=True)
class AudioOptions:
    bitrate: Mp3Bitrate = Mp3Bitrate.K320
    embed_metadata: bool = True
    embed_thumbnail: bool = True

@dataclass(frozen=True, slots=True)
class DownloadRequest:
    url: str
    destination: Path                    # must exist & be writable (validated by controller)
    mode: DownloadMode
    video: VideoOptions = VideoOptions()
    audio: AudioOptions = AudioOptions()
    task_id: str = field(default_factory=lambda: uuid4().hex[:12])

@dataclass(frozen=True, slots=True)
class ProgressSnapshot:
    downloaded_bytes: int
    total_bytes: int | None              # None => unknown (indeterminate UI)
    total_is_estimate: bool              # True when derived from yt-dlp filesize_approx
    percent: float | None                # 0.0–100.0, None when total unknown
    speed_bps: float | None              # bytes/second, None until ≥ 2 samples
    eta_seconds: float | None            # None when total or speed unknown
    stream_index: int = 1                # 1-based, for multi-stream yt-dlp downloads
    stream_count: int = 1

@dataclass(frozen=True, slots=True)
class MediaInfo:
    title: str | None = None
    filename: str | None = None          # final basename once known
    selected_height: int | None = None
    selected_fps: float | None = None
    selected_vcodec: str | None = None
    selected_acodec: str | None = None

@dataclass(frozen=True, slots=True)
class ErrorInfo:
    code: "ErrorCode"
    user_message: str                    # short, actionable, shown in status label
    detail: str | None = None            # technical text, logged + shown in "Details" tooltip
    retryable: bool = False

@dataclass(frozen=True, slots=True)
class DownloadEvent:
    task_id: str
    kind: EventKind
    timestamp: float                     # time.monotonic()
    state: TaskState | None = None
    stage: Stage | None = None
    progress: ProgressSnapshot | None = None
    media: MediaInfo | None = None
    message: str | None = None           # WARNING/LOG text, or human summary for STATE
    error: ErrorInfo | None = None       # only on STATE=FAILED
    output_path: Path | None = None      # only on STATE=COMPLETED
```

**Invariants:**
- Every task emits exactly **one** terminal `STATE` event (`COMPLETED`, `FAILED` or `CANCELLED`), and it is always the last event for that task.
- `COMPLETED` always carries `output_path`, which must exist on disk.
- `FAILED` always carries `error`.

#### `idm/core/errors.py`

```python
class ErrorCode(StrEnum):
    INVALID_URL; UNSUPPORTED_URL; PLAYLIST_NOT_SUPPORTED; LIVE_NOT_SUPPORTED
    VIDEO_UNAVAILABLE; PRIVATE_VIDEO; AGE_RESTRICTED; MEMBERS_ONLY; GEO_BLOCKED; BOT_CHECK
    NO_FORMATS
    NETWORK; TIMEOUT; HTTP_CLIENT_ERROR; HTTP_SERVER_ERROR; INCOMPLETE_DOWNLOAD
    DISK_FULL; PERMISSION_DENIED; DESTINATION_INVALID
    FFMPEG_MISSING; FFMPEG_FAILED; JS_RUNTIME_MISSING
    CANCELLED; UNKNOWN

class DownloadError(Exception):
    def __init__(self, code: ErrorCode, user_message: str, *, detail: str | None = None,
                 retryable: bool = False, cause: BaseException | None = None) -> None: ...
    def to_info(self) -> ErrorInfo: ...

class DownloadCancelledError(DownloadError):   # code fixed to CANCELLED
    def __init__(self) -> None: ...
```

`RETRYABLE_CODES = {NETWORK, TIMEOUT, HTTP_SERVER_ERROR, INCOMPLETE_DOWNLOAD}`.

#### `idm/core/cancellation.py`

```python
class CancelToken:
    def __init__(self) -> None: ...                # wraps threading.Event
    def cancel(self) -> None: ...                  # idempotent, thread-safe
    @property
    def is_cancelled(self) -> bool: ...
    def raise_if_cancelled(self) -> None: ...      # raises DownloadCancelledError
    def wait(self, timeout: float) -> bool: ...    # interruptible sleep for backoff; True if cancelled
```

Backoff sleeps **must** use `token.wait(delay)` rather than `time.sleep`, so Cancel works immediately.

#### `idm/core/progress.py`

```python
class ProgressTracker:
    """Sliding-window speed + ETA. Not thread-safe; owned by a single engine run."""
    def __init__(self, window_s: float = SPEED_WINDOW_S, clock: Callable[[], float] = time.monotonic) -> None: ...
    def reset(self, initial_bytes: int = 0) -> None: ...    # call on resume/retry
    def update(self, downloaded_bytes: int, total_bytes: int | None, *, total_is_estimate: bool = False,
               stream_index: int = 1, stream_count: int = 1) -> ProgressSnapshot: ...
```
- Samples are kept in a `deque[(t, bytes)]` and pruned to `window_s`. `speed = Δbytes / Δt` over the window, which needs at least 2 samples and `Δt ≥ 0.25 s`, otherwise `None`.
- `eta = (total - downloaded) / speed` when both are known and `speed > 0`.
- `percent = min(100.0, downloaded / total * 100)` when `total` is greater than 0.
- **Override rule:** for yt-dlp, the engine may pass yt-dlp's own `speed`/`eta` via `update_external(...)` (same return type). Prefer yt-dlp's values when they are not `None`, since yt-dlp already accounts for fragments.

```python
    def update_external(self, downloaded: int, total: int | None, speed: float | None, eta: float | None,
                        *, total_is_estimate: bool, stream_index: int, stream_count: int) -> ProgressSnapshot: ...

class EventThrottler:
    def __init__(self, interval_s: float = PROGRESS_EMIT_INTERVAL_S, clock=time.monotonic) -> None: ...
    def should_emit(self, *, force: bool = False) -> bool: ...  # True if force or interval elapsed
```
`force=True` is used for the first and final progress tick of each stream (100%).

#### `idm/core/engine_base.py`

```python
EventSink = Callable[[DownloadEvent], None]    # MUST be thread-safe & non-blocking (manager supplies queue.put_nowait)

class BaseEngine(ABC):
    def __init__(self, request: DownloadRequest, sink: EventSink, cancel: CancelToken, tools: "ToolStatus") -> None: ...
    @abstractmethod
    def run(self) -> Path:
        """Blocking. Returns final output path. Raises DownloadError (incl. DownloadCancelledError).
        MUST NOT emit terminal STATE events — the manager does that."""
    # Protected helpers (implemented in base):
    def _emit_state(self, state: TaskState, stage: Stage, message: str | None = None) -> None: ...
    def _emit_progress(self, snap: ProgressSnapshot, stage: Stage, *, force: bool = False) -> None: ...  # throttled
    def _emit_metadata(self, media: MediaInfo) -> None: ...
    def _emit_warning(self, message: str) -> None: ...
```

#### `idm/core/manager.py` — the only place threads are created

```python
class DownloadManager:
    def __init__(self, tools: ToolStatus, settings: Settings,
                 engine_factory: Callable[[DownloadRequest, EventSink, CancelToken, ToolStatus], BaseEngine] | None = None) -> None: ...
    @property
    def events(self) -> "queue.Queue[DownloadEvent]": ...   # GUI drains this
    def submit(self, request: DownloadRequest) -> str: ...  # returns task_id; emits STATE=QUEUED synchronously
    def cancel(self, task_id: str) -> None: ...             # idempotent; unknown id is a no-op
    def cancel_all(self) -> None: ...
    def is_busy(self) -> bool: ...
    def shutdown(self, timeout: float = SHUTDOWN_JOIN_TIMEOUT_S) -> None: ...  # cancel_all + sentinel + join
```
- `engine_factory` defaults to `default_engine_factory` (`VIDEO`/`AUDIO` → `YouTubeEngine`, `DIRECT` → `DirectEngine`). It can be injected so tests can use fake engines.
- See §C for the threading model.

#### `idm/core/youtube_engine.py`, `idm/core/direct_engine.py`
Both are `BaseEngine` subclasses. Details are in §B.3 and §B.4.

#### `idm/core/format_selector.py` (pure)

```python
@dataclass(frozen=True, slots=True)
class YtdlpFormatPlan:
    format: str
    format_sort: list[str]
    merge_output_format: str | None
    postprocessors: list[dict[str, Any]]
    extra_opts: dict[str, Any]          # e.g. {"writethumbnail": True}

def build_video_plan(opts: VideoOptions) -> YtdlpFormatPlan: ...
def build_audio_plan(opts: AudioOptions) -> YtdlpFormatPlan: ...
def describe_selection(info: dict[str, Any]) -> MediaInfo: ...   # reads requested_formats / top-level keys
def fallback_warning(requested: VideoOptions, selected: MediaInfo) -> str | None: ...
```

#### `idm/core/ytdlp_errors.py` (pure)

```python
def classify_ytdlp_exception(exc: BaseException) -> DownloadError: ...
```

#### `idm/utils/tool_locator.py`

```python
class ToolSource(StrEnum): SETTINGS = "settings"; BUNDLED = "bundled"; PATH = "path"; COMMON_DIR = "common_dir"; IMAGEIO = "imageio-ffmpeg"

@dataclass(frozen=True, slots=True)
class ToolInfo:
    name: str                     # "ffmpeg" | "ffprobe" | "deno" | "node"
    path: Path | None
    version: str | None
    source: ToolSource | None
    @property
    def available(self) -> bool: ...

@dataclass(frozen=True, slots=True)
class ToolStatus:
    ffmpeg: ToolInfo
    ffprobe: ToolInfo
    js_runtime: ToolInfo          # deno preferred, node fallback
    @property
    def ffmpeg_location(self) -> str | None: ...   # value for yt-dlp "ffmpeg_location" (directory if ffprobe co-located, else exe path)
    @property
    def can_merge(self) -> bool: ...               # ffmpeg available
    @property
    def can_extract_audio(self) -> bool: ...       # ffmpeg available
    def warnings(self) -> list[str]: ...           # user-facing warning lines

def locate_tools(settings_override: str | None = None, *, app_root: Path) -> ToolStatus: ...
def probe_executable(path: Path, version_args: Sequence[str] = ("-version",)) -> str | None: ...
```

#### `idm/utils/filenames.py` (pure)

```python
def parse_content_disposition(header: str | None) -> str | None: ...     # RFC 6266 + RFC 5987 filename*
def filename_from_url(url: str) -> str | None: ...                        # last non-empty path segment, percent-decoded
def extension_for_content_type(content_type: str | None) -> str: ...      # ".bin" fallback
def sanitize_filename(name: str, max_len: int = MAX_FILENAME_LEN) -> str: ...
def resolve_direct_filename(final_url: str, headers: Mapping[str, str], now: datetime | None = None) -> str: ...
def allocate_unique_path(directory: Path, filename: str) -> Path: ...     # "name (1).ext", "name (2).ext", ...
def part_path(final_path: Path) -> Path: ...                              # final_path + ".part"
```

#### `idm/utils/formatting.py` (pure)

```python
def human_bytes(n: int | float | None) -> str: ...     # "—" for None; binary units: "512.0 KiB", "1.25 GiB"
def human_speed(bps: float | None) -> str: ...         # "3.4 MiB/s" | "—"
def human_eta(seconds: float | None) -> str: ...       # "45s" | "3m 05s" | "1h 02m" | "—"
def human_size_pair(done: int, total: int | None, estimate: bool) -> str: ...  # "120.0 MiB / ~512.0 MiB"
```

#### `idm/utils/url_tools.py` (pure)

```python
def normalize_url(raw: str) -> str: ...                 # strip whitespace/quotes; prepend https:// if scheme missing and looks like a host
def is_valid_http_url(url: str) -> bool: ...            # scheme in {http, https} and netloc present
def is_youtube_url(url: str) -> bool: ...               # youtube.com, www./m./music. youtube.com, youtu.be, youtube-nocookie.com
def is_playlist_only_url(url: str) -> bool: ...         # youtube.com/playlist?list=... (no v=)
def looks_like_direct_file(url: str) -> bool: ...       # path ends with known file extension (mp3, mp4, zip, exe, iso, pdf, ...)
def suggest_mode(url: str) -> DownloadMode | None: ...  # used for a non-binding UI hint
```

#### `idm/utils/settings_store.py`

```python
@dataclass(slots=True)
class Settings:
    download_dir: str = str(Path.home() / "Downloads")
    mode: str = "video"
    resolution: int = 1080
    fps: int = 30
    container: str = "mp4"
    mp3_bitrate: int = 320
    ffmpeg_path: str | None = None            # manual override
    cookies_from_browser: str | None = None   # e.g. "chrome", "firefox", "edge" (age-restricted content)
    chunk_size: int = DEFAULT_CHUNK_SIZE
    window_geometry: str | None = None

class SettingsStore:
    def __init__(self, path: Path | None = None) -> None: ...   # default: platformdirs.user_config_path(APP_NAME, APP_AUTHOR)/"settings.json"
    def load(self) -> Settings: ...          # missing/corrupt file -> defaults (corrupt file renamed to .bak, logged)
    def save(self, settings: Settings) -> None: ...   # atomic: write tmp + os.replace
```
Unknown keys are ignored. Out-of-range values are replaced with their default.

#### `idm/utils/logging_setup.py`

```python
def configure_logging(debug: bool = False) -> Path: ...   # returns log file path
```
Uses a `RotatingFileHandler` (1 MiB × 3) under `platformdirs.user_log_path(APP_NAME, APP_AUTHOR)`, plus a console handler. Format: `%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s`. The thread name matters because it makes cross-thread bugs diagnosable.

#### `idm/gui/*` — see §C.4 and Milestone 3 for widget contracts.

```python
class AppController:
    def __init__(self, window: "AppWindow", manager: DownloadManager, settings_store: SettingsStore,
                 settings: Settings, tools: ToolStatus) -> None: ...
    def on_start_clicked(self) -> None: ...
    def on_cancel_clicked(self) -> None: ...
    def on_mode_changed(self, mode: DownloadMode) -> None: ...
    def on_browse_clicked(self) -> None: ...
    def on_open_folder_clicked(self) -> None: ...
    def on_url_changed(self, text: str) -> None: ...   # mode suggestion hint only
    def handle_event(self, event: DownloadEvent) -> None: ...
    def on_close_requested(self) -> None: ...
```

#### `main.py`

```python
def main() -> int:
    log_path = configure_logging(debug="--debug" in sys.argv)
    store = SettingsStore(); settings = store.load()
    tools = locate_tools(settings.ffmpeg_path, app_root=Path(__file__).resolve().parent)
    manager = DownloadManager(tools, settings)
    window = AppWindow()
    controller = AppController(window, manager, store, settings, tools)
    window.bind_controller(controller)
    window.start_event_pump(manager.events, controller.handle_event)
    window.mainloop()
    return 0

if __name__ == "__main__":
    sys.exit(main())
```
On Windows, call `ctypes.windll.shcore.SetProcessDpiAwareness(1)` inside a `try` before creating the window (CustomTkinter also handles scaling, so ignore failures).

---

## B. Technical Specifications & Dependencies

### B.1 Dependencies

Minimum Python is **3.11**, because the design uses `StrEnum` and `slots=True` dataclasses. The reference interpreter is **3.13**.

`requirements.txt`:
```text
yt-dlp[default]==2026.10.21     # [default] pulls yt-dlp-ejs (YouTube JS challenge solver), certifi, brotli, websockets, etc.
yt-dlp-ejs==0.8.0               # explicit pin so the solver version is reproducible
customtkinter==5.2.2            # see note below
requests==2.34.2
platformdirs==4.13.5
imageio-ffmpeg==0.6.0           # OPTIONAL fallback ffmpeg binary (no ffprobe); keep, it is a last-resort only
```

`requirements-dev.txt`:
```text
-r requirements.txt
pytest==9.1.1
pytest-timeout>=2.3
ruff>=0.7
```

> [!IMPORTANT]
> **CustomTkinter pin:** PyPI now has `customtkinter 6.0.0`. This spec is written against the stable **5.2.x API** (`CTkSegmentedButton`, `CTkOptionMenu`, `CTkProgressBar.configure(mode="indeterminate")`, `.start()`, `.stop()`). Pin `5.2.2`. Upgrading to 6.x is a separate, later task.

> [!IMPORTANT]
> **yt-dlp churn:** YouTube changes often. `yt-dlp` must be updatable without code changes. The README must document `pip install -U "yt-dlp[default]"`. Never patch or vendor yt-dlp internals. Use only the public `YoutubeDL` options and hooks listed here.

**External (non-pip) runtime tools:**

| Tool | Required for | Install hint shown to user (Windows / macOS / Linux) |
|------|--------------|------------------------------------------------------|
| `ffmpeg` (+ `ffprobe`) | Merging >720p video+audio, MP3 extraction, metadata/thumbnail embed | `winget install Gyan.FFmpeg` / `brew install ffmpeg` / `sudo apt install ffmpeg` |
| `deno` (preferred) or `node` | yt-dlp's YouTube JS challenge solving (EJS). Without it, many YouTube formats are missing or downloads fail | `winget install DenoLand.Deno` / `brew install deno` / `curl -fsSL https://deno.land/install.sh \| sh` |

### B.2 Tool Discovery (`tool_locator.locate_tools`)

**Executable names:** use `ffmpeg.exe`/`ffprobe.exe`/`deno.exe`/`node.exe` on Windows (`os.name == "nt"`), and bare names elsewhere.

**Search order for ffmpeg.** The first candidate that passes validation wins:

1. **Settings override** (`settings.ffmpeg_path`): this can be a file *or* a directory containing the executable.
2. **Bundled:** `<app_root>/bin/`.
3. **PATH:** `shutil.which("ffmpeg")`.
4. **Common install directories** (only those that exist are checked):
   - Windows: `%LOCALAPPDATA%\Microsoft\WinGet\Links`, `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin` (glob), `C:\ffmpeg\bin`, `%ProgramFiles%\ffmpeg\bin`, `%USERPROFILE%\scoop\shims`, `C:\ProgramData\chocolatey\bin`.
   - macOS: `/opt/homebrew/bin`, `/usr/local/bin`, `/opt/local/bin`.
   - Linux: `/usr/bin`, `/usr/local/bin`, `/snap/bin`.
5. **imageio-ffmpeg:** `imageio_ffmpeg.get_ffmpeg_exe()`, wrapped in `try/except Exception` because the import or download may fail. This source provides **ffmpeg only**.

**ffprobe:** look in the directory where ffmpeg was found first, then repeat steps 1–4 for `ffprobe`.

**JS runtime:** search steps 2–4 for `deno`, then for `node`. The Windows common dirs for Deno add `%USERPROFILE%\.deno\bin`.

**Validation (`probe_executable`):**
```python
subprocess.run([str(path), *version_args], capture_output=True, text=True,
               timeout=TOOL_PROBE_TIMEOUT_S, check=False,
               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
```
A candidate is valid when `returncode == 0` and stdout matches:
- ffmpeg/ffprobe: `r"^(ffmpeg|ffprobe) version (\S+)"`
- deno: `r"^deno (\S+)"` with `version_args=("--version",)`
- node: `r"^v(\S+)"` with `("--version",)`

Catch `OSError`, `subprocess.TimeoutExpired` and `PermissionError`, then move to the next candidate. **Never raise from `locate_tools`.**

**`ToolStatus.ffmpeg_location`:**
- If ffmpeg and ffprobe share a directory, return that directory. yt-dlp then finds both.
- Otherwise return the ffmpeg executable path.
- Return `None` if ffmpeg is missing.

**Fallback handling & user-facing warnings:**

| Condition | Behaviour |
|-----------|-----------|
| ffmpeg missing | Status bar shows a red **"ffmpeg not found"** badge, with a tooltip containing the install hint. On startup the status label shows a one-time warning. **Audio (MP3)** mode is blocked: Start shows an `FFMPEG_MISSING` error dialog. **Video** mode is allowed in *degraded mode*: the plan switches to progressive single-file formats only (`b[height<=H]/b`, which is usually ≤ 360p on YouTube today), and a WARNING event says: *"ffmpeg not found — limited to pre-merged formats (often 360p). Install ffmpeg for HD."* **Direct** mode is unaffected. |
| ffmpeg found but ffprobe missing (e.g. imageio source) | Amber badge **"ffmpeg (limited)"**. Downloads proceed. yt-dlp logs a warning that is relayed as a WARNING event. |
| JS runtime missing | Amber badge **"JS runtime not found"**. Video/Audio are still allowed. On YouTube failures with `NO_FORMATS`/`BOT_CHECK`, the error message appends the Deno install hint. |
| Settings override invalid | Log a warning, ignore it, continue the search. The status label says: "Configured ffmpeg path is invalid; using auto-detected ffmpeg." |

Tool discovery runs once at startup, on the main thread. The maximum cost is a few `-version` probes, roughly 5 s in the worst case. Clicking a status-bar badge triggers "Re-check tools", which re-runs `locate_tools` on a short-lived worker thread. That thread must **not** call Tk (that includes `after()`). It puts a `ToolsUpdated(status)` message on the shared UI event queue instead (see §C.2, `UiMessage` union), and the main thread picks it up from there.

### B.3 YouTube Engine (`YouTubeEngine`)

#### B.3.1 Format plans (`format_selector`)

Let `H = opts.resolution` and `F = opts.fps`.

**Video plan (ffmpeg available):**
```python
format = (
    f"bv*[height<={H}][fps<={F + 5}]+ba/"      # best video within both caps + best audio
    f"bv*[height<={H}]+ba/"                    # relax fps cap
    f"b[height<={H}]/"                         # progressive within height cap
    f"bv*+ba/b"                                # absolute fallback: anything (handled by warning)
)
format_sort = [f"res:{H}", f"fps:{F}", "hdr:SDR", "vcodec:avc1" if H <= 1080 else "vcodec", "acodec:m4a" if container==MP4 else "acodec", "size", "br"]
merge_output_format = opts.container.value     # "mp4" | "mkv"
postprocessors = [{"key": "FFmpegMetadata", "add_metadata": True}]
```
Rationale:
- `res:H` in `format_sort` means "prefer the largest ≤ H, else the smallest > H". Combined with the filtered selectors, this gives **graceful downward fallback**.
- `fps:F` prefers ≤ F. For 60 it prefers 60 and falls back to 30. For 30 it avoids 60 when a 30 fps variant exists.
- The `+5` absorbs 29.97/30.0/25 variance.
- Prefer AVC1/M4A at ≤ 1080p so MP4 output plays everywhere. At 1440p/4K, YouTube only serves VP9/AV1. These merge into MP4 fine with ffmpeg, but the UI tooltip recommends MKV.
- `hdr:SDR` avoids surprise HDR files that look washed-out in non-HDR players.

**Video plan (ffmpeg missing, degraded):** `format = f"b[height<={H}]/b"`, `format_sort = [f"res:{H}"]`, no `merge_output_format`, no postprocessors.

**Audio plan:**
```python
format = "bestaudio/best"
format_sort = ["acodec:opus", "abr"]       # best source quality before transcoding
postprocessors = [
    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(opts.bitrate.value)},  # "320" => CBR 320k
    *([{"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
       {"key": "EmbedThumbnail", "already_have_thumbnail": False}] if opts.embed_thumbnail else []),
    *([{"key": "FFmpegMetadata", "add_metadata": True}] if opts.embed_metadata else []),
]
extra_opts = {"writethumbnail": opts.embed_thumbnail}
```
Order matters: ExtractAudio → EmbedThumbnail → Metadata. This matches yt-dlp's CLI ordering, so tags and cover art end up in the final MP3.

**`fallback_warning(requested, selected)`:**
- Returns `"Requested {H}p is not available; downloading {h}p instead."` when `selected_height < H`.
- Returns `"60 fps not available at {h}p; downloading {fps:.0f} fps."` when `F == 60` and `selected_fps < 50`.
- Otherwise returns `None`.

#### B.3.2 YoutubeDL options (exact)

```python
ydl_opts = {
    "format": plan.format,
    "format_sort": plan.format_sort,
    "merge_output_format": plan.merge_output_format,    # omit key if None
    "postprocessors": plan.postprocessors,
    **plan.extra_opts,
    "paths": {"home": str(request.destination)},
    "outtmpl": {"default": "%(title).150B [%(id)s].%(ext)s"},
    "windowsfilenames": True,
    "noplaylist": True,
    "overwrites": False,
    "continuedl": True,                 # resume .part files on retry
    "retries": 10,
    "fragment_retries": 10,
    "extractor_retries": 3,
    "file_access_retries": 3,
    "socket_timeout": 20,
    "concurrent_fragment_downloads": 4,
    "http_chunk_size": 10 * 1024 * 1024,  # mitigates throttling on DASH https formats
    "ffmpeg_location": tools.ffmpeg_location,  # omit key if None
    "quiet": True,
    "no_warnings": False,
    "noprogress": True,
    "color": "no_color",
    "logger": _YtdlpLogBridge(self),    # see below
    "progress_hooks": [self._on_progress],
    "postprocessor_hooks": [self._on_postprocess],
    "cookiesfrombrowser": (settings.cookies_from_browser,) if settings.cookies_from_browser else None,  # omit if None
}
```
- `_YtdlpLogBridge` has `debug`, `info`, `warning` and `error` methods.
  - `debug` messages starting with `"[debug] "` → `logging.debug` only.
  - `warning` → logged and emitted as a WARNING event. Dedupe identical messages per task, and suppress a known-noisy allowlist.
  - `error` → logged only. The exception path handles the UI.

#### B.3.3 `run()` algorithm

```
1. Validate: url valid (is_valid_http_url) else INVALID_URL; is_playlist_only_url -> PLAYLIST_NOT_SUPPORTED.
   Mode AUDIO and not tools.can_extract_audio -> FFMPEG_MISSING.
2. emit STATE(RESOLVING, Stage.RESOLVING)
3. with YoutubeDL(opts) as ydl:
     info = ydl.extract_info(url, download=False)           # resolves + selects formats; raises on private/age/etc.
     cancel.raise_if_cancelled()
     if info.get("_type") == "playlist": raise PLAYLIST_NOT_SUPPORTED
     if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}: raise LIVE_NOT_SUPPORTED
     media = describe_selection(info); emit METADATA(media)
     if (w := fallback_warning(...)): emit WARNING(w)
     self._stream_count = len(info.get("requested_formats") or [info])
     self._stream_totals = [f.get("filesize") or f.get("filesize_approx") for f in requested_formats]
     emit STATE(DOWNLOADING, first stage)
     ydl.process_ie_result(info, download=True)              # no second network extraction
4. Determine output path (first that exists):
     a) self._final_path captured from postprocessor hook (MoveFiles/finished -> info_dict["filepath"])
     b) info["requested_downloads"][-1]["filepath"]
     c) ydl.prepare_filename(info) with ext replaced by merge_output_format / "mp3"
   If none exist -> raise DownloadError(UNKNOWN, "Download finished but output file not found.")
5. return path
```
**Outer retry wrapper** (`run()` is wrapped by `_run_with_retries()`):
- On `DownloadError` with `retryable=True`, retry up to `YTDLP_ENGINE_MAX_ATTEMPTS`.
- Use backoff `min(CAP, BASE * 2**attempt) + random.uniform(0, 0.5)` via `cancel.wait()`.
- Emit `STATE(DOWNLOADING, Stage.RETRYING, "Connection lost — retrying (2/3)…")` before each retry.
- `.part` files are kept, so `continuedl` resumes the download.

#### B.3.4 Progress hook → `DownloadEvent` mapping

`_on_progress(d: dict)` runs **on the worker thread** (yt-dlp calls it synchronously):

```
cancel.raise_if_cancelled()   -> raises DownloadCancelledError; yt-dlp propagates exceptions from hooks.
                                 (Also acceptable: raise yt_dlp.utils.DownloadCancelled; classifier maps both to CANCELLED.)
status == "downloading":
    idx = stream index: track by d["info_dict"]["format_id"]; new format_id => idx += 1 (1-based)
    stage = DOWNLOADING if stream_count == 1 else (DOWNLOADING_VIDEO if vcodec != "none" else DOWNLOADING_AUDIO)
    downloaded = d.get("downloaded_bytes") or 0
    total = d.get("total_bytes") or d.get("total_bytes_estimate"); estimate = "total_bytes" not in d or d["total_bytes"] is None
    # Aggregate across streams for a single overall bar:
    agg_done  = sum(completed_stream_bytes) + downloaded
    agg_total = sum of known totals for all streams (use current stream's live total for this idx); None if any unknown and not estimable
    snap = tracker.update_external(agg_done, agg_total, d.get("speed"), d.get("eta"),
                                   total_is_estimate=estimate, stream_index=idx, stream_count=stream_count)
    emit PROGRESS (throttled)
status == "finished":
    completed_stream_bytes.append(d.get("total_bytes") or d.get("downloaded_bytes") or 0); emit PROGRESS(force=True)
status == "error":   log only (exception follows)
```
**Fragment downloads (HLS/DASH):** when `total_bytes` is missing but `fragment_index` and `fragment_count` are present, use `percent = fragment_index / fragment_count * 100` for that stream. Set `total_is_estimate=True` and use `total_bytes_estimate` for the size display.

`_on_postprocess(d: dict)`:
- `status == "started"`: emit `STATE(POSTPROCESSING, stage)`, where stage maps from `d["postprocessor"]`:
  - `Merger` → MERGING
  - `ExtractAudio` → CONVERTING
  - `EmbedThumbnail`/`Metadata`/`FFmpegMetadata` → EMBEDDING
  - `MoveFiles` → FINALIZING
  - anything else → FINALIZING
- While postprocessing, the GUI switches the progress bar to **indeterminate** mode, because ffmpeg gives no progress through this API.
- `status == "finished"`: record `self._final_path = Path(d["info_dict"]["filepath"])` when the key is present.
- Check `cancel.raise_if_cancelled()` at each hook.

> [!NOTE]
> A cancel during an ffmpeg merge only takes effect when the next hook fires (end of that postprocessor). That's acceptable. The UI shows "Cancelling…" until then.

#### B.3.5 Error classification (`classify_ytdlp_exception`)

yt-dlp wraps most failures in `yt_dlp.utils.DownloadError`, whose `.exc_info[1]` holds the original exception. Unwrap first, then classify **by type** before falling back to **message regex** (case-insensitive) on `str(exc)`:

| Order | Match | ErrorCode | User message | retryable |
|------|-------|-----------|--------------|-----------|
| 1 | `DownloadCancelledError` / `yt_dlp.utils.DownloadCancelled` | CANCELLED | "Download cancelled." | no |
| 2 | `yt_dlp.utils.UnsupportedError` or `Unsupported URL` | UNSUPPORTED_URL | "This URL is not supported." | no |
| 3 | `GeoRestrictedError` or `not available in your country` | GEO_BLOCKED | "This video is not available in your region." | no |
| 4 | `Private video` | PRIVATE_VIDEO | "This video is private." | no |
| 5 | `Sign in to confirm your age` / `age-restricted` / `inappropriate for some users` | AGE_RESTRICTED | "Age-restricted video. Set 'Cookies from browser' in Settings and sign in to YouTube in that browser." | no |
| 6 | `members-only` / `Join this channel` | MEMBERS_ONLY | "Members-only content cannot be downloaded without membership cookies." | no |
| 7 | `confirm you.?re not a bot` | BOT_CHECK | "YouTube requested bot verification. Use 'Cookies from browser' and ensure Deno is installed." | no |
| 8 | `Video unavailable` / `has been removed` / `This video is unavailable` / `account .* terminated` | VIDEO_UNAVAILABLE | "This video is unavailable or has been removed." | no |
| 9 | `Requested format is not available` / `No video formats found` | NO_FORMATS | "No downloadable formats found." (+ Deno hint if `js_runtime` missing) | no |
| 10 | `ffmpeg (is )?not (found\|installed)` / `ffprobe .* not found` | FFMPEG_MISSING | "ffmpeg is required for this download." | no |
| 11 | `PostProcessingError` / `Postprocessing:` / `Conversion failed` | FFMPEG_FAILED | "ffmpeg failed while processing the file." | no |
| 12 | `OSError` with `errno.ENOSPC` / `No space left` / Windows `winerror 112` | DISK_FULL | "Not enough disk space." | no |
| 13 | `PermissionError` / `Permission denied` / `winerror 5` | PERMISSION_DENIED | "Cannot write to the destination folder." | no |
| 14 | `HTTP Error 403` | HTTP_CLIENT_ERROR | "Access denied by server (HTTP 403). Try updating yt-dlp." | **yes** (once, since 403s are often transient on YouTube) |
| 15 | `HTTP Error 5\d\d` / `HTTP Error 429` | HTTP_SERVER_ERROR | "Server error — retrying." | yes |
| 16 | `timed out` / `TimeoutError` / `socket.timeout` | TIMEOUT | "Connection timed out." | yes |
| 17 | `urllib3`/`requests`/`ConnectionError`/`Connection reset`/`Remote end closed`/`getaddrinfo failed`/`IncompleteRead`/`ContentTooShortError` | NETWORK | "Network connection lost." | yes |
| 18 | fallback | UNKNOWN | "Download failed: <first line of message, ≤160 chars>" | no |

`detail` always holds the full, ANSI-stripped message (`re.sub(r"\x1b\[[0-9;]*m", "", msg)`).

### B.4 Direct Link Engine (`DirectEngine`)

The design decision is **`requests`**, not `httpx`. It is synchronous, mature, and `iter_content` streaming is simple. One `requests.Session` is created per engine run and closed in `finally`.

**Session config:**
- Headers: `User-Agent: USER_AGENT`, `Accept: */*`, `Accept-Encoding: identity`. The identity encoding is **critical**: `Content-Length` must match the bytes on disk, and `iter_content` must not transparently decompress.
- `allow_redirects=True` (the default for GET), max redirects 10.
- Timeout `(HTTP_CONNECT_TIMEOUT_S, HTTP_READ_TIMEOUT_S)` on **every** request. The read timeout applies per socket read, so a stalled transfer raises `ReadTimeout` instead of hanging forever.

**`run()` algorithm:**
```
1. url = normalize_url(request.url); if not is_valid_http_url(url): INVALID_URL
2. emit STATE(RESOLVING)
3. resp = GET(url, stream=True)        # no HEAD: many servers mishandle HEAD; we read headers from the GET
   _raise_for_status(resp)             # 4xx (≠408/429) -> HTTP_CLIENT_ERROR non-retryable; 408/429/5xx -> retryable
   final_url = resp.url
   filename  = resolve_direct_filename(final_url, resp.headers)
   final_path = allocate_unique_path(dest, filename); part = part_path(final_path)
   total = int(Content-Length) if present, numeric, and resp.headers.get("Content-Encoding") in (None, "identity") else None
   accept_ranges = resp.headers.get("Accept-Ranges", "").lower() == "bytes"
   validator = resp.headers.get("ETag") or resp.headers.get("Last-Modified")   # for If-Range on resume
   emit METADATA(MediaInfo(title=filename, filename=final_path.name))
4. Disk check: if total: shutil.disk_usage(dest).free < total + 50 MiB -> DISK_FULL (fail fast)
5. emit STATE(DOWNLOADING, Stage.DOWNLOADING)
6. attempt loop (0..DIRECT_MAX_RETRIES):
     try:
        _stream_to_part(resp, part, mode="ab" if resuming else "wb")
        break
     except (ConnectionError, ChunkedEncodingError, ReadTimeout, ConnectTimeout, ProtocolError, IncompleteDownload) as e:
        if attempt == max: raise classified error (NETWORK/TIMEOUT, retryable exhausted)
        emit STATE(DOWNLOADING, Stage.RETRYING, f"Connection lost — retrying ({attempt+1}/{max})…")
        if cancel.wait(backoff(attempt)): raise DownloadCancelledError
        have = part.stat().st_size if part.exists() else 0
        if accept_ranges and have > 0:
            headers = {"Range": f"bytes={have}-"} | ({"If-Range": validator} if validator else {})
            resp = GET(final_url, stream=True, headers=headers)
            206 -> verify Content-Range start == have, resume ("ab"); tracker.reset(have)
            200 -> server ignored range / file changed: truncate, restart ("wb"); tracker.reset(0)
            416 -> if total and have == total: treat as complete; else truncate + restart
        else:
            resp = GET(final_url, stream=True); restart ("wb"); tracker.reset(0)
7. Integrity: if total is not None and part.stat().st_size != total -> IncompleteDownload (retry path above)
8. os.replace(part, final_path)   # atomic rename on same volume
   If final_path got taken meanwhile (race), re-allocate unique path and replace.
9. return final_path
finally: resp.close(); session.close()
On cancellation or non-retryable failure: delete `part` (best effort; log on failure). Never leave a final-named partial file.
```

**`_stream_to_part(resp, part, mode)`:**
```python
with open(part, mode, buffering=0) as fh:   # unbuffered; chunks are already large
    for chunk in resp.iter_content(chunk_size=self._chunk_size):
        cancel.raise_if_cancelled()
        if not chunk: continue
        fh.write(chunk)
        downloaded += len(chunk)
        snap = tracker.update(downloaded, total)
        self._emit_progress(snap, Stage.DOWNLOADING)          # throttled
    self._emit_progress(tracker.update(downloaded, total), Stage.DOWNLOADING, force=True)
```
- **Chunk size:** default 1 MiB (`settings.chunk_size`, clamped to 256 KiB–4 MiB). *Adaptive (optional, but specify the exact rule if implemented):* when the measured speed is above 20 MiB/s for 3 consecutive seconds, raise the chunk to 4 MiB on the next request (it cannot change mid-`iter_content`, so it applies on resume only). Memory stays bounded by roughly one chunk.
- **Progress with unknown total:** `percent=None`, `eta=None`. The GUI shows an indeterminate bar plus "123.4 MiB downloaded • 4.2 MiB/s".
- **Retry backoff:** `min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2**attempt) + uniform(0, 0.5)`. For `429`/`503` with a `Retry-After` header, use `min(int(Retry-After), 60)` when it is numeric.

**Filename resolution (`resolve_direct_filename`) priority:**
1. `Content-Disposition` → `filename*` (RFC 5987: `UTF-8''name%20here.zip`; decode with `urllib.parse.unquote(value, encoding=charset, errors="replace")`).
2. `Content-Disposition` → `filename=` (quoted or token; strip quotes; also try latin-1→utf-8 re-decode for mojibake).
3. Last path segment of the **final** (post-redirect) URL, percent-decoded, query string ignored. Reject it if it is empty or one of a few generic script names (`download`, `index.php`, `get`, `file`, `download.php`, `view`). Rejected names fall through to step 4.
4. Fallback: `f"download_{now:%Y%m%d_%H%M%S}"`.

After choosing the name:
- If it has **no extension**, append `extension_for_content_type(Content-Type)`. Use `mimetypes.guess_extension(ct.split(";")[0].strip())`, with overrides: `audio/mpeg→.mp3`, `video/mp4→.mp4`, `application/zip→.zip`, `application/octet-stream→.bin`, `application/x-msdownload→.exe`. The default is `.bin`.
- Then call `sanitize_filename`:
  - Replace `<>:"/\|?*` and control chars (`\x00-\x1f`) with `_`.
  - Collapse whitespace.
  - Strip trailing dots and spaces.
  - Prefix `_` to Windows reserved stems (`CON, PRN, AUX, NUL, COM1–9, LPT1–9`, case-insensitive).
  - Truncate the stem so the stem plus extension is at most `max_len`, preserving the extension.
  - If the result is empty, use `"download"`.

**`allocate_unique_path`:** if `name.ext` or `name.ext.part` exists, try `name (1).ext`, `name (2).ext`, and so on, up to 9999.

---

## C. Concurrency & Thread-Safety Model

### C.1 Topology

```mermaid
flowchart LR
    subgraph MainThread["Tk Main Thread"]
        W["AppWindow / widgets"]
        C["AppController"]
        P["Event pump: after(50ms)"]
    end
    subgraph Worker["Worker Thread: idm-worker"]
        M["DownloadManager._worker_loop"]
        E["Engine.run (YouTubeEngine | DirectEngine)"]
        H["yt-dlp hooks / iter_content loop"]
    end
    JQ[("jobs: queue.Queue[Job | None]")]
    EQ[("events: queue.Queue[DownloadEvent | UiMessage]")]
    CT["CancelToken (threading.Event)"]

    C -- "submit(request)" --> JQ
    JQ --> M --> E --> H
    H -- "put_nowait(event)" --> EQ
    P -- "get_nowait() drain" --> EQ
    P --> C --> W
    C -- "cancel(task_id)" --> CT
    H -. "is_cancelled?" .-> CT
```

### C.2 Rules

1. **Exactly two cross-thread channels:**
   - **Outbound** (`worker → UI`): `queue.Queue` (unbounded, thread-safe). It carries `DownloadEvent` plus one extra message type: `ToolsUpdated(status: ToolStatus)` (frozen dataclass). The union is `UiMessage = DownloadEvent | ToolsUpdated`.
   - **Inbound** (`UI → worker`): `CancelToken` per task. A job is submitted through `jobs: queue.Queue`.
   - Nothing else is shared. There are no shared mutable attributes read by both threads.
2. **Immutability:** every object that crosses threads is a `frozen=True` dataclass or primitive. `Path` and enums are immutable.
3. **Worker never touches Tk.** No `widget.configure`, no `after`, no `messagebox`, no `filedialog`, no `StringVar.set`. Code review must grep `idm/core` and `idm/utils` for `tkinter|customtkinter` and expect zero matches. Milestone 4 adds a test for this.
4. **UI polls; it never blocks.** `AppWindow.start_event_pump(q, handler)` schedules `_pump` every `UI_POLL_INTERVAL_MS`:
   ```python
   def _pump(self) -> None:
       latest_progress: dict[str, DownloadEvent] = {}
       ordered: list[UiMessage] = []
       for _ in range(UI_MAX_EVENTS_PER_TICK):
           try: msg = self._q.get_nowait()
           except queue.Empty: break
           if isinstance(msg, DownloadEvent) and msg.kind is EventKind.PROGRESS:
               latest_progress[msg.task_id] = msg          # coalesce: keep only latest per task
           else:
               ordered.append(msg)
       # deliver non-progress in order, then latest progress -- BUT a terminal STATE must be last:
       for msg in ordered:
           if _is_terminal(msg): latest_progress.pop(msg.task_id, None)   # drop stale progress after terminal
       for msg in ordered: self._handler(msg)                   # handler wrapped in try/except -> log, never kill the pump
       for msg in latest_progress.values(): self._handler(msg)
       if not self._closing: self.after(UI_POLL_INTERVAL_MS, self._pump)
   ```
   This yields at most about 20 UI refreshes per second regardless of event rate, which prevents a flooded Tk event loop.
5. **Back-pressure:** engines throttle PROGRESS to ≤ 10/s, so an unbounded queue stays small. State, warning and metadata events are rare.
6. **Exceptions never escape the worker.** `_worker_loop` wraps each job:
   ```python
   def _execute(self, job: Job) -> None:
       sink = self._events.put_nowait
       try:
           engine = self._engine_factory(job.request, sink, job.cancel, self._tools)
           path = engine.run()
           sink(DownloadEvent(job.id, EventKind.STATE, now(), state=TaskState.COMPLETED, output_path=path,
                              message=f"Saved to {path.name}"))
       except DownloadCancelledError:
           sink(DownloadEvent(job.id, EventKind.STATE, now(), state=TaskState.CANCELLED, message="Download cancelled."))
       except DownloadError as e:
           log.warning(...); sink(DownloadEvent(..., state=TaskState.FAILED, error=e.to_info()))
       except Exception as e:                   # programming bug: still a clean terminal event
           log.exception("Unhandled engine error")
           sink(DownloadEvent(..., state=TaskState.FAILED,
                error=ErrorInfo(ErrorCode.UNKNOWN, "Unexpected error — see log file.", detail=repr(e))))
       finally:
           with self._lock: self._active.pop(job.id, None)
   ```
   Note the engine's `yt-dlp` classification happens inside the engine. The engine must convert yt-dlp exceptions with `classify_ytdlp_exception` before they leave `run()`.
7. **Manager internal state:** `_active: dict[str, Job]` is accessed from both threads (`cancel()` runs on the UI thread, `finally` runs on the worker), so it is guarded by `threading.Lock`. Lock hold time is O(1), and the lock is never held while calling an engine or sink.
8. **Worker lifecycle:**
   - One long-lived thread `threading.Thread(target=self._worker_loop, name="idm-worker", daemon=True)` is started lazily on the first `submit`.
   - It loops `job = jobs.get()`. A `None` sentinel means exit.
   - v1 runs **one download at a time**; the GUI disables Start while busy. Jobs are still queued FIFO, so concurrency or queueing can be added later by turning the single thread into N threads without changing the contracts.
9. **Shutdown** (`AppController.on_close_requested`):
   1. If busy, show `messagebox.askyesno("Download in progress", "Cancel the download and exit?")`. If "No", return.
   2. `manager.shutdown(timeout=5)`: `cancel_all()` → `jobs.put(None)` → `thread.join(timeout)`.
   3. `settings_store.save(...)` with the current UI values and `window.geometry()`.
   4. Set `window._closing = True`, then `window.destroy()`.

   If the join times out (e.g. ffmpeg mid-merge), the daemon thread dies with the process. That is acceptable because `.part` files are resumable and yt-dlp cleans its own temp files.

### C.3 Standardised State Machine (both engines)

```mermaid
stateDiagram-v2
    [*] --> QUEUED: submit()
    QUEUED --> RESOLVING: worker picks job
    QUEUED --> CANCELLED: cancel before start
    RESOLVING --> DOWNLOADING: metadata / headers OK
    RESOLVING --> FAILED: invalid / private / 404 ...
    DOWNLOADING --> DOWNLOADING: PROGRESS / Stage.RETRYING
    DOWNLOADING --> POSTPROCESSING: yt-dlp postprocessor started
    DOWNLOADING --> COMPLETED: direct download renamed
    POSTPROCESSING --> COMPLETED
    DOWNLOADING --> FAILED
    POSTPROCESSING --> FAILED
    RESOLVING --> CANCELLED
    DOWNLOADING --> CANCELLED
    POSTPROCESSING --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

**Engine-to-event mapping:**

| Moment | yt-dlp source | Direct source | Event emitted |
|--------|---------------|---------------|---------------|
| Job accepted | — | — | `STATE QUEUED` (manager, sync in `submit`) |
| Start | before `extract_info` | before first GET | `STATE RESOLVING / Stage.RESOLVING` |
| Metadata | after `extract_info` | after headers | `METADATA(MediaInfo)` (+ optional `WARNING`) |
| Transfer | `progress_hooks` status=downloading | `iter_content` loop | `PROGRESS(ProgressSnapshot, stage)` throttled |
| Retry | outer retry wrapper | attempt loop | `STATE DOWNLOADING / Stage.RETRYING` + message |
| ffmpeg | `postprocessor_hooks` started | n/a | `STATE POSTPROCESSING / MERGING|CONVERTING|EMBEDDING|FINALIZING` |
| Done | `run()` returns | `run()` returns | `STATE COMPLETED` (manager) |
| Error | `DownloadError` | `DownloadError` | `STATE FAILED + ErrorInfo` (manager) |
| Cancel | hook raises | chunk loop raises | `STATE CANCELLED` (manager) |

**Cancelling a QUEUED job:** the worker checks `job.cancel.is_cancelled` before constructing the engine. If it is cancelled, the worker emits `CANCELLED` and skips the job.

### C.4 GUI State Machine (`AppController`)

```python
class UiState(StrEnum): IDLE = "idle"; BUSY = "busy"; CANCELLING = "cancelling"
```

| UiState | Start btn | Cancel btn | Inputs (URL, dest, mode, options) | Progress bar |
|---------|-----------|------------|-----------------------------------|--------------|
| IDLE | enabled | hidden/disabled | enabled | last result kept (0 or 100%) |
| BUSY | disabled | enabled | disabled | determinate or indeterminate per event |
| CANCELLING | disabled | disabled, text "Cancelling…" | disabled | unchanged |

Transitions:
- `on_start_clicked` (validation OK) → BUSY.
- `on_cancel_clicked` → CANCELLING.
- Any terminal event for the current task → IDLE.

`handle_event` ignores events whose `task_id` doesn't match `self._current_task_id`, except to log them.

**`ProgressViewModel.from_event(event)`** (pure, unit-testable) produces:
- `bar_mode: Literal["determinate", "indeterminate"]`
- `bar_value: float` (0–1)
- `percent_text`, e.g. `"42.3%"` or `""`
- `size_text`, e.g. `"120.0 MiB / 512.0 MiB"`, `"120.0 MiB / ~512.0 MiB"` or `"120.0 MiB downloaded"`
- `speed_text`, `eta_text`
- `stage_text`, e.g. `"Downloading video stream (1/2)"`

Determinate mode applies when `percent is not None` and the state is DOWNLOADING; otherwise the bar is indeterminate. Switching to indeterminate calls `bar.start()`, and switching back calls `bar.stop()` and then `bar.set(v)`. Track the current mode to avoid redundant calls.

**Status label severity colours (theme.py):** INFO `#A0A0A0`, SUCCESS `#2FA572`, WARNING `#E0A526`, ERROR `#E05252`.

---

## D. Edge Cases & Resilience Strategy

### D.1 Invalid, broken, private or age-restricted YouTube URLs

| Case | Where detected | Handling |
|------|----------------|----------|
| Empty URL / whitespace | Controller, pre-submit | Inline error "Please enter a URL." The job is never submitted. |
| Malformed (`htps:/x`, no host) | Controller via `normalize_url` + `is_valid_http_url` | "This doesn't look like a valid link." |
| Playlist-only URL (`/playlist?list=`) | Controller (pre-check) + engine | `PLAYLIST_NOT_SUPPORTED`: "Playlists aren't supported yet — open a single video link." A `watch?v=X&list=Y` URL downloads **only** video X (`noplaylist=True`). |
| Non-YouTube URL in Video/Audio mode | Not blocked | yt-dlp supports many sites. Unsupported URLs fail with `UNSUPPORTED_URL`. If `looks_like_direct_file(url)`, the controller shows a hint: "This looks like a direct file link — switch to Direct Link mode?" |
| Private / removed / geo / members / age / bot check | `extract_info` raises → `classify_ytdlp_exception` (§B.3.5) | A specific, actionable message per code. Age-restricted and bot-check messages point to Settings → *Cookies from browser*. These are **non-retryable**, so no pointless retries happen. |
| Live / upcoming stream | After `extract_info` | `LIVE_NOT_SUPPORTED`: "Live streams can't be downloaded until they end." |
| Cookie extraction failure (browser locked, DB encrypted) | `extract_info` raises a message containing `cookies` / `Could not copy` / `failed to decrypt` | Map to `UNKNOWN` with the message "Couldn't read cookies from <browser>. Close the browser and try again." Add this regex row before the fallback. |

### D.2 Network dropouts and timeouts during large downloads

- **Detection:**
  - Every HTTP read has a 30 s read timeout (direct) or a 20 s `socket_timeout` (yt-dlp), so a dead connection surfaces as an exception and never hangs.
  - A mismatch between `Content-Length` and bytes written is detected after the stream ends (`INCOMPLETE_DOWNLOAD`). This catches servers that close cleanly mid-file.
- **Recovery (direct):**
  - Up to 5 retries with exponential backoff (1, 2, 4, 8, 16 s, cap 30, plus jitter).
  - Resume from the `.part` offset using `Range` + `If-Range` when `Accept-Ranges: bytes` is advertised. Otherwise restart from zero.
  - A server that ignores the Range header and sends `200` is detected, and the file is truncated rather than corrupted by appending.
  - `Content-Range` start is verified to equal the local offset.
- **Recovery (yt-dlp):**
  - First tier: yt-dlp's built-in `retries=10`, `fragment_retries=10`, `continuedl=True`.
  - Second tier: the engine-level wrapper adds up to 3 attempts for retryable codes, and the `.part`/fragment files resume.
- **UX:** during backoff the status label shows "Connection lost — retrying (n/N) in Xs…" (Stage.RETRYING), with an amber colour. The progress bar keeps the last value, and speed shows "—".
- **Cancel during backoff:** `CancelToken.wait()` returns immediately and the job ends `CANCELLED`.
- **Exhaustion:** `FAILED` with code NETWORK/TIMEOUT and message "Network connection lost after N retries. Check your connection and try again." The direct `.part` file is **deleted** on final failure. Resume across app sessions is deliberately out of scope for v1, to avoid stale-validator corruption. yt-dlp `.part` files are left for yt-dlp's own resume next time.

### D.3 Unsupported target resolution or FPS

- The selector chain (§B.3.1) never fails because a resolution is missing. It always degrades in this order:
  1. ≤ H & ≤ F
  2. ≤ H at any fps
  3. ≤ H progressive
  4. anything
- After `extract_info`, `describe_selection(info)` reads the chosen `height`/`fps`. `fallback_warning` then emits a WARNING, e.g. *"Requested 2160p is not available; downloading 1080p instead."*. The status label shows it in amber for the rest of the download, and it remains in the completion message ("Saved (1080p): …").
- If the only formats are **above** H (rare, e.g. a vertical short whose `height` is 1920 for "1080p" content), `format_sort res:H` picks the smallest above H. The warning is then phrased: "Requested {H}p not available; downloading closest ({h}p)."
- **Vertical videos:** yt-dlp's `height` for portrait video is the long edge. Accept this behaviour and document it. No special-casing in v1.
- **ffmpeg missing:** see §B.2. The degraded progressive-only plan applies, with an explicit warning.

### D.4 Direct downloads without `Content-Length` or with unresolvable filenames

- **No `Content-Length`**, chunked transfer, or a non-identity `Content-Encoding`:
  - `total=None` → indeterminate bar, size shown as "X MiB downloaded", speed still shown, ETA "—".
  - The disk-space pre-check is skipped. Instead, `OSError(ENOSPC)` during write is mapped to `DISK_FULL`, and the part file is deleted.
  - Integrity check: the download is complete when the stream ends without exception. A clean EOF is trusted, and no length check is possible.
  - Resume: with an unknown total, a retry **restarts from zero**, even if `Accept-Ranges` is present. There's no way to verify the final size, so restarting is safer.
- **Invalid `Content-Length`** (non-numeric, negative) is treated as missing.
- **Unresolvable filename:** the priority chain in §B.4 *always* produces a valid, sanitised, unique name, e.g. `download_20261023_152400.bin`. The final name is shown in the METADATA event, so the user sees what will be written.
- **HTML instead of a file:** if `Content-Type` starts with `text/html` and the URL path suggested a binary extension (via `looks_like_direct_file`), emit a WARNING: "Server returned a web page instead of a file — the link may require login or have expired." The download continues, because some servers mislabel content.
- **Destination problems:**
  - Before submit, the controller checks that the folder exists, `os.access(dest, os.W_OK)` passes, and a probe file can be created and deleted. Failure gives `DESTINATION_INVALID`: "Choose a folder you can write to."
  - Write errors mid-download map to `PERMISSION_DENIED` / `DISK_FULL`.

### D.5 Additional resilience items (required)

- **Duplicate click / double submit:** Start is disabled synchronously in `on_start_clicked` before `submit`.
- **Very long titles / emoji / RTL characters:** yt-dlp `outtmpl` `%(title).150B` byte-limits the title, and `windowsfilenames=True` sanitises it. Direct names go through `sanitize_filename`. Full Unicode is allowed (NTFS is UTF-16).
- **Path length (Windows MAX_PATH):** if `len(str(final_path)) > 240` on Windows, truncate the stem further (direct engine). For yt-dlp, reduce to `%(title).80B` when `len(str(destination)) > 120`.
- **App closed mid-download:** see §C.2 rule 9.
- **Clipboard Paste with junk:** Paste reads `window.clipboard_get()` inside `try/except tk.TclError`, then calls `normalize_url`. It strips surrounding quotes and `<>`.

---

## E. Step-by-Step Task Roadmap

Each milestone ends with a **verification gate**. Do not start the next milestone until the gate passes.
- Run tests with `python -m pytest -q`. Network tests are opt-in with `-m network`.
- `pyproject.toml` must set `markers = ["network: hits the real internet"]`, `addopts = "-m 'not network'"` and `timeout = 60`.

### Milestone 1 — Project setup & utilities

| Step | Task | Verify |
|------|------|--------|
| 1.1 | Create the folder layout from §A exactly (empty modules with docstrings). Add `requirements*.txt`, `pyproject.toml` (ruff: line-length 110, target py311; pytest config), `.gitignore` (`__pycache__/`, `.venv/`, `bin/`, `*.part`, `.pytest_cache/`). | `python -c "import idm, idm.core, idm.gui, idm.utils"` succeeds. |
| 1.2 | Create a venv and install: `python -m venv .venv` → `.venv\Scripts\pip install -r requirements-dev.txt`. | `python -c "import yt_dlp, customtkinter, requests, platformdirs; print(yt_dlp.version.__version__)"` prints `2026.10.21`. |
| 1.3 | Implement `config.py`, `core/models.py`, `core/errors.py`, `core/cancellation.py`. | Unit test: dataclasses are frozen (assigning raises `FrozenInstanceError`); `CancelToken.wait(5)` returns `True` within 50 ms when cancelled from another thread. |
| 1.4 | Implement `utils/formatting.py`. | Tests: `human_bytes(0)=="0 B"`, `human_bytes(1536)=="1.5 KiB"`, `human_eta(185)=="3m 05s"`, `human_eta(None)=="—"`, `human_speed(None)=="—"`. |
| 1.5 | Implement `utils/url_tools.py`. | Tests: `youtu.be/x`, `m.youtube.com/watch?v=x`, `music.youtube.com/...` → youtube; `youtube.com/playlist?list=PL` → playlist-only; `watch?v=a&list=b` → **not** playlist-only; `"  'https://a.com/f.zip'  "` normalises; `ftp://` is invalid. |
| 1.6 | Implement `utils/filenames.py`. | Tests: `filename*=UTF-8''%E2%82%AC%20rates.pdf` → `€ rates.pdf`; `filename="a b.zip"` → `a b.zip`; URL `.../dl/My%20Song.mp3?x=1` → `My Song.mp3`; no header, URL `/download.php` + `audio/mpeg` → `download_YYYYmmdd_HHMMSS.mp3`; `CON.txt` → `_CON.txt`; `a<b>:c?.mp4` → `a_b__c_.mp4`; a 300-char name is truncated with the extension kept; `allocate_unique_path` yields `x (1).zip` when `x.zip` exists and `x (2).zip` when `x (1).zip.part` also exists. |
| 1.7 | Implement `core/progress.py` with an injectable clock. | Tests with a fake clock: 10 MiB over 2 s → speed ≈ 5 MiB/s (±1%); ETA correct; `total=None` → percent/eta `None`; fewer than 2 samples → speed `None`; `EventThrottler` allows 1 emit per 100 ms and `force=True` always passes. |
| 1.8 | Implement `utils/tool_locator.py`. | Tests (mock `shutil.which`, `subprocess.run`, `os.path.isfile`, env vars): the precedence order is respected; an invalid override falls through; a timeout is handled; the imageio fallback gives `ffprobe` unavailable; `ffmpeg_location` returns the dir when co-located and the exe otherwise. **Manual:** run `python -c "from idm.utils.tool_locator import locate_tools; from pathlib import Path; print(locate_tools(app_root=Path('.')))"`. On this host, expect ffmpeg from `imageio-ffmpeg` or missing, and nothing raised. |
| 1.9 | Implement `utils/settings_store.py` and `utils/logging_setup.py`. | Tests: round-trip save/load in `tmp_path`; a corrupt JSON file → defaults plus a `.bak` file; out-of-range `resolution=999` → 1080. |

**Gate 1:** `pytest -q` is green, and `ruff check .` is clean.

### Milestone 2 — Core download engines

| Step | Task | Verify |
|------|------|--------|
| 2.1 | `core/engine_base.py` (BaseEngine + emit helpers using EventThrottler). | Unit test with a list-backed sink: 1000 rapid `_emit_progress` calls within 50 ms produce ≤ 2 events, and `force=True` is always emitted. |
| 2.2 | `tests/integration/local_http_server.py`: a `ThreadingHTTPServer` fixture on `127.0.0.1:0` serving a deterministic 8 MiB payload (`bytes(range(256))` repeated). Routes: `/file.bin` (Content-Length + Accept-Ranges + ETag; honours Range/If-Range → 206), `/nolength` (no Content-Length, `Connection: close`), `/drop` (sends 3 MiB of a declared 8 MiB then closes the socket; the first N requests drop, then it serves fully with Range support), `/cd` (Content-Disposition `filename*=UTF-8''r%C3%A9sum%C3%A9.pdf`), `/norange` (ignores Range, always 200), `/404`, `/500-then-ok` (first request 500, then 200), `/slow` (stalls longer than the read timeout; the test overrides the timeout to 1 s). | The fixture starts and stops cleanly in `conftest.py`. |
| 2.3 | `core/direct_engine.py`, per §B.4. | Integration tests: `/file.bin` → file SHA-256 matches the payload and the event sequence is `RESOLVING → METADATA → DOWNLOADING → PROGRESS… → (engine returns)`; `/nolength` → all PROGRESS events have `percent is None` and the file is correct; `/drop` → at least one `Stage.RETRYING` event, the final file is correct, and the second request carried a `Range` header; `/norange` + drop → restart from zero and a correct file; `/cd` → `résumé.pdf`; `/404` → `DownloadError(HTTP_CLIENT_ERROR)` with no retries and no leftover `.part`; `/500-then-ok` → success after a retry; `/slow` → TIMEOUT after retries; cancelling mid-download (cancel from another thread after the first PROGRESS) → `DownloadCancelledError` within 1 s and the `.part` file is deleted. Peak RSS growth is under 20 MiB (`tracemalloc` peak < 2 × chunk size + 1 MiB). |
| 2.4 | `core/format_selector.py`. | Unit tests: `build_video_plan(VideoOptions(P1080, FPS60))` gives a format string starting with `bv*[height<=1080][fps<=65]+ba/`, a `format_sort[0]=="res:1080"`, `"fps:60"` in format_sort, and `merge_output_format=="mp4"`; the degraded plan has no `+`; the audio plan contains ExtractAudio with `preferredquality=="320"` before EmbedThumbnail; `fallback_warning` covers the height and fps cases, including `None` when satisfied. `describe_selection` with a hand-built `info` dict containing `requested_formats` gives the correct height/fps/codecs. |
| 2.5 | `core/ytdlp_errors.py`. | Table-driven unit tests: build `yt_dlp.utils.DownloadError(msg, exc_info=(type(e), e, None))` for every row in §B.3.5 and assert the code and retryable flag; ANSI codes are stripped from `detail`. |
| 2.6 | `core/youtube_engine.py`, per §B.3 (opts, extract → process_ie_result, hooks, stream aggregation, output path resolution, outer retry). | Unit tests with a **fake `YoutubeDL`** (monkeypatch `idm.core.youtube_engine.YoutubeDL`) that replays recorded hook dicts: two-stream aggregation produces a monotonically non-decreasing overall percent ending at 100; postprocessor `Merger` → `Stage.MERGING`; `MoveFiles` finished → returned path; a cancel inside a hook → `DownloadCancelledError`; `is_live` → LIVE_NOT_SUPPORTED; AUDIO without ffmpeg → FFMPEG_MISSING before any network call. **Network tests (`-m network`)**, using a short, stable, Creative-Commons test video (e.g. `https://www.youtube.com/watch?v=jNQXAC9IVRw`, "Me at the zoo", 19 s, 240p max): (a) 1080p request → a WARNING about the fallback and an output file that exists; (b) audio → `.mp3` exists and `ffprobe` reports `mp3` at ~320 kb/s (skip if no ffprobe); (c) a bogus id `watch?v=xxxxxxxxxxx` → VIDEO_UNAVAILABLE. |
| 2.7 | `core/manager.py`, per §C.2. | Integration tests with a fake engine factory: (a) success → events end with a single COMPLETED carrying `output_path`; (b) engine raises `DownloadError` → a single FAILED; (c) engine raises `RuntimeError` → FAILED/UNKNOWN and the worker survives to run the next job; (d) cancel while QUEUED → CANCELLED without the engine being constructed; (e) `shutdown()` returns within the timeout; (f) the thread name is `idm-worker`. Also an end-to-end manager + real `DirectEngine` against the local server. |

**Gate 2:** all non-network tests are green. Network tests pass at least once locally with ffmpeg and Deno installed. Add a CLI smoke script, `python -m idm.core.manager --url <u> --dest <d> --mode direct|video|audio`, under `if __name__ == "__main__"`, that prints events to stdout. It is used for manual verification without a GUI.

### Milestone 3 — GUI layout & state binding

**Window spec:**
- `ctk.set_appearance_mode("dark")`, `ctk.set_default_color_theme("blue")`.
- Title `"IDM For Me"`, min size 720×480, default 820×520, restoring `settings.window_geometry`.
- Single-column grid, `padx=16`.

| Row | Widget(s) (module) | Details |
|-----|--------------------|---------|
| 0 | Header label | "IDM For Me" bold 20pt + subtitle "YouTube & direct-link downloader". |
| 1 | `UrlPanel` | `CTkEntry(placeholder_text="Paste a YouTube or direct download link…")` (expands), `CTkButton("Paste", width=70)`, `CTkButton("✕", width=32)`. Exposes `get_url() -> str`, `set_enabled(bool)`, `on_change(cb)`. Return key → `on_start_clicked`. |
| 2 | `DestinationPanel` | Read-only `CTkEntry` showing the path, `CTkButton("Browse…")` → `filedialog.askdirectory(initialdir=current, mustexist=True)` on the **main thread**. Exposes `get_path() -> Path`, `set_path(Path)`, `set_enabled(bool)`. |
| 3 | `ModePanel` | `CTkSegmentedButton(values=["Video", "Audio (MP3)", "Direct Link"])`. Exposes `get_mode() -> DownloadMode`, `set_mode()`, `on_change(cb)`. |
| 4 | `OptionsPanel` | Video controls: `CTkOptionMenu` Quality `["2160p (4K)", "1440p", "1080p", "720p", "480p", "360p"]`, `CTkSegmentedButton` FPS `["30 fps", "60 fps"]`, `CTkOptionMenu` Container `["mp4", "mkv"]`. Audio controls: `CTkOptionMenu` Bitrate `["320 kbps", "256 kbps", "192 kbps", "128 kbps"]`. Direct: label "Direct mode downloads the file as-is." Use `grid_remove()`/`grid()` for visibility (`grid_remove` keeps config). Exposes `get_video_options() -> VideoOptions`, `get_audio_options() -> AudioOptions`, `show_for_mode(mode)`, `set_enabled(bool)`. Label↔enum maps live in `view_models.py`, not in widgets. |
| 5 | Action row | `CTkButton("Download", height=40)` (primary) and `CTkButton("Cancel", fg_color="#7a2e2e")`. |
| 6 | `ProgressPanel` | `CTkProgressBar` (expands), percent label right-aligned. A second line holds the stage label, size, speed and ETA labels. Exposes `render(vm: ProgressViewModel)` and `reset()`. |
| 7 | `StatusBar` | Status `CTkLabel` (wraplength bound to width, coloured by severity), "Open folder" button (visible after COMPLETED; uses `os.startfile(dir)` on Windows, `open` on macOS, `xdg-open` on Linux, wrapped in try/except), right-side tool badges `ffmpeg ✓ 7.1` / `ffmpeg ✗` and `JS ✓` / `JS ✗` (click → re-check tools, §B.2). Exposes `set_status(text, severity)`, `set_tools(ToolStatus)`, `show_open_folder(path | None)`. |

| Step | Task | Verify |
|------|------|--------|
| 3.1 | `gui/theme.py`, `gui/view_models.py` (`UiState`, label↔enum maps, `ProgressViewModel.from_event`). | Pure unit tests: a determinate snapshot gives `"42.3%"`; a None total gives indeterminate with `"X downloaded"`; a POSTPROCESSING state gives indeterminate with stage text "Merging streams (ffmpeg)"; stream text gives "(1/2)". |
| 3.2 | All widgets in `gui/widgets/*`, as dumb views. No business logic and no imports of `core.manager`. | Manual: `python -m idm.gui.app_window --preview` renders every panel with fake data, and mode switching shows/hides options correctly. |
| 3.3 | `gui/app_window.py`: composition, `bind_controller`, `start_event_pump`, `WM_DELETE_WINDOW` → `controller.on_close_requested`. | Manual: the window opens, resizes, and the pump runs (debug log every 100th tick only when `--debug`). |
| 3.4 | `gui/controller.py`: validation (URL, destination writable, ffmpeg for audio), building `DownloadRequest` from widgets, the `UiState` machine (§C.4), `handle_event` → widget updates, warning persistence, settings save on close and on mode/option change (debounced 500 ms via `after`). | Unit test the controller with a fake window (a duck-typed object recording calls) and a fake manager: Start with an empty URL makes no submit and shows an error status; a valid start → BUSY, then a COMPLETED event → IDLE plus the open-folder button; a FAILED event → an ERROR severity status with `user_message`; events with a foreign task_id are ignored. |
| 3.5 | `main.py` wiring (§A.1) plus startup tool warnings. | `python main.py` launches. With ffmpeg missing, the red badge and startup warning appear, and Audio mode Start shows the FFMPEG_MISSING message. |

**Gate 3:** the GUI launches and all controller/view-model unit tests are green. Dragging the window during a simulated fast fake download (a fake engine emitting 1000 events/s) shows no visible stutter, and the UI stays responsive (Cancel works within 1 s).

### Milestone 4 — Integration & end-to-end testing

| Step | Task | Verify |
|------|------|--------|
| 4.1 | Architecture guard test `tests/unit/test_layering.py`: parse `ast` imports of every file under `idm/core` and `idm/utils`, and assert none import `tkinter`, `customtkinter` or `idm.gui`. | Green. |
| 4.2 | E2E Direct (manual + automated against the local server via the manager): a large file (≥ 500 MiB public test file, e.g. `https://ash-speed.hetzner.com/1GB.bin` or any reachable equivalent) downloads with steady speed/ETA display. Disabling Wi-Fi for 10 s mid-download → "retrying" shown → resumes and the file completes. | The file size matches `Content-Length`; RAM stays roughly flat (Task Manager < 150 MB total). |
| 4.3 | E2E Video: install ffmpeg and Deno, then download a known 4K/60 video at 2160p60 (→ VP9/AV1, suggest MKV), a 1080p30 request, and a 720p request on a 480p-max video (→ fallback warning shown). | `ffprobe` confirms the resolution/fps of the output, which includes both video and audio streams. |
| 4.4 | E2E Audio: a music video → `.mp3`, 320 kbps, title tag + embedded cover. | `ffprobe -show_format -show_streams` confirms `codec_name=mp3`, `bit_rate≈320000`, `tags.title` present, and an attached_pic stream. |
| 4.5 | E2E errors in the GUI: a private video, an age-restricted video without cookies, a bogus URL, a playlist-only URL, a direct `/404`, and an unwritable destination (e.g. `C:\Windows\System32`). | Each shows the exact user message from §B.3.5 / §D. The app returns to IDLE, no traceback dialogs appear, and the log file contains details. |
| 4.6 | Cancel tests in the GUI at each stage: RESOLVING, DOWNLOADING (direct + yt-dlp), POSTPROCESSING (merge). Close the window mid-download (confirm dialog → exits ≤ 5 s). | No orphan `.part` file from the direct engine. The app exits cleanly. Relaunching works. |
| 4.7 | README: requirements; install steps (venv, pip, `winget install Gyan.FFmpeg`, `winget install DenoLand.Deno`, or put `ffmpeg.exe`/`ffprobe.exe` in `bin/`); usage; keeping yt-dlp updated; the cookies-from-browser setting; log file location; known limitations (no playlists, no live streams, one download at a time, no cross-session resume for direct downloads). | Reviewed. |

**Gate 4 (Definition of Done):**
- All automated tests are green (`pytest -q`, and `pytest -m network` with tools installed).
- E2E checklists 4.2–4.6 pass on Windows.
- `ruff check .` is clean.
- No module in `core/` or `utils/` imports a GUI toolkit.

---

## Appendix 1 — Decision Log (do not revisit without reason)

| Decision | Choice | Why |
|----------|--------|-----|
| GUI toolkit | CustomTkinter 5.2.2 | Polished dark theme; ships with Tk; no Qt licensing or install weight. |
| HTTP client | `requests` | Sync model fits the worker-thread design; `iter_content` streaming; mature. `httpx` offers no benefit without async. |
| Concurrency | 1 worker thread + 2 queues + polling | Simplest provably race-free Tk pattern. Polling at 50 ms costs nothing and avoids cross-thread `event_generate` pitfalls. |
| yt-dlp integration | Python API (`YoutubeDL`) not subprocess | Native hooks give structured progress; no stdout parsing. |
| Single extraction | `extract_info(download=False)` → `process_ie_result(download=True)` | Lets us warn about the fallback *before* downloading, without hitting YouTube twice. |
| Format fallback | Filtered selector chain + `format_sort res:H,fps:F` | Never fails on a missing resolution; deterministic downward degrade. |
| Default container | MP4 (MKV option) | MP4 plays everywhere; AVC preferred ≤ 1080p for compatibility. |
| Direct resume | In-session only via `Range`/`If-Range` | Cross-session resume needs validator persistence; deferred to v2. |
| Throttling | Engine ≤ 10 Hz, UI coalesces to ≤ 20 Hz | Keeps Tk responsive under any event rate. |

## Appendix 2 — Future Extensions (out of scope for v1, contracts already allow them)
- Multi-download queue UI (manager already FIFO; switch to N workers + per-task rows keyed by `task_id`).
- Playlist support (yt-dlp `noplaylist=False` + per-entry child tasks).
- Segmented/multi-connection direct downloads (IDM-style) using parallel `Range` requests into a preallocated file.
- Cross-session resume (persist `{url, etag, size, part_path}` sidecar JSON).
- Auto-update of yt-dlp from within the app.
