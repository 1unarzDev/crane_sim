# crane sim

```bash
crane sim list                          # the sims you can start by name (* is this machine's default)
crane sim up roboboat-high              # the RoboBoat course in the Unity world, full quality
crane sim use roboboat-high --display window    # once per machine: a bare `crane sim up` starts it
crane sim up && crane sim check --wait 120
astro use sim                           # with astro: use it like the boat; without: eval "$(crane sim env)"
crane sim down
```

`crane sim` runs a domain's world (the Unity player, or the T1 twin) plus the robot software beside it, so it is used
exactly like the robot. `astro sim up|down|status|check` calls it through the sim profile's `astro.sim`;
`Tools/Sim/sim_up` is its old name and passes every argument through (bare `sim_up` means `up`). Exit codes: 0
ok, 1 the world failed or is not ready, 2 usage or config.

## Choosing a sim

Four words choose everything:

| Word | What it is | Where it is defined |
|---|---|---|
| **sim** | a named recipe: domain, course, fidelity, and any other up setting | `config/sims/NAME.yaml`; your own in `~/.config/crane/sims/` (yours win by name) |
| **fidelity** | `twin` (T1, no Unity), `low`, `high`, `eval` (T2 with the player's interactive-low, interactive-high, evaluation-high) | the domain's `fidelity:` ladder |
| **stack** | the software beside the world: a team's (its container, from the team's stack file), `bridge` (crane's ROS-TCP endpoint, bring your own nodes), `none` (the player alone) | the stack path, `config/stacks/bridge.yaml` |
| **instance** | which parallel world: 0, 1 and up, or `auto` | `--instance`, `CRANE_SIM_INSTANCE` |

- **Which sim.** The SIM word, else `CRANE_SIM`, else this machine's default, else the domain's defaults (today's
  `roboboat`). `--domain` without a SIM word skips the machine's default.
- **The layers**, lowest first: the domain's defaults, the sim file, this machine's `~/.config/crane/crane.yaml`
  `sim:` block (`default`, `display`, `player`, `stack`; written by `crane sim use` and by `crane setup`), then
  the flags. `crane sim show [SIM] [flags]` prints each value with where it came from.
- **Expert overrides.** `--tier` and `--profile` beat the fidelity's. `--course NAME` (or `--env course:NAME`) picks
  the course version: `crane sim up --list env` lists them.
- **Stack auto.** The first team stack on the stack path whose checkout is here, else bridge.
- **Images.** The installer and `crane update` pull the images the stacks need (`crane images pull`; `crane images
  status` lists them): the team stack's, and the bridge image published with each release
  (`lunarzdev/crane:bridge-vX.Y.Z`, tagged `crane-bridge:jazzy`). `sim up` fetches one that is still missing.

A sim file:

```yaml
about: RoboBoat 2026 course in the Unity world, full quality (needs a GPU)
domain: boat
course: roboboat_2026
fidelity: high
```

### The boat's twin: plant and corrections together

Every boat sim pairs a plant with the corrections fitted beside it (the domain's `sim_defaults`):

- **The plant** is `card: blastoise-twin`. `Tools/Characterization/from_state.py` builds it from the boat's
  applied characterization:
  - per-direction drag from the speed curves, so each pure-axis effort reaches the boat's speed;
  - added mass from t95;
  - a port/starboard and bow/stern thrust imbalance, fitted so that the boat's own decoupling cancels it: with the
    boat's numbers in force the twin runs straight, as the boat did (`--cross surge=0 --cross sway=0`; a residual a
    watch run measured can be given instead).
- **The robot side** gets the same corrections. `vessel_state:` names the boat's state file, and on up crane copies
  its correction keys into the sim's own state file (the stack's `state`: its env when exported, else its
  default; a stack without one pairs nothing):
  - the copied keys are `characterization`, `decoupling`, `decoupling_negative`, `reverse_thrust_ratio`, and the
    boat's controller entries;
  - wiring and the sim's own gains stay;
  - the old file is kept as `.bak-crane-STAMP`.
- **Why both.** The boat's code then runs with the boat's numbers on a plant that drifts the way the boat does, and
  the corrections cancel it as they do on the water. A symmetric plant with the boat's corrections, or the boat's
  plant without them, drifts in a way the boat never does.
- **When the boat is re-characterized.** Copy its state file over
  `Tools/Characterization/states/blastoise-DATE.yaml` and point `sim_defaults.vessel_state` at it. Then rebuild:
  `python3 -I Tools/Characterization/from_state.py --state ... --out Tools/Characterization/profiles/blastoise-twin.json --cross surge=0 --cross sway=0 --check`
  (`--check` prints the twin's speeds against the boat's).
