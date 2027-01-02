# Image Recognizer

Find out what's in a picture. Upload images or paste a screenshot, and get a short plain-English description of each.

## How to use

The page is a chat. It opens with a message saying what the app can do. Type a message and press **Send** (or Enter), and the app answers. Pictures in the message box go with it: ask it to describe them, and each gets its reply. Anything else you ask, it only says what it can do and how to ask.

To speak your message instead, press **Talk**, the microphone next to the message field, and allow the browser to use the microphone. What you say is added to the field as you talk, a phrase at a time. While the app is speaking out loud, it doesn't listen, so its own words aren't added. Press Talk again to stop, then Send. It stops by itself once the message is 1000 characters long.

1. Paste or drop pictures anywhere on the page, or press **+** and **Add pictures**. Up to 5 at a time sit in the message box: remove any you don't want.
2. Press **Describe images**, or send a message asking for it. Each picture gets its own reply in the chat, in order, a part at a time: what it saw, how the people in the picture look (if there are any), how the picture makes it feel, with its top three moods, and an offer to write you a story. On a laptop the first part takes about 15 seconds. Replies to a message come whole, once every picture in it is done. A picture it has described before gets the same reply at once, not a part at a time, unless the people it knows have changed since. Pictures you describe later are added below. Reloading the page clears everything.
3. Optionally pick a mood and a genre on the newest reply and click **Brainstorm story ideas** for 1–3 short story pitches, from the newest picture. They show in tabs beside the chat, each saying whether it's Waiting…, Writing…, Ready or Failed (with the reason). Expect about half a minute, plus 15–30 seconds per idea. Story ideas stay until you brainstorm again.

The app's words always show in the chat, errors included. **Voice**, the sound-wave button next to the message box, also says them out loud: turn it on and it speaks what comes next, not what's already been said. While it's on, the button reads **Stop**: press it to turn Voice off, and it stops mid-word.

The voice comes out of the computer the app runs on. If that computer can't speak, there's no Voice button.

## Good to know

- **It can be wrong.** Descriptions are one-sentence captions, and can miss small objects or who is doing what.
- **How people feel is read from their faces**, and only the main characters'. It's a guess about how someone looks, not a fact about how they feel.
- **Moods are the app's own reaction**, picked from a fixed list. It can feel differently about a picture than you do.
- **Story ideas are made up**, starting from the picture and the mood you picked.
- **Images:** common formats such as JPG and PNG, up to 16 MB. They aren't saved.

## Run it yourself

The app runs only on your own computer: other computers can't reach it, and your images never leave it.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8000. Installing compiles llama.cpp, which takes a few minutes, and the first run downloads about 3.3 GB of model weights.
**It needs a GPU**: a Mac with Apple silicon, or an NVIDIA GPU with CUDA. Without one it stops as it starts and says why. Five models are exceptions: YuNet, SCRFD, Parakeet and Silero VAD always run on the CPU, and Piper does on a Mac. Intel Macs aren't supported.

Use Python 3.10, which is also what JetPack 6 has. ONNX Runtime has no build for Python 3.15 yet.

### On a Jetson

> These steps haven't been tried on a Jetson yet. They're for an **Orin Nano with JetPack 6**. The original Jetson Nano can't run the app: its last JetPack is 4.6, whose PyTorch builds are for Python 3.6, too old for these models.

PyTorch, ONNX Runtime and llama.cpp each need a build with CUDA, and the usual ones don't have it. The first two come from the Jetson AI Lab's package index (this one is for CUDA 12.6); pick versions of both made for your JetPack.

```bash
python3 -m venv .venv && source .venv/bin/activate
INDEX=https://pypi.jetson-ai-lab.io/jp6/cu126
pip install --index-url $INDEX torch
CMAKE_ARGS="-DGGML_CUDA=on" pip install --no-cache-dir --no-binary llama-cpp-python llama-cpp-python
pip install -r requirements.txt
pip uninstall -y onnxruntime && pip install --force-reinstall --no-deps --index-url $INDEX onnxruntime-gpu
```

Check that this prints `True` and a list with `CUDAExecutionProvider` in it:

```bash
python -c "import torch, onnxruntime as o; print(torch.cuda.is_available(), o.get_available_providers())"
```

Settings, as environment variables for `python app.py`:

| Setting | What it does |
|---|---|
| `VOICE` | The voice it speaks in: `piper`, the only one so far. |
| `LANGUAGE_MODEL` | The model that puts things into words and writes stories: `smollm3` (the usual one) or `qwen-1.5b`, smaller but leaves about 1 story idea in 10 unwritten. |
| `PORT` | The port `python app.py` listens on (8000). |

On Linux, speaking out loud needs PortAudio: `sudo apt install libportaudio2`.

- **Tests** (no models needed): `pip install pytest && pytest`
- **Command line:** `python -m brain images/*.jpg` prints each image's caption, moods and description.

## How it works

| Job | Model | Code |
|---|---|---|
| Describing the picture | [Florence-2](https://huggingface.co/florence-community/Florence-2-base) | `brain/perception/sight.py` |
| Feeling a mood | [CLIP](https://huggingface.co/openai/clip-vit-base-patch32), zero-shot | `brain/affect/mood.py` |
| Finding the main characters' faces | [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | `brain/perception/faces.py` |
| Reading each face | [EmotiEffLib](https://github.com/sb-ai-lab/EmotiEffLib) | `brain/networks/face_emotion.py` |
| Putting it into words, and story ideas | [SmolLM3-3B](https://huggingface.co/ggml-org/SmolLM3-3B-GGUF), 4-bit, on [llama.cpp](https://github.com/abetlen/llama-cpp-python) | `brain/language/speech.py`, `brain/imagination/story.py` |
| Turning what you say into text | [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) by NVIDIA ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | `brain/networks/parakeet.py`, `senses/ear.py` |
| Telling speech from noise | [Silero VAD](https://github.com/snakers4/silero-vad) ([MIT](https://github.com/snakers4/silero-vad/blob/master/LICENSE)), on sherpa-onnx | `brain/networks/silero_vad.py` |
| Speaking out loud | [Piper](https://github.com/OHF-Voice/piper1-gpl), in a voice trained on public-domain [LJ Speech](https://keithito.com/LJ-Speech-Dataset/) | `brain/networks/piper.py`, `effectors/mouth.py` |

The language model never sees the picture: it only words what the other models found. Story ideas are brainstormed from Florence-2's description, checked against the picture with CLIP, then written one at a time.

How the code is organised, and how to add an ability or a voice: see [ARCHITECTURE.md](ARCHITECTURE.md).

## Example
<img width="614" height="896" alt="image" src="https://github.com/user-attachments/assets/e27ef025-d9ee-419f-90c3-6d47641ceed6" />
