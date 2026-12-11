import json
import os
import threading
os.environ["SDL_AUDIODRIVER"] = "alsa"
import pygame


PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(PROJECT_DIR, "speaker_config.json")
_PLAYBACK_THREAD = None
_PLAYBACK_LOCK = threading.Lock()


DEVICE_NAME = "bcm2835 Headphones, bcm2835 Headphones"


def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as config_file:
        config = json.load(config_file)

    duration = float(config["duration_seconds"])
    if duration <= 0:
        raise ValueError("duration_seconds phải lớn hơn 0")

    mp3_path = config["mp3_path"]
    if not os.path.isabs(mp3_path):
        mp3_path = os.path.join(PROJECT_DIR, mp3_path)

    if not os.path.isfile(mp3_path):
        raise FileNotFoundError(f"Không tìm thấy file MP3: {mp3_path}")

    return {"duration_seconds": duration, "mp3_path": mp3_path}


def play_mp3_for_duration(mp3_path, duration_seconds):
    if not os.path.isfile(mp3_path):
        raise FileNotFoundError(f"Không tìm thấy file MP3: {mp3_path}")

    pygame.mixer.init(devicename=DEVICE_NAME)
    try:
        pygame.mixer.music.load(mp3_path)
        pygame.mixer.music.play(-1)
        pygame.time.wait(int(duration_seconds * 1000))
    finally:
        pygame.mixer.music.stop()
        pygame.mixer.quit()


def play_warning():
    """Phát cảnh báo một lần theo cấu hình và không chặn luồng AI/backend."""
    global _PLAYBACK_THREAD

    with _PLAYBACK_LOCK:
        if _PLAYBACK_THREAD is not None and _PLAYBACK_THREAD.is_alive():
            return

        config = load_config()
        _PLAYBACK_THREAD = threading.Thread(
            target=play_mp3_for_duration,
            args=(config["mp3_path"], config["duration_seconds"]),
            name="warning-speaker",
            daemon=True,
        )
        _PLAYBACK_THREAD.start()


def stop_warning():
    """Dừng âm thanh cảnh báo nếu Pygame đang phát."""
    try:
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
    except pygame.error:
        pass


def main():
    config = load_config()
    in_value = input("Nhập yes để phát loa trong thời gian cấu hình, no để im lặng: ").strip().lower()

    if in_value == "yes":
        play_mp3_for_duration(config["mp3_path"], config["duration_seconds"])
    elif in_value != "no":
        print("Chỉ nhập yes hoặc no.")


if __name__ == "__main__":
    main()
