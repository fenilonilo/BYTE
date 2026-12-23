# Byte body firmware (ESP32-S3)

Firmware for Byte's physical body: an ESP32-S3 N16R8 with an INMP441 mic, a MAX98357A amplifier,
a 2.4" SPI ILI9341 touch display (JC2432S024) and a mute button. The pin map is in
`main/board.h` and matches the wiring guide.

It is one more client of the server's plain WebSocket protocols:

| What | Route | Behavior |
|---|---|---|
| Talk | `WS /api/v1/live` | Tap the screen (or BOOT): wake chime, then speak. Audio is PCM16 mono, 16 kHz from the mic upsampled to 24 kHz; Byte's replies play at 24 kHz. |
| Reminders and alarms | `WS /api/v1/ws/notifications` | Always connected. A reminder plays once; a tap silences it; an alarm beeps until a tap (max 5 min). Each is acked after it plays. Volume follows `{"type":"volume"}`. |
| Status | the same link, `{"type":"status"}` | Mood, focus and attention, drawn as below. Unknown types and values are ignored. The last status stays until a new one replaces it. |
| Sign-in | `POST /api/v1/auth/refresh` | Device session (Spec 8). The device holds only a refresh token, rotated on every refresh; never the master token. |

TLS: the device trusts only Caddy's local root certificate and checks the server certificate's
name (`cn`). Never set `skip_cert_common_name_check`.

## Controls and faces

| Input | Effect |
|---|---|
| Tap while idle | Start a conversation |
| Tap while Byte speaks | Cut Byte off; speak right after the beep |
| Tap while listening | End the conversation |
| Tap while an alarm rings or a reminder plays | Stop it at once |
| Mute button (GPIO7) | Mic off/on; ends any conversation |
| Tap while Byte waits for an answer | Start a conversation as usual |

**Answering a question.** After a reminder marked `"ask": true` has played to its end (not
silenced) and was acked, the board listens for 6 s, no tap and no beep. Speech (three loud 40 ms
frames in a row) opens the conversation with what was already heard; otherwise nothing leaves the
board. Muted, offline or in a conversation it does not listen, and an alarm cancels the wait.

The conversation also ends after 8 s of silence following Byte's reply, or 12 s with no speech.
While you talk the 8 s do not run (up to 90 s without a word from the server). Speech is judged
against the room's measured noise floor, and nothing is sent to the server before the first speech.
Faces: idle (blinks), listening, thinking (connecting), speaking (mouth follows the sound),
muted (red X), offline (X eyes), alarm (red !), not set up (red ?). The two dots at the bottom
left are Wi-Fi and the reminders link.

When idle, the face follows the status: one per mood (normal, lively, sleepy, worried, proud; an
unknown mood is normal), or the focus face with the minutes left under it. Attention (Lynus or
Claude Code finished or failed) is a small steady amber square in the top right corner. Order,
first wins (`view_pick` in `main/view.c`): not set up, alarm, offline, muted, conversation,
focus, mood; the attention square sits over the last two.

The minutes are counted by the server's clock: each status carries `"now"`, and the board keeps
the difference to its own timer. It contacts no other host. Until a status with a time arrives,
the focus face shows no number.

## Limits (phase 1)

- **Mood, focus, attention and the answer window are not tested on the board.** Only the build
  and the host tests were run.

- **No wake word yet.** The "Ei Byte" model in `voice/models/` is an openWakeWord ONNX model,
  which does not run on the ESP32. A microWakeWord model has to be trained on the PC (GPU),
  then added here.
- **Half duplex.** The mic is ignored while Byte talks (no echo cancellation). Tap to interrupt.
- **One listener.** The server keeps one `/ws/notifications` listener and one `/live` session.
  `byte-voice.service` (the speech client on the server) uses both. With it running, the
  device and the service take the link from each other: stop the service while the body is
  in use (`sudo systemctl disable --now byte-voice.service`). After a 4000 close the device
  does not fight back; restart it to take the link again.

## Build

On the server, from `firmware/`:

```sh
docker run --rm -u $(id -u):$(id -g) -e HOME=/tmp -v $PWD:/project -w /project \
    espressif/idf:v5.4.1 idf.py build
```

Display options (mirror, colors, ST7789 controller) are in `idf.py menuconfig` under
"Byte body"; add the change to `sdkconfig.defaults` to keep it.

Host tests of the audio helpers and of the face choice:

```sh
cc -I main main/dsp.c tools/test_dsp.c -lm -o /tmp/test_dsp && /tmp/test_dsp
cc -I main main/view.c tools/test_view.c -o /tmp/test_view && /tmp/test_view
```

## Set up (once per device)

```sh
tools/provision.sh
```

It asks for the Wi-Fi (2.4 GHz only) and the master token, signs the device in, reads Caddy's
root certificate and writes `out/nvs.bin`. `out/` holds the Wi-Fi password and the device's
refresh token: it is gitignored; never commit or share it.

The refresh token rotates on the device. Flashing an old `out/nvs.bin` again gives the device
a token that no longer works (face "?"): run `tools/provision.sh` again instead.

## Flash

Plug the board into the server with the port marked **USB** or **COM** (both work). The port
shows up as `/dev/ttyACM0` (or `/dev/ttyUSB0`).

```sh
PORT=/dev/ttyACM0
docker run --rm -it --device=$PORT -u $(id -u):$(id -g) --group-add dialout -e HOME=/tmp \
    -v $PWD:/project -w /project espressif/idf:v5.4.1 bash -c "
    idf.py -p $PORT flash &&
    python -m esptool --chip esp32s3 -p $PORT write_flash 0x9000 out/nvs.bin &&
    idf.py -p $PORT monitor"
```

Ctrl+] leaves the monitor. If the board does not answer, hold BOOT, press RESET, release BOOT,
and run it again.

Flashing the app alone (`idf.py flash`) keeps the settings; only `erase-flash` wipes them.

### From the PC's browser instead

1. On the server: `idf.py merge-bin -o byte.bin` (same `docker run` as Build).
2. Copy `build/byte.bin` and `out/nvs.bin` to the PC. `nvs.bin` holds secrets: delete the copy
   after flashing.
3. Open <https://espressif.github.io/esptool-js/> in Chrome or Edge, connect the board,
   add `byte.bin` at `0x0` and `nvs.bin` at `0x9000`, and program.

## Code map

| File | Role |
|---|---|
| `main/app_main.c` | Starts everything; maps taps and mute, gathers what the screen shows |
| `main/audio.c` | I2S mic and speaker, tones, playback queue, volume |
| `main/dsp.c` | Pure helpers: 16→24 kHz upsampler, mic conversion, ring buffer, speech detection (host-tested) |
| `main/face.c` | Display, backlight, touch, buttons, pixel faces |
| `main/net.c` | Wi-Fi, device-session tokens, TLS WebSocket setup |
| `main/live.c` | `/live` conversation state machine |
| `main/notify.c` | `/ws/notifications`: reminders, alarms, acks, volume, status |
| `main/view.c` | Pure: parses the status, picks the face, times the answer window (host-tested) |
| `main/config.c` | Settings in NVS (namespace `byte`) |
| `tools/provision.sh` | Builds `out/nvs.bin` |
