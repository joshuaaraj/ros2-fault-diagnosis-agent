# Film the video

Plays the shots of the README's 60-second video, one command each. The storyboard is in [#16](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/16).

**This folder contains the benchmark's answers. No diagnoser may be able to read it.**

RViz is used only here, in a container of its own. The pipeline and the tool are the same images as everywhere else.

## Before filming

Needs Docker, Python 3.12, and Linux with an X server. No GPU is needed. From the repo root:

```sh
docker build -t demo-pipeline pipeline
docker build -t fault-diagnosis tool
docker build -t film-rviz film/rviz
pip install -r benchmark/requirements.txt
PS1='$ '    # hides your user and host name
```

RViz opens 800 pixels wide at the top left. Put the terminal to its right, at least 80 columns wide.

## Shots

```sh
python film/shot.py 1
```

| Shot | On screen | Caption |
|---|---|---|
| `1` | The healthy pipeline starts, and the arm cycles | "A small pick-and-place pipeline." |
| `2` | It starts with a wrong remap at the detector. The arm is parked, and `ros2 node list` shows all five nodes | "One launch remap is wrong. The arm parks, but every node is up." |
| `3`, waiting | The tool records | "It watches for 15 s, and changes nothing." Label the speed-up, such as "8× speed" |
| `3`, report | The report | "Four checks failed. One root cause." |
| `4` | The pipeline is relaunched without the remap, and the arm cycles | "A person makes the fix. The arm moves again." |
| `5`, answers | Hard scenario H1: the truth, and what the rules and the hybrid answered | "Does an LLM do better? Not here: cut off in this trial, it left the rules' wrong answer." |
| `5`, scores | Scenarios right per group, and the result sentence | "It fixed no scenario that the rules got wrong." |

- **Any shot can be repeated, in any order.** Shots 3 and 4 use the faulty pipeline of shot 2 if it is up, or else start one first.
- **Shot 3 is live**, so read its report before using the take: the caption says four failed checks and one root cause.
- **Shot 5 isn't a new run.** It shows the saved reports of H1's first scored trial, which was chosen before the result was known. Both answers are wrong, as in all 5 trials of H1; the cut-off reply explains only this one. Each report blames the same node for nine stale frames, which are shown and scored as one cause. The shot also scores the [published data](../docs/benchmark/results/README.md) again, and stops if that differs from the published results.
- **RViz closes and reopens in shot 4**, as it shares the pipeline's network. Cut there.
- **Commands are shown as they are run**, except for starting RViz and removing old containers. Shots replace any container called `demo-pipeline` or `film-rviz`.
- **`ros2 node list` leaves out `/_film`**, a hidden node that passes the arm's movements on to RViz. The tool's report does list it, under "Not in the manifest, and not a fault".

Afterwards, `python film/shot.py stop` removes the containers.

## Test it

```sh
pytest film/tests        # shot 5, without Docker
pytest film/live_tests   # shots 1 to 4 on a virtual screen, about 1.5 minutes
```

The live tests look at RViz's pixels: the arm has to move when healthy, and stand still with the fault.
