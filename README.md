# Image Recognizer

Find out what's in a picture. Upload images or paste a screenshot, and get a short plain-English description of each.

## How to use

1. Paste or drop pictures onto the page, or click **Choose Files**. Up to 5 at a time: remove any you don't want, **+ Add more**, or go **Back**.
2. Click **Describe images**. Each picture gets its own reply, in order, a part at a time: what it saw, how the people in the picture look (if there are any), how the picture makes it feel, with its top three moods, and an offer to write you a story. On a laptop the first part takes about 15 seconds.
3. Optionally pick a mood and a genre on the newest reply and click **Brainstorm story ideas** for 1–3 short story pitches, from the newest picture. They show in tabs beside the replies, each saying whether it's Waiting…, Writing…, Ready or Failed (with the reason). Expect about half a minute, plus 15–30 seconds per idea.
4. **+ Add pictures**, at the bottom, adds more to your collection: choose **Add to collection** to put their replies below the others, or **Start a new collection** to clear the old pictures, replies and ideas. Story ideas stay until you brainstorm again. Reloading the page clears everything.

**Text** and **Voice**, at the top, set how the app tells you things, story ideas and errors included. Have either or both on, and switch them whenever you like: a ✓ means on. Text starts on.

- **Text** shows or hides the words. The pictures, the moods and genres to pick from, what the app is doing, and errors always show.
- **Voice** says them out loud. Turn it on and it speaks what comes next, not what's already been said; turn it off and it stops. **Stop talking**, there while it's speaking, stops it but leaves Voice on for the next thing you ask for. If something can't be said, Text comes on.

The voice comes out of the computer the app runs on. If that computer can't speak, or the app is served to other people without `SPEAK_ALOUD=1`, there's nothing to switch, and everything is in text.

## Good to know

- **It can be wrong.** Descriptions are one-sentence captions, and can miss small objects or who is doing what.
- **How people feel is read from their faces**, and only the main characters'. It's a guess about how someone looks, not a fact about how they feel.
- **Moods are the app's own reaction**, picked from a fixed list. It can feel differently about a picture than you do.
- **Story ideas are made up**, starting from the picture and the mood you picked.
- **Images:** common formats such as JPG and PNG, up to 16 MB. They aren't saved.
- **Free demo limits:** 10 requests per minute and 100 per day per visitor. The first request after a quiet period can be slow.

## Run it yourself

Everything runs on your own computer, so there are no limits and your images never leave it.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8000. Installing compiles llama.cpp, which takes a few minutes, and the first run downloads about 2.3 GB of model weights.
**It needs a GPU**: a Mac with Apple silicon, or an NVIDIA GPU with CUDA. Without one it stops as it starts and says why. Two small models are exceptions: YuNet always runs on the CPU, and Piper does on a Mac. Intel Macs aren't supported.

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

To serve it to other people, use gunicorn with one worker, since each worker loads its own copy of the models:

```bash
SECRET_KEY=change-me gunicorn -w 1 --threads 4 -b 0.0.0.0:8000 app:app
```

| Setting | What it does |
|---|---|
| `SECRET_KEY` | Signs the story ideas the server hands out. Without it, ideas planned before a restart can't be written. |
| `SPEAK_ALOUD=1` | Lets a served app speak through its machine's speaker, for a robot, say. It's off under gunicorn otherwise, because any visitor could make that machine talk. |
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
| Speaking out loud | [Piper](https://github.com/OHF-Voice/piper1-gpl), in a voice trained on public-domain [LJ Speech](https://keithito.com/LJ-Speech-Dataset/) | `brain/networks/piper.py`, `effectors/mouth.py` |

The language model never sees the picture: it only words what the other models found. Story ideas are brainstormed from Florence-2's description, checked against the picture with CLIP, then written one at a time.

## How the code is organised

The code is laid out like the parts of a mind, so a new ability can be added without changing the others.

```
senses/          eye.py                    takes in the picture; no model, no understanding
effectors/       mouth.py                  says things through the speaker; no model, no language
brain/
  workspace.py                             what the brain has in mind about one picture
  faculty.py                               what every faculty looks like, and running them in turn
  brain.py                                 loads the networks, lists the faculties
  networks/                                the models, each loaded once; gpu.py picks the GPU they run
                                           on, voices.py lists the voices
  perception/    sight.py  faces.py        what's in the picture, who, and how they look
  affect/        mood.py                   how the picture makes the app feel
  language/      speech.py  sentences.py   putting what it has to say into words
  imagination/   story.py                  story ideas
app.py                                     the web server: requests, limits, signed ideas
web/                                       the page
```

Each **faculty** is one specialist (`Sight`, `ReadFaces`, `Mood`, `Speak`). It declares what it `needs` and what it `gives`, and faculties never call each other: they read from and post to a shared **workspace**. A faculty is skipped when something it needs isn't there.

To add an ability, write a faculty and add it to `build_faculties` in `brain/brain.py`:

```python
class Mood(Faculty):
    needs = ("image",)
    gives = ("moods",)

    def run(self, workspace):
        workspace.post(moods=self.moods(workspace["image"]))
```

To add a voice, write a class with a `sounds(text)` method in `brain/networks/` and list it in `brain/networks/voices.py`. `VOICE=<its name>` then switches to it.

The layout borrows from [global workspace theory](https://en.wikipedia.org/wiki/Global_workspace_theory). It's an analogy to organise code by, not a model of a brain: faculties run in a fixed order, and nothing is remembered between pictures.

## Example
<img width="614" height="896" alt="image" src="https://github.com/user-attachments/assets/e27ef025-d9ee-419f-90c3-6d47641ceed6" />
