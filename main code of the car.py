import cv2
import numpy as np
import requests
import threading
import time
import os
from datetime import datetime

# ==========================================
# 1. HYBRID SERVER CONFIGURATION
# ==========================================
# [SERVER A] Android Phone (IP Webcam App)
CAMERA_IP = "10.105.131.149"

# [SERVER B] ESP32 Motor Controller
MOTOR_IP = "10.105.131.164"

CONFIG = {
    # URLs
    "URL_STREAM": f"http://{CAMERA_IP}:8080/video",
    "URL_LIGHT": f"http://{CAMERA_IP}:8080",
    "URL_MOTOR": f"http://{MOTOR_IP}/action",

    # Motor Settings
    "SPEED_PATROL": 5,
    "SPEED_RESCUE": 7,

    # Logic Tuning
    "DIST_STOP": 25.0,
    "DIST_BACKUP": 15.0,
    "CENTER_ZONE": 60,
    "FOCAL_CONST": 900.0,
    "FACE_TIMEOUT": 10,
    "LOG_COOLDOWN": 5.0,
    "DISPLAY_SCALE": 3
}


# ==========================================
# 2. HIGH-SPEED VIDEO ENGINE (UPDATED)
# ==========================================
class VideoEngine:
    """
    Replaced manual byte parsing with cv2.VideoCapture.
    This runs in a separate thread to constantly 'drain' the buffer
    so we always get the freshest frame.
    """

    def __init__(self, url):
        self.url = url
        self.frame = None
        self.running = False
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.update, daemon=True)
        # Use OpenCV's native capture - it's much faster (C++ backend)
        self.cap = cv2.VideoCapture(self.url)

    def start(self):
        if self.cap.isOpened():
            self.running = True
            self.thread.start()
        else:
            print(f"[ERROR] Could not open video stream: {self.url}")
        return self

    def update(self):
        while self.running:
            # Grab the frame
            ret, img = self.cap.read()

            if ret:
                # Resize immediately to ensure processing speed (QVGA standard)
                if img.shape[1] > 320:
                    img = cv2.resize(img, (320, 240))

                with self.lock:
                    self.frame = img
            else:
                print("[Video] Frame drop or stream ended.")
                time.sleep(0.5)
                # Try to reconnect if stream drops
                self.cap.release()
                self.cap = cv2.VideoCapture(self.url)

    def read(self):
        with self.lock:
            return self.frame.copy() if self.frame is not None else None

    def stop(self):
        self.running = False
        if self.cap:
            self.cap.release()


# ==========================================
# 3. SPLIT COMMAND LINK
# ==========================================
class RobotLink:
    def __init__(self, motor_url, light_url):
        self.motor_url = motor_url
        self.light_url = light_url
        self.last_cmd = "S"
        self.light_state = False
        self.running = True

        # --- NEW THROTTLE VARIABLES ---
        self.last_send_time = 0
        self.throttle_delay = 0.15  # 150ms minimum delay between commands

    def send_move(self, cmd, speed=None):
        if cmd == self.last_cmd and speed is None: return

        # --- NEW THROTTLE CHECK ---
        # If we sent a command too recently, skip this one to let ESP32 catch up
        if (time.time() - self.last_send_time) < self.throttle_delay:
            return

        def _req():
            try:
                if speed is not None:
                    requests.get(f"{self.motor_url}?go=SS,{speed}", timeout=0.1)  # Reduced timeout
                requests.get(f"{self.motor_url}?go={cmd}", timeout=0.1)
            except:
                pass

        self.last_cmd = cmd
        self.last_send_time = time.time()  # Update time sent
        threading.Thread(target=_req, daemon=True).start()
        print(f">>> MOTOR: {cmd}")

    def set_light(self, turn_on):
        if turn_on == self.light_state: return
        self.light_state = turn_on
        cmd = "/enabletorch" if turn_on else "/disabletorch"

        def _req():
            try:
                requests.get(f"{self.light_url}{cmd}", timeout=0.3)
            except:
                pass

        threading.Thread(target=_req, daemon=True).start()


