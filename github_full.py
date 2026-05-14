import json
import random
import os
from pathlib import Path
from datetime import datetime

import yt_dlp
from textual import work
from textual.app import App, ComposeResult
from textual.widgets import (
    Header, Footer, Input, ListView, ListItem,
    DataTable, Button, Static, ProgressBar, Sparkline,
    LoadingIndicator, Digits, ContentSwitcher,
)
from textual.containers import Horizontal, Vertical, Center
from textual.binding import Binding
from textual.widget import Widget
from rich.markup import escape
from rich.text import Text

try:
    from pygame import mixer
    HAS_MIXER = True
except ImportError:
    HAS_MIXER = False

try:
    from mutagen.mp3 import MP3
    HAS_MUTAGEN = True
except ImportError:
    HAS_MUTAGEN = False

class Theme:
    BASE = "#08080f"
    MANTLE = "#050509"
    CRUST = "#020204"
    SURFACE = "#111119"
    LIFT = "#1a1a28"
    GROOVE = "#252535"

    TEXT = "#eeeef8"
    SUB = "#9999bb"
    MUTED = "#555570"

    ACCENT = "#00d9f5"
    ACCENT2 = "#00ffcc"
    DIM_ACC = "#006070"

    WARN = "#f5a623"
    ERR = "#f05060"
    GREEN = "#00ffcc"

APP_DIR = Path.home() / "Affiny"
SONGS_DIR = APP_DIR / "Songs"
PLAYLISTS_DIR = APP_DIR / "Playlists"
ANALYTICS_FILE = APP_DIR / "analytics.json"

def format_duration(seconds):
    if seconds <= 0:
        return "0:00"
    minutes = int(seconds) // 60
    secs = int(seconds) % 60
    return f"{minutes}:{secs:02d}"

def format_size(num_bytes):
    if not num_bytes:
        return "0 B"
    
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            precision = 0 if unit == "B" else 1
            return f"{size:.{precision}f} {unit}"
        size /= 1024

def get_result_duration(result):
    if result.get("is_live"):
        return "LIVE"
    duration = result.get("duration") or 0
    return format_duration(duration) if duration > 0 else "--:--"

def initialize_app():
    SONGS_DIR.mkdir(parents=True, exist_ok=True)
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    
    defaults = {
        "settings.json": {"version": "0.2.0", "theme": "void-cyan"},
        "analytics.json": {"total_downloads": 0, "total_plays": 0, "history": []},
    }
    
    for filename, content in defaults.items():
        path = APP_DIR / filename
        if not path.exists():
            path.write_text(json.dumps(content, indent=2))

def search_youtube(query):
    options = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': True
    }
    
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"ytsearch10:{query}", download=False)
            entries = info.get('entries', [])
            
            if not entries:
                return [{"title": "No results found.", "url": "", "author": "", "duration": 0, "is_live": False}]
            
            results = []
            for entry in entries:
                results.append({
                    "title": entry.get('title', 'Unknown'),
                    "url": entry.get('url') or f"https://www.youtube.com/watch?v={entry.get('id')}",
                    "author": entry.get('uploader') or entry.get('channel', 'Unknown Channel'),
                    "duration": entry.get('duration') or 0,
                    "is_live": entry.get("live_status") == "is_live",
                })
            return results
    except Exception as e:
        return [{"title": f"Search Error: {e}", "url": "", "author": "", "duration": 0, "is_live": False}]

def download_audio(url, output_path, progress_callback=None):
    options = {
        'format': 'bestaudio/best',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '320'
        }],
        'outtmpl': os.path.join(output_path, '%(title)s.%(ext)s'),
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'progress_hooks': [progress_callback] if progress_callback else [],
    }
    
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return info.get('title', 'Unknown')

