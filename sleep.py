#!/usr/bin/env python3
"""Sleep the Windows host after a video, URL, or playlist item finishes.

This script is designed to run from WSL and suspend the Windows host after the
remaining playback time of a video elapses. It supports:

- Local video files
- Video URLs
- Playlist URLs (with optional item selection)
- Reading a video URL from the Windows clipboard
- Respecting a current timestamp embedded in the URL

Dependencies:
- Python 3.10+
- yt-dlp (for online video metadata)
- ffprobe (for local file duration)

Typical usage:
    python3 video_sleep.py "https://www.youtube.com/watch?v=..."
    python3 video_sleep.py --clipboard
    python3 video_sleep.py --playlist-index 3 "https://www.youtube.com/playlist?..."
    python3 video_sleep.py /mnt/c/Users/me/Videos/movie.mp4
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse


@dataclass
class VideoSelection:
    """Resolved playback target and timing information.

    Attributes:
        title: Human-readable title for the selected media.
        source: URL or local file path.
        duration_seconds: Total duration of the selected media in seconds.
        start_offset_seconds: Playback start offset in seconds.
        is_remote: Whether the media source is a remote URL.
    """

    title: str
    source: str
    duration_seconds: int
    start_offset_seconds: int = 0
    is_remote: bool = False

    @property
    def remaining_seconds(self) -> int:
        """Return the remaining playback time, clamped to zero."""
        return max(0, self.duration_seconds - self.start_offset_seconds)


def run_command(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a subprocess command and return a completed process.

    Args:
        cmd: Command and arguments.
        check: Whether to raise on non-zero exit codes.

    Returns:
        The completed process with captured text output.
    """
    return subprocess.run(cmd, check=check, text=True, capture_output=True)


def is_url(value: str) -> bool:
    """Return True if the input resembles an HTTP(S) URL."""
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def powershell(command: str) -> str:
    """Execute a PowerShell command on the Windows host and return stdout."""
    result = run_command([
        "powershell.exe",
        "-NoProfile",
        "-Command",
        command,
    ])
    return result.stdout.strip()


def get_windows_clipboard_text() -> str:
    """Read plain text from the Windows clipboard."""
    return powershell("Get-Clipboard")


def parse_timecode_to_seconds(value: str) -> int:
    """Parse common timecode formats into seconds.

    Supported inputs include:
    - 95
    - 1m35s
    - 2h4m10s
    - 01:35
    - 1:02:03
    """
    value = value.strip().lower()

    if value.isdigit():
        return int(value)

    colon_match = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+)", value)
    if colon_match:
        hours = int(colon_match.group(1) or 0)
        minutes = int(colon_match.group(2))
        seconds = int(colon_match.group(3))
        return hours * 3600 + minutes * 60 + seconds

    unit_pattern = re.compile(r"(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m)?(?:(?P<s>\d+)s)?$")
    match = unit_pattern.fullmatch(value)
    if match and match.group(0):
        hours = int(match.group("h") or 0)
        minutes = int(match.group("m") or 0)
        seconds = int(match.group("s") or 0)
        return hours * 3600 + minutes * 60 + seconds

    raise ValueError(f"Unsupported time format: {value}")


def extract_start_offset_from_url(url: str) -> int:
    """Extract playback offset from common URL timestamp parameters."""
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    candidates = []
    for key in ("t", "start", "time_continue"):
        candidates.extend(query.get(key, []))

    fragment = parsed.fragment
    if fragment.startswith("t="):
        candidates.append(fragment[2:])

    for candidate in candidates:
        try:
            return parse_timecode_to_seconds(candidate)
        except ValueError:
            continue

    return 0


def ffprobe_duration_seconds(path: str) -> int:
    """Return the duration of a local media file using ffprobe."""
    result = run_command([
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        path,
    ])
    payload = json.loads(result.stdout)
    duration = float(payload["format"]["duration"])
    return int(math.ceil(duration))


def yt_dlp_json(url: str, *, flat_playlist: bool) -> dict[str, Any]:
    """Fetch media metadata as JSON using yt-dlp."""
    cmd = ["yt-dlp", "--dump-single-json"]
    if flat_playlist:
        cmd.append("--flat-playlist")
    cmd.append(url)
    result = run_command(cmd)
    return json.loads(result.stdout)


def resolve_local_media(path: str, manual_start_offset: int | None = None) -> VideoSelection:
    """Resolve a local media file into a VideoSelection."""
    resolved_path = str(Path(path).expanduser().resolve())
    if not Path(resolved_path).exists():
        raise FileNotFoundError(f"File not found: {resolved_path}")

    duration_seconds = ffprobe_duration_seconds(resolved_path)
    title = Path(resolved_path).name
    return VideoSelection(
        title=title,
        source=resolved_path,
        duration_seconds=duration_seconds,
        start_offset_seconds=manual_start_offset or 0,
        is_remote=False,
    )


def choose_playlist_entry_interactively(entries: list[dict[str, Any]]) -> int:
    """Prompt the user to choose a playlist entry index from the terminal."""
    print("Playlist entries:")
    for i, entry in enumerate(entries, start=1):
        title = entry.get("title") or f"Item {i}"
        print(f"  {i:>2}. {title}")

    while True:
        raw = input("Select an item number: ").strip()
        if raw.isdigit():
            selected = int(raw)
            if 1 <= selected <= len(entries):
                return selected - 1
        print("Invalid selection. Enter a valid playlist item number.")


