# Film the video

Records the README's 60-second video, [`video.gif`](video.gif), with one command. The storyboard is in [#16](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/16).

**This folder contains the benchmark's answers. No diagnoser may be able to read it.**

RViz is used only here, in a container of its own. The pipeline and the tool are the same images as everywhere else.

## Record it

Needs Docker, and Python 3.12 on Linux. No GPU or screen is needed. From the repo root:

```sh
docker build -t demo-pipeline pipeline
docker build -t fault-diagnosis tool
docker build -t film-rviz film/rviz
pip install -r benchmark/requirements.txt
python film/video.py
```

The last command replaces `film/video.gif`, and can be repeated. It takes about 2 minutes.

- **Only a virtual screen is filmed**, with RViz and two terminals that show what the shots print. Your desktop can't get in, and it stops if a shot prints your user name, host name or home folder.
- **It stops with an error, and keeps the old video,** if shot 3 doesn't show four failed checks and the injected root cause alone, if shot 5 differs from the published results, if a caption of shot 5 no longer fits them, or if the arm doesn't move or stand still as it should.
- **The terminal fills the frame** for the report and for shot 5. 80 columns beside RViz are too small to read at the 800 pixels the README shows it at.
- **Only the tool's wait is sped up**, and labelled. Starting the pipeline and RViz is cut out.
- **It is a GIF** because GitHub plays one inline from a file in the repo, which it doesn't do with an MP4.

## Shots

`video.py` plays these. Each can also be played alone on your own screen, which needs an X server:

```sh
python film/shot.py 1
```

| Shot | On screen | Caption |
|---|---|---|
| `1` | The healthy pipeline starts, and the arm cycles | "A small pick-and-place pipeline." |
| `2` | It starts with a wrong remap at the detector. The arm is parked, and `ros2 node list` shows all five nodes | "One launch remap is wrong. The arm parks, but every node is up." |
| `3`, waiting | The tool records | "It watches for 15 s, and changes nothing." The speed-up is labelled, such as "3× speed" |
| `3`, report | The report | "Four checks failed. One root cause." |
| `4` | The pipeline is relaunched without the remap, and the arm cycles | "A person makes the fix. The arm moves again." |
| `5`, answers | Hard scenario H1: the truth, and what the rules and the hybrid answered | "Does an LLM do better? Not here: cut off in this trial, it left the rules' wrong answer." |
| `5`, scores | Scenarios right per group, and the result sentence | "It fixed no scenario that the rules got wrong." |

- **Any shot can be repeated, in any order.** Shots 3 and 4 use the faulty pipeline of shot 2 if it is up, or else start one first.
- **Shot 3 is live**, so its report can differ. `video.py` refuses a take that doesn't fit the caption.
- **Shot 5 isn't a new run.** It shows the saved reports of H1's first scored trial, which was chosen before the result was known. Both answers are wrong, as in all 5 trials of H1; the cut-off reply explains only this one. Each report blames the same node for nine stale frames, which are shown and scored as one cause. The shot also scores the [published data](../docs/benchmark/results/README.md) again, and stops if that differs from the published results.
- **RViz closes and reopens in shot 4**, as it shares the pipeline's network. The video cuts there.
- **Commands are shown as they are run**, except for starting RViz and removing old containers. Shots replace any container called `demo-pipeline` or `film-rviz`, and `video.py` also `film-screen`.
- **`ros2 node list` is shown once it finds all five nodes.** On a busy computer, one try can miss some. If it never does, the shot stops with an error.
- **`ros2 node list` leaves out `/_film`**, a hidden node that passes the arm's movements on to RViz. The tool's report does list it, under "Not in the manifest, and not a fault".

After playing shots alone, `python film/shot.py stop` removes the containers.

## Test it

```sh
pytest film/tests        # shot 5 and the checks of a take, without Docker
pytest film/live_tests   # shots 1 to 4, then the whole video, about 4 minutes
```

The live tests look at RViz's pixels: the arm has to move when healthy, and stand still with the fault.
