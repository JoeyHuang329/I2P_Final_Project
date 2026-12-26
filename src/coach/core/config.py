"""分層 Config：OmegaConf 負責合併、pydantic 負責型別驗證（附錄B §3）。

合併順序（固定，且可用 --print-config 印出結果）：
    config/defaults.yaml
      → config/profiles/<profile>.yaml
      → config/users/<user>.yaml
      → overrides（程式內 dict，給測試用）
      → CLI dotlist（--set perception.tier1.model=lite）

設計重點：
* 每一個 BaseModel 都 extra="forbid"：打錯的 key 立刻爆，不會被靜默忽略。
* defaults.yaml 是唯一真實來源；pydantic 的預設值只是防呆，兩者若不一致以 YAML 為準。
* snapshot() 產生的 JSON 會寫進每段錄檔的 meta.json 與每次評測的結果目錄。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from omegaconf import DictConfig, OmegaConf
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from coach.core.paths import CONFIG_DIR


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ───────────────────────────── run / paths ─────────────────────────────
class RunCfg(Strict):
    profile: str = "laptop_demo"
    lang: Literal["zh_TW", "en"] = "zh_TW"
    seed: int = 42


class PathsCfg(Strict):
    data_dir: str = "data"
    models_dir: str = "models"


# ───────────────────────────── source ─────────────────────────────
class CameraCfg(Strict):
    index: int | Literal["auto"] = "auto"       # auto：0→max_index-1，第一個讀得到畫面者勝
    max_index: int = Field(4, ge=1, le=10)
    prefer_external: bool = False               # true：掃描順序反過來（USB 優先）
    width: int = 1280
    height: int = 720
    fps: int = 30
    api: Literal["auto", "msmf", "dshow", "any"] = "auto"   # auto（Windows）= msmf → dshow
    fourcc: str | None = "MJPG"
    warmup_s: float = Field(3.0, gt=0)


class VideoCfg(Strict):
    path: str | None = None
    realtime: bool = False


class SyntheticCfg(Strict):
    fps: float = 30.0
    seconds: float = 10.0
    motion: Literal["auto", "squat", "pushup", "plank", "burpee", "leg_raise", "jack", "turn", "idle"] = "auto"
    yaw_deg: float = 90.0
    roll_deg: float = 0.0
    noise_px: float = 1.5
    squat_depths: list[float] = [1.0]           # 每一下的深度（0–1），循環；0.45 ≈ 半程（深蹲與伏地挺身共用）
    period_s: float = Field(2.5, gt=0.3)        # 一下深蹲的週期
    stand_s: float = Field(1.5, ge=0)           # 開始前先站多久（讓 FSM 進入 TOP）
    n_persons: int = Field(1, ge=1)             # >1 模擬背景有人（架機檢核器測試用）
    distance_m: float | None = None             # 相機距離；None = 站姿 3.0 m、俯臥 2.2 m
    sag_events: list[list[float]] = []          # 棒式／伏地挺身：[[開始秒, 持續秒, 度數], ...]，+ = 塌腰
    valgus_events: list[list[float]] = []       # v1 深蹲：[[開始秒, 持續秒, 膝距下降比例], ...]
    yaw_schedule: list[list[float]] = []        # v1：[[秒, yaw], ...] 線性內插（兩段式：先正面再轉側面）
    rig: dict[str, Any] = {}                    # v1：額外的 RigParams（support、hand_width_ratio…）；
    #                                             空 = 若有 session.variation 就用該卡的 demo 參數


class ReplayCfg(Strict):
    session: str | None = None                  # 錄檔目錄（data/sessions/...）
    with_video: bool = False                    # 同時解碼 video.mp4（除錯視窗才需要）
    realtime: bool = False                      # 依原始時間戳節流


class RemoteCfg(Strict):
    """手機鏡頭（v4 W1）：只有 `python -m coach.web` 能用，由首頁／卡片頁選擇。"""

    width: int = Field(1280, ge=160, le=4096)   # 請手機開的解析度；實際值以 hello 訊息為準
    height: int = Field(720, ge=160, le=4096)
    fps: float = Field(30.0, gt=0, le=120)
    stall_s: float = Field(2.0, gt=0)           # 這麼久沒收到骨架 → 顯示「鏡頭重試中」
    gap_s: float = Field(0.5, gt=0)             # 時間戳跳這麼多 → 視為追蹤中斷（那一下 LOST_TRACKING）
    queue_size: int = Field(600, ge=30)         # 佇列上限（幀）；滿了丟最舊的
    lite_below_fps: float = Field(15.0, ge=0)   # 手機推論低於此 fps → 改用 lite 模型；0 = 不換


class SourceCfg(Strict):
    kind: Literal["camera", "video", "synthetic", "replay", "remote"] = "camera"
    camera: CameraCfg = Field(default_factory=CameraCfg)
    video: VideoCfg = Field(default_factory=VideoCfg)
    synthetic: SyntheticCfg = Field(default_factory=SyntheticCfg)
    replay: ReplayCfg = Field(default_factory=ReplayCfg)
    remote: RemoteCfg = Field(default_factory=RemoteCfg)


# ───────────────────────────── perception ─────────────────────────────
class Tier1Cfg(Strict):
    backend: str = "mediapipe"
    model: Literal["lite", "full", "heavy"] = "full"
    device: Literal["cpu", "gpu"] = "cpu"
    num_poses: int = Field(2, ge=1, le=4)       # 1：您確認背景無人（W3）；2：偵測背景有人並鎖定主角
    min_detection_conf: float = Field(0.5, ge=0, le=1)
    min_presence_conf: float = Field(0.5, ge=0, le=1)
    min_tracking_conf: float = Field(0.5, ge=0, le=1)
    relock_after_s: float = Field(1.5, ge=0)    # 還沒開始計數時，主角跟丟這麼久就重新鎖定唯一的人；0 = 不重新鎖定


class Tier2Cfg(Strict):
    enabled: bool = False
    backend: str = "rtmw"
    device: Literal["cpu", "cuda"] = "cuda"
    target_hz: float = 10.0
    timeout_ms: int = 120
    max_age_ms: int = 400


class PerceptionCfg(Strict):
    tier1: Tier1Cfg = Field(default_factory=Tier1Cfg)
    tier2: Tier2Cfg = Field(default_factory=Tier2Cfg)


# ───────────────────────────── filtering ─────────────────────────────
class OneEuroCfg(Strict):
    enabled: bool = True
    mincutoff: float = Field(1.0, gt=0)
    beta: float = Field(4.0, ge=0)
    dcutoff: float = Field(1.0, gt=0)


class FilteringCfg(Strict):
    one_euro: OneEuroCfg = Field(default_factory=OneEuroCfg)
    l0_branch: OneEuroCfg = Field(default_factory=lambda: OneEuroCfg(mincutoff=3.0))
    min_visibility: float = Field(0.5, ge=0, le=1)


# ───────────────────────────── geometry ─────────────────────────────
class CalibrationCfg(Strict):
    standing_s: float = Field(3.0, gt=0)
    max_torso_tilt_deg: float = 15.0


class ViewCfg(Strict):
    disagree_deg: float = 20.0


class GeometryCfg(Strict):
    scale_window_s: float = Field(5.0, gt=0)
    calibration: CalibrationCfg = Field(default_factory=CalibrationCfg)
    view: ViewCfg = Field(default_factory=ViewCfg)
    mirror_display: bool = True


# ───────────────────────────── session / setup / recording（W2） ─────────────────────────────
class SessionCfg(Strict):
    """一次錄製＝一組。這些欄位會寫進 meta.json；CLI 旗標 --exercise/--subject/... 對應到這裡。"""

    exercise: Literal["squat", "pushup", "plank", "burpee", "leg_raise", "jack"] | None = None
    view: Literal["frontal", "lateral", "oblique", "oblique_lateral"] = "lateral"
    subject_id: str = "s00"
    condition: str = "normal"        # normal | half | error:<CODE>（裁決 8：只收刻意的誇張版本）
    equipment: list[str] = []
    notes: str = ""
    variation: str | None = None     # v1：變化卡 ID（catalog/*.yaml）；設定後 exercise/view 由卡片決定
    side_only_squat: bool = False  # Older recordings used a frontal stance check.
    slow_eccentric: bool = False     # v1：K4「慢慢下」開關（ecc_s 目標見 engine.prescription）
    # v4 A2：做到目標就結束這一組。都是 None = 自由練習，行為與沒有這個功能時相同
    target_reps: int | None = Field(None, ge=1, le=100)
    target_hold_s: float | None = Field(None, ge=1, le=600)
    trailing_s: float = Field(3.0, ge=0, le=10)      # 按結束前這麼久內的追蹤中斷 = 走去按按鈕，不算嘗試；0 = 關閉
    finish_max_s: float = Field(5.0, gt=0, le=30)    # 達標後最多等語音播這麼久


class SetupCfg(Strict):
    """架機檢核器（T2.6，04 §4.4）。"""

    enabled: bool = True
    hold_s: float = Field(1.0, ge=0)            # 全部通過要持續多久才放行
    margin: float = Field(0.03, ge=0, le=0.2)   # 關鍵點離畫面邊界至少多少（正規化）
    min_vis: float = Field(0.5, ge=0, le=1)
    body_extent: tuple[float, float] = (0.45, 0.85)
    max_roll_deg: float = 8.0
    min_luma: float = 45.0
    max_jitter: float = Field(0.065, gt=0)       # robust short-window landmark displacement / torso length
    view_ranges: dict[str, tuple[float, float]] = {
        "frontal": (0.0, 25.0), "oblique": (30.0, 60.0), "oblique_lateral": (45.0, 65.0),
        "lateral": (65.0, 90.0)}


class RecordingCfg(Strict):
    enabled: bool = True
    save_video: bool = True
    video_fourcc: str = "mp4v"
    queue_size: int = Field(256, ge=8)
    ask_rir: bool = True                        # 結束時在終端機問自評 RIR（補不回來的欄位）
    dir_name: str = "sessions"


# ───────────────────────────── ui / engine ─────────────────────────────
class UiCfg(Strict):
    overlay: bool = True
    show_raw: bool = False
    window_scale: float = Field(1.0, gt=0)
    sparkline_s: float = Field(6.0, gt=0)       # 主訊號小圖的時間窗
    font: str | None = None                     # 中文字型檔；None = 自動找（Windows：微軟正黑體）
    flash_on_cue: bool = False                  # L0 提示觸發時畫面閃白框（T3.6 高速攝影量測用）
    explain_card_s: float = Field(4.0, gt=0)    # C1：解說卡最多顯示多久（來源時間；下一下開始就收掉）
    explain_joint_s: float = Field(2.0, gt=0)   # C1：相關關節標紅多久
    explain_margin: bool = True                 # C1：有效的那一下也顯示餘裕


class AudioCfg(Strict):
    """音訊（T3.5）。反射軌只播預合成的 WAV；認知軌（W7）才即時合成。"""

    enabled: bool = True
    backend: Literal["sounddevice", "null"] = "sounddevice"   # null = 不出聲，只記事件（CI、測試）
    hostapi: str = "auto"                       # auto：Windows 優先 WASAPI；或填 "MME" / "DirectSound"
    device: int | str | None = None             # None = 該 host API 的預設輸出；可填編號或名稱片段
    samplerate: int = 24000
    blocksize: int = Field(256, ge=32)          # 越小延遲越低、越容易爆音（T0.1 audio_latency 決定）
    latency: Literal["low", "high"] | float = "low"
    cache_dir: str = "cache/audio"              # 相對 COACH_DATA_DIR；<cache_dir>/<lang>/<cue_id>.wav
    beep_ms: int = Field(80, ge=0)              # 先響警示音再說話（心理延遲感低）
    beep_hz: float = 880.0
    gain: float = Field(0.8, ge=0, le=1)
    cooldown_s: float = Field(4.0, ge=0)        # 同一 cue 的冷卻時間
    missing_cue: Literal["beep", "silent"] = "beep"   # 快取缺檔時的退路


class DetectorCfg(Strict):
    """偵測器設定（W3 起：PL_SAG；W4 補齊其餘）。三態 enabled：True / False / "auto"（能力可用才開）。"""

    enabled: bool | Literal["auto"] = True
    level: Literal["L0", "L1", "L2", "L3", "report"] = "L1"
    requires: list[str] = []
    exercises: list[str] = []                   # 只在這些動作啟用（空 = 全部）
    cue: str | None = None                      # knowledge/cues 的 cue_id
    confirm_ms: int = 80                        # 超標要持續多久才算（時間窗，不用幀數）
    cooldown_s: float = 4.0
    min_kp_conf: float = Field(0.4, ge=0, le=1) # 關鍵點信心低於此 → 不發（寧可漏也不要亂喊）
    degraded_relax: float = Field(1.25, ge=1)   # 視角合約為 degraded 時，閾值放寬的倍數
    thresholds: dict[str, float] = {}
    phases: list[str] = []                      # v1：只在這些 FSM 相位判定（空 = 該動作的預設）
    signal: str | None = None                   # v1：覆寫偵測器的訊號特徵（例：跪姿用 body_line_knee_deg）


class FsmCfg(Strict):
    """RepFSM 參數（T2.2）。放在 config 而不是 knowledge/：這些是「要調、要掃、要個人化」的數字。"""

    signal: str
    top_enter: float
    descend_enter: float
    bottom_enter: float
    bottom_exit: float
    min_dwell_s: float = Field(0.12, ge=0)
    min_ecc_s: float = Field(0.5, ge=0)
    min_con_s: float = Field(0.3, ge=0)
    max_gap_s: float = Field(0.5, gt=0)         # 一下之中訊號消失超過這麼久 → LOST_TRACKING
    max_rep_s: float = Field(10.0, gt=0)
    # 姿勢閘門（W3）：posture_feature 不在 posture_band 內時，主訊號視為「沒有」（None）。
    # 伏地挺身用 incline_deg：站著時手臂也是直的，沒有閘門的話起身、趴下都可能被算成一下。
    posture_feature: str | None = None
    posture_band: tuple[float, float] | None = None

    @model_validator(mode="after")
    def _ordering(self) -> FsmCfg:
        if not (self.top_enter > self.descend_enter > self.bottom_exit > self.bottom_enter):
            raise ValueError("need top_enter > descend_enter > bottom_exit > bottom_enter "
                             f"(got {self.top_enter}, {self.descend_enter}, "
                             f"{self.bottom_exit}, {self.bottom_enter})")
        return self


class HoldCfg(Strict):
    """HoldFSM 參數（T3.2，棒式）：計的是「有效張力時間」而不是次數。"""

    signal: str = "body_line_deg"
    band: tuple[float, float] = (-10.0, 8.0)   # 合格帶；+ = 塌腰、− = 翹臀
    posture_feature: str | None = "incline_deg"
    posture_band: tuple[float, float] | None = (-35.0, 40.0)   # 不在此範圍 = 不在棒式姿勢（例如站起來）
    min_lift: float | None = None               # 肩膀至少要比手肘高幾個軀幹長（shoulder_lift）；None = 不檢查
    enter_s: float = Field(0.6, ge=0)           # 第一次進入合格帶要持續多久才開始計時
    break_confirm_s: float = Field(0.4, ge=0)   # 超出合格帶持續多久才算中斷（不對稱遲滯：偏嚴格）
    resume_confirm_s: float = Field(0.6, ge=0)  # 回到合格帶持續多久才恢復計時
    max_gap_s: float = Field(0.5, gt=0)         # 訊號消失超過此時間 → 中斷（LOST_TRACKING）

    @model_validator(mode="after")
    def _band(self) -> HoldCfg:
        if not self.band[0] < self.band[1]:
            raise ValueError(f"hold band must be (lo, hi) with lo < hi, got {self.band}")
        return self


class PrescriptionCfg(Strict):
    """v1 處方迴圈（03 §3；D8）。"""

    setup_hold_s: float = Field(1.0, ge=0)      # 靜態旋鈕要連續達標多久
    setup_timeout_s: float = Field(10.0, gt=0)  # 逾時照樣開始計數（不懲罰）
    setup_cue_every_s: float = Field(3.0, gt=0) # 不在範圍內時，每隔多久提醒一次
    setup_grace_s: float = Field(2.0, ge=0)     # 開場指示後多久才開始提醒（先讓使用者照著做）
    mismatch_reps: int = Field(2, ge=1)         # 同一旋鈕連續幾下不符才提醒
    mismatch_cooldown_s: float = Field(8.0, ge=0)
    slow_ecc_s: tuple[float, float] = (2.5, 4.0)  # K4 開啟時的離心秒數目標
    min_kp_conf: float = Field(0.4, ge=0, le=1)   # 關鍵點信心低於此 → 這一幀不量

    @model_validator(mode="after")
    def _range(self) -> PrescriptionCfg:
        if not self.slow_ecc_s[0] < self.slow_ecc_s[1]:
            raise ValueError(f"slow_ecc_s must be (lo, hi) with lo < hi, got {self.slow_ecc_s}")
        return self


class EngineCfg(Strict):
    detectors: dict[str, DetectorCfg] = {}
    fsm: dict[str, FsmCfg] = {}
    hold: dict[str, HoldCfg] = {}
    prescription: PrescriptionCfg = Field(default_factory=PrescriptionCfg)


# ───────────────────────────── root ─────────────────────────────
class WebCfg(Strict):
    """v1 網頁介面（程式碼包 B；02 §6）：uv run python -m coach.web"""

    host: str = "127.0.0.1"                     # 只聽本機（不會跳防火牆提示）
    port: int = Field(8765, ge=1024, le=65535)
    open_browser: bool = True
    mjpeg_fps: float = Field(15.0, gt=0, le=30)
    jpeg_quality: int = Field(70, ge=30, le=95)
    preview: Literal["full", "skeleton"] = "full"   # full：W3 的除錯疊圖；skeleton：只畫骨架
    idle_home_s: float = Field(0.0, ge=0)       # >0：這麼久沒有操作就回首頁（評審模式）
    show_debug: bool = True                     # 結算頁的逐下表格、事件數等
    camera_retry_s: float = Field(2.0, gt=0)    # 鏡頭中斷後多久重試一次
    synthetic_seconds: float = Field(30.0, gt=0)  # 「合成示範」來源的長度
    plan_exclude: list[str] = []                # 還沒驗證的卡：不進自動菜單、標「beta」


class BattleCfg(Strict):
    """魔王戰（v4 BO1）：血量 = hp_base + hp_per_level × 等級。傷害只來自引擎判定有效的動作。"""

    hp_base: int = Field(40, ge=0)
    hp_per_level: int = Field(20, ge=1)


class OvertimeCfg(Strict):
    """BX1：做到目標之後繼續做（docs/v4/E13 §2）。開關是 features.overtime。"""

    idle_s: float = Field(5.0, gt=0, le=30)          # 達標後這麼久沒有開始新的一下就結束
    stuck_s: float = Field(12.0, gt=0, le=60)        # 停在一下的中間這麼久，當作已經不做了
    off_pose_s: float = Field(2.0, gt=0, le=30)      # 棒式：姿勢跑掉這麼久就結束
    bad_reps: int = Field(2, ge=1)                   # 連續無效幾下就結束
    warnings: int = Field(3, ge=1)                   # 塌腰等安全警示累計幾次就結束
    max_factor: float = Field(3.0, ge=1)             # 最多做到目標的幾倍
    max_reps: dict[str, int] = {}                    # 每個動作的安全上限（下；棒式是秒）


class ProgressCfg(Strict):
    """PG1：個人標準值自動調整（docs/v4/E13 §3）。開關是 features.standards。"""

    up_fraction: float = Field(0.5, gt=0, le=1)      # 超過標準時往上調差距的幾成；1.0 = 直接跟上
    min_quality: float = Field(0.8, ge=0, le=1)
    max_factor: float = Field(2.0, ge=1)
    ignore_last: int = Field(2, ge=0)                # 超標階段最後連續的無效，算品質時最多不計幾下
    low_fraction: float = Field(0.7, ge=0, le=1)
    down_fraction: float = Field(0.1, ge=0, le=1)
    cap_reps: int = Field(30, ge=1, le=100)
    cap_hold_s: int = Field(60, ge=1, le=100)
    min_reps: int = Field(3, ge=1)
    min_hold_s: int = Field(5, ge=1)


class XpCfg(Strict):
    """XP1：經驗值（docs/v4/E13 §4）。開關是 features.xp。"""

    over_factor: float = Field(1.5, ge=1)            # 超過標準的部分
    over_limit: float = Field(3.0, ge=1)             # 超過標準這麼多倍之後只算 1.0
    plan_factor: float = Field(1.2, ge=1)            # 整份菜單做完
    daily_full: dict[str, int] = {"reps": 60, "seconds": 180}     # 同一動作家族一天這麼多以內全額
    daily_half: dict[str, int] = {"reps": 120, "seconds": 360}    # 到這裡一半，之後 0
    boss_per_level: int = Field(2, ge=0)
    versus_win: int = Field(10, ge=0)
    versus_daily: int = Field(3, ge=0)               # 對戰獲勝加分一天最多幾場
    level_first: int = Field(50, ge=1)
    level_step: int = Field(25, ge=0)
    per_unit: dict[str, float] = {}                  # 每一下（棒式：每秒）的分數，一張卡一個


class AuthCfg(Strict):
    """AU1：Google 登入（docs/v4/E15 §2）。"""

    google_client_id: str | None = None                     # 結尾是 .apps.googleusercontent.com；不是秘密。空的 = 沒有登入功能
    session_days: float = Field(7, gt=0, le=90)


class CloudCfg(Strict):
    """DP1：在公開網址上執行（docs/v4/E15 §4）。用 `--profile cloud`，不要單獨打開。"""

    enabled: bool = False
    guest_hours: float = Field(24, gt=0)             # 訪客的資料保留多久
    logins_per_minute: int = Field(20, ge=1)         # 同一個網路位址；現場的人可能共用一個
    starts_per_minute: int = Field(30, ge=1)
    guests_per_day: int = Field(100, ge=1)           # 同一個網路位址
    max_profiles: int = Field(2000, ge=1)
    quiet_set_s: float = Field(180, gt=0)            # 這麼久沒有收到骨架就結束那一組，把名額讓出來
    max_set_s: float = Field(1800, gt=0)


class RoomsCfg(Strict):
    """HUB1／RM1：多位玩家與房間（docs/v4/E14）。開關是 features.players／rooms／versus。"""

    max_players: int = Field(4, ge=1, le=8)          # 同時訓練的人數；8 人實測跟不上（E14 §1）
    idle_s: float = Field(600, gt=0)                 # 玩家的引擎閒置這麼久就收掉
    turn_s: float = Field(60, gt=0)                  # 合作打 Boss：一棒
    time_s: float = Field(60, gt=0)                  # 限時賽
    countdown_s: float = Field(3, ge=0)
    grace_s: float = Field(1.5, ge=0)                # 時間到時正在做的那一下
    idle_end_s: float = Field(10, gt=0)              # 耐久賽：沒有新的有效下
    bad_reps: int = Field(3, ge=1)
    wait_setup_s: float = Field(60, gt=0)            # 同時的耐久賽：先開始之後，等沒準備好的人這麼久
    lost_s: float = Field(10, gt=0)                  # 同時的耐久賽：斷線這麼久就結束那個人
    hp_factor: float = Field(0.8, gt=0)
    idle_close_s: float = Field(7200, gt=0)
    wrong_codes: int = Field(10, ge=1)
    block_s: float = Field(60, gt=0)


class FeaturesCfg(Strict):
    """v4 功能開關（docs/v4/E00）。只管「要不要出現」；門檻與參數放各自的區塊。"""

    phone_camera: bool = False
    live_explain: bool = True
    plan_runner: bool = True
    goal_chat: bool = False
    highlights: bool = False
    progress_curve: bool = True
    admin_skip: bool = True
    weekly_report: bool = False
    goal_chat_llm_rephrase: bool = False
    vlm_review: bool = False
    vlm_review_auto: bool = False
    bonus_reps: bool = False
    relay_boss: bool = False
    gesture: bool = False
    senior_mode: bool = False
    # docs/v4/E13–E15：還沒有真人測過，一律預設關；`--profile preview` 全開
    phone_qr: bool = False
    phone_voice: bool = False
    lazy_preview: bool = False
    overtime: bool = False
    standards: bool = False
    xp: bool = False
    players: bool = False
    rooms: bool = False
    versus: bool = False
    google_login: bool = False
    session_summary: bool = False

    @model_validator(mode="after")
    def _dependencies(self) -> FeaturesCfg:
        for child, parent in (("vlm_review_auto", "vlm_review"),
                              ("goal_chat_llm_rephrase", "goal_chat"),
                              ("bonus_reps", "plan_runner"),
                              ("phone_qr", "phone_camera"),
                              ("phone_voice", "phone_camera"),
                              ("overtime", "plan_runner"),
                              ("xp", "standards"),
                              ("rooms", "players"),
                              ("versus", "rooms"),
                              ("google_login", "players"),
                              ("session_summary", "plan_runner")):
            if getattr(self, child) and not getattr(self, parent):
                raise ValueError(f"features.{child} needs features.{parent}")
        return self


class AppCfg(Strict):
    run: RunCfg = Field(default_factory=RunCfg)
    paths: PathsCfg = Field(default_factory=PathsCfg)
    source: SourceCfg = Field(default_factory=SourceCfg)
    perception: PerceptionCfg = Field(default_factory=PerceptionCfg)
    filtering: FilteringCfg = Field(default_factory=FilteringCfg)
    geometry: GeometryCfg = Field(default_factory=GeometryCfg)
    session: SessionCfg = Field(default_factory=SessionCfg)
    setup: SetupCfg = Field(default_factory=SetupCfg)
    recording: RecordingCfg = Field(default_factory=RecordingCfg)
    ui: UiCfg = Field(default_factory=UiCfg)
    audio: AudioCfg = Field(default_factory=AudioCfg)
    engine: EngineCfg = Field(default_factory=EngineCfg)
    web: WebCfg = Field(default_factory=WebCfg)
    overtime: OvertimeCfg = Field(default_factory=OvertimeCfg)
    progress: ProgressCfg = Field(default_factory=ProgressCfg)
    xp: XpCfg = Field(default_factory=XpCfg)
    rooms: RoomsCfg = Field(default_factory=RoomsCfg)
    auth: AuthCfg = Field(default_factory=AuthCfg)
    cloud: CloudCfg = Field(default_factory=CloudCfg)
    battle: BattleCfg = Field(default_factory=BattleCfg)
    features: FeaturesCfg = Field(default_factory=FeaturesCfg)

    @model_validator(mode="after")
    def _where(self) -> AppCfg:
        f = self.features
        if f.phone_voice and not (f.rooms or self.cloud.enabled):      # 語音檔只在房間功能打開時對外開放（E16 §1.1）
            raise ValueError("features.phone_voice needs features.rooms")
        if self.cloud.enabled:
            if not (f.players and f.phone_camera):
                raise ValueError("cloud.enabled needs features.players and features.phone_camera")
            wrong = [n for n in ("rooms", "highlights", "admin_skip") if getattr(f, n)]
            if wrong:                                                  # 這些功能預設操作的人坐在這台電腦前面
                raise ValueError(f"cloud.enabled does not support features.{wrong[0]}")
        return self

    _raw: dict[str, Any] = PrivateAttr(default_factory=dict)
    _layers: list[str] = PrivateAttr(default_factory=list)

    @property
    def raw(self) -> dict[str, Any]:
        return self._raw

    @property
    def layers(self) -> list[str]:
        """實際被合併進來的層（除錯用：「我到底套了哪些檔？」）。"""
        return self._layers


class ConfigError(ValueError):
    pass


def load_config(
    profile: str | None = None,
    user: str | None = None,
    overrides: dict[str, Any] | None = None,
    cli: list[str] | None = None,
    config_dir: Path = CONFIG_DIR,
) -> AppCfg:
    layers = ["defaults.yaml"]
    cfg: DictConfig = OmegaConf.load(config_dir / "defaults.yaml")  # type: ignore[assignment]

    # profile 可能來自參數、CLI（--set run.profile=x）或 defaults
    cli = list(cli or [])
    cli_cfg = OmegaConf.from_dotlist(cli) if cli else OmegaConf.create({})
    profile = profile or OmegaConf.select(cli_cfg, "run.profile") or cfg.run.profile

    p = config_dir / "profiles" / f"{profile}.yaml"
    if not p.exists():
        known = sorted(x.stem for x in (config_dir / "profiles").glob("*.yaml"))
        raise ConfigError(f"unknown profile '{profile}'. Known: {known}")
    cfg = OmegaConf.merge(cfg, OmegaConf.load(p))  # type: ignore[assignment]
    layers.append(f"profiles/{profile}.yaml")

    if user:
        u = config_dir / "users" / f"{user}.yaml"
        if not u.exists():
            raise ConfigError(f"user config not found: {u}")
        cfg = OmegaConf.merge(cfg, OmegaConf.load(u))  # type: ignore[assignment]
        layers.append(f"users/{user}.yaml")

    if overrides:
        cfg = OmegaConf.merge(cfg, OmegaConf.create(overrides))  # type: ignore[assignment]
        layers.append("overrides")

    if cli:
        cfg = OmegaConf.merge(cfg, cli_cfg)  # type: ignore[assignment]
        layers.append("cli")

    raw = OmegaConf.to_container(cfg, resolve=True)
    assert isinstance(raw, dict)
    try:
        app = AppCfg(**raw)  # type: ignore[arg-type]
    except Exception as e:  # pydantic.ValidationError → 帶上「哪幾層」的資訊
        raise ConfigError(f"invalid config (layers={layers}):\n{e}") from e
    app._raw = app.model_dump(mode="json")
    app._layers = layers
    return app


def snapshot(cfg: AppCfg) -> str:
    """寫進 meta.json / 評測結果目錄的完整合併後 config。"""
    return json.dumps(
        {"layers": cfg.layers, "config": cfg.raw}, ensure_ascii=False, sort_keys=True, indent=2
    )
