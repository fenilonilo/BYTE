# Voice client

## What it is

Runs on the **server** and is changed only there, except `voice/training/` and
`voice/models/`: the wake word is trained on the owner's Windows PC (GPU). See CLAUDE.md, Ambientes.

`voice/` is a small daemon that runs on the machine with the microphone and speaker (an Ubuntu
Server laptop). It listens for the wake word "Ei Byte" locally with openWakeWord; nothing leaves the
machine while idle. After the wake word it opens `WS /live` on the Byte API, streams microphone
audio, and plays the agent's reply. The microphone is not sent while the agent speaks
(half-duplex); saying "Ei Byte" over it cuts it off. Once the agent finishes a turn, the client closes the session after
`BYTE_VOICE_IDLE_SECONDS` of silence (before the first finished turn, the server's own 30 s idle
limit applies). A new wake word opens a new session. Design:
`docs/superpowers/specs/2026-10-05-voice-client-wake-word-design.md`.

Settings (env, `BYTE_` prefix): `BYTE_API_TOKEN` (same token as the server, at least 32 chars),
`BYTE_VOICE_WAKE_MODEL` (openWakeWord model name such as `hey_jarvis`, or a path to an `.onnx`),
`BYTE_VOICE_URL` (default `ws://127.0.0.1:8000/api/v1/live`: the compose API on host loopback, plain
ws:// because the audio never leaves the machine), `BYTE_VOICE_THRESHOLD` (0.5),
`BYTE_VOICE_PATIENCE` (3 frames in a row), `BYTE_VOICE_COOLDOWN_SECONDS` (2),
`BYTE_VOICE_VAD_THRESHOLD` (0.5, openWakeWord's own voice gate),
`BYTE_VOICE_IDLE_SECONDS` (8), `BYTE_VOICE_NO_SPEECH_SECONDS` (6, `0` = never),
`BYTE_VOICE_SPEECH_THRESHOLD` (0.7), `BYTE_VOICE_MIN_PEAK` (0.87, `0` = off), `BYTE_VOICE_SEGMENT` (`auto`), `BYTE_VOICE_INPUT_DEVICE`,
`BYTE_VOICE_OUTPUT_DEVICE`, `BYTE_VOICE_LOG_LEVEL`.

The model retrained on 2026-12-23 (`novo2`, SHA-256 `dedf3683…`) needs `BYTE_VOICE_PATIENCE=2`: with
3 it lost 2 of the owner's 9 test calls, with 2 it kept all 9 and opened 1 of 10 false ones (October
model: 9 and 6). Change model and patience together; to go back, restore the October model and
remove the variable.

A local speech detector (Silero VAD, bundled with openWakeWord) decides what counts as speech:
three 80 ms frames in a row at or above `BYTE_VOICE_SPEECH_THRESHOLD`. While you talk the idle clock
does not run, for at most 90 s without any message from the server, and the client sends
`{"type":"speaking"}` at most every 2 s. A wake with no speech, no transcript and no answer closes
after `BYTE_VOICE_NO_SPEECH_SECONDS`, counted from the session going live or from the first short word
(below), whichever is later. If the detector cannot load (`voice.vad_unavailable`) or fails
(`voice.vad_failed`), the client keeps working without it: nothing closes for no speech, and an
utterance longer than the idle timeout after a turn can be cut.

Nothing is sent before someone speaks. After a wake the frames are held on the machine, the chime
and what you say over it included; from the first speech on they are sent, with two frames of
lead-in. A one-word command ("pausa", "sim") often fails the three-frame rule, so sending also
starts on a softer one: two frames in a row at 0.5 (or at `BYTE_VOICE_SPEECH_THRESHOLD`, if lower).
It does nothing else: no `speaking` message, no hold on the idle clock, and only its first hit moves
the no-speech close, so a TV cannot keep a false wake open (about 12 s at most). Frames of the 0.3 s after Byte stops talking are held too, and sent only if the next two
frames are both speech. Without the detector, audio is sent from the start and the chime and those
0.3 s are dropped.

When Byte asks something (a reminder with `ask`), the client listens for 6 s after playing it,
0.3 s after the speaker stops, without the wake word. Two frames in a row at 0.5 open a
conversation with what was heard and its lead-in: no chime and no wake clip. Silence returns to
waiting (`voice.question_unanswered`), and other notices wait meanwhile. Saying "Ei Byte" in the
window also opens the conversation and is sent with the rest, usually without the chime or a wake
clip, since its first syllables already count as speech. There is no window without the speech detector, with "only my voice" on, or when the
question was silenced: it is only spoken, and "Ei Byte, sim" still answers it for 15 minutes.

A wake opens a conversation only if, besides the usual consecutive frames over the threshold, one of
them reaches `BYTE_VOICE_MIN_PEAK`. Stopping an alarm and cutting Byte off ignore it.

## What is recorded

To train a better wake word, the service keeps WAV files (PCM16 mono 16 kHz) on this server. The
service sends them nowhere. They leave it only when you listen to them on the labelling page or
copy a training pack (both below).

| Kind | Folder in `/var/lib/byte-voice/voice_clips` | What it holds |
|---|---|---|
| Wake | the folder itself | the `BYTE_VOICE_CLIP_SECONDS` (10) before each wake |
| Near miss | `near/` | the same, each time the wake word almost fired (`voice.wake_rejected`) |
| Command | `command/` | what was sent for one turn: from your first speech to Byte's answer or the end of the session, at most 30 s |

Each folder keeps the newest `BYTE_VOICE_CLIP_KEEP` (500) files. Folders are `0700` and files
`0600`; older files are fixed at start. A command is not recorded if the local speech detector heard
nothing, not even by the softer rule, or is unavailable. `BYTE_VOICE_CLIP_DIR` moves the folder.

To turn all three off, set `BYTE_VOICE_CLIP_SECONDS=0` and restart the service. That stops new
recordings but deletes nothing. To delete them, together with your labels (`labels.json` is in the
same folder; a training pack you already built is a separate file, delete it too, and so is the
owner filter's model, `/var/lib/byte-voice/owner.npz`):

```bash
sudo rm -r /var/lib/byte-voice/voice_clips
sudo systemctl restart byte-voice
```

## Labelling the recordings

A page on the server plays each wake and near miss and asks whether it was you: "Era eu" (key 1),
"Não era" (2) or "Descartar" (3); space plays it again, "Desfazer" undoes what you marked since the
page was opened. Commands are not listed. The answers go to `labels.json` in the clip folder.

```bash
cd /opt/byte/voice
sudo -u byte STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.review \
    --host-name <host>.ts.net
```

`STATE_DIRECTORY` points it at the service's recordings (systemd sets it only for the service).
The page listens on `127.0.0.1:8099` (`--port` changes it) and answers only to the names
`localhost`, `127.0.0.1` and `--host-name`. To open it on the phone or notebook, in another
terminal:

```bash
tailscale serve --bg --https=8445 http://127.0.0.1:8099
```

and go to `https://<host>.ts.net:8445`. The page has no password: while it is served, every device
in your tailnet can hear the recordings. When you finish, close it and stop the program (Ctrl+C):

```bash
tailscale serve --https=8445 off
```

Never publish it with `tailscale funnel`. The oldest recordings are still deleted when a folder
passes `BYTE_VOICE_CLIP_KEEP`, labelled or not, so build the pack soon after labelling.

## Training pack

With at least 20 "era eu" and 10 "não era" recordings:

```bash
cd /opt/byte/voice
sudo -u byte STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.pack \
    --out /var/lib/byte-voice/treino-ei-byte.zip
sudo install -m 600 -o "$USER" /var/lib/byte-voice/treino-ei-byte.zip ~/
sudo rm /var/lib/byte-voice/treino-ei-byte.zip
```

`--october <dir>` adds October's recordings (a folder with `real_positive/`, `real_negative/`,
`synth_positive/` and `synth_negative/`, readable by the `byte` user). The clips of the newest
fifth of the labelled days go whole to `teste/` and are never used to train. Copy the zip to the
notebook and follow the `LEIA-ME.md` inside it.

## Only my voice wakes it

Off by default. When on, a wake that passes the usual rules is also checked against a small model
of your voice; a refused one plays nothing, opens nothing, is kept in `near/` and logged as
`voice.not_owner`. It never applies to stopping an alarm or cutting Byte off. It is a convenience
against TV and visitors, not a lock: a recording of you can pass.

Train it on the server, with at least 20 "era eu" and 10 "não era" recordings from two or more
days, then restart:

```bash
cd /opt/byte/voice
sudo -u byte STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.owner train
sudo systemctl restart byte-voice
```

It prints how many clips it got right, always scored by a model that had not seen them: first the
training clips (5-fold), then the newest fifth of the days. Judge it by the second line, and leave
the filter off if it recognised fewer than 9 in 10 of your calls. It is tuned to let you in rather
than to keep others out: with this many recordings it blocks about half of the other voices. It needs `scikit-learn`, which the
openWakeWord install below already brings; the running service uses numpy only. Pass
`--model <path>` if `BYTE_VOICE_WAKE_MODEL` is not `models/ei_byte.onnx`, and train again after
changing the wake model.

Turn it on with "só me escuta" and off with "escuta todo mundo", or with
`POST /api/v1/voice/owner-only {"on": true}`. The choice is kept in
`/var/lib/byte-voice/owner_only.json` and survives restarts. Without a trained model it cannot be
turned on. If the check itself fails, the wake is allowed and `voice.owner_failed` is logged. If
it locks you out, turn it off by message or route, or delete `owner_only.json` and restart.

## Install on Ubuntu Server

The API runs in Docker on the same host and listens on loopback; the voice client runs on the
host (not in Docker) so it can reach the sound card. Voice dependencies are not in the lock file
used by the Docker image.

```bash
sudo apt install libportaudio2 alsa-utils python3.12-venv git
sudo useradd --system --create-home --shell /usr/sbin/nologin byte
sudo usermod -aG audio byte
sudo git clone <your repository URL> /opt/byte
sudo chown -R byte:byte /opt/byte
cd /opt/byte/voice
sudo -u byte python3.12 -m venv .venv
sudo -u byte .venv/bin/pip install -e ../backend -e .   # voice/ reuses the backend's app.* logger and config
sudo -u byte .venv/bin/pip install --no-deps openwakeword
sudo -u byte .venv/bin/pip install onnxruntime tqdm scikit-learn requests
sudo -u byte .venv/bin/python -c "import openwakeword; openwakeword.utils.download_models()"
```

openWakeWord is installed with `--no-deps` because its `tflite-runtime` dependency has no wheel
for Python 3.12/3.13 and is not needed with the onnx framework.

Put the settings in `/opt/byte/.env` (copy `.env.example`; at minimum `BYTE_API_TOKEN` and
`BYTE_VOICE_WAKE_MODEL`). The daemon reads this file itself from its working directory; the unit
does not inject it into the environment. It runs from `/opt/byte/voice` and reads the
root `.env` (`../.env`), the same file docker compose uses. Lock it down (it holds the API token; only its owner
should read it, and the `byte` user must own it), then install the service:

```bash
sudo chown byte:byte /opt/byte/.env
sudo chmod 600 /opt/byte/.env   # holds the API token: readable only by its owner
sudo cp byte-voice.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now byte-voice
journalctl -u byte-voice -f
```

## Choosing audio devices

```bash
arecord -l                       # capture devices
aplay -l                         # playback devices
.venv/bin/python -m sounddevice  # indexes and names as the client sees them
```

Set `BYTE_VOICE_INPUT_DEVICE` and `BYTE_VOICE_OUTPUT_DEVICE` to an index or a name. Built-in
codecs often cannot capture at 16 kHz on raw `hw:` devices. Use a `plughw:CARD=...,DEV=0` name
(or `default`) so ALSA converts the rate.

With the built-in mic and speaker, half-duplex means you interrupt the agent only with the wake
word, not by talking over it. A USB speakerphone or headset with hardware echo cancellation is the planned upgrade.

## Training the "Ei Byte" wake word (local)

The wake word is **"Ei Byte"** (two words fire far less on TV and conversation than "Byte"
alone). The trained model, `voice/models/ei_byte.onnx`, is committed; this section is how it was made
and how to redo it.

**Why not the Colab notebook.** openWakeWord's notebook generates its clips with Piper TTS, whose
`piper-phonemize` package has no wheel for the Python 3.13 that Colab runs now, so the first cell
fails. It is also English-only. `train.py` can skip generation (`--generate_clips` is a separate
flag), so we feed it our own pt-BR clips and train locally.

Needs: an NVIDIA GPU (the first model took about 25 minutes on an RTX 4060 8 GB), about 30 GB of
free disk, the `uv`-managed Python 3.12, and internet for the datasets. Commands below are
for Git Bash; `<T>` is a training directory outside the repository, for example
`D:/Projetos/Byte/wakeword_train`.

### 1. Clips

Run from `voice/training/` on the PC.

```bash
pip install edge-tts soundfile sounddevice scipy numpy
python wakeword_clips.py          # ~900 synthetic pt-BR clips -> data/ (30-60 min)
```

`wakeword_clips.py` uses Microsoft Edge TTS (online; only the phrases leave the machine) with the
three pt-BR voices, varying rate and pitch, plus near-miss negatives ("Ei Pedro", "bate aqui").
Edit `POSITIVE` there if you pronounce the name differently.

Then record **your own voice**; there are only three pt-BR voices, so these clips matter most. Each
command plays three low beeps, then a high beep before every take. Say the phrase right after it.
Takes with no clear speech are dropped and repeated.

```bash
python wakeword_record.py pos s1_normal 20     # normal voice, close to the mic
python wakeword_record.py pos s2_other 20      # the other pronunciation
python wakeword_record.py pos s3_far 20        # far from the mic, quieter
python wakeword_record.py pos s4_loud 20       # fast, louder, calling out
python wakeword_record.py neg s5_speech 90     # talk freely, TV on; never say the phrase
```

### 2. Training environment and data

```bash
T=D:/Projetos/Byte/wakeword_train; mkdir -p $T/data && cd $T
"$HOME/AppData/Roaming/uv/python/cpython-3.12.0-windows-x86_64-none/python.exe" -m venv venv
./venv/Scripts/python.exe -m pip install torch==2.5.0 torchaudio==2.5.0 \
    --index-url https://download.pytorch.org/whl/cu121
./venv/Scripts/python.exe -m pip install "numpy<2" "scipy==1.14.1" soundfile pyyaml tqdm requests \
    huggingface_hub datasets mutagen==1.47.0 torchinfo torchmetrics audiomentations \
    torch_audiomentations pronouncing onnx onnxruntime speechbrain acoustics
./venv/Scripts/python.exe -m pip install --no-deps openwakeword
B=https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main
curl -L -o data/validation_set_features.npy $B/validation_set_features.npy             # 185 MB
curl -L -o data/acav100m.npy $B/openwakeword_features_ACAV100M_2000_hrs_16bit.npy      # 17 GB
curl -L -o data/esc50.zip https://github.com/karolpiczak/ESC-50/archive/master.zip     # 600 MB
curl -L -o base_config.yml \
    https://raw.githubusercontent.com/dscripka/openWakeWord/main/examples/custom_model.yml
```

`scipy` stays at 1.14.1: `acoustics` imports `scipy.special.sph_harm`, removed in scipy 1.17.
Python 3.12 and torch 2.5 are what openWakeWord's training code was written against.

### 3. Prepare and train

```bash
cd <repo>/voice/training
$T/venv/Scripts/python.exe wakeword_train.py prepare $T
$T/venv/Scripts/python.exe wakeword_train.py train $T      # about 25 minutes
cp $T/ei_byte.onnx ../models/ei_byte.onnx   # and frontend/models/ for the panel's wake word
```

`prepare` splits the clips 85/15, removes identical TTS renders before the split, peak-normalises
your negatives, cuts them to 2 s, and writes each clip as several on-disk copies (your voice
counts 4x more): `train.py` makes one augmentation pass over the files, so `augmentation_rounds`
alone does nothing. `train` runs a patched copy of openWakeWord's `train.py` (written to
`<T>/train_patched.py`) with three Windows fixes: `num_workers=0` (the workers cannot pickle
lambdas under `spawn`), a `trim_mmap` that does not rewrite a file still memory-mapped, and no
tflite export (it needs tensorflow). The script stops if upstream `train.py` changed.