def resolve_remote_media(
    url: str,
    *,
    playlist_index: int | None = None,
    interactive_playlist: bool = False,
    manual_start_offset: int | None = None,
) -> VideoSelection:
    """Resolve a remote URL, including playlist handling, into a VideoSelection."""
    start_offset = manual_start_offset if manual_start_offset is not None else extract_start_offset_from_url(url)

    flat_info = yt_dlp_json(url, flat_playlist=True)

    if flat_info.get("_type") == "playlist":
        entries = [entry for entry in flat_info.get("entries", []) if entry]
        if not entries:
            raise ValueError("The playlist contains no readable entries.")

        if playlist_index is not None:
            selected_idx = playlist_index - 1
        elif interactive_playlist:
            selected_idx = choose_playlist_entry_interactively(entries)
        else:
            selected_idx = 0

        if not (0 <= selected_idx < len(entries)):
            raise IndexError(
                f"Playlist index {playlist_index} is out of range. "
                f"Valid range is 1 to {len(entries)}."
            )

        entry = entries[selected_idx]
        entry_url = entry.get("url") or entry.get("webpage_url")
        if not entry_url:
            raise ValueError("Selected playlist entry does not contain a usable URL.")

        if not is_url(entry_url):
            extractor_key = entry.get("ie_key")
            video_id = entry.get("id")
            if extractor_key == "Youtube" and video_id:
                entry_url = f"https://www.youtube.com/watch?v={video_id}"
            elif video_id:
                entry_url = video_id

        detailed = yt_dlp_json(entry_url, flat_playlist=False)
        duration_seconds = int(detailed.get("duration") or 0)
        if duration_seconds <= 0:
            raise ValueError("Could not determine duration for the selected playlist item.")

        return VideoSelection(
            title=detailed.get("title") or entry.get("title") or "Untitled video",
            source=detailed.get("webpage_url") or entry_url,
            duration_seconds=duration_seconds,
            start_offset_seconds=start_offset,
            is_remote=True,
        )

    detailed = flat_info if flat_info.get("duration") else yt_dlp_json(url, flat_playlist=False)
    duration_seconds = int(detailed.get("duration") or 0)
    if duration_seconds <= 0:
        raise ValueError("Could not determine duration for the provided URL.")

    return VideoSelection(
        title=detailed.get("title") or "Untitled video",
        source=detailed.get("webpage_url") or url,
        duration_seconds=duration_seconds,
        start_offset_seconds=start_offset,
        is_remote=True,
    )


def format_seconds(total_seconds: int) -> str:
    """Format seconds as HH:MM:SS."""
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def suspend_windows_host() -> None:
    """Suspend the Windows host machine from WSL."""
    command = (
        "Add-Type -TypeDefinition @\"\n"
        "using System;\n"
        "using System.Runtime.InteropServices;\n"
        "public class SleepUtility {\n"
        "  [DllImport(\"powrprof.dll\", SetLastError=true, ExactSpelling=true)]\n"
        "  public static extern bool SetSuspendState(bool hibernate, bool forceCritical, bool disableWakeEvent);\n"
        "}\n"
        "\"@; "
        "[SleepUtility]::SetSuspendState($false, $true, $false)"
    )
    powershell(command)


def build_argument_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Suspend Windows after a video's remaining playback time elapses."
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="A local video path or remote video/playlist URL.",
    )
    parser.add_argument(
        "--clipboard",
        action="store_true",
        help="Read the URL from the Windows clipboard.",
    )
    parser.add_argument(
        "--start-at",
        help="Manual playback offset such as 95, 1m35s, or 01:35.",
    )
    parser.add_argument(
        "--playlist-index",
        type=int,
        help="1-based playlist item index to use when the target is a playlist.",
    )
    parser.add_argument(
        "--pick",
        action="store_true",
        help="Interactively choose a playlist item.",
    )
    parser.add_argument(
        "--grace-seconds",
        type=int,
        default=15,
        help="Extra seconds to wait before suspending. Default: 15.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the computed timer without suspending.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Require an Enter keypress before starting the timer.",
    )
    return parser


def resolve_target(args: argparse.Namespace) -> VideoSelection:
    """Resolve CLI inputs into a concrete video selection."""
    manual_start_offset = parse_timecode_to_seconds(args.start_at) if args.start_at else None

    if args.clipboard:
        target = get_windows_clipboard_text().strip()
        if not target:
            raise ValueError("The Windows clipboard is empty.")
    elif args.target:
        target = args.target.strip()
    else:
        target = input("Enter a video file path or URL: ").strip()

    if not target:
        raise ValueError("No target was provided.")

    if is_url(target):
        return resolve_remote_media(
            target,
            playlist_index=args.playlist_index,
            interactive_playlist=args.pick,
            manual_start_offset=manual_start_offset,
        )

    return resolve_local_media(target, manual_start_offset=manual_start_offset)


def main() -> int:
    """Program entrypoint."""
    parser = build_argument_parser()
    args = parser.parse_args()

    try:
        selection = resolve_target(args)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    wait_seconds = selection.remaining_seconds + max(0, args.grace_seconds)

    print(f"Title:      {selection.title}")
    print(f"Source:     {selection.source}")
    print(f"Duration:   {format_seconds(selection.duration_seconds)}")
    print(f"Start at:   {format_seconds(selection.start_offset_seconds)}")
    print(f"Remaining:  {format_seconds(selection.remaining_seconds)}")
    print(f"Grace:      {args.grace_seconds} seconds")
    print(f"Sleep in:   {format_seconds(wait_seconds)}")

    if args.dry_run:
        return 0

    if wait_seconds <= 0:
        print("Nothing remains to play. Suspending now.")
        suspend_windows_host()
        return 0

    if args.confirm:
        input("Press Enter to start the timer...")

    try:
        time.sleep(wait_seconds)
        suspend_windows_host()
    except KeyboardInterrupt:
        print("Cancelled.")
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
