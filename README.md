# sleepy

A small command-line utility for automatically putting your Windows PC to sleep when a video finishes playing.

`sleepy` runs from WSL or any terminal with `uv`, determines how much time remains in a YouTube video, waits for that duration, then suspends the Windows host. All you have to do is play the video, right click and select "Copy video URL at current time" then run one command in the cloned repository `uv run sleep.py --clipboard` and the program will grab the URL from your clipboard, calculate how much time remains, and shut off your PC after a short grace period at the end of your video.

## Features

* Local video files
* Online videos supported by `yt-dlp`
* Playlists and playlist item selection
* Windows clipboard input
* URL timestamps such as `?t=1m30s`
* Manual playback offsets
* Configurable grace period
* Dry-run mode

## Requirements

* Windows with WSL
* Python 3.13+
* [`uv`](https://docs.astral.sh/uv/)
* [`yt-dlp`](https://github.com/yt-dlp/yt-dlp)
* `ffprobe` / FFmpeg for local video files

## Installation

Clone the repository:

```bash
git clone https://github.com/charlesmerritt/sleepy.git
cd sleepy
```

Install the Python dependencies:

```bash
uv sync
```

If you want to use local video files, make sure `ffprobe` is installed:

```bash
sudo apt install ffmpeg
```

## Usage

Pass a video URL:

```bash
uv run python sleep.py "https://www.youtube.com/watch?v=..."
```

Use a URL copied to the Windows clipboard:

```bash
uv run python sleep.py --clipboard
```

Use a local video:

```bash
uv run python sleep.py /mnt/c/Users/me/Videos/movie.mp4
```

Select a specific playlist item:

```bash
uv run python sleep.py --playlist-index 3 "https://www.youtube.com/playlist?list=..."
```

Interactively choose a playlist item:

```bash
uv run python sleep.py --pick "https://www.youtube.com/playlist?list=..."
```

Specify the current playback position manually:

```bash
uv run python sleep.py --start-at 1:25:00 "https://www.youtube.com/watch?v=..."
```

Check the calculated timer without actually suspending Windows:

```bash
uv run python sleep.py --dry-run "https://www.youtube.com/watch?v=..."
```

## Options

```text
--clipboard              Read the target URL from the Windows clipboard
--start-at TIME          Set the current playback position
--playlist-index N       Select a playlist item by its 1-based index
--pick                   Interactively select a playlist item
--grace-seconds N        Extra time before sleeping (default: 15 seconds)
--dry-run                Calculate the timer without sleeping
--confirm                Wait for confirmation before starting the timer
```

The timer can be cancelled with `Ctrl+C`.

## License

MIT License
