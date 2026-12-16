"""
An ability is one specialist of the brain: seeing, reading faces, feeling a
mood, saying something. It says what it needs from the workspace and what it
gives, and knows nothing else about the rest of the brain.
"""


class Ability:
    needs = ()  # what it reads from the workspace; it's skipped unless all are there
    gives = ()  # what it posts to the workspace

    def run(self, workspace):
        """
        Do the work: read `needs` from the workspace and post `gives` to it.
        An ability with something for whoever is listening (the page) yields
        it as events, plain dicts that can be sent as JSON:
        - what it found: {"caption": ..., "description": ...};
        - something it says, under its section: {"saw": "I saw a grey cat."};
        - what it's doing meanwhile, shown where a section will appear:
          {"status": "Looking at their faces…", "for": "feelings"}.
        """
        raise NotImplementedError

    def __str__(self):
        return type(self).__name__


def run(abilities, workspace):
    """
    Each ability in turn on one workspace, yielding their events. An ability
    is skipped when something it needs isn't there (a sense that took in
    nothing this time, say).
    """
    for ability in abilities:
        if all(name in workspace for name in ability.needs):
            yield from ability.run(workspace) or ()


def check_wiring(abilities, stimulus):
    """
    Raise ValueError if an ability needs something that neither the stimulus
    (the names the workspace can start with) nor an ability before it gives.
    Checked when the brain starts, so a misspelt name isn't an ability that
    silently never runs.
    """
    there = set(stimulus)
    for ability in abilities:
        missing = sorted(set(ability.needs) - there)
        if missing:
            raise ValueError(
                f"{ability} needs {', '.join(missing)}, which nothing before it gives"
            )
        there.update(ability.gives)
