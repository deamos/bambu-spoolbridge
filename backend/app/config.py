import os
from pathlib import Path
from cryptography.fernet import Fernet


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.getenv("DATA_DIR", "./data")).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "spoolbridge.db"
        self.default_spoolman_url = os.getenv("SPOOLMAN_URL", "").strip().rstrip("/")
        self.default_swap_policy = os.getenv("DEFAULT_SWAP_POLICY", "hold").strip().lower()
        self.enable_demo_printer = os.getenv("ENABLE_DEMO_PRINTER", "false").strip().lower() == "true"
        self.port = int(os.getenv("PORT", "8080"))
        self.app_version = self._load_version()
        self._fernet = self._init_fernet()

    def _load_version(self) -> str:
        env_ver = os.getenv("APP_VERSION", "").strip()
        if env_ver:
            return env_ver
        version_file = Path(__file__).resolve().parents[2] / "version"
        if version_file.exists():
            text = version_file.read_text(encoding="utf-8").strip()
            if text:
                return text
        return "dev"

    def _init_fernet(self) -> Fernet:
        env_key = os.getenv("ENCRYPTION_KEY", "").strip()
        if env_key:
            return Fernet(env_key.encode("utf-8"))

        key_file = self.data_dir / ".secret_key"
        if key_file.exists():
            key = key_file.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            key_file.write_bytes(key)
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass
        return Fernet(key)

    def encrypt_secret(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt_secret(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")


settings = Settings()