Set `BYTE_VOICE_WAKE_MODEL=models/ei_byte.onnx` (relative to `voice/`; on the server: `/opt/byte/voice/models/ei_byte.onnx`).

### 4. Check the model

Offline, on clips held out of training, the first model scored above 0.5 on 12/12 of the owner's
test takes and 41/44 synthetic ones, with 0/91 negatives above 0.5. Those clips come from the same
sessions as the training clips, so treat the result as optimistic. Live, on the microphone: every
phrase fired with scores of 0.8 to 0.95, and 60 seconds of normal speech gave no trigger (peak
0.10). Not yet measured: distance, a quiet voice, hours of TV, and near-miss words.

To retrain after more problems appear, record more clips with `wakeword_record.py` (it never
overwrites earlier takes) and run `prepare` and `train` again.

## Tuning

`BYTE_VOICE_THRESHOLD` (default 0.5): raise it if the wake word fires on TV or conversation,
lower it if it misses you. Keep a one-day tally of false triggers and misses before judging the
model.

To see what a model and a minimum peak would do with recorded clips, label them in a JSON file
(`{"<file>.wav": "eu" | "nao" | "descartar"}`) and replay them, from `voice/`:

```bash
.venv/bin/python -m voice.replay <clip dir> <labels.json> [--model PATH] [--min-peak X]
```