- **Opting out.** `roboboat-ideal` (and `roboboat-still`) run the symmetric ideal plant on the sim's own state
  (`vessel_state: none`).
- **Water.** Sims start in still water (`tiers.T2.current.start`). `--current 0.15,270` is the scene's own current.

### ROS domains

You never set one. The sim's ROS_DOMAIN_ID is astro's sim profile's (101), or `config/sim.yaml` `ros_domain_base`
(101) without astro; instance N counts down from it (101, 100, 99, …), so every instance stays in ROS 2's safe
0..101 on Linux. A domain that another robot profile names (blastoise's 42) is always refused, so a shell on the
boat's robot (`astro crane …` on the operator laptop) cannot put the sim on the boat's network. The ROS side runs
with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` (`ros.discovery` changes it), so a sim on a robot's network stays on
loopback. To connect, use the team's host tooling (e.g. `astro use sim`) or `eval "$(crane sim env)"` (any tool).

### Drive it from rviz (with astro)

```sh
crane sim up                 # the world and the team stack (sensors, localization, perception, drive, Nav2)
astro start                  # a shell in the dev container (a second terminal: astro start again)
astro use sim                # that shell on the sim's domain and clock
astro up                     # shows what crane started; nothing to start by hand
rviz2                        # the boat, its plan and the costmap; 2D Goal Pose sends Nav2 a goal
astro move 0.5               # or any command: forward at 0.5 m/s for 3 s
```

`crane sim status` prints the same next steps. Without astro, `eval "$(crane sim env)"` then `ros2 ...` or
`rviz2 --ros-args -p use_sim_time:=true` reach the sim the same way.

### Running twice, people and scripts

`up` writes `recipe.json` (the recipe, its identity and its owner) into the instance's state dir.

- **The same sim already up, same owner:** it is reused at once (`--fresh` restarts it).
- **A different sim up:** refused, naming `--fresh`, `--instance auto` and `down`.
- **A person's sim and a script's up:** a terminal is a person; an agent, test or pipeline is a script
  (`CRANE_SIM_OWNER` overrides). A script's T1 world goes to the next free instance. A T2 world is refused, because
  the one Unity player runs one T2 world at a time.
- **A script's down:** it never stops a person's sim without `--force`.

### Repeated trials

`crane sim reset` puts the boat back at the course or pool start without restarting anything. It calls the world's
`/crane/reset_to_start` (the T2 player's or the T1 node's), which also re-seats the EKFs. Stop any goal first: the
navigation keeps running. On the bridge stack, the T1 twin publishes truth odometry (there is no EKF there).

### Watching

`crane sim watch` brings a headless T2 player back in a window. Only the player restarts, so the ROS side and the
course stay up and the boat goes back to the start. `crane sim restart player --display headless|window` does the
same either way. A T1 world has no 3-D view: follow `/crane/odom` after `eval "$(crane sim env)"`.

In the window, WASD and Q/E drive the boat, 1-8 and V pick camera views, and F2 toggles **drive assist** (on by
default). With assist on, the keys ask for a body velocity within the card's envelope, so the boat goes where you
point it instead of crabbing or yawing from the twin's real asymmetries:

- **Through the robot's stack**, when the sim's stack declares a `teleop` entry (a team stack may: the topic,
  velocity or effort, and the state that shows which lane drives). The keys go to that topic and the team's own
  controller drives the boat; the player writes no thrust. This needs the stack's drive layer up with its velocity
  controller. If the state doesn't show the driving lane within 0.6 s, or there is no state at all, the keys fall
  back to the player's loop and the log says why. A stop held by the stack is respected.
- **In the player**, otherwise (`--stack bridge` or `none`, or a stack whose drive isn't up). The keys are tracked by
  the player's velocity loop, the same one ROS `cmd_vel` uses, with gains for a person.

Assist off sends full thrust straight to the thrusters, as before. Runs, workers and benchmarks start with assist
off (`--crane-manual-assist on|off` overrides), and commands from ROS never go through it. The player log records
`CRANE_MANUAL_DRIVE manual_assist=on|off` when someone drives by hand.

## up

Start the world and return once it is ready.

```bash
crane sim up                                   # window on a terminal with a display, else headless
crane sim up --headless --seed 3 --current 0   # still water, for characterization
crane sim up --card characterized --env course:roboboat_2026 --profile interactive-high
```

1. The ROS side starts in its container (`ros.container`: `sim_up_ros` for a team stack, `crane_sim_ros` for the bridge) on its image, host
   network and IPC, with the endpoint on port `port_base + ROS_DOMAIN_ID`. up waits up to `ros.endpoint_s`
   (60 s) for it.
2. The player starts through `heavy unity` in its own process group: in a window (`--window`), or under
   `xvfb-run` (`--headless`). up waits up to `ready_s` (300 s, `SIM_UP_READY_S`) for the domain's ready marker.
   So the sim doesn't load the machine, crane adds two things. It caps Unity's job workers at about half the
   cores (2 to 6; Unity's default of one per core spins). A headless player also runs as a batch player
   (`-batchmode`): it renders only the sensor cameras, when they need a frame, instead of drawing the viewer and
   presenting to xvfb every frame. That took a headless player from about 3.5 cores to under 1 on a 24-core
   laptop, with the same camera, LiDAR, detection and clock rates. With no saved render tier it is given the one
   this device starts on (minimal on integrated or software graphics). `crane sim up -- -job-worker-count N` or
   `-- --crane-sim-profile T` overrides these, and `CRANE_SIM_BATCH=0` runs headless as a window again.

What you'll see: `crane sim: ROS side starting (domain 101, endpoint port 10101, …)`, `crane sim: player queued
on heavy unity (headless), waiting up to 300 s for the course`, then the status block (`--json`: the progress
lines on stderr, the status as JSON). A failure is one line naming the cause and the fix, for example
`crane sim: headless needs xvfb-run: install xvfb or use --window`. Run as `sim_up`, the lines say `sim_up:`.

| Option | Meaning |
|---|---|
| `--seed N` | the world seed (default 1) |
| `--env KIND:NAME`, `--course FAMILY` | the world, default `course:roboboat_2026` |
| `--card F`, `--profile-json F` | a plant profile JSON, or a name in `card.dir` |
| `--profile P` | the player's runtime profile, one of `tiers.T2.profiles` (default `interactive-low`) |
| `--current SPEED,TOWARD_DEG`, `--current 0` | the water current in m/s toward deg; 0 is still water |
| `--display window\|headless`, `--window`, `--headless` | default: a window when stdin is a terminal and DISPLAY or WAYLAND_DISPLAY is set |
| `--player PATH` | else `CRANE_PLAYER`, `Builds/CRANE-Worker`, `~/.cache/crane-phase1/player` (the first with `required_flag`) |
| `--robot R`, `--set K=V`, `--domain D`, `-- ARGS` | the robot, a pinned world parameter, the domain (default `config/sim.yaml`), extra player args |
| `--dry-run` | print the resolved player argv and the ROS side's `docker run`; nothing starts |

## status

Show what runs. Run it any time; it never changes anything.

```bash
crane sim status            # --json for one JSON document
```

What you'll see:

```
sim_up status
  mode:      headless
  vessel:    sim   ROS_DOMAIN_ID 101   endpoint 127.0.0.1:10101
  player:    running, pgid 41234 (/home/me/crane_ml/Builds/CRANE-Worker/CRANE.x86_64)
  ros:       container sim_up_ros running (bringup.launch.py layers:=sensors,…)
  stack:     mhseals
  course:    ready (seed 3, truth /home/me/.cache/sim_up/course_truth.json)
  current:   0.15 m/s toward 270 deg (the scene default)
  logs:      ~/.cache/sim_up/player.log  ~/.cache/sim_up/player-stdout.log  ~/.cache/sim_up/ros.log
  next:      astro start, then astro use sim
             …
```

## check

Ask whether the running world is ready to use, right after up or when something looks wrong.

```bash
crane sim check --wait 120      # poll every 2 s, up to 120 s; --json for one JSON document
crane sim check axis RESULTS    # an offline Tools/SimCheck check on recorded results
```

What you'll see: one `ok`/`FAIL` row each for the player, the course (the ready marker), the plant applied, the
ROS container, the ready nodes in `ros2 node list` and player exceptions, then `sim check: ready` (exit 0) or
`sim check: not ready, failed: …` (exit 1).

## logs

Read the last lines of the logs.

```bash
crane sim logs                 # player.log, player-stdout.log and ros.log, 40 lines each
crane sim logs ros -n 100
```

## restart

Restart one part of the running world and keep the rest.

```bash
crane sim restart nav        # new nav2_limits in the sim state take effect; nothing else stops
crane sim restart ros        # the ROS container again with the same docker run; the player stays and reconnects
crane sim restart player     # the player again with the same argv; ROS stays
```

- **nav** runs the domain's `tiers.T2.ros.restart.nav` recipe inside the ROS container: TERM the Nav2 nodes
  (matched by exact `__node:=NAME`), wait up to `stop_s` (20 s), KILL if needed, start
  the recipe's `start` (the stack's navigation launch alone, with the nav arguments as `NAME:=VALUE` words), and
  wait up to `ready_s` (90 s) for `bt_navigator` to be `active`. It never
  starts a second set while the first is alive. Goals in flight are lost.
- **ros** waits up to 60 s for the endpoint and 120 s for the ready nodes. **player** waits up to `ready_s` of the
  course (300 s).
- The state dir keeps the argv of `up` (`player.argv`, `ros.docker`); status shows `restarted:`. Exit 0 ok, 1
  failed, 2 usage or nothing running, 75 timed out waiting. It ends with `next: crane sim check`.

## down

Stop the world: the player's process group (TERM, then KILL after 10 s) and the domain's container, nothing
else. What you'll see: `crane sim: down` (`--json`: one JSON document).

```bash
crane sim down
```

## Where things come from

- **Domain config:** `config/domains/<domain>.yaml` `tiers.T2` names the scene, the runtime profile, the player
  flag bundle, `required_flag`, the course truth flag, the default current, the ready and plant markers, the ROS
  launch, container, image, mounts and ready nodes, and the `next:` lines. `env`, `robot` and `card` map the
  selectors to player flags. `crane/player.py` `resolve()` builds the player argv from them.
- **Stacks:** a stack file's `T2` and `T1` lay over `tiers.T2` and `tiers.T1.sim` (`crane/sim/stacks.py`), and the
  domain's `stacks.NAME` may add keys over it. `config/stacks/bridge.yaml` is crane's (container `crane_sim_ros`, one
  command: the endpoint, or `wait` beside the T1 node). The running world's stack is in the state dir's `stack`.
- **Host tooling** (a team stack's `T2.host`):
  - An exported `ROS_DOMAIN_ID` counts only when `robot_env` names the sim robot (`vessel_env`, the old key, is
    still read). A shell on a real robot exports that robot's domain, so it is ignored. `robot_env` also goes into
    the ROS container set to the stack's `robot`, so the host tooling inside resolves the sim robot.
  - Otherwise the id comes from the robot profile's `network.env` under `profiles` (its env, else the `KEY=` line of
    its file, else its default). With no profile set on the machine it is `config/sim.yaml` `ros_domain_base` (101).
  - A domain that any other robot profile names is refused, instance offsets included.
  - The envs in `ros.state_env` go into the ROS container with a leading `$HOME` mapped to `ros.home`, so its
    nodes read the sim's state.
  - `dock` is the checkout the ROS container mounts; `heavy` the guard when crane's `bin/heavy` is missing; `up`
    the host's own command, named in fixes.

### Plug in a team's stack

A team ships one file, `NAME.yaml`, in its own repo and points crane at its folder: `CRANE_STACKS=DIR` (`:`
separated), or once per machine in `~/.config/crane/crane.yaml`:

```yaml
stacks: [~/ws/src/team_pkg/config/crane]
```

`crane sim up --list stack` then offers `NAME`, and `auto` picks it when its `T2.host.dock` exists. The file holds
`about`, `domains` (the domains it serves) and the `T2`/`T1` sections above: `ros.launch` (the `ros2 launch` ARGS;
`{port}` is the endpoint port; nav arguments are appended), `container`, `image`, `user`, `home`, `workspace`,
`env`, `mounts` (a nav argument's host path under a mount is passed as the container sees it), `dirs`,
`ready_nodes`, `restart.nav` (`{match}`, `{args}`), `state` (the drive state file paired with the card), `teleop`
(the window keys' topic, kind and mux state), `host` and `next_up`/`next_down`. `T1.ros.launch` and
`T1.ros.ready_nodes` may be keyed by odom mode (`sensors`, `truth`). tests/fixtures/stacks/team.yaml is a complete
example.
- **Environment:** `SIM_UP_ROBOT` (`SIM_UP_VESSEL`, its old name), `SIM_UP_RUN` (the state dir, `~/.cache/sim_up`), `SIM_UP_READY_S`,
  `CRANE_PLAYER`, `HEAVY` (default crane's `bin/heavy`; `none` runs bare) and the image env named in
  `ros.image.env`.
