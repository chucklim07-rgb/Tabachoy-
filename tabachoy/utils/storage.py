"""
Encrypted-at-rest storage for credentials and session data.

Uses Fernet symmetric encryption (AES-128-CBC + HMAC-SHA256).
The key is generated once and stored in ~/.tabachoy/.key (chmod 600).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography.fernet import Fernet, InvalidToken


class SecureStorage:
    """Read/write JSON blobs encrypted with a per-user Fernet key."""

    _CONFIG_DIR_NAME = ".tabachoy"

    def __init__(self, config_dir: Optional[Path] = None) -> None:
        self.config_dir = config_dir or (Path.home() / self._CONFIG_DIR_NAME)
        self.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._fernet = Fernet(self._load_or_create_key())

    # ------------------------------------------------------------------
    # Internal key management
    # ------------------------------------------------------------------

    def _load_or_create_key(self) -> bytes:
        key_path = self.config_dir / ".key"
        if key_path.exists():
            return key_path.read_bytes()
        key = Fernet.generate_key()
        key_path.write_bytes(key)
        key_path.chmod(0o600)
        return key

    # ------------------------------------------------------------------
    # Encrypted I/O
    # ------------------------------------------------------------------

    def save(self, data: Dict[str, Any], filename: str = "config.enc") -> None:
        """Encrypt *data* and write to *filename* inside config_dir."""
        plaintext = json.dumps(data, default=str).encode()
        ciphertext = self._fernet.encrypt(plaintext)
        path = self.config_dir / filename
        path.write_bytes(ciphertext)
        path.chmod(0o600)

    def load(self, filename: str = "config.enc") -> Optional[Dict[str, Any]]:
        """Decrypt and return stored JSON, or None if not found / corrupt."""
        path = self.config_dir / filename
        if not path.exists():
            return None
        try:
            plaintext = self._fernet.decrypt(path.read_bytes())
            return json.loads(plaintext)
        except (InvalidToken, json.JSONDecodeError):
            return None

    # ------------------------------------------------------------------
    # Plain-text JSON (for non-sensitive config)
    # ------------------------------------------------------------------

    def save_json(self, data: Dict[str, Any], filename: str) -> None:
        path = self.config_dir / filename
        path.write_text(json.dumps(data, indent=2, default=str))

    def load_json(self, filename: str) -> Optional[Dict[str, Any]]:
        path = self.config_dir / filename
        if not path.exists():
            return None
        return json.loads(path.read_text())
