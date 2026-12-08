# Ally Companion Beta 0.9.0

**Testing notice:** This beta is still in testing on the original ASUS ROG Ally Z1 Extreme (RC71L). Other systems have not been tested. Use at your own risk, or modify the included source to suit your needs.

## Install and set up

1. Install [64-bit Python 3.11 or newer](https://www.python.org/downloads/windows/) with Tcl/Tk. Setup checks for Python; it does not download or install it. The beta installer is unsigned.
2. Run **Ally Companion Beta Setup.exe**. It installs for the current Windows user, normally to the **Ally Companion Beta** folder under Local AppData. It does not replace an existing private Ally Companion install or alter Windows startup during installation.
3. Open **Ally Companion Beta** from Start. In **First-time setup**, select the built-in speakers or your preferred handheld audio output. If docked, choose your desk audio output and check **Save current display layout for PC Mode**. This saves the current positions and main display without changing them. If undocked, leave that unchecked and return later via **Settings → First-time setup**.
4. Optionally connect an external gamepad, click **Refresh controllers**, and select it. This only lets Console Mode check whether it is connected. If it is not detected, choose **Do not require a controller**. The beta does not toggle or remap gamepads or edit emulator profiles. Manage those in your existing controller software.
5. Test **Handheld**, then your saved **PC Mode**, then **TV Mode** on a separate wired display. Keep the Ally screen on initially. Try **Undo last switch** before enabling any automation, and use the audio dropdown if the screen has no speakers.

Handheld uses the internal screen; PC restores your saved desk; TV and Console use a separate wired display. Console can check your selected controller and launch your configured gaming apps. TV and Console do not change the controller state. HDMI and native DisplayPort/USB-C are intended; wireless displays and DisplayLink are not in scope. Live TV, external-display hotplug, and other devices still need beta testing.

**Settings → Automation** contains startup apps and display auto-switch. Both are off by default. Auto-switch watches only while the panel is visible, does not use your saved PC displays, and asks before remembering a non-HDMI display. The tray and Windows startup are opt-in. If you use G-Helper, you can manually assign the launcher to its Command Center custom action; the beta does not edit G-Helper or Armoury Crate settings.

**Check for updates** remains disabled until the official GitHub release is connected and verified.

## Remove the beta

Quit the beta from the tray. If enabled, turn off **Start with Windows** and save first. Remove the **Ally Companion Beta** Start shortcut and the matching beta installation folder only; back up your setup JSON and desk layout first if you want to retain them. Do not remove your separate private install or Python unless you no longer need them.

## Report a problem

Include your Ally model, Windows version, display connection and dock, the mode you tried, and any exact error. Remove personal paths and device serial numbers from logs or screenshots. If a display is lost, disconnect the dock or external screen and use Windows display settings to return to the built-in screen.
