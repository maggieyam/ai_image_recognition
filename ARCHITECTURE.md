# How the code is organised

The code is laid out like the parts of a mind, so a new ability can be added without changing the others.

```
senses/          eye.py                    takes in the picture; no model, no understanding
                 ear.py                    takes in what the user said; no model, no understanding
effectors/       mouth.py                  says things through the speaker; no model, no language
brain/
  workspace.py                             what the brain has in mind about one picture,
                                           or one typed message and its pictures
  ability.py                               what every ability looks like, and running them in turn
  brain.py                                 loads the networks, lists the abilities
  networks/                                the models, each loaded once; gpu.py picks the GPU they run
                                           on, voices.py lists the voices
  perception/    sight.py  faces.py        what's in the picture, who, and how they look
  affect/        mood.py                   how the picture makes the app feel
  language/      speech.py  sentences.py   putting what it has to say into words
  imagination/   story.py                  story ideas
  memory/        remember.py               each picture's episode: what the app worked out about it
                 semantic.py               the people the app knows: each one's name and face vectors
app.py                                     the web server: requests, and checks on what they send
web/                                       the page
```

Each **ability** is one specialist (`Sight`, `ReadFaces`, `Mood`, `Speak`). It declares what it `needs` and what it `gives`, and abilities never call each other: they read from and post to a shared **workspace**. An ability is skipped when something it needs isn't there.

`brain/networks/` has one class per model. Each is loaded once and shared between the abilities that use it. Its methods are named for the job (`describe`, `find_faces`), so a model can be swapped for another class with the same methods.

To add an ability, write a class that extends `Ability` and add it to `build_abilities` in `brain/brain.py`:

```python
class Mood(Ability):
    needs = ("image",)
    gives = ("moods",)

    def run(self, workspace):
        workspace.post(moods=self.moods(workspace["image"]))
```

To add a voice, write a class with a `sounds(text)` method in `brain/networks/` and list it in `brain/networks/voices.py`. `VOICE=<its name>` then switches to it.

The layout borrows from [global workspace theory](https://en.wikipedia.org/wiki/Global_workspace_theory). It's an analogy to organise code by, not a model of a brain: abilities run in a fixed order, and episodes are kept in `memory/`.
