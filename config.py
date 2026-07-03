from dataclasses import dataclass


@dataclass
class AppConfig:
    model_path: str = "models/best.pt"
    # Regex matched (case-insensitive) against the emulator's window title AND
    # owning app name. macOS has no LDPlayer; use a Mac Android emulator:
    #   BlueStacks Air ......... ".*BlueStacks.*"
    #   Android Studio AVD ..... ".*Emulator.*" or ".*qemu.*"
    #   Genymotion ............. ".*Genymotion.*"
    window_title_re: str = ".*BlueStacks.*"
    conf: float = 0.5
    # No CUDA on Apple Silicon; EasyOCR has no MPS backend, so default to CPU.
    gpu: bool = False
    max_retries: int = 4

    # YOLO class labels used across the bot
    ATTACK_BTN_HOME: str = "attack_btn_home"
    FIND_BTN: str = "find_btn"
    ATTACK_BTN: str = "attack_btn"

    # Resource text labels (top bar during search)
    GOLD: str = "gold"
    ELIXIR: str = "elixir"
    D_ELIXIR: str = "d_elixir"

    # Base layout labels
    END_BTN: str = "end_btn"
    S_GOBLIN: str = "s_goblin"
    ELIXIRS: str = "elixirs"
    NXT_BTN: str = "nxt_btn"
    GOLDS: str = "golds"
    D_ELIXIRS: str = "d_elixirs"

    # Post-battle / surrender labels
    SURR_CONF: str = "surr_conf"
    POST_GOLD: str = "post_gold"
    POST_ELIXIR: str = "post_elixir"
    POST_D_ELIXIR: str = "post_d_elixir"
    RETURN_HOME: str = "return_home"

    # ---- Template matching (features the YOLO model can't see) ----
    template_dir: str = "templates"
    match_threshold: float = 0.80  # 0-1; higher = stricter. Lower if matches are missed.

    # ---- Full-auto orchestration ----
    cycle_interval_sec: float = 5.0   # pause between full cycles
    attacks_per_cycle: int = 1        # how many farm attacks per cycle before other modes

    # ---- Base selection ----
    # Modern CoC has no "Next" button on the match screen, so the bot can't skip.
    # When it can't skip (or hits this many skips), it attacks the current base
    # regardless of the loot thresholds, instead of looping forever.
    max_base_skips: int = 8

    # ---- Troop deployment (auto-attack) ----
    # The bot deploys all troops/heroes, then lets the battle END ITSELF (troops
    # finish or the timer runs out). It only force-surrenders as a last resort if
    # the battle is still going after battle_max_wait_sec.
    battle_max_wait_sec: float = 200.0   # max wait for the battle to end on its own
    deploy_settle_sec: float = 2.0       # pause after deploying before watching for the end
    deploy_inset_x: float = 0.14      # deploy ring inset from L/R edges (fraction)
    deploy_inset_y: float = 0.18      # deploy ring inset from top/bottom edges (fraction)
    deploy_points_per_side: int = 7   # taps spread along each edge of the deploy ring
    deploy_taps_per_slot: int = 14    # map taps per army slot (lower = less spammy)
    # New attack mechanic: select a slot, then PRESS-AND-HOLD on the field for
    # this many seconds (dragging slowly so the units spread), then move to the
    # next slot and hold again, until every slot is emptied.
    deploy_hold_sec: float = 10.0     # seconds to hold per army slot
    deploy_drag_step_sec: float = 0.2 # cursor move interval while holding

    # Army bar layout (fractions of the window). The bot selects EACH slot in
    # turn and deploys it, so troops AND heroes all get played.
    army_slots: int = 12
    army_bar_x0: float = 0.135        # center x of the first (leftmost) slot
    army_bar_x1: float = 0.85         # center x of the last slot
    army_bar_y: float = 0.90          # y of the army bar
    activate_hero_abilities: bool = True  # re-tap each slot to fire hero abilities
    hero_deploy_extra: bool = True    # explicit pass to push out single-unit heroes

    # ---- Auto-upgrade ----
    # Optional explicit building tap points as (x_frac, y_frac). If empty, the bot
    # auto-scans a grid over the village and upgrades whatever offers an Upgrade
    # button. Set these to focus on specific buildings, e.g. ((0.30,0.55),(0.62,0.40)).
    upgrade_tap_points: tuple = ()
    upgrade_grid_cols: int = 4        # auto-scan grid columns
    upgrade_grid_rows: int = 3        # auto-scan grid rows
    upgrades_per_cycle: int = 3       # max buildings to upgrade per cycle
    # Grid-scan buildings and upgrade whatever is upgradable+affordable. The
    # floating green "Upgrade" button is matched by the hammer-icon template
    # (upgrade_btn.png); tapping it starts the upgrade directly (no confirm).
    upgrade_focus_townhall: bool = False
    th_tap_x: float = 0.50            # Town Hall location (fraction of window)
    th_tap_y: float = 0.42
    # Detect the Upgrade/Confirm buttons by green colour when no template exists.
    # OFF: CoC's village is all green, so colour guessing taps grass and rushes
    # without really checking. Capture upgrade_btn.png + confirm_btn.png for
    # reliable, deliberate upgrades (the bot then waits and verifies each step).
    upgrade_green_fallback: bool = False

    # Template file names (drop matching <name>.png into templates/).
    # Navigation / recovery
    T_RETURN_HOME: str = "return_home"
    T_CLOSE: str = "close_btn"
    T_BACK: str = "back_btn"
    T_RECONNECT: str = "reconnect_btn"
    T_OK: str = "ok_btn"
    # Resource collection (the floating bubbles above storages/collectors)
    T_COLLECT_GOLD: str = "collect_gold"
    T_COLLECT_ELIXIR: str = "collect_elixir"
    T_COLLECT_DELIXIR: str = "collect_delixir"
    # Upgrade flow
    T_UPGRADE: str = "upgrade_btn"
    T_CONFIRM: str = "confirm_btn"
    T_CANCEL: str = "cancel_btn"
    T_BUILDER_FREE: str = "builder_free"
    # Free gems
    T_OBSTACLE: str = "obstacle"      # tree / bush / gem box
    T_REMOVE: str = "remove_btn"
    T_GEM_MINE: str = "gem_mine"