class AudioEngine:
    def __init__(self):
        self.is_ready = False
        if HAS_MIXER:
            try:
                mixer.init()
                self.is_ready = True
            except Exception:
                pass
        
        self.active_track = None
        self._volume = 0.7
        
        if self.is_ready:
            mixer.music.set_volume(self._volume)

    def get_available_songs(self):
        if not SONGS_DIR.exists():
            return []
        
        songs = []
        for file in sorted(SONGS_DIR.glob("*.mp3")):
            songs.append({
                "name": file.stem,
                "path": str(file),
                "size": f"{file.stat().st_size / (1024 * 1024):.1f} MB"
            })
        return songs

    def remove_song(self, path):
        try:
            Path(path).unlink()
            return True
        except Exception:
            return False

    def play(self, path):
        if not self.is_ready:
            return False
        try:
            mixer.music.load(path)
            mixer.music.play()
            self.active_track = path
            return True
        except Exception:
            return False

    def pause(self):
        if self.is_ready:
            mixer.music.pause()

    def resume(self):
        if self.is_ready:
            mixer.music.unpause()

    def stop(self):
        if self.is_ready:
            mixer.music.stop()
        self.active_track = None

    def is_playing(self):
        return mixer.music.get_busy() if self.is_ready else False

    def get_position(self):
        if self.is_ready and mixer.music.get_busy():
            return mixer.music.get_pos() / 1000.0
        return 0

    def get_track_duration(self, path):
        if HAS_MUTAGEN:
            try:
                return MP3(path).info.length
            except Exception:
                pass
        return 0

    @property
    def volume(self):
        return self._volume

    @volume.setter
    def volume(self, value):
        self._volume = max(0.0, min(1.0, value))
        if self.is_ready:
            mixer.music.set_volume(self._volume)

    def get_playlists(self):
        if not PLAYLISTS_DIR.exists():
            return []
        return [f.stem for f in PLAYLISTS_DIR.glob("*.json")]

    def new_playlist(self, name):
        path = PLAYLISTS_DIR / f"{name}.json"
        if not path.exists():
            path.write_text("[]")
            return True
        return False

    def add_to_playlist(self, name, song_path):
        path = PLAYLISTS_DIR / f"{name}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if song_path not in data:
                    data.append(song_path)
                    path.write_text(json.dumps(data))
                    return True
            except Exception:
                pass
        return False

def load_stats():
    if not ANALYTICS_FILE.exists():
        return {}
    try:
        return json.loads(ANALYTICS_FILE.read_text())
    except Exception:
        return {}

def save_stats(data):
    ANALYTICS_FILE.write_text(json.dumps(data, indent=2))

def ensure_stats_defaults(data):
    data.setdefault("total_downloads", 0)
    data.setdefault("total_plays", 0)
    data.setdefault("history", [])
    return data

def log_download(title, author):
    stats = ensure_stats_defaults(load_stats())
    stats["total_downloads"] += 1
    stats["history"].append({
        "action": "download",
        "title": title,
        "author": author,
        "ts": datetime.now().isoformat()
    })
    stats["history"] = stats["history"][-200:]
    save_stats(stats)

def log_play(title):
    stats = ensure_stats_defaults(load_stats())
    stats["total_plays"] += 1
    stats["history"].append({
        "action": "play",
        "title": title,
        "ts": datetime.now().isoformat()
    })
    stats["history"] = stats["history"][-200:]
    save_stats(stats)

def get_sparkline_data():
    stats = ensure_stats_defaults(load_stats())
    today = datetime.now().date()
    counts = [0.0] * 10
    
    for event in stats.get("history", []):
        try:
            event_date = datetime.fromisoformat(event["ts"]).date()
            days_ago = (today - event_date).days
            if 0 <= days_ago < 10:
                counts[9 - days_ago] += 1
        except Exception:
            continue
            
    return counts

def get_weekly_activity():
    stats = ensure_stats_defaults(load_stats())
    today = datetime.now().date()
    grid = {}
    
    for event in stats.get("history", []):
        try:
            dt = datetime.fromisoformat(event["ts"]).date()
            days_ago = (today - dt).days
            if days_ago < 28:
                week = days_ago // 7
                dow = dt.weekday()
                grid[(week, dow)] = grid.get((week, dow), 0) + 1
        except Exception:
            continue
            
    blocks = " ░▒▓█"
    rows = []
    for w in range(3, -1, -1):
        row = []
        for d in range(7):
            val = grid.get((w, d), 0)
            idx = min(val, 4)
            row.append(blocks[idx])
        rows.append(row)
    return rows

