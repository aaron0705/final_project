"""Đọc cấu hình dùng chung từ config.json ở thư mục gốc dự án."""
import json
from pathlib import Path


CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

try:
    with CONFIG_PATH.open("r", encoding="utf-8") as config_file:
        CONFIG = json.load(config_file)
except FileNotFoundError as exc:
    raise RuntimeError(f"Không tìm thấy file cấu hình: {CONFIG_PATH}") from exc
except json.JSONDecodeError as exc:
    raise RuntimeError(f"File cấu hình JSON không hợp lệ: {CONFIG_PATH}: {exc}") from exc
