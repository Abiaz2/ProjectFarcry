# server.py - RUN THIS IN PYCHARM
import threading
import socket
import pyaudio
from flask import Flask, render_template_string, request, Response
import time

# --- CONFIGURATION ---
# 0.0.0.0 means "Listen to the whole wifi network"
AUDIO_PORT = 9999
WEB_PORT = 5000
CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 44100

app = Flask(__name__)
current_frame = None
current_location = "Waiting for GPS..."
frame_lock = threading.Lock()


# --- AUDIO LISTENER (Background Thread) ---
def audio_server():
    # Setup Speakers
    p = pyaudio.PyAudio()
    stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE, output=True, frames_per_buffer=CHUNK)

    # Setup Network Socket
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.bind(('0.0.0.0', AUDIO_PORT))
    server_socket.listen(1)
    print(f"EARS OPEN: Listening for Audio on port {AUDIO_PORT}...")

    while True:
        try:
            conn, addr = server_socket.accept()
            print(f"Audio Connected to {addr}")
            while True:
                data = conn.recv(CHUNK)
                if not data: break
                stream.write(data)
            conn.close()
        except Exception as e:
            print(f"Audio Error: {e}")


# --- VIDEO/GPS WEBSITE ---
@app.route('/')
def index():
    return render_template_string('''
        <html>
            <body style="background:#111; color:#0f0; text-align:center; font-family:Courier;">
                <h1>SENTINEL COMMAND</h1>
                <img src="/video_feed" style="border:2px solid #0f0; width:90%; max-width:640px;">
                <br><br>
                <div style="border:1px dashed #444; padding:10px; display:inline-block;">
                    <h2 id="loc">Waiting for Coordinates...</h2>
                </div>
                <script>
                    setInterval(() => {
                        fetch('/get_loc').then(r => r.text()).then(d => document.getElementById("loc").innerText = d);
                    }, 1000);
                </script>
            </body>
        </html>
    ''')


@app.route('/upload_frame', methods=['POST'])
def upload_frame():
    global current_frame
    if request.files.get('frame'):
        with frame_lock: current_frame = request.files['frame'].read()
    return "OK"


@app.route('/upload_location', methods=['POST'])
def upload_location():
    global current_location
    if request.form.get('lat'):
        current_location = f"LAT: {request.form.get('lat')} | LON: {request.form.get('lon')}"
    return "OK"


def generate_frames():
    while True:
        with frame_lock:
            if current_frame:
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + current_frame + b'\r\n')
        time.sleep(0.05)


@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/get_loc')
def get_loc(): return current_location


if __name__ == '__main__':
    # Start Audio Listener in background
    threading.Thread(target=audio_server, daemon=True).start()
    # Start Web Server
    app.run(host='0.0.0.0', port=WEB_PORT, debug=False, threaded=True)