# TV Multiview

Watch up to four HLS feeds on one Fire TV. A Mac decodes the feeds independently, tiles them into a single 1080p stream, and sends it to a lightweight Android receiver. The remote selects a pane for audio, replaces a feed, or expands a pane to fullscreen.

## Set up the Mac

Requires an Apple Silicon Mac, Python 3.12+, and FFmpeg with VideoToolbox encoding. Keep the receiver and Mac on a trusted local network.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp backend/channels.example.json backend/channels.json
```

Replace the placeholder with HTTPS HLS feeds you have permission to view. Each feed needs video and audio tracks. Add up to four channels for a typical session, or create a larger catalog to switch among. The local catalog is ignored because signed feed URLs can contain credentials. Start with `./start-mac.command` or run `.venv/bin/python backend/server.py`. The server listens on port 8765 and generates its pairing secret locally.

## Build and pair the Fire TV

```sh
python3 bootstrap.py
bash build.sh
TV_ADDRESS=192.0.2.10:5555  # replace with your own TV's address
adb connect "$TV_ADDRESS"
adb -s "$TV_ADDRESS" install -r build/multiview.apk
python3 pair-tv.py --tv "$TV_ADDRESS"
```

Enable ADB debugging and approve the connection on the TV first. If the Mac is connected to several networks, pass its LAN IP with `--host`. Use **OK** or **Menu** on the TV to open the channel picker.

## Verification

```sh
.venv/bin/python -m unittest discover -s backend -p 'test_*.py'
```

The original prototype was exercised on a Hisense Fire TV. The public release loads sources from a local catalog. Hardware playback also depends on the source feeds and local network.
