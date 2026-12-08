# Build and verify

Run .\Build.ps1 from this folder. Python 3.11+ must be on PATH, or pass -Python with its full path. The build uses the Windows .NET Framework C# compiler and the Python standard library. It outputs the installer next to Source and intermediate files in Build.

Use the installer with --self-test and the path to python.exe to test in a disposable directory. This runs the packaged GUI checks without writing user shortcuts, settings or profiles. Follow README.md to smoke-test real hardware before expanding support claims.

The official GitHub repository is not pinned. Do not enable in-app updates until a release is verified. Existing local user profiles are never included in a distribution.
