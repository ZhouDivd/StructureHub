"""Theme-aware QSS builder for the StructAI Viewer AI Copilot panel."""

from __future__ import annotations

from structai.viewer.themes import get_theme_tokens


def build_panel_qss(light: bool = False) -> str:
    """Return scoped QSS rules for CopilotPanel in light or dark mode."""
    tokens = get_theme_tokens(light)
    if light:
        t = {
            "panel_bg": tokens["bg_window"],
            "panel_border": tokens["border"],
            "header_bg": tokens["bg_surface"],
            "context_bg": tokens["bg_elevated"],
            "text": tokens["text_primary"],
            "muted": tokens["text_secondary"],
            "empty_hint": tokens["text_muted"],
            "accent": tokens["accent"],
            "accent_soft": tokens["accent_soft"],
            "user_bg": tokens["accent_soft"],
            "user_border": "#7dd3fc",
            "assistant_bg": tokens["bg_surface"],
            "assistant_border": tokens["border_subtle"],
            "tool_bg": tokens["bg_elevated"],
            "tool_border": tokens["border"],
            "approval_bg": "#fffbeb",
            "approval_border": "#f59e0b",
            "error_bg": "#fef2f2",
            "error_border": "#ef4444",
            "error_text": "#b91c1c",
            "chip_bg": tokens["bg_surface"],
            "chip_border": tokens["border"],
            "input_bg": tokens["bg_surface"],
        }
    else:
        t = {
            "panel_bg": tokens["bg_window"],
            "panel_border": tokens["border_subtle"],
            "header_bg": tokens["bg_surface"],
            "context_bg": "#161e2b",
            "text": tokens["text_primary"],
            "muted": tokens["text_muted"],
            "empty_hint": tokens["text_muted"],
            "accent": tokens["accent"],
            "accent_soft": tokens["accent_soft"],
            "user_bg": "#17324d",
            "user_border": "#2563eb",
            "assistant_bg": tokens["bg_surface"],
            "assistant_border": tokens["border"],
            "tool_bg": "#161e2b",
            "tool_border": tokens["border"],
            "approval_bg": "#241d12",
            "approval_border": "#d97706",
            "error_bg": "#2b1418",
            "error_border": "#dc2626",
            "error_text": "#fca5a5",
            "chip_bg": tokens["bg_elevated"],
            "chip_border": tokens["border"],
            "input_bg": tokens["bg_window"],
        }

    return f"""
QFrame#copilotPanel {{
    background-color: {t["panel_bg"]};
    border-left: 1px solid {t["panel_border"]};
    color: {t["text"]};
}}
QFrame#copilotHeader {{
    background-color: {t["header_bg"]};
    border-bottom: 1px solid {t["panel_border"]};
}}
QFrame#copilotContextBar {{
    background-color: {t["context_bg"]};
    border-bottom: 1px solid {t["panel_border"]};
}}
QLabel#copilotTitleLabel {{
    font-weight: 700;
    font-size: 13px;
    color: {t["accent"]};
}}
QLabel#copilotContextLabel {{
    color: {t["muted"]};
    font-size: 11px;
}}
QLabel#copilotEmptyHint {{
    color: {t["empty_hint"]};
    font-size: 11px;
    padding: 8px;
}}
QScrollArea#copilotFeedScroll, QWidget#copilotFeedContainer {{
    background-color: {t["panel_bg"]};
    border: none;
}}
QFrame#copilotBubbleUser {{
    background-color: {t["user_bg"]};
    border: 1px solid {t["user_border"]};
    border-radius: 10px;
}}
QFrame#copilotBubbleAssistant {{
    background-color: {t["assistant_bg"]};
    border: 1px solid {t["assistant_border"]};
    border-radius: 10px;
}}
QFrame#copilotToolCard {{
    background-color: {t["tool_bg"]};
    border: 1px solid {t["tool_border"]};
    border-radius: 8px;
}}
QFrame#copilotApprovalCard {{
    background-color: {t["approval_bg"]};
    border: 1px solid {t["approval_border"]};
    border-radius: 8px;
}}
QFrame#copilotErrorCard {{
    background-color: {t["error_bg"]};
    border: 1px solid {t["error_border"]};
    border-radius: 8px;
}}
QLabel#copilotErrorText {{
    color: {t["error_text"]};
}}
QPushButton#copilotChipBtn, QPushButton#copilotQuickChip {{
    background-color: {t["chip_bg"]};
    color: {t["text"]};
    border: 1px solid {t["chip_border"]};
    border-radius: 11px;
    padding: 3px 9px;
    font-size: 11px;
}}
QPushButton#copilotChipBtn:hover, QPushButton#copilotQuickChip:hover {{
    border-color: {t["accent"]};
    background-color: {t["accent_soft"]};
}}
QPlainTextEdit#copilotComposerInput {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["chip_border"]};
    border-radius: 8px;
    padding: 5px 8px;
    color: {t["text"]};
}}
QPlainTextEdit#copilotComposerInput:focus {{
    border-color: {t["accent"]};
}}
QTextBrowser#copilotMarkdownBrowser {{
    background-color: transparent;
    border: none;
    color: {t["text"]};
}}
QPushButton#copilotReasoningToggle {{
    background-color: {t["tool_bg"]};
    border: 1px solid {t["tool_border"]};
    border-radius: 5px;
    color: {t["muted"]};
    font-size: 11px;
    padding: 3px 8px;
    text-align: left;
}}
QPushButton#copilotReasoningToggle:hover {{
    border-color: {t["accent"]};
    color: {t["text"]};
}}
QLabel#copilotReasoningLabel {{
    background-color: {t["tool_bg"]};
    border-left: 2px solid {t["accent"]};
    border-radius: 4px;
    color: {t["muted"]};
    font-family: Consolas, "Courier New", monospace;
    font-size: 11px;
    padding: 6px 8px;
}}
QLabel#copilotSkillBadge {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent"]};
    border-radius: 10px;
    color: {t["text"]};
    font-size: 10px;
    font-weight: 600;
    padding: 2px 7px;
}}
"""


_build_panel_qss = build_panel_qss

__all__ = [
    "_build_panel_qss",
    "build_panel_qss",
]