# ==========================================
# 4. INTELLIGENT BRAIN CORE
# ==========================================
class RescueBrain:
    def __init__(self):
        self.cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        self.state = "PATROL"
        self.missed_frames = 0
        self.survivor_count = 0
        self.last_log_time = 0
        if not os.path.exists("logs"): os.makedirs("logs")

    def process(self, frame, link):
        h, w = frame.shape[:2]
        cx = w // 2
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # OPTIMIZATION: Scale Factor increased to 1.2 (Faster, slightly less accurate)
        faces = self.cascade.detectMultiScale(gray, 1.2, 5, minSize=(30, 30))

        if len(faces) > 0:
            self.missed_frames = 0
            self.state = "RESCUE"

            # Sort by size (largest is closest)
            sorted_faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
            target = sorted_faces[0]
            (x, y, fw, fh) = target

            # Draw target
            cv2.rectangle(frame, (x, y), (x + fw, y + fh), (0, 255, 255), 2)

            fcx = x + (fw // 2)
            dist = CONFIG["FOCAL_CONST"] / fw

            self._handle_survivor_logging(frame, link)
            self._drive_logic(fcx, cx, dist, link)
            self._draw_hud(frame, dist, link)

        else:
            self.missed_frames += 1
            if self.missed_frames > CONFIG["FACE_TIMEOUT"]:
                self.state = "PATROL"
                link.send_move("F", CONFIG["SPEED_PATROL"])
            self._draw_patrol_hud(frame, link)

        return frame

    def _drive_logic(self, fcx, cx, dist, link):
        margin = CONFIG["CENTER_ZONE"]
        if fcx < (cx - margin):
            link.send_move("L", CONFIG["SPEED_RESCUE"])
        elif fcx > (cx + margin):
            link.send_move("R", CONFIG["SPEED_RESCUE"])
        else:
            if dist > CONFIG["DIST_STOP"]:
                link.send_move("F", CONFIG["SPEED_RESCUE"])
            elif dist < CONFIG["DIST_BACKUP"]:
                link.send_move("B", CONFIG["SPEED_RESCUE"])
            else:
                link.send_move("S")

    def _handle_survivor_logging(self, frame, link):
        if (time.time() - self.last_log_time) > CONFIG["LOG_COOLDOWN"]:
            self.survivor_count += 1
            self.last_log_time = time.time()
            link.send_move("S")
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            cv2.imwrite(f"logs/Survivor_{self.survivor_count}_{ts}.jpg", frame)
            print(f"!!! SURVIVOR LOGGED")

    def _draw_hud(self, frame, dist, link):
        cv2.putText(frame, f"MODE: {self.state}", (5, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        cv2.putText(frame, f"DIST: {dist:.0f}cm", (5, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)

    def _draw_patrol_hud(self, frame, link):
        cv2.putText(frame, "PATROL MODE", (5, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        y = int((time.time() * 100) % frame.shape[0])
        cv2.line(frame, (0, y), (frame.shape[1], y), (0, 255, 0), 1)


# ==========================================
# 5. MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    print("Initializing Low-Latency System...")
    video = VideoEngine(CONFIG["URL_STREAM"]).start()
    bot = RobotLink(CONFIG["URL_MOTOR"], CONFIG["URL_LIGHT"])
    brain = RescueBrain()

    time.sleep(2.0)  # Allow camera buffer to settle
    print("System Online.")

    try:
        while True:
            frame = video.read()
            if frame is None:
                continue

            processed_frame = brain.process(frame, bot)

            display = cv2.resize(processed_frame, None, fx=CONFIG["DISPLAY_SCALE"], fy=CONFIG["DISPLAY_SCALE"],
                                 interpolation=cv2.INTER_NEAREST)
            cv2.imshow("Rescue Command Center", display)

            key = cv2.waitKey(1)
            if key == ord('q'):
                break
            elif key == ord('l'):
                bot.set_light(not bot.light_state)

    except KeyboardInterrupt:
        pass
    finally:
        bot.send_move("S")
        video.stop()
        cv2.destroyAllWindows()