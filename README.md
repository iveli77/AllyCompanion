# Ally Companion 0.9.3 Beta

Ally Companion is a Windows utility for switching an ASUS ROG Ally between Handheld, PC, Console, and TV setups. It can restore displays, audio, and controller settings without opening several Windows menus. It pairs well with [G-Helper](https://github.com/seerge/g-helper/releases/latest), but G-Helper is optional.

**Beta notice:** Developed and tested on the original ROG Ally Z1 Extreme (RC71L). Other models and Armoury Crate SE integration have not been verified. TV, VR, and dock behavior can vary. Use at your own risk.

## Install or update

- **Already on 0.9.1 or 0.9.2?** In Ally Companion, go to **Settings → General**, enable **Include beta updates**, then return to the main panel and choose **Update → Install & restart**. Review the release before installing. The updater verifies the GitHub asset's SHA-256 digest and keeps your preferences. Nothing installs automatically.
- **New install or coming from 0.9.0?** Download **Ally Companion Beta Setup.exe** from Releases, not the GitHub source ZIP. The unsigned installer requires 64-bit [Python 3.11 or newer](https://www.python.org/downloads/windows/) with Tcl/Tk. **SHA256.txt** lists hashes for both downloads.

## Set up your modes

1. In **Settings → Devices → First-time setup**, select the Ally's audio output and, optionally, a Console gamepad. PC Mode is designed for a dock with an audio output and one or more external displays. Connect that setup before saving your PC layout.
2. Try **Handheld** and **PC** first. In **Settings → Displays**, **Auto-mode switch (ex: KVM switch)** can follow your saved desk setup. A KVM must expose the disconnect and reconnect to Windows. **Display auto-switch** is a separate setting for external TV and Console connections.
3. In **Settings → Launchers**, **Startup apps** controls what opens with each mode. **Console arrow (alt. launcher setups)** adds one-session choices, without changing the default. The arrow stays hidden until you configure an alternative.
4. **Console loading screens** is optional. Customize the fallback logo and background or map another screen to a specific launcher. Match the background image to the screen's resolution and aspect ratio.
5. To use VR, enable **VR tools** in **Settings → Devices** and choose your own startup stack. Readiness is informational; nothing starts until requested. No launchers, VR dependencies, or return-focus apps are preconfigured.

Use the built-in gamepad checkbox before launching a game when needed. Games and emulators decide which controller is Player 1. Use **Undo last switch** if a mode change didn't give you the setup you wanted. In **Settings → General**, **Show tooltips** controls hover and keyboard-focus help.

## G-Helper and uninstall

If G-Helper is detected, you can optionally assign the Command Center button to Ally Companion. Automatic setup backs up the prior assignment and may restart G-Helper; manual instructions are also available. Restore the previous assignment in Settings while the Ally Companion mapping is active.

Use **Windows Settings → Apps → Installed apps → Ally Companion Beta → Uninstall**. Quit the tray app first. Choose **Keep my settings** if you might reinstall. This does not remove Python or G-Helper.

## Feedback and credits

Include your Ally model, Windows version, display connection, dock, mode and exact error. Remove personal paths and serial numbers from reports. Improvements and integrations are welcome.

Ivan Linares: concept and testing. Owly: development. Thanks to the G-Helper contributors. The [Big Box wordmark](https://forums.launchbox-app.com/files/file/36-large-big-box-text-logo-in-black/) is by Jason Carr. ASUS ROG and Big Box marks belong to their respective owners.
