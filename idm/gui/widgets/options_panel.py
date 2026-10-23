"""Options panel for Video, Audio, Direct, Turbo 16x, Speed Limit, Subtitles, and Auto-Shutdown."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from idm.core.models import (
    AudioOptions,
    Container,
    DownloadMode,
    FrameRate,
    Mp3Bitrate,
    Resolution,
    VideoOptions,
)
from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_PRIMARY_ACCENT,
    COLOR_PRIMARY_HOVER,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_STATUS_WARNING,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
)
from idm.gui.view_models import (
    BITRATE_LABELS,
    BPS_TO_SPEED_PRESET,
    CONTAINER_LABELS,
    FPS_LABELS,
    LABEL_TO_BITRATE,
    LABEL_TO_CONTAINER,
    LABEL_TO_FPS,
    LABEL_TO_RESOLUTION,
    RESOLUTION_LABELS,
    SPEED_PRESETS,
)


class OptionsPanel(ctk.CTkFrame):
    """Dynamic options panel displaying format choices, Turbo mode, speed limiter, and auto-shutdown."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)

        self._on_change_cb: Callable[[], None] | None = None
        self._panel_enabled: bool = True
        self._aria2_available: bool = True
        self.grid_columnconfigure(0, weight=1)

        # 1. Video Frame
        self._video_frame = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._video_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._video_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        # Quality
        q_box = ctk.CTkFrame(self._video_frame, fg_color="transparent")
        q_box.grid(row=0, column=0, padx=12, pady=10, sticky="ew")
        ctk.CTkLabel(
            q_box,
            text="RESOLUTION",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(anchor="w")
        self._quality_menu = ctk.CTkOptionMenu(
            q_box,
            values=list(LABEL_TO_RESOLUTION.keys()),
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            button_color=COLOR_SECONDARY_BUTTON,
            button_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._notify_change,
        )
        self._quality_menu.pack(fill="x", pady=(4, 0))
        self._quality_menu.set(RESOLUTION_LABELS[Resolution.P1080])

        # FPS
        fps_box = ctk.CTkFrame(self._video_frame, fg_color="transparent")
        fps_box.grid(row=0, column=1, padx=12, pady=10, sticky="ew")
        ctk.CTkLabel(
            fps_box,
            text="FRAME RATE",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(anchor="w")
        self._fps_seg = ctk.CTkSegmentedButton(
            fps_box,
            values=list(LABEL_TO_FPS.keys()),
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            selected_color=COLOR_PRIMARY_ACCENT,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_SECONDARY_BUTTON,
            unselected_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._notify_change,
        )
        self._fps_seg.pack(fill="x", pady=(4, 0))
        self._fps_seg.set(FPS_LABELS[FrameRate.FPS30])

        # Container
        c_box = ctk.CTkFrame(self._video_frame, fg_color="transparent")
        c_box.grid(row=0, column=2, padx=12, pady=10, sticky="ew")
        ctk.CTkLabel(
            c_box,
            text="CONTAINER",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(anchor="w")
        self._container_menu = ctk.CTkOptionMenu(
            c_box,
            values=list(LABEL_TO_CONTAINER.keys()),
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            button_color=COLOR_SECONDARY_BUTTON,
            button_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._notify_change,
        )
        self._container_menu.pack(fill="x", pady=(4, 0))
        self._container_menu.set(CONTAINER_LABELS[Container.MP4])

        # Subtitles / CC checkbox
        sub_box = ctk.CTkFrame(self._video_frame, fg_color="transparent")
        sub_box.grid(row=0, column=3, padx=12, pady=10, sticky="ew")
        ctk.CTkLabel(
            sub_box,
            text="CAPTIONS",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(anchor="w")
        self._subtitles_var = ctk.BooleanVar(value=False)
        self._subtitles_cb = ctk.CTkCheckBox(
            sub_box,
            text="Download Subtitles / CC (.srt)",
            variable=self._subtitles_var,
            font=("Segoe UI", 11),
            text_color=COLOR_TEXT_MAIN,
            fg_color=COLOR_PRIMARY_ACCENT,
            hover_color=COLOR_PRIMARY_HOVER,
            border_color=COLOR_BORDER,
            corner_radius=4,
            command=self._notify_change,
        )
        self._subtitles_cb.pack(anchor="w", pady=(6, 0))

        # 2. Audio Frame
        self._audio_frame = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._audio_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._audio_frame.grid_columnconfigure(0, weight=1)

        br_box = ctk.CTkFrame(self._audio_frame, fg_color="transparent")
        br_box.grid(row=0, column=0, padx=14, pady=10, sticky="w")
        ctk.CTkLabel(
            br_box,
            text="MP3 BITRATE",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(anchor="w")
        self._bitrate_menu = ctk.CTkOptionMenu(
            br_box,
            values=list(LABEL_TO_BITRATE.keys()),
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            button_color=COLOR_SECONDARY_BUTTON,
            button_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._notify_change,
        )
        self._bitrate_menu.pack(fill="x", pady=(4, 0))
        self._bitrate_menu.set(BITRATE_LABELS[Mp3Bitrate.K320])

        # 3. Direct Frame
        self._direct_frame = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._direct_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._direct_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self._direct_frame,
            text=(
                "Direct mode streams and saves arbitrary files with automatic "
                "16x aria2c acceleration and HTTP Range pause/resume."
            ),
            font=("Segoe UI", 12),
            text_color=COLOR_TEXT_MUTED,
        ).grid(row=0, column=0, padx=16, pady=12, sticky="w")

        # 4. Common Power-User Card: Speed Limit + Auto-Shutdown + Turbo Acceleration
        self._common_frame = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._common_frame.grid(row=1, column=0, sticky="ew")
        self._common_frame.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            self._common_frame,
            text="Speed Limit:",
            font=("Segoe UI", 12, "bold"),
            text_color=COLOR_TEXT_MAIN,
        ).grid(row=0, column=0, padx=(14, 8), pady=(10, 6), sticky="w")

        self._speed_menu = ctk.CTkOptionMenu(
            self._common_frame,
            values=list(SPEED_PRESETS.keys()),
            width=130,
            height=28,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            button_color=COLOR_SECONDARY_BUTTON,
            button_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_speed_preset_changed,
        )
        self._speed_menu.grid(row=0, column=1, padx=(0, 6), pady=(10, 6), sticky="w")
        self._speed_menu.set("Unlimited")

        self._custom_speed_var = ctk.StringVar(value="1000")
        self._custom_speed_entry = ctk.CTkEntry(
            self._common_frame,
            textvariable=self._custom_speed_var,
            placeholder_text="KB/s",
            width=90,
            height=28,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
        )
        self._custom_speed_entry.grid(row=0, column=2, padx=(0, 6), pady=(10, 6), sticky="w")
        self._custom_speed_entry.grid_remove()

        self._shutdown_var = ctk.BooleanVar(value=False)
        self._shutdown_cb = ctk.CTkCheckBox(
            self._common_frame,
            text="Shutdown PC when finished",
            variable=self._shutdown_var,
            font=("Segoe UI", 12),
            text_color=COLOR_TEXT_MAIN,
            fg_color=COLOR_PRIMARY_ACCENT,
            hover_color=COLOR_PRIMARY_HOVER,
            border_color=COLOR_BORDER,
            corner_radius=4,
            command=self._notify_change,
        )
        self._shutdown_cb.grid(row=0, column=3, padx=14, pady=(10, 6), sticky="e")

        # 5. Turbo Acceleration Row (aria2c 16x multi-connection)
        self._turbo_var = ctk.BooleanVar(value=True)
        self._turbo_cb = ctk.CTkSwitch(
            self._common_frame,
            text="Turbo Acceleration (16x Connections via aria2c)",
            variable=self._turbo_var,
            font=("Segoe UI", 12, "bold"),
            text_color=COLOR_TEXT_MAIN,
            progress_color=COLOR_PRIMARY_ACCENT,
            button_color=COLOR_TEXT_MAIN,
            command=self._notify_change,
        )
        self._turbo_cb.grid(row=1, column=0, columnspan=2, padx=(14, 8), pady=(2, 10), sticky="w")

        self._turbo_hint_lbl = ctk.CTkLabel(
            self._common_frame,
            text="Accelerates downloads using multi-connection splitting.",
            font=("Segoe UI", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._turbo_hint_lbl.grid(
            row=1, column=2, columnspan=2, padx=(4, 14), pady=(2, 10), sticky="w"
        )

        # Initial visibility
        self.show_for_mode(DownloadMode.VIDEO)

    def show_for_mode(self, mode: DownloadMode) -> None:
        self._video_frame.grid_remove()
        self._audio_frame.grid_remove()
        self._direct_frame.grid_remove()

        if mode == DownloadMode.VIDEO:
            self._video_frame.grid()
        elif mode == DownloadMode.AUDIO:
            self._audio_frame.grid()
        elif mode == DownloadMode.DIRECT:
            self._direct_frame.grid()

    def get_video_options(self) -> VideoOptions:
        res = LABEL_TO_RESOLUTION.get(self._quality_menu.get(), Resolution.P1080)
        fps = LABEL_TO_FPS.get(self._fps_seg.get(), FrameRate.FPS30)
        container = LABEL_TO_CONTAINER.get(self._container_menu.get(), Container.MP4)
        subs = bool(self._subtitles_var.get())
        return VideoOptions(
            resolution=res,
            fps=fps,
            container=container,
            download_subtitles=subs,
        )

    def set_video_options(self, opts: VideoOptions) -> None:
        if opts.resolution in RESOLUTION_LABELS:
            self._quality_menu.set(RESOLUTION_LABELS[opts.resolution])
        if opts.fps in FPS_LABELS:
            self._fps_seg.set(FPS_LABELS[opts.fps])
        if opts.container in CONTAINER_LABELS:
            self._container_menu.set(CONTAINER_LABELS[opts.container])
        self._subtitles_var.set(opts.download_subtitles)

    def get_audio_options(self) -> AudioOptions:
        br = LABEL_TO_BITRATE.get(self._bitrate_menu.get(), Mp3Bitrate.K320)
        return AudioOptions(bitrate=br, embed_metadata=True, embed_thumbnail=True)

    def set_audio_options(self, opts: AudioOptions) -> None:
        if opts.bitrate in BITRATE_LABELS:
            self._bitrate_menu.set(BITRATE_LABELS[opts.bitrate])

    def get_download_subtitles(self) -> bool:
        return bool(self._subtitles_var.get())

    def set_download_subtitles(self, enabled: bool) -> None:
        self._subtitles_var.set(bool(enabled))

    def get_speed_limit_bps(self) -> int | None:
        label = self._speed_menu.get()
        preset_bps = SPEED_PRESETS.get(label, 0)
        if preset_bps == 0:
            return None
        if preset_bps > 0:
            return preset_bps
        raw = self._custom_speed_var.get().strip()
        try:
            kb = float(raw)
            if kb > 0:
                return int(kb * 1024)
        except ValueError:
            pass
        return None

    def set_speed_limit_bps(self, bps: int | None) -> None:
        val = bps or 0
        if val <= 0:
            self._speed_menu.set("Unlimited")
            self._custom_speed_entry.grid_remove()
        elif val in BPS_TO_SPEED_PRESET:
            self._speed_menu.set(BPS_TO_SPEED_PRESET[val])
            self._custom_speed_entry.grid_remove()
        else:
            self._speed_menu.set("Custom")
            self._custom_speed_var.set(str(max(1, val // 1024)))
            self._custom_speed_entry.grid()

    def get_shutdown_when_done(self) -> bool:
        return bool(self._shutdown_var.get())

    def set_shutdown_when_done(self, enabled: bool) -> None:
        self._shutdown_var.set(bool(enabled))

    def get_turbo_enabled(self) -> bool:
        return bool(self._turbo_var.get())

    def set_turbo_enabled(self, enabled: bool) -> None:
        self._turbo_var.set(bool(enabled))

    def set_aria2_available(self, available: bool) -> None:
        """Enable or disable the Turbo toggle depending on aria2c presence."""
        self._aria2_available = bool(available)
        if self._aria2_available:
            state = "normal" if self._panel_enabled else "disabled"
            self._turbo_cb.configure(state=state)
            self._turbo_hint_lbl.configure(
                text="Accelerates downloads using multi-connection splitting.",
                text_color=COLOR_TEXT_MUTED,
            )
        else:
            self._turbo_cb.configure(state="disabled")
            self._turbo_hint_lbl.configure(
                text=(
                    "Accelerates downloads using multi-connection splitting. "
                    "(Install: winget install aria2)"
                ),
                text_color=COLOR_STATUS_WARNING,
            )

    @property
    def turbo_hint_text(self) -> str:
        """Return the current Turbo acceleration status/tooltip note."""
        return str(self._turbo_hint_lbl.cget("text"))

    def set_enabled(self, enabled: bool) -> None:
        self._panel_enabled = bool(enabled)
        state = "normal" if enabled else "disabled"
        self._quality_menu.configure(state=state)
        self._fps_seg.configure(state=state)
        self._container_menu.configure(state=state)
        self._bitrate_menu.configure(state=state)
        self._subtitles_cb.configure(state=state)
        self._speed_menu.configure(state=state)
        self._custom_speed_entry.configure(state=state)
        self._turbo_cb.configure(
            state="normal" if (enabled and self._aria2_available) else "disabled"
        )

    def on_change(self, callback: Callable[[], None]) -> None:
        self._on_change_cb = callback

    def _on_speed_preset_changed(self, choice: str) -> None:
        if choice == "Custom":
            self._custom_speed_entry.grid()
        else:
            self._custom_speed_entry.grid_remove()
        self._notify_change()

    def _notify_change(self, *_args: object) -> None:
        if self._on_change_cb:
            self._on_change_cb()
