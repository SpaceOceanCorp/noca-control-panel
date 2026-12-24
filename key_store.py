"""Keeps the API key on this computer, only if the person turns that on.

On Windows the key is encrypted with the person's Windows account (DPAPI). On
other systems it goes in a file that only their user account can open. The page
is told whether a key is saved, never what it is.
"""
import base64
import json
import os
import subprocess
import threading

POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
SCRIPT = ("$ErrorActionPreference='Stop';Add-Type -AssemblyName System.Security;$t=[Console]::In.ReadToEnd().Trim();"
          "$p=[Security.Cryptography.ProtectedData];[Console]::Out.Write(%s)")
LOCK = SCRIPT % "[Convert]::ToBase64String($p::Protect([Convert]::FromBase64String($t),$null,'CurrentUser'))"
OPEN = SCRIPT % "[Convert]::ToBase64String($p::Unprotect([Convert]::FromBase64String($t),$null,'CurrentUser'))"


class KeyStoreError(Exception):
    pass


def windows(script, text):
    """Text goes in and out through pipes, so it never shows in a list of running programs."""
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                              input=text.encode(), capture_output=True, timeout=40, cwd="/mnt/c")
    except (OSError, subprocess.TimeoutExpired):
        raise KeyStoreError("Windows did not answer.") from None
    if done.returncode or not done.stdout.strip():
        raise KeyStoreError("Windows could not do that.")
    return done.stdout.decode().strip()


class KeyStore:
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.current = {}  # the key in use, in memory only, so it can be saved later without typing it again

    @property
    def encrypted(self):
        return os.path.exists(POWERSHELL)

    @property
    def saved(self):
        return self.path.exists()

    def save(self, keys):
        text = base64.b64encode(json.dumps(keys).encode()).decode()
        how = "windows" if self.encrypted else "file"
        data = json.dumps({"how": how, "data": windows(LOCK, text) if how == "windows" else text})
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(".tmp")
                temporary.unlink(missing_ok=True)
                with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
                    handle.write(data)
                temporary.replace(self.path)
            except OSError:
                raise KeyStoreError("The key could not be saved.") from None

    def load(self):
        try:
            data = json.loads(self.path.read_text())
            text = windows(OPEN, data["data"]) if data["how"] == "windows" else data["data"]
            keys = json.loads(base64.b64decode(text))
            return {k: v for k, v in keys.items() if isinstance(k, str) and isinstance(v, str)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, KeyStoreError):
            raise KeyStoreError("The saved key could not be opened. Paste your key again.") from None

    def forget(self):
        with self.lock:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                raise KeyStoreError("The saved key could not be deleted.") from None