class Visualizer(Widget):
    DEFAULT_CSS = "Visualizer { width: 100%; height: 1fr; content-align: center middle; }"

    def __init__(self):
        super().__init__()
        self.bar_count = 32
        self.max_height = 12
        self.amplitudes = [0.0] * self.bar_count
        self.is_active = False

    def on_mount(self):
        self.set_interval(1/12, self.update_frame)

    def start(self):
        self.is_active = True

    def stop(self):
        self.is_active = False

    def update_frame(self):
        if self.is_active:
            center = self.bar_count / 2
            for i in range(self.bar_count):
                distance = abs(i - center) / center
                target = random.uniform(
                    self.max_height * (1 - distance * 0.5) * 0.1,
                    self.max_height * (1 - distance * 0.5)
                )
                self.amplitudes[i] += (target - self.amplitudes[i]) * 0.3
        else:
            for i in range(self.bar_count):
                self.amplitudes[i] *= 0.82
                if self.amplitudes[i] < 0.1:
                    self.amplitudes[i] = 0
        self.refresh()

    def render(self):
        palette = [
            Theme.GROOVE, Theme.GROOVE, Theme.MUTED, Theme.MUTED,
            Theme.DIM_ACC, Theme.DIM_ACC, Theme.ACCENT, Theme.ACCENT,
            Theme.ACCENT, Theme.ACCENT2, Theme.ACCENT2, Theme.TEXT,
        ]
        chars = " ▁▂▃▄▅▆▇█"
        lines = []
        
        for h in range(self.max_height, 0, -1):
            row_parts = []
            color = palette[min(h - 1, len(palette) - 1)]
            for amp in self.amplitudes:
                if amp >= h:
                    row_parts.append(f"[{color}]█[/]")
                elif amp > h - 1:
                    char_idx = min(int((amp - (h - 1)) * 8) + 1, 8)
                    row_parts.append(f"[{color}]{chars[char_idx]}[/]")
                else:
                    row_parts.append(" ")
            lines.append("".join(row_parts))
            
        return Text.from_markup("\n".join(lines))

class ControlBar(Widget):
    DEFAULT_CSS = f"""
    ControlBar {{
        dock: bottom;
        height: 4;
        background: {Theme.MANTLE};
        border-top: solid {Theme.GROOVE};
        padding: 0 3;
    }}
    ControlBar Static {{
        height: 1;
    }}
    ControlBar Button {{
        min-width: 4;
        height: 1;
        margin: 0 1 0 0;
        border: none;
        background: transparent;
        color: {Theme.SUB};
    }}
    ControlBar Button:hover {{
        color: {Theme.ACCENT};
        background: transparent;
    }}
    ControlBar #progress_container {{
        height: 1;
    }}
    ControlBar #playback_progress {{
        width: 1fr;
    }}
    ControlBar #timestamp {{
        width: auto;
        margin-left: 2;
        color: {Theme.MUTED};
    }}
    """

    def compose(self) -> ComposeResult:
        yield Static(f"[{Theme.MUTED}]  no track[/]", id="track_info")
        with Horizontal(id="progress_container"):
            yield ProgressBar(id="playback_progress", show_eta=False, show_percentage=False)
            yield Static("", id="timestamp")
        with Horizontal(id="media_controls"):
            yield Button("⏮", id="btn_prev")
            yield Button("▶", id="btn_pp")
            yield Button("⏹", id="btn_stop")
            yield Button("⏭", id="btn_next")
            yield Static(f" [{Theme.GROOVE}]·[/] ", id="sep_1")
            yield Button("－", id="btn_vol_down")
            yield Static(f"[{Theme.ACCENT}]70%[/]", id="vol_display")
            yield Button("＋", id="btn_vol_up")
            yield Static(f" [{Theme.GROOVE}]·[/] ", id="sep_2")
            yield Button("⬆", id="btn_expand")

    def update_track(self, title="", author=""):
        if title:
            markup = f"[bold {Theme.TEXT}]{escape(title)}[/]"
            if author:
                markup += f"  [{Theme.MUTED}]{escape(author)}[/]"
        else:
            markup = f"[{Theme.MUTED}]  no track[/]"
        self.query_one("#track_info", Static).update(Text.from_markup(markup))

    def update_progress(self, current, total):
        bar = self.query_one("#playback_progress", ProgressBar)
        label = self.query_one("#timestamp", Static)
        
        if total > 0:
            bar.update(total=total, progress=current)
            label.update(Text.from_markup(
                f"[{Theme.MUTED}]{format_duration(current)}[/] [{Theme.GROOVE}]/[/] [{Theme.SUB}]{format_duration(total)}[/]"
            ))
        else:
            bar.update(total=100, progress=0)
            label.update(Text.from_markup(f"[{Theme.MUTED}]{format_duration(current)}[/]"))

    def update_volume_ui(self, percentage):
        filled = round(percentage / 100 * 8)
        bar_str = "━" * filled + "╌" * (8 - filled)
        self.query_one("#vol_display", Static).update(
            Text.from_markup(
                f"[{Theme.ACCENT}]{'━' * filled}[/][{Theme.GROOVE}]{'╌' * (8 - filled)}[/] [{Theme.MUTED}]{percentage}%[/]"
            )
        )

