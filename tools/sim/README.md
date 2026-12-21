# Session simulator

Runs the real bot loop against a set of screens instead of the game, and lists every click, drag and key press it
made. It needs neither Windows nor the game, and virtual time makes a one-minute attack finish in a few seconds.

```bash
python tools/sim/run_scenario.py tools/sim/scenarios/derank.json
```

```
     1.01  home                 > click  (55, 1332)  => attack menu
     1.86  attack menu          > click  (376, 1001)  => army
     2.52  army                 > click  (2153, 1237)  => clouds
     5.02  clouds               ~ scene  after 2.5 s  => opponent
     5.68  opponent             > drag   (1280, 1100) to (1280, 700)
     8.79  opponent             > key    1
     9.41  opponent             > click  (1042, 1005)
```

`=>` marks an action that led to another screen. Options:

| Option | Effect |
|---|---|
| `--log` | also show the messages the bot writes to its log |
| `--bot-output FILE` | save everything the bot prints, including detector scores and tracebacks |
| `--json FILE` | save the whole result, for example to compare two versions of the code |

The exit code is 0 when the requested number of attacks was completed, and 1 when the bot paused itself or the time
limit was reached.

## Writing a scenario

Take 2560x1440 screenshots of the game at the moments that matter, put them in a folder, and describe how one leads
to the next:

```json
{
  "profile": "Farming",
  "settings": {"min_resources": 900000, "troop_counts": [7, 8, 0, 0, 0, 0, 0]},
  "attacks": 1,
  "start": "home",
  "scenes": {
    "home":   {"image": "home.png",   "on": [{"click": [41, 1205, 234, 1389], "go": "menu"}]},
    "menu":   {"image": "menu.png",   "on": [{"click": [283, 960, 483, 1060], "go": "army"}]},
    "army":   {"image": "army.png",   "on": [{"click": [2000, 1170, 2320, 1290], "go": "base"}]},
    "base":   {"image": "base.png",   "on": [{"after": 45, "go": "result"}]},
    "result": {"image": "result.png", "on": [{"click": [1100, 1150, 1460, 1300], "go": "home"}]}
  }
}
```

| Entry | Meaning |
|---|---|
| `profile` | the profile to run, as named in the GUI; default `Custom` |
| `settings` | settings that differ from the defaults of a new installation. Your own settings file is never used |
| `attacks` | stop after this many completed attacks; default 1 |
| `time_limit` | stop after this many virtual seconds; default 900 |
| `seed` | seed for the random parts of the bot; the same seed always gives the same run |
| `scenes` | the screens. `image` is a screenshot; without it the screen is plain green |
| `patches` | images (`image`, `at`) or coloured areas (`fill`, `region`) pasted on top of a screen |
| `on` | what leads to another scene: a `click` in [left, top, right, bottom], a `key`, or `after` seconds |

Paths are relative to the scenario file. Screenshots can show account names, so check them before committing any.

## What it does and does not tell you

It checks what the bot decides and does for given screens: the order of steps, timing, skipping, pausing, counting and
the recorded loot. During a run nothing is sent to Discord, and `data/` is neither read nor written.

It does not check that the game would react the way the scenario says. Dragging does not move the picture, troops do
not change it, and capture time is a fixed estimate (0.03 s). The PyAutoGUI pause of 0.1 s after every call is
included. The Windows input calls themselves, the connection monitor, scheduled breaks and queues are not simulated.

`tests/test_simulator.py` shows how to build a scenario in Python, with numbers drawn from the digit templates.
