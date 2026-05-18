# Install on Linux

The short version (see the project README for the full walkthrough):

```bash
# 1. System packages
sudo apt install -y xbindkeys pipewire-utils ffmpeg xdotool xclip libnotify-bin

# 2. Clone + install
git clone https://github.com/joshstorz/hotmic ~/projects/hotmic
cd ~/projects/hotmic/server && uv sync && cd ..

# 3. Install the hotkey script
cp hotmic ~/.local/bin/hotmic && chmod +x ~/.local/bin/hotmic

# 4. Append the hotkey binding
cat setup/xbindkeysrc.example >> ~/.xbindkeysrc
pkill xbindkeys; nohup xbindkeys > /tmp/xbindkeys.log 2>&1 & disown

# 5. Install + start the systemd user service
mkdir -p ~/.config/systemd/user
cp setup/hotmic-server.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable hotmic-server.service
systemctl --user start hotmic-server.service

# 6. Open the page
xdg-open http://127.0.0.1:8002/
```

Press **Ctrl+Alt+A**, speak, press it again. The answer appears on the page.

## macOS / Windows

Not yet supported. Contributions welcome — see the project README for what's needed.