class AffinyApp(App):
    CSS_PATH = "style.tcss"
    TITLE = "Affiny"
    SUB_TITLE = "music, offline"

    BINDINGS = [
        Binding("d", "navigate('discover')", "Discover"),
        Binding("l", "navigate('library')", "Library"),
        Binding("p", "navigate('profile')", "Profile"),
        Binding("space", "toggle_playback", "Play/Pause", priority=True),
        Binding("m", "toggle_fullscreen", "Expand"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self):
        super().__init__()
        initialize_app()
        self.engine = AudioEngine()
        self.search_results = []
        self.current_title = ""
        self.current_author = ""
        self.current_duration = 0
        self.queue = []
        self.queue_index = -1
        self.is_fullscreen = False
        self.current_view = "discover"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)

        with Horizontal(id="app_shell"):
            with Vertical(id="sidebar"):
                yield Static(f"[bold {Theme.ACCENT}]A[/][bold {Theme.TEXT}]ffiny[/]", id="app_logo")
                yield Button("Discover", id="nav_discover", classes="nav-link active")
                yield Button("Library", id="nav_library", classes="nav-link")
                yield Button("Profile", id="nav_profile", classes="nav-link")

            with Vertical(id="main_stage"):
                with ContentSwitcher(initial="page_discover", id="view_manager"):
                    with Vertical(id="page_discover", classes="tab"):
                        yield Input(placeholder="Search YouTube...", id="search_bar")
                        yield LoadingIndicator(id="search_loader")
                        with Vertical(id="download_overlay"):
                            yield Static("", id="download_label")
                            yield ProgressBar(id="download_bar", show_eta=False)
                        yield ListView(id="search_view")
                        with Horizontal(classes="toolbar"):
                            yield Button("Download", id="btn_dl_action", classes="primary")

                    with Vertical(id="page_library", classes="tab"):
                        yield DataTable(id="library_grid")
                        with Horizontal(classes="toolbar"):
                            yield Button("Play", id="btn_lib_play", classes="primary")
                            yield Button("Delete", id="btn_lib_del", classes="danger")
                            yield Button("Refresh", id="btn_lib_sync", classes="ghost")

                    with Vertical(id="page_profile", classes="tab"):
                        yield Static(f"[bold {Theme.TEXT}]User Activity[/]", id="profile_header")
                        with Horizontal(id="metrics_row"):
                            with Vertical(classes="metric-box"):
                                yield Static(f"[{Theme.MUTED}]DOWNLOADS[/]", classes="metric-tag")
                                yield Digits("0", id="val_downloads")
                            with Vertical(classes="metric-box"):
                                yield Static(f"[{Theme.MUTED}]PLAYS[/]", classes="metric-tag")
                                yield Digits("0", id="val_plays")
                            with Vertical(classes="metric-box"):
                                yield Static(f"[{Theme.MUTED}]LATEST[/]", classes="metric-tag")
                                yield Static("", id="val_last_event", classes="metric-text")
                        yield Static(f"[{Theme.MUTED}]TRENDS[/]", classes="sub-section")
                        yield Sparkline(get_sparkline_data(), id="usage_spark")
                        yield Static(f"[{Theme.MUTED}]ACTIVITY HEATMAP[/]", classes="sub-section")
                        yield DataTable(id="heatmap_grid")

        with Vertical(id="fullscreen_view"):
            yield Static("", id="fs_track_title", classes="fs-hero-text")
            yield Static("", id="fs_track_author", classes="fs-sub-text")
            yield Center(Visualizer())
            with Horizontal(classes="fs-controls"):
                yield Button("⏮", id="fs_prev")
                yield Button("⏯", id="fs_pp")
                yield Button("⏹", id="fs_stop")
                yield Button("⏭", id="fs_next")
                yield Button("⬇", id="fs_close")

        yield ControlBar()
        yield Footer()

    def on_mount(self):
        lib = self.query_one("#library_grid", DataTable)
        lib.add_columns("Title", "Size")
        lib.cursor_type = "row"

        heat = self.query_one("#heatmap_grid", DataTable)
        heat.add_columns("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        heat.show_header = True
        heat.show_cursor = False

        self.query_one("#fullscreen_view").display = False
        self.query_one("#search_loader").display = False
        self.query_one("#download_overlay").display = False

        self.sync_library()
        self.sync_profile()
        self.query_one(ControlBar).update_volume_ui(int(self.engine.volume * 100))
        self.set_interval(1, self.on_playback_tick)

    def action_navigate(self, view_id):
        if self.is_fullscreen:
            return
        
        self.current_view = view_id
        self.query_one(ContentSwitcher).current = f"page_{view_id}"
        
        for link in self.query(".nav-link"):
            link.remove_class("active")
        self.query_one(f"#nav_{view_id}").add_class("active")
        
        if view_id == "library":
            self.sync_library()
        elif view_id == "profile":
            self.sync_profile()

    def action_toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.query_one("#app_shell").display = not self.is_fullscreen
        self.query_one("#fullscreen_view").display = self.is_fullscreen
        
        viz = self.query_one(Visualizer)
        if self.is_fullscreen:
            title = self.current_title or "No track"
            self.query_one("#fs_track_title", Static).update(
                Text.from_markup(f"[bold {Theme.TEXT}]{escape(title)}[/]")
            )
            self.query_one("#fs_track_author", Static).update(
                Text.from_markup(f"[{Theme.MUTED}]{escape(self.current_author)}[/]")
            )
            if self.engine.is_playing():
                viz.start()
        else:
            viz.stop()

    def set_search_state(self, loading):
        view = self.query_one("#search_view", ListView)
        loader = self.query_one("#search_loader", LoadingIndicator)
        
        if loading:
            view.clear()
        
        loader.display = loading
        view.display = not loading

    def render_search_results(self, results):
        view = self.query_one("#search_view", ListView)
        self.search_results = results
        self.set_search_state(False)
        view.clear()

        if not results or (len(results) == 1 and not results[0]["url"]):
            message = results[0]["title"] if results else "No results found."
            view.append(ListItem(
                Static(Text.from_markup(f"[{Theme.MUTED}]{escape(message)}[/]")),
                disabled=True,
            ))
            return

        for i, res in enumerate(results):
            title = escape(res.get("title", "Unknown"))
            author = escape(res.get("author") or "Unknown Channel")
            dur = get_result_duration(res)
            
            dur_style = f"[bold {Theme.ERR}]LIVE[/]" if res.get("is_live") else f"[{Theme.MUTED}]{dur}[/]"
            
            item = ListItem(
                Vertical(
                    Horizontal(
                        Static(Text.from_markup(f"[{Theme.MUTED}]{i + 1:>2}[/]  [bold {Theme.TEXT}]{title}[/]"), classes="row-title"),
                        Static(Text.from_markup(f"[{Theme.SUB}]{author}[/]"), classes="row-author"),
                        Static(Text.from_markup(dur_style), classes="row-duration"),
                        classes="row-container"
                    ),
                    classes="result-card"
                )
            )
            view.append(item)
        view.index = 0

    def toggle_download_status(self, visible, msg=""):
        overlay = self.query_one("#download_overlay", Vertical)
        label = self.query_one("#download_label", Static)
        bar = self.query_one("#download_bar", ProgressBar)
        
        self.query_one("#btn_dl_action", Button).disabled = visible
        overlay.display = visible
        
        if visible:
            bar.update(total=None, progress=0)
            label.update(Text.from_markup(f"[{Theme.SUB}]{escape(msg)}[/]"))

    def update_download_ui(self, msg, progress=None, speed=None):
        overlay = self.query_one("#download_overlay", Vertical)
        label = self.query_one("#download_label", Static)
        bar = self.query_one("#download_bar", ProgressBar)
        
        overlay.display = True
        if progress is None:
            bar.update(total=None, progress=0)
        else:
            bar.update(total=100, progress=max(0, min(progress, 100)))
            
        suffix = f"  {format_size(speed)}/s" if speed else ""
        label.update(Text.from_markup(f"[{Theme.SUB}]{escape(msg + suffix)}[/]"))

    async def on_input_submitted(self, event: Input.Submitted):
        if event.input.id == "search_bar" and event.value.strip():
            self.run_search(event.value.strip())

    @work(exclusive=True, thread=True)
    def run_search(self, query):
        self.call_from_thread(self.set_search_state, True)
        results = search_youtube(query)
        self.call_from_thread(self.render_search_results, results)

    async def on_button_pressed(self, event: Button.Pressed):
        btn_id = event.button.id
        
        actions = {
            "btn_dl_action": self.handle_download,
            "btn_lib_play": self.handle_library_play,
            "btn_lib_del": self.handle_library_delete,
            "btn_lib_sync": self.sync_library,
            "btn_prev": self.play_previous,
            "fs_prev": self.play_previous,
            "btn_pp": self.action_toggle_playback,
            "fs_pp": self.action_toggle_playback,
            "btn_stop": self.stop_playback,
            "fs_stop": self.stop_playback,
            "btn_next": self.play_next,
            "fs_next": self.play_next,
            "btn_expand": self.action_toggle_fullscreen,
            "fs_close": self.action_toggle_fullscreen,
            "btn_vol_up": lambda: self.adjust_volume(0.1),
            "btn_vol_down": lambda: self.adjust_volume(-0.1),
            "nav_discover": lambda: self.action_navigate("discover"),
            "nav_library": lambda: self.action_navigate("library"),
            "nav_profile": lambda: self.action_navigate("profile"),
        }
        
        if btn_id in actions:
            res = actions[btn_id]()
            if hasattr(res, "__await__"):
                await res

    def adjust_volume(self, delta):
        self.engine.volume += delta
        self.query_one(ControlBar).update_volume_ui(int(self.engine.volume * 100))

    def on_playback_tick(self):
        if self.engine.is_playing():
            self.query_one(ControlBar).update_progress(self.engine.get_position(), self.current_duration)

    async def handle_download(self):
        view = self.query_one("#search_view", ListView)
        idx = view.index
        
        if idx is None or idx < 0 or idx >= len(self.search_results):
            self.notify("Please select a result first", severity="warning")
            return
            
        item = self.search_results[idx]
        if not item["url"]:
            return
            
        self.toggle_download_status(True, f"Preparing {item['title']}...")
        self.process_download(item)

    @work(exclusive=True, thread=True)
    def process_download(self, item):
        title = item["title"]

        def progress_hook(data):
            status = data.get("status")
            if status == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                downloaded = data.get("downloaded_bytes", 0)
                progress = (downloaded / total * 100) if total else None
                self.call_from_thread(
                    self.update_download_ui,
                    f"Downloading {title}",
                    progress=progress,
                    speed=data.get("speed")
                )
            elif status == "finished":
                self.call_from_thread(self.update_download_ui, f"Processing {title}...", progress=100)

        try:
            filename = download_audio(item["url"], str(SONGS_DIR), progress_callback=progress_hook)
            log_download(filename, item["author"])
            self.call_from_thread(self.sync_library)
            self.call_from_thread(self.sync_profile)
            self.call_from_thread(self.notify, f"Downloaded: {filename}")
        except Exception as e:
            self.call_from_thread(self.notify, f"Download failed: {e}", severity="error")
        finally:
            self.call_from_thread(self.toggle_download_status, False)

    def sync_library(self):
        grid = self.query_one("#library_grid", DataTable)
        grid.clear()
        for song in self.engine.get_available_songs():
            grid.add_row(song["name"], song["size"])

    def handle_library_play(self):
        grid = self.query_one("#library_grid", DataTable)
        songs = self.engine.get_available_songs()
        
        if grid.cursor_row is not None and 0 <= grid.cursor_row < len(songs):
            self.queue = songs
            self.queue_index = grid.cursor_row
            self.start_queued_track()

    def start_queued_track(self):
        if 0 <= self.queue_index < len(self.queue):
            song = self.queue[self.queue_index]
            if self.engine.play(song["path"]):
                self.current_title = song["name"]
                self.current_author = ""
                self.current_duration = self.engine.get_track_duration(song["path"])
                
                log_play(song["name"])
                
                bar = self.query_one(ControlBar)
                bar.update_track(song["name"])
                bar.update_progress(0, self.current_duration)
                
                self.notify(f"Playing: {song['name']}")
                
                if self.is_fullscreen:
                    self.query_one("#fs_track_title", Static).update(song["name"])
                    self.query_one(Visualizer).start()
            else:
                self.notify("Could not play track", severity="warning")

    def play_next(self):
        if self.queue and self.queue_index < len(self.queue) - 1:
            self.queue_index += 1
            self.start_queued_track()

    def play_previous(self):
        if self.queue and self.queue_index > 0:
            self.queue_index -= 1
            self.start_queued_track()

    def action_toggle_playback(self):
        if self.engine.is_playing():
            self.engine.pause()
            self.notify("Playback paused")
            if self.is_fullscreen:
                self.query_one(Visualizer).stop()
        elif self.engine.active_track:
            self.engine.resume()
            self.notify("Playback resumed")
            if self.is_fullscreen:
                self.query_one(Visualizer).start()

    def stop_playback(self):
        self.engine.stop()
        bar = self.query_one(ControlBar)
        bar.update_track()
        bar.update_progress(0, 0)
        self.notify("Playback stopped")
        
        if self.is_fullscreen:
            self.query_one(Visualizer).stop()
            self.query_one("#fs_track_title", Static).update("No track")
            self.query_one("#fs_track_author", Static).update("")

    def handle_library_delete(self):
        grid = self.query_one("#library_grid", DataTable)
        songs = self.engine.get_available_songs()
        
        if grid.cursor_row is not None and 0 <= grid.cursor_row < len(songs):
            song = songs[grid.cursor_row]
            self.engine.remove_song(song["path"])
            self.notify(f"Deleted: {song['name']}")
            self.sync_library()

    def sync_profile(self):
        stats = ensure_stats_defaults(load_stats())
        self.query_one("#val_downloads", Digits).update(str(stats["total_downloads"]))
        self.query_one("#val_plays", Digits).update(str(stats["total_plays"]))
        
        history = stats.get("history", [])
        last_event_ui = self.query_one("#val_last_event", Static)
        
        if history:
            last = history[-1]
            last_event_ui.update(Text.from_markup(
                f"[{Theme.TEXT}]{escape(last.get('action', ''))} — {escape(last.get('title', ''))}[/]"
            ))
        else:
            last_event_ui.update(Text.from_markup(f"[{Theme.MUTED}]No activity recorded[/]"))
            
        try:
            self.query_one("#usage_spark", Sparkline).data = get_sparkline_data()
        except Exception:
            pass
            
        try:
            grid = self.query_one("#heatmap_grid", DataTable)
            grid.clear()
            
            blocks = " ░▒▓█"
            colors = [Theme.GROOVE, Theme.MUTED, Theme.SUB, Theme.DIM_ACC, Theme.ACCENT]
            
            for row in get_weekly_activity():
                styled_row = []
                for char in row:
                    color_idx = min(blocks.find(char), 4)
                    styled_row.append(Text.from_markup(f"[{colors[color_idx]}]{char * 2}[/]"))
                grid.add_row(*styled_row)
        except Exception:
            pass

if __name__ == "__main__":
    AffinyApp().run()