It needs no network, sound card or token, and counts how many of your calls and of the false wakes
would still open a conversation, and how many labelled files were not found. Each clip ends at the
frame that fired the wake when it was recorded, so a peak that would come later is not in it: your
kept calls are a lower bound.

## Troubleshooting

- "Invalid sample rate": the device cannot capture at 16 kHz. See the device notes above.
- `config error` at start: the message names the invalid settings. Fix them in `/opt/byte/.env`.
- No sound out: test with `aplay /usr/share/sounds/alsa/Front_Center.wav` as the `byte` user and
  confirm `id byte` lists the `audio` group.
- Service restarts in a loop: read `journalctl -u byte-voice`.

## Verify on the laptop

These checks have not been run on real hardware yet. Run them once before treating the voice
client as done:

1. Idle: with the service running and nobody speaking, it stays silent and opens no `/live`
   connection.
2. Wake and answer: say "Ei Byte", ask something; the agent's spoken answer plays.
3. Mute while speaking: the microphone is not picked up while the agent talks (no self-trigger,
   no feedback loop).
4. Idle close: after the agent finishes and you stay silent, the session closes after about
   `BYTE_VOICE_IDLE_SECONDS` (8 s by default).
5. API restart recovery: restart the API container during a session; the client ends the
   session and a new wake word opens a fresh one.
6. Bad token: set a wrong `BYTE_API_TOKEN`; the client reports a clear authentication error in
   the journal, with no secrets in it.
7. Device error: if you get "Invalid sample rate", select a `plughw:` or `default` device as
   described above and confirm it then works.
