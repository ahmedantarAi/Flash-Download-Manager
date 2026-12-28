"""Standalone UI preview window for Flash Download Manager (FlashDM)."""

from __future__ import annotations

import customtkinter as ctk

ctk.set_appearance_mode("dark")

WIN_BG = "#141416"
WIN_SIDEBAR = "#1c1c1f"
WIN_CARD = "#232326"
WIN_BORDER = "#303034"
WIN_ACCENT = "#0a84ff"
WIN_ACCENT_HOVER = "#0071e3"
WIN_TEXT_MAIN = "#f4f4f6"
WIN_TEXT_MUTED = "#8e8e93"
WIN_INPUT = "#18181b"


class WindowsCleanPreview(ctk.CTk):
    """Preview window showcasing the Flash Download Manager (FlashDM) desktop layout."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Flash Download Manager — [16x Turbo]")
        self.geometry("980x640")
        self.configure(fg_color=WIN_BG)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)

        # 1. Left Sidebar
        sidebar = ctk.CTkFrame(body, width=220, fg_color=WIN_SIDEBAR, corner_radius=0)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        logo_box = ctk.CTkFrame(sidebar, fg_color="transparent")
        logo_box.pack(fill="x", padx=16, pady=(20, 15))

        ctk.CTkLabel(
            logo_box,
            text="FlashDM",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=WIN_TEXT_MAIN,
        ).pack(side="left")

        ctk.CTkLabel(
            logo_box,
            text="16x",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#30d158",
            fg_color="#182e20",
            corner_radius=6,
            padx=6,
            pady=2,
        ).pack(side="right")

        ctk.CTkLabel(
            sidebar,
            text="TASKS",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=WIN_TEXT_MUTED,
        ).pack(anchor="w", padx=16, pady=(10, 6))

        nav_items = [
            ("Active Tasks", "1", True),
            ("Download Queue", "3", False),
            ("Completed", "12", False),
        ]

        for title, count, is_active in nav_items:
            btn = ctk.CTkButton(
                sidebar,
                text=f"{title}  ({count})" if count else title,
                anchor="w",
                fg_color=WIN_ACCENT if is_active else "transparent",
                hover_color=WIN_ACCENT_HOVER if is_active else WIN_CARD,
                text_color="#ffffff" if is_active else WIN_TEXT_MAIN,
                height=34,
                corner_radius=6,
                font=ctk.CTkFont(size=12, weight="bold" if is_active else "normal"),
            )
            btn.pack(fill="x", padx=10, pady=2)

        ctk.CTkLabel(
            sidebar,
            text="ENVIRONMENT",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=WIN_TEXT_MUTED,
        ).pack(anchor="w", padx=16, pady=(24, 6))

        status_box = ctk.CTkFrame(
            sidebar,
            fg_color=WIN_INPUT,
            corner_radius=6,
            border_width=1,
            border_color=WIN_BORDER,
        )
        status_box.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(
            status_box,
            text="● aria2c: Ready (16x)\n● ffmpeg: Ready\n● Deno: Ready",
            justify="left",
            font=ctk.CTkFont(family="Consolas", size=10),
            text_color=WIN_TEXT_MUTED,
        ).pack(anchor="w", padx=10, pady=8)

        ctk.CTkFrame(body, width=1, fg_color=WIN_BORDER).pack(side="left", fill="y")

        # 2. Right Workspace
        workspace = ctk.CTkFrame(body, fg_color="transparent")
        workspace.pack(side="right", fill="both", expand=True, padx=24, pady=20)

        input_card = ctk.CTkFrame(
            workspace,
            fg_color=WIN_CARD,
            corner_radius=8,
            border_width=1,
            border_color=WIN_BORDER,
        )
        input_card.pack(fill="x", pady=(0, 18))

        url_entry = ctk.CTkEntry(
            input_card,
            placeholder_text="Enter YouTube link, video URL, or direct file link...",
            height=38,
            fg_color=WIN_INPUT,
            border_width=1,
            border_color=WIN_BORDER,
            text_color=WIN_TEXT_MAIN,
            corner_radius=6,
        )
        url_entry.pack(side="left", fill="x", expand=True, padx=(10, 8), pady=8)

        start_btn = ctk.CTkButton(
            input_card,
            text="Download",
            width=100,
            height=38,
            fg_color=WIN_ACCENT,
            hover_color=WIN_ACCENT_HOVER,
            corner_radius=6,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        start_btn.pack(side="right", padx=(0, 10), pady=8)

        card = ctk.CTkFrame(
            workspace,
            fg_color=WIN_CARD,
            corner_radius=8,
            border_width=1,
            border_color=WIN_BORDER,
        )
        card.pack(fill="x", pady=(0, 18), ipady=8)

        ctk.CTkLabel(
            card,
            text="DOWNLOADING (TASK 1 OF 4)",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=WIN_ACCENT,
        ).pack(anchor="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(
            card,
            text="Windows_Server_Architecture_and_Security_Guide.mp4",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=WIN_TEXT_MAIN,
        ).pack(anchor="w", padx=16, pady=(0, 12))

        pbar = ctk.CTkProgressBar(
            card,
            height=6,
            fg_color=WIN_INPUT,
            progress_color=WIN_ACCENT,
            corner_radius=3,
        )
        pbar.set(0.64)
        pbar.pack(fill="x", padx=16, pady=(0, 8))

        stats = ctk.CTkFrame(card, fg_color="transparent")
        stats.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(
            stats,
            text="64%  •  960 MB of 1.48 GB",
            font=ctk.CTkFont(size=12),
            text_color=WIN_TEXT_MAIN,
        ).pack(side="left")
        ctk.CTkLabel(
            stats,
            text="18.2 MB/s  •  ETA: 29s",
            font=ctk.CTkFont(size=12),
            text_color=WIN_TEXT_MUTED,
        ).pack(side="right")

        ctk.CTkFrame(card, height=1, fg_color=WIN_BORDER).pack(
            fill="x", padx=16, pady=(0, 10)
        )

        ctk.CTkLabel(
            card,
            text="Concurrent Streams (aria2c engine):",
            font=ctk.CTkFont(size=11),
            text_color=WIN_TEXT_MUTED,
        ).pack(anchor="w", padx=16, pady=(0, 6))

        threads_bar = ctk.CTkFrame(card, fg_color="transparent")
        threads_bar.pack(anchor="w", padx=16, pady=(0, 14))

        for i in range(16):
            c = WIN_ACCENT if i < 13 else ("#505056" if i < 15 else WIN_INPUT)
            ctk.CTkFrame(
                threads_bar, width=22, height=8, fg_color=c, corner_radius=2
            ).grid(row=0, column=i, padx=2)

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(anchor="w", padx=16)

        ctk.CTkButton(
            actions,
            text="Pause",
            width=75,
            height=28,
            fg_color=WIN_INPUT,
            border_width=1,
            border_color=WIN_BORDER,
            text_color=WIN_TEXT_MAIN,
            hover_color=WIN_BORDER,
            corner_radius=6,
            font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            actions,
            text="Cancel",
            width=75,
            height=28,
            fg_color=WIN_INPUT,
            border_width=1,
            border_color=WIN_BORDER,
            text_color="#ff453a",
            hover_color=WIN_BORDER,
            corner_radius=6,
            font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            actions,
            text="Open Folder",
            width=95,
            height=28,
            fg_color="transparent",
            text_color=WIN_TEXT_MUTED,
            hover_color=WIN_BORDER,
            corner_radius=6,
            font=ctk.CTkFont(size=11),
        ).pack(side="left")

        footer = ctk.CTkFrame(
            workspace,
            fg_color=WIN_CARD,
            corner_radius=6,
            border_width=1,
            border_color=WIN_BORDER,
            height=30,
        )
        footer.pack(fill="x", side="bottom")
        ctk.CTkLabel(
            footer,
            text="Flash Download Manager  •  Turbo: Enabled (16x)  •  Auto-Categorize: ON",
            font=ctk.CTkFont(size=11),
            text_color=WIN_TEXT_MUTED,
        ).pack(side="left", padx=12, pady=4)


if __name__ == "__main__":
    app = WindowsCleanPreview()
    app.mainloop()
