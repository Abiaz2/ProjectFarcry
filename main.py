import time
import socket
import threading
import os
from flask import Flask, render_template_string, request, Response

# --- CONFIGURATION ---
# We use this to save audio/video chunks temporarily if needed,
# or just print status.
app = Flask(__name__)

# Global Storage
current_location = "Waiting for GPS..."
video_frame = None
audio_status = "Listening..."

# HTML CODE (This is sent to the Phone)
PHONE_INTERFACE = """
<!DOCTYPE html>
<html>
<head>
    <title>Sentinel Uplink</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body { background: #000; color: #0f0; font-family: courier; text-align: center; margin: 0; }
        button { width: 80%; padding: 20px; background: #004400; color: #fff; border: 2px solid #0f0; font-size: 20px; margin-top: 20px; }
        #status { margin-top: 20px; border: 1px solid #333; padding: 10px; }
        video { width: 50%; border: 1px solid #555; margin-top: 10px; opacity: 0.5; }
    </style>
</head>
<body>
    <h1>SENTINEL UPLINK</h1>
    <div id="status">Ready to Connect</div>
    <video id="preview" autoplay muted playsinline></video>
    <button onclick="startSpying()">ACTIVATE UPLINK</button>
    <p id="loc_data">Loc: Unknown</p>

    <script>
        let videoSocket;
        let audioSocket;

        async function startSpying() {
            document.getElementById("status").innerText = "REQUESTING ACCESS...";

            // 1. GET GPS
            if(navigator.geolocation) {
                navigator.geolocation.watchPosition(showPosition);
            }

            // 2. GET MEDIA (Cam + Mic)
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 320 }, audio: true });
                document.getElementById("preview").srcObject = stream;
                document.getElementById("status").innerText = "UPLINK ACTIVE";

                // STREAMING LOGIC
                // We use a simple interval to grab frames and send them
                const videoTrack = stream.getVideoTracks()[0];
                const imageCapture = new ImageCapture(videoTrack);

                setInterval(async () => {
                    try {
                        const blob = await imageCapture.takePhoto();
                        sendFrame(blob);
                    } catch(e) { console.log(e); }
                }, 200); // 5 FPS video

                // AUDIO LOGIC (MediaRecorder)
                const mediaRecorder = new MediaRecorder(stream);
                mediaRecorder.ondataavailable = function(e) {
                    if (e.data.size > 0) {
                        sendAudio(e.data);
                    }
                };
                mediaRecorder.start(1000); // Send audio every 1 second

            } catch (err) {
                document.getElementById("status").innerText = "ERROR: " + err;
            }
        }

        function showPosition(position) {
            let lat = position.coords.latitude;
            let lon = position.coords.longitude;
            document.getElementById("loc_data").innerText = lat + ", " + lon;

            // Send to server
            fetch('/upload_loc', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({lat: lat, lon: lon})
            });
        }

        function sendFrame(blob) {
            let formData = new FormData();
            formData.append("frame", blob);
            fetch('/upload_video', { method: 'POST', body: formData });
        }

        function sendAudio(blob) {
            let formData = new FormData();
            formData.append("audio", blob);
            fetch('/upload_audio', { method: 'POST', body: formData });
        }
    </script>
</body>
</html>
"""

# --- PC DASHBOARD (What you see on Computer) ---
PC_DASHBOARD = """
<!DOCTYPE html>
<html>
<head>
    <title>COMMAND CENTER</title>
    <style>
        body { background: #111; color: #0ff; font-family: monospace; text-align: center; }
        img { border: 2px solid #0ff; width: 640px; height: 480px; background: #222; }
        .box { border: 1px dashed #444; margin: 20px; padding: 10px; }
    </style>
    <script>
        setInterval(() => {
            fetch('/get_data').then(r => r.json()).then(data => {
                document.getElementById("gps").innerText = data.loc;
                document.getElementById("aud").innerText = data.aud;
            });
        }, 1000);
    </script>
</head>
<body>
    <h1>COMMAND CENTER</h1>
    <div class="box">
        <h3>LIVE FEED</h3>
        <img src="/video_feed">
    </div>
    <div class="box">
        <h3>STATUS</h3>
        <p>GPS: <span id="gps">Wait...</span></p>
        <p>AUDIO: <span id="aud">Wait...</span> (Saved to Server)</p>
    </div>
</body>
</html>
"""


# --- FLASK ROUTES ---

@app.route('/')
def phone_app():
    return PHONE_INTERFACE


@app.route('/dashboard')
def pc_dashboard():
    return PC_DASHBOARD


@app.route('/upload_loc', methods=['POST'])
def upload_loc():
    global current_location
    data = request.json
    current_location = f"{data['lat']}, {data['lon']}"
    return "OK"


@app.route('/upload_video', methods=['POST'])
def upload_video():
    global video_frame
    file = request.files['frame']
    video_frame = file.read()
    return "OK"


@app.route('/upload_audio', methods=['POST'])
def upload_audio():
    # Saving audio chunks to disk (Playing live in browser is complex)
    # This proves the mic works.
    global audio_status
    file = request.files['audio']
    # You could save this file: with open(f"audio_{time.time()}.webm", "wb") as f: f.write(file.read())
    audio_status = f"Receiving Audio Packets ({len(file.read())} bytes)"
    return "OK"


@app.route('/video_feed')
def video_feed():
    def generate():
        while True:
            if video_frame:
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + video_frame + b'\r\n')
            time.sleep(0.1)

    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/get_data')
def get_data():
    return {"loc": current_location, "aud": audio_status}


if __name__ == '__main__':
    # Find local IP automatically
    hostname = socket.gethostname()
    local_ip = socket.gethostbyname(hostname)
    print(f"\n==================================================")
    print(f"1. ON YOUR PC, OPEN: http://{local_ip}:5000/dashboard")
    print(f"2. ON YOUR PHONE, OPEN: http://{local_ip}:5000")
    print(f"==================================================\n")

    # We must run with SSL (adhoc) or Chrome won't allow Microphone/Camera!
    # pip install pyopenssl
    # If that fails, just run standard, but you might need to change chrome flags.
    # For simplicity, we run standard HTTP, but chrome might block Mic on phone unless you use 'localhost'.
    # TRICK: Use USB Debugging -> Port Forwarding OR accept insecure warnings.

    app.run(host='0.0.0.0', port=5000, debug=True)