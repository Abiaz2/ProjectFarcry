#include <WiFi.h>
#include <WebServer.h>

// ================= USER CONFIG =================
const char* ssid = "Redmi";
const char* password = "MdSadman20040812()";

// Motor Pins (Safe GPIOs for Standard ESP32)
const int R_PIN1 = 26;
const int R_PIN2 = 27;
const int L_PIN1 = 25;
const int L_PIN2 = 33;

// PWM Properties
const int FREQ = 5000;
const int RES = 8;

// State
int motor_speed = 180; // Default speed (0-255)

// ===============================================

WebServer server(80);

// --- WEB INTERFACE HTML ---
const char index_html[] PROGMEM = R"rawliteral(
<!DOCTYPE html><html><head><title>Rescue Controller</title>
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<style>
  body { font-family: sans-serif; background-color: #1a1a1a; color: white; text-align: center; overflow: hidden; touch-action: none; }
  h2 { margin: 10px 0; }
  .grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; max-width: 300px; margin: 0 auto; }
  .btn { 
    background: #333; border: 2px solid #555; color: white; 
    padding: 30px 0; border-radius: 10px; font-size: 24px; cursor: pointer; user-select: none; 
  }
  .btn:active { background: #007bff; border-color: #007bff; }
  .btn-stop { background: #dc3545; border-color: #a71d2a; grid-column: 2; }
  .slider-container { margin: 20px auto; width: 80%; }
  input[type=range] { width: 100%; }
</style>
</head><body>
  <h2>Motor Control</h2>
  <div class="slider-container">
    <label>Speed: <span id="sVal">5</span></label><br>
    <input type="range" min="0" max="10" value="5" oninput="spd(this.value)">
  </div>
  <div class="grid">
    <div></div><button class="btn" ontouchstart="mv('F')" ontouchend="mv('S')" onmousedown="mv('F')" onmouseup="mv('S')">▲</button><div></div>
    <button class="btn" ontouchstart="mv('L')" ontouchend="mv('S')" onmousedown="mv('L')" onmouseup="mv('S')">◀</button>
    <button class="btn btn-stop" onclick="mv('S')">■</button>
    <button class="btn" ontouchstart="mv('R')" ontouchend="mv('S')" onmousedown="mv('R')" onmouseup="mv('S')">▶</button>
    <div></div><button class="btn" ontouchstart="mv('B')" ontouchend="mv('S')" onmousedown="mv('B')" onmouseup="mv('S')">▼</button><div></div>
  </div>
  <script>
    function mv(d) { fetch('/action?go=' + d); }
    function spd(v) { document.getElementById('sVal').innerText = v; fetch('/action?go=SS,' + v); }
  </script>
</body></html>
)rawliteral";

// Helper to parse "SS,10"
String getValue(String data, char separator, int index) {
  int found = 0;
  int strIndex[] = {0, -1};
  int maxIndex = data.length() - 1;
  for (int i = 0; i <= maxIndex && found <= index; i++) {
    if (data.charAt(i) == separator || i == maxIndex) {
      found++;
      strIndex[0] = strIndex[1] + 1;
      strIndex[1] = (i == maxIndex) ? i + 1 : i;
    }
  }
  return found > index ? data.substring(strIndex[0], strIndex[1]) : "";
}

// --- MOTOR LOGIC WITH PWM (v3.0 Compatible) ---
void move(int r1, int r2, int l1, int l2) {
  ledcWrite(R_PIN1, r1);
  ledcWrite(R_PIN2, r2);
  ledcWrite(L_PIN1, l1);
  ledcWrite(L_PIN2, l2);
}

void stop() { move(0, 0, 0, 0); }
void forward() { move(motor_speed, 0, motor_speed, 0); }
void backward() { move(0, motor_speed, 0, motor_speed); }
void left() { move(motor_speed, 0, 0, motor_speed); }
void right() { move(0, motor_speed, motor_speed, 0); }

// --- WEB HANDLERS ---
void handleRoot() {
  Serial.println("Web Page Requested");
  server.send(200, "text/html", index_html);
}

void handleAction() {
  if (server.hasArg("go")) {
    String cmd = server.arg("go");
    Serial.print("Action: "); Serial.println(cmd);
    
    if (cmd.startsWith("SS")) {
      String val = getValue(cmd, ',', 1);
      int raw_val = val.toInt();
      motor_speed = map(raw_val, 0, 10, 0, 255);
      if (motor_speed > 0 && motor_speed < 100) motor_speed = 100; 
    }
    else if (cmd == "F") forward();
    else if (cmd == "B") backward();
    else if (cmd == "L") left();
    else if (cmd == "R") right();
    else if (cmd == "S") stop();
    
    server.send(200, "text/plain", "OK");
  } else {
    server.send(400, "text/plain", "Bad Req");
  }
}

void handleSensors() {
  // Dummy endpoint for Python script compatibility
  server.send(200, "application/json", "{\"temp\":0,\"hum\":0}");
}

void handleNotFound() {
  String message = "File Not Found\n\n";
  message += "URI: ";
  message += server.uri();
  message += "\nMethod: ";
  message += (server.method() == HTTP_GET) ? "GET" : "POST";
  server.send(404, "text/plain", message);
  Serial.print("404 Error: "); Serial.println(server.uri());
}

void setup() {
  Serial.begin(115200);

  // Configure PWM Channels (v3.0 Syntax)
  if (!ledcAttach(R_PIN1, FREQ, RES)) Serial.println("PWM Init Fail R1");
  if (!ledcAttach(R_PIN2, FREQ, RES)) Serial.println("PWM Init Fail R2");
  if (!ledcAttach(L_PIN1, FREQ, RES)) Serial.println("PWM Init Fail L1");
  if (!ledcAttach(L_PIN2, FREQ, RES)) Serial.println("PWM Init Fail L2");
  
  stop();

  // WiFi
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  
  Serial.println("\nMotor Controller Online");
  Serial.println(WiFi.localIP());

  server.on("/", handleRoot); 
  server.on("/action", handleAction);
  server.on("/sensors", handleSensors); // Added for Python script compatibility
  server.onNotFound(handleNotFound);    // Debug handler
  
  server.begin();
}

void loop() {
  server.handleClient();
  
  // Print IP every 5 seconds so you don't miss it
  static unsigned long lastTime = 0;
  if (millis() - lastTime > 5000) {
    lastTime = millis();
    if(WiFi.status() == WL_CONNECTED) {
      Serial.print("Controller Link: http://");
      Serial.println(WiFi.localIP());
    }
  }
}