# Ally Companion Beta 0.9.1

Ally Companion is a Windows utility for the ASUS ROG Ally. Switch between handheld, a docked desk, and a TV without setting up displays and audio each time. It pairs well with [G-Helper](https://github.com/seerge/g-helper), which can keep handling power and fans. G-Helper is optional. Ally Companion does not modify Armoury Crate SE settings; running the two together has not been tested.

**Beta notice:** Tested on the original ASUS ROG Ally Z1 Extreme (RC71L). Other models, live TV and Duplicate setups, and different dock/KVM combinations still need testing. Use at your own risk or adapt the source for your setup.

## Install and first-time setup

1. Install [64-bit Python 3.11 or newer for Windows](https://www.python.org/downloads/windows/) with Tcl/Tk. The unsigned setup does not install Python for you.
2. Download the setup EXE from [GitHub Releases](https://github.com/iveli77/AllyCompanion/releases), not GitHub's automatic source ZIP or the update ZIP. The installer installs per user. Close an existing beta, including its tray icon, before upgrading; no uninstall is needed.
3. Choose the Start Menu and desktop shortcuts you want. If G-Helper is detected, you can optionally map the **Command Center Button** to toggle Ally Companion. Setup offers automatic or manual mapping. Review any prior assignment before replacing it.
4. In First-time setup, choose the audio playback device for Handheld. When docked, capture your desk layout and audio for PC Mode. Choose an external gamepad if you want Console to check for it.
5. Try Handheld and PC first, then connect the TV and try **Console Readiness Check**. Keep the Ally screen on while testing, so you can recover if an external display goes blank.

## Modes and controls

| Mode | What it sets up |
| --- | --- |
| Handheld | Built-in display and the saved handheld audio output. |
| PC | Saved desk display positions, primary display and audio output. |
| Console | External wired screen for gaming, with the Ally screen available and an optional external gamepad check. |
| TV | External wired display for media, with the Ally screen available. |

- **Display controls:** Choose a supported resolution and refresh-rate combination. In PC Mode, pick the monitor first. Changes revert after 15 seconds unless you select **Keep**. Use **Save layout for PC Mode** to retain the desk setup you want restored next time.
- **Local co-op:** In Console Mode, **Duplicate displays** mirrors the same picture on the Ally and external screen. **Extend displays** returns to separate desktops. The optional **Enable Ally gamepad in Console Mode** setting can turn on the built-in gamepad alongside your external one on supported hardware. The game or emulator decides player assignments. Mirroring does not give each player a separate view.
- **Desktop/KVM switching:** With a saved PC setup, the default-on PC/Handheld auto-switch follows stable changes to the saved displays. A KVM that keeps reporting disconnected screens to Windows may still require a manual switch.
- **Startup apps:** Optionally launch apps after a successful mode switch. On a manual switch, Ally Companion can offer to close the apps it launched for the previous mode. Apps you opened yourself are left alone.
- **Undo:** Restore the prior display and audio layout if it remains available. Undo does not close apps or remap controllers.

## Update or uninstall

**From 0.9.0:** Close Ally Companion and run the 0.9.1 setup EXE once. Version 0.9.0 does not support in-app updates; setup preserves your beta settings.

**From 0.9.1 onward:** Choose **Update** in the main panel. Enable **Include beta updates** in Settings to see prereleases. The availability badge checks release information while the app is open; nothing downloads or installs until you choose to install. The updater checks the official GitHub asset digest and can roll back a failed update.

To remove the app, use **Windows Settings > Apps > Installed apps > Ally Companion Beta > Uninstall**. Choose whether to keep your settings. Restore any Command Center assignment you made manually in G-Helper separately.

## Report a problem

Include your Ally model, Windows version, active mode, display connection or dock, and the exact message if you saw one. Remove personal paths and device serial numbers from logs or screenshots. If a screen stays blank, allow previews to revert; disconnect the external display if needed and return to the built-in screen through Windows.
