# Build and verify

From Source, run `./Build.ps1`. Pass `-Python` with the path to 64-bit Python 3.11+ if needed. Setup is compiled with the Windows .NET Framework C# compiler. Build files land under Build; the installer and verified update ZIP land next to Source.

Run the installer with `--self-test "<python.exe>"` to test the packaged build in a disposable location. Before broadening compatibility claims, complete the real-device smoke tests in README.md.

## GitHub release

Commit only clean Source contents. Never include settings from an installed app, personal shortcuts, drive-aware playlist data, local test folders, or backups. User choices remain in the local install and are preserved during upgrades, not distributed in the installer or updater. On the release for the matching `vX.Y.Z` tag, attach **Ally Companion Beta Setup.exe**, **SHA256.txt**, and **Ally-Companion-Windows-update.zip**. GitHub must record the update ZIP with a SHA-256 asset digest. Keep beta releases marked **Pre-release**. Drafts are ignored. Do not substitute GitHub's automatic source ZIP for the update asset.

The update ZIP contains a root manifest with the exact release version and only allowlisted application files. Build.ps1 validates it with the actual updater. Checksum verification provisions integrity from the pinned official GitHub release; it is not an Authenticode signature.
