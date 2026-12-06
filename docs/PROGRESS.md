# 進度紀錄（PROGRESS）

新紀錄加在最上方。每筆格式：

```
## YYYY-MM-DD  T-xx 任務名稱  [x | ~ | !]
- 做了什麼：
- 量測數字：
- 問題與處理：
- 下一輪注意事項：
```

---

## 待人工處理
- [ ] T-13：看 `assets_meta/region_map.png`，確認區域上色與名稱正確，然後把 `assets_meta/region_map.json` 的 `human_verified` 改成 true
- [x] T-02：把 `封存.zip` 解壓到 `assets/`（2026-12-05 確認 `assets/body/`、`assets/garments/` 已在）
- [ ] 設定 `.claude/settings.json` 權限，讓無人值守 loop 不會每輪停下等確認（見 README 步驟 4）
- [ ] 安裝 Claude Code CLI（`claude` 目前不在 PATH，`loop.sh` 需要它）
- [ ] T-50：看 `reports/golden_candidates/rest.png`、`elbows_flex_120.png`（由 `uv run pytest -m gpu tests/test_render.py` 產生）。沒問題就複製到 `tests/golden/`。另外請確認兩件事：`top_tee_white_01` 渲染出來是長袖；右腰有一道小裂縫（T-31 的渲染圖也看得到）。
- [ ] T-36：用 `uv run python tools/record_fixture.py --name front_slow`（以及 `turn_side`、`fast_raise`）錄 3 段真人影片，各 20–30 秒，並在 `fixtures/real/README.md` 記錄拍攝條件。第一次執行時終端機會詢問相機權限。

## 待人工決定
（loop 遇到驗收條件疑義或需要決策時寫在這裡）
- **T-83.b render + composite 預算**：CPU 合成已從 152 ms 降到 p95 10.6 ms，加上 render 6.1 ms 合計 16 ms，預算 10 ms。整體延遲估計 p95 67 ms（預算 100 ms）。**需要決定**：(a) 接受成容忍值（例如 ≤ 18 ms），或 (b) 開新任務把合成移進 GPU 渲染器。
- **T-14.b 胸圍定義**：`measure_definitions` 寫「frontal silhouette width of the torso at spine_03 − 7 cm」。照字面實作（該高度包含 x=0 的切面輪廓寬度）量到 0.409 m，基準值是 0.291 m，差 117 mm。試過 5 種定義（中心輪廓、區域 0/1 的三角形 all/any、主要關節為 spine 的頂點、軀幹權重門檻 0.5–0.99 搭配高度 1.10–1.32 m），17 個狀態中最好的最大誤差是 8.7 mm（門檻 3 mm）。另一個線索：`raw` 中 BS_arm_girth 對胸圍沒有影響，但切面寬度會變 5 mm，所以原始工具一定有排除手臂，方法不明。**需要**：原始檢測腳本（`blender_lib/tryon_assets`）裡胸圍的實際算法，或同意改用其他定義並重算 `raw`。
- ~~T-14.c 穿模驗收對純 LBS 不成立~~（已解決：碰撞推出後通過）**原記錄**：BS_thigh_girth=+1 時，黑色寬褲在所有動作都是 0.91%（跟 ASSETS.md 的檢測一致），三條褲子在 leg_l_forward_45 約 1.0–1.2%；中性體型是 0%，所以門檻是 0.5%。這是素材的大腿 morph 不夠寬，不是實作問題。我把它放到 T-21（碰撞推出）之後再驗；如果碰撞後仍不過，需要美術修大腿 morph（已加入素材待修清單 A11）。

- **T-22.b 手肘彎 120° 的疊穿**：`elbows_flex_120` 下，帽 T 穿在外套內穿出 2.857%（光線比例；排除 A5 的 neck 光線後），白 T 穿在外套內穿出 1.321%，門檻是 0.5%。其他 7 個動作、14 個組合全部 < 0.5%。原因：手肘內側 LBS 讓身體和袖子體積塌陷，碰撞推出把外套袖子頂點推了最多 52 mm（白 T 26 mm），袖子三角形被拉長後切進內層。這跟 D-11 膝蓋摺疊面是同一類問題，逐點推出解決不了，要靠布料模擬、修正 blendshape，或美術調手肘權重（A2）。**需要決定**：(a) 接受成已知限制並定容忍值（例如極端動作 ≤ 3%），或 (b) 保持 [!]，等 M5 布料模擬或素材修正後再驗。測試目前用 strict xfail 加回歸鎖定；數字變好時測試會失敗，提醒更新。

- **T-42.b 體型求解的兩個缺口**：
  - (1) 胸圍量測定義未定（同 T-14.b）。沒有胸圍時，`BS_chest` 無法觀測，`BS_waist` 會吸收 0.22 × BS_chest，最差誤差 0.17。
  - (2) `BS_thigh_girth` 只影響剪影臀寬（每單位 4.3 mm），網格量測和線性模型差約 1 mm，換算誤差 0.217，門檻 0.15。
  - 建議：新增「大腿中段剪影寬度」量測（runtime 可以從分割遮罩量），用 `tools/` 從 ±1 形狀量出 base/delta 存到 `assets_meta/`。**需要決定**：(a) 同意新增這個量測，或 (b) 放寬 BS_thigh_girth 的門檻。

## 素材待修清單（交給美術）
- A1 外套立領綁在 head，改綁 neck_01 / spine_03
- A2 上衣手肘、A3 褲子膝蓋：加密網格、調權重
- A4 球鞋鞋口外推
- A5 外套領口加大（疊帽 T 時）
- A6 鞋子焊接頂點、左右共用材質
- A7 底色貼圖改 JPEG/WebP
- 補上 `_REGION` 編號對照表；確認 garments 的授權與貼圖來源
- A11 褲子（尤其黑色寬褲）的 `BS_thigh_girth` morph 不夠寬：+1 時大腿穿模 0.9–1.2%
- A12 帽 T 的 `_SIM_WEIGHT` 最大 1.0（文件寫 0–0.6），請確認是否故意（runtime 已 clamp 到 0.6，D-17）
- A13 白 T 下擺的蒙皮權重有 84% 綁在大腿（抬腿、深蹲時下擺被拉長）
- A14 白色球鞋鞋面與鞋底之間有縫隙（縮圖可見）
- A15 白 T 渲染出來是長袖；右腰有一道小裂縫（待 T-50 目視確認）

---

## 2026-12-06  Unity 前端：體型貼合與露邊處理（D-26）  [x]
- 做了什麼：
  - Python：`core/bodyfit.py`（長度、寬度、MediaPipe 偏差修正、`fit_rig`、`fitted_model`、`BodyFitEstimator`）。封包加 `fit` / `girth`。ring 加 label 平面（person、clothes）。`Segmenter.submit` 可多讀類別，`vision_step` 可回傳機率。
  - Unity：`BodyFit`（長度用子關節位置，寬度用 bindpose）、`AvatarDriver.anchorHips`、`FrameRingReader` 讀 label、`CameraBackground` 累積背景 plate 和畫露邊補丁（`PlateUpdate`、`LeakFill` shader）、K 鍵、HUD 顯示 leak fill 狀態。
- 量測數字：
  - Python `make check` 通過；Unity EditMode 33/33（新增 BodyFitTests 3 項、LeakFillTests 1 項、FrameRingTests 的 label 平面 1 項）。
  - bench 影片（就是 CC0 身體）修正後的長度比例全部 1.00；寬度：胸 0.41、腰 0.33、臀 0.38、上臂 0.13、前臂 0.11、大腿 0.18、小腿 0.08 m（含真人衣服）。
  - 合成測試：比例不同的人，擬合後 placement 的重投影誤差從 7.0 px 降到 4.0 px。
  - Play（m04 西裝、同一幀比較）：關閉貼合時兩臂露出白袖子、兩腿旁露出牛仔褲；開啟後大部分被蓋住（m01 的 L：軀幹 1.12、前臂 0.83；G：胸 1.13、上臂 1.20、前臂 1.28）。
  - 把 plate 填成洋紅色檢查補丁的判斷：舉手那側軀幹露出的白衣服和大腿內側的牛仔褲會被補。
- 問題與處理：
  - 你的終端機串流和我的 bench 串流同時寫同一個 port 和 ring，畫面變條紋。已請你停掉，之後只用一個串流。
  - MediaPipe 的關節點和骨架關節有系統偏差（肩 0.88、前臂 1.12），用 CC0 渲染量出修正係數。
  - 擬合後的骨架用 `LandmarkModel` 算手指偏移會錯（偏移是用固定世界座標算的），改成沿用原骨架的局部偏移。
  - 軀幹只縮放脊椎鏈時只達到 1.037（目標 1.05），改成依實測的脊椎鏈占比換算。
  - `Graphics.Blit` 在 URP 下 view-projection 沒設定，PlateUpdate 改成直接輸出 clip 座標。
- 追加（同日）：
  - 手臂加寬上限 `armGirthMax` 1.1（W 鍵切換），EditMode 34/34。
  - CLO 免費 T 恤測試：`tools/clo_garment.py` 把 CLO 匯出的靜態網格（137 萬面）轉成衣櫃套裝 `m09_clo_tee_wool`（2.4 萬面、綁定姿勢與 m07 誤差 1.4e-5）。原始檔不進 git；授權未確認，只供內部測試。限制：CLO 人體手臂比 A-pose 低 14°，腋下有拉伸；整體偏貼身。測試後依使用者要求已從 Unity 移除（套裝、貼圖、材質、預覽、index 條目），轉換工具保留。
  - 比對 ZERO10 影片：差距主要在展示衣服的選擇、拍攝環境、合成（陰影、調色），追蹤本身的誤差在 1–1.5% 畫面寬。
- 下一輪注意事項：
  - `[HUMAN]` 用真相機確認：先讓鏡頭看空場景幾秒（累積 plate）再走進去；站好約 5 秒讓長度、寬度收斂；看肩、腰、上臂的真衣服是否被蓋住或補掉；K 鍵前後比較。
  - bench 影片裡的人從不離開，兩腿之間學不到 plate；人離得遠時分割解析度不夠，細的部位不會補。
  - m01 的前臂比例被限制在下限附近（0.83），MakeHuman 的前臂比 CC0 長，之後可以檢查 Mixamo Hand 骨的位置。

## 2026-12-06  Unity 前端：新版衣櫃、2D landmark 疊圖、手影修正、新 UI（D-25）  [x]
- 做了什麼：
  - Python：封包加可選欄位 `lm2d`（33 × [x, y, visibility]），重新產生 Unity fixture。
  - Unity：新素材（15 套服裝 + 2 個配件檔）匯入成 Humanoid，材質與貼圖已設定。舊的 CC0 衣服、縮圖、`avatar.fbx`、`OutfitMenu`、`Wardrobe`、`OutfitBinder` 都移除。
  - 新增：`Dressing`（分槽）、`DressingRoom`（單一骨架換裝、遮擋體、配件）、`MirrorUI`（新 UI、P 鍵 2D landmark 疊圖、左下角按鍵說明）、`DepthOnly` 的 `_Inset`。
  - `AvatarDriver` 加 `matchHeight`（依身高等比例縮放）。
- 量測數字：
  - Unity EditMode 28/28 通過。新增 `DressingTests` 10 項：分槽、m05 上下分開換、遮擋體不含手、性別與配件、衣服跟著骨架、停用的 host 在 Build 時就做 rest 對齊和身高縮放。
  - Play + bench 影片：
    - m05：上下分開，短褲下露出影片裡的人。
    - m07：紮進褲子的 T 恤，層次正確。
    - f07：緊身衣。
  - 遮擋體三角形數：m05 15482、m07 9148、f07 12192。
  - 身高縮放比例：f01 1.080、m01 0.991。
  - 2D 疊圖與 host 骨架投影對齊。Console 沒有錯誤或警告。
- 問題與處理：
  - **黑色手影**：身體遮擋體的手在衣服上切出手形的洞。遮擋體已拿掉手部三角形；真的手由前景遮罩處理。
  - 女性 host 切換後手臂不跟：rest 對齊延後到第一次啟用才做，改成在 Build 時做。
  - 女性角色比 CC0 骨架矮：帽子和眼鏡落在下巴、手套在前臂。改成依身高縮放。
- 已知問題（素材）：
  - f05 毛衣下襬有褲頭透出的小黑點。
  - 名稱含 suit 的是一整件 mesh，不能拆上下。
  - 配件只貼合預設體型。
  - f03（長裙）、f05 需要之後的布料模擬。
  - 只縮放身高；肩寬差異沒處理，所以 bench 影片裡的男性穿女裝時，兩側會露出原本的衣服。
- 下一輪注意事項：
  - `[HUMAN]` 用真相機確認：手在身體前方時不再有黑色手影；P 鍵疊圖；停留選單；f07 的穿模程度。
  - 新 FBX 共約 210 MB。這台機器沒有安裝 git-lfs，commit 前要決定是否改用 LFS。

## 2026-12-06  Unity 前端：手勢選單、站位引導、HUD（T-62，D-24）  [x]
- 做了什麼：
  - Python：封包加 `hands`、`facing`、`hint`（在 `PoseSolver` 裡用未平滑的 landmark 算）。`tools/export_unity_fixture.py` 多產生 `gesture_fixture.json`，並有過期檢查。
  - Unity：`DwellSelector`、`Wardrobe`（兩者都是 Python 移植）、`OutfitMenu`（縮圖、進度條、手部游標、提示、HUD、按鍵、角色 / 衣櫃模式）。
  - 另外 5 件 CC0 衣服和 8 張縮圖複製進 Unity；遮擋開關改成 X 鍵。
- 量測數字：
  - Unity EditMode 26/26 通過。停留確認和 Python 逐幀一致：觸發順序 top_a、bottom_a、top_b，劃過和轉身都不觸發。
  - Play + bench 影片：`facing` 為 true、2 隻手、提示「Come a little closer」（影片裡的人在畫面中偏小）。
  - 用程式選帽 T、米色長褲、靴子：切到衣櫃模式，三件都穿在 CC0 身體上，選單標出目前穿的衣服。
- 問題與處理：
  - 選單需要能換的衣服，但 MakeHuman 只有一套，所以衣櫃用 CC0 的 8 件，MakeHuman 當成另一種模式。
  - O 鍵原本是遮擋開關，依 SPEC 改給外套。
- 下一輪注意事項：
  - `[HUMAN]` 用真相機實際用手操作選單（PLAN T-62 的人工驗收）。
  - CC0 衣服在 Unity 沒有布料和疊穿推出。

## 2026-12-06  Unity 前端：環境光（D-23）  [x]
- 做了什麼：
  - `core/lighting.py`（從 tryon 移過來）。
  - `arm-unity stream` 在每個封包放 `light`（`--no-light` 可關）。
  - 封包欄位為可選，舊封包照樣能解碼。
  - Unity：`PosePacket.light`、`PoseApplier.LastLight`、`CameraLight`（平行光 + Flat 環境光，L 鍵）。
  - 兩邊的 fixture 都重新產生過（封包多了 `light: []`）。
- 量測數字：
  - Python 封包 / 串流測試全部通過；e2e 測試確認 MediaPipe 實際跑出來的 `light` 最亮通道為 1、強度在 0.4–1.8 之間。
  - Unity EditMode 21/21 通過。
  - Play + bench 影片：估計值 `[0.778, 0.918, 1.000, 1.80]`（影片背景偏冷、很亮），平行光和環境光都跟著改變。
- 問題與處理：第一次試 `baseAmbient` 0.4 時衣服過曝，改成 0.25（約等於原本 skybox 環境光）。
- 下一輪注意事項：
  - 真實房間的觀感要 `[HUMAN]` 用真相機看。
  - 估計用整張畫面（同 Python），穿白衣會偏亮。

## 2026-12-06  Unity 前端：PBD 布料（D-22）  [x]
- 做了什麼：
  - `ClothSolver`：Python `ClothSim` 的 Burst 移植。
  - `GarmentCloth`：BakeMesh 取蒙皮目標 → 解算 → 寫進 MeshRenderer；焊接 UV 接縫；從開口推權重；碰撞可選。
  - 掛到 MakeHuman 衣服（`avatar.male_casualsuit06`）上，鞋子不模擬。
  - Python `tools/export_unity_fixture.py` 多產生 `cloth_fixture.json`：8×8 布片、24 幀、含一次 0.3 m 跳動。`tests/test_bridge.py` 檢查它有沒有過期。
- 量測數字：
  - Unity EditMode 19/19 通過。
  - C# 和 Python `ClothSim` 逐幀最大差 0.0005 mm，edge 順序與著色完全相同，重設次數相同（2 次）。
  - MakeHuman 衣服：3935 頂點焊接成 3708 個粒子，856 個自由，10 色。
  - 100 幀內插姿勢：被固定的粒子誤差 0 mm；自由粒子最大偏離 48.6 mm；額外拉伸 p95 4.32%（D-17 門檻 10%）；只有第一幀重設。
  - Play + bench 串流：`LastStepMs` 1.36 ms，最大偏離 19.4 mm。
- 問題與處理：
  - MakeHuman 的人體在衣服底下的頂點被刪掉了（8712 頂點），衣服離身體的距離沒有意義（p90 348 mm），所以權重改從開口推，這件衣服也不開碰撞。
  - 開口共 7 個：領口固定；兩個袖口、上衣下擺、褲管兩個、腰部一圈都自由。腰部那圈藏在上衣裡面，沒有碰撞，極端動作時可能從上衣穿出來，要在 Play 時留意。
- 下一輪注意事項：
  - CC0 衣服的 `_SIM_WEIGHT` 還沒有傳到 Unity（glTFast 不匯入自訂屬性），要用時可從 Python 匯出成旁檔。
  - 布料用的是 SMR 局部空間，所以人在畫面裡整體移動不會帶動布料慣性（同 Python 的模型空間）。

## 2026-12-06  Unity 前端：MakeHuman 測試角色 + 逐骨 retarget（D-21）  [x]
- 做了什麼：
  - `armirror-avatar/out/avatar.fbx` 複製到 Unity `Assets/Characters/Avatar/`（原目錄未改）。匯入設定：Humanoid（55 根骨頭對應，沒有紅骨，不需要 Enforce T-Pose）、Scale 1、身高約 1.75 m（Hips 0.923 m）。貼圖抽到 `Textures/`（normal map 已設定類型），材質改成 URP Lit。
  - 新增 `AvatarDriver`：用隱藏的 CC0 骨架逐骨轉移（D-21）。角色身體和眼睛只寫深度，畫面上只看得到衣服和鞋。
  - CC0 的 Outfit 停用，`OutfitBinder` 移到 Outfit 物件上，跟著一起停用。
  - M2 重做：`ArmWaveTest` 掛在角色上，骨頭是 `mixamorig:LeftArm`；Python 送姿勢時自動暫停。
- 量測數字：
  - EditMode 13/13 通過。
  - 骨段方向誤差：rest 0.0°；6 個姿勢中手臂、腿、頸都是 0.0°，pelvis→neck 最大 4.3°，與 root yaw 無關。
  - 用 bench 影片串流時 LivePose 為 true，左右上臂方向誤差 0.00°。
  - Play 時不跑 Python，左上臂仰角在 −24° 到 +5.5° 之間擺動。
- 素材分析（avatar.fbx）：64 關節、4 個 mesh（body 8712 頂點、眼睛 low-poly、male_casualsuit06 3708、shoes06 1594），沒有 morph、沒有動畫。左臂在 glTF 慣例的 +x（正確）。
- 已知限制：
  - T 恤和牛仔褲是同一個 mesh（male_casualsuit06），不能分開換。
  - NPC 等級的品質，上衣有 MakeHuman logo。
  - 只是測試素材，會被替換。
  - 衣服沒有 `_SIM_WEIGHT` 屬性，PBD 布料要另外決定哪些頂點要模擬。
  - HumanPoseHandler（muscle space）方案誤差 60–155°，已放棄（D-21）。
- 下一輪注意事項：
  - PBD 布料移植到 Unity（D-16 的著色 Gauss-Seidel）。
  - 要在 Play 時試 Mixamo 動畫，得先把 `AvatarDriver.drive` 關掉。

## 2026-12-06  Unity 前端 M5：分割遮罩 + 遮擋合成（D-19、D-20）  [x]
- 做了什麼：Python 串流時跑分割（與姿態重疊），`core/segment.occluder_alpha` 羽化後寫進 ring 的 alpha（`--no-mask` 可關）。Unity：預設穿搭（白 T、牛仔褲、白球鞋）複製進專案，`OutfitBinder` 把衣服綁到人體骨架、人體改成只寫深度的遮擋體；`CameraBackground` 加前景層（`ArmMirror/CameraForeground`，遮罩當 alpha，O 鍵切換）。關掉 SSAO、開 Run In Background、平行光改從相機側照（D-20）。
- 量測數字：Unity EditMode 10 個測試全過（新增 3 件衣服各一個：綁到人體骨架後的變形與用自己骨架完全一致，誤差 < 0.1 mm）。bench 影片串流：畫面配對 238/238、遮罩旗標每幀都有；Editor 約 430 fps。
- 問題與處理：第一次跑出現大片水平條紋與頭消失，只在衣服顯示時發生；關掉 SSAO、改 Run In Background 後重跑沒有再出現（無法 100% 確定是哪一個造成的，請人工在前景看一次）。
- 素材備註：`top_tee_white_01/garment.json` 的 `params.sleeve` 是 `"long"`，所以 A15「白 T 渲染出來是長袖」是素材本來的設定，不是載入錯誤。
- 下一輪注意事項：還沒有布料模擬（Magica Cloth 2 或沿用 PBD）、碰撞推出、接觸陰影、環境光估計、換衣 UI。衣服穿模時會露出相機畫面（人體是透明的）。

## 2026-12-06  Unity 前端 M4：相機畫面背景 + 鏡像（D-19）  [x]
- 做了什麼：Python `core/frame_mmap.py`（檔案型 mmap ring，RGBA，alpha 留給 M5 遮罩）接進 `arm-unity stream`（先寫畫面再送姿勢，同一個 seq）；Unity `FrameRingReader`（`MemoryMappedFile.CreateFromFile`）、`CameraBackground`（依姿勢 seq 選幀、內參算四邊形）、`MirrorDisplay`（RenderTexture + RawImage uvRect 翻轉，M 鍵切換）、`ArmMirror/CameraBackground` shader；fixture 工具多產生 `ring_fixture.bytes`。
- 量測數字：bench 影片 450 幀：Unity 收到 450 個姿勢封包、畫面配對 446 幀、配不上 0 幀（其餘是 ring 開啟前）。Unity EditMode 7 個測試全過（C# 讀 Python 寫的 ring 逐位元組一致；背景四角投影誤差 < 0.05 px）。
- 問題與處理：背景一開始被天空盒蓋掉（URP 在不透明物件之後畫天空盒，背景沒寫深度），改成背景寫深度、相機清成黑色。
- 下一輪注意事項：M5 把遮擋遮罩寫進 alpha（`FrameMmapWriter.write(mask=...)`），Unity 端遮擋 shader 讀 `CameraBackground.Texture` 的 alpha。

## 2026-12-06  Unity 前端 M1–M3（D-19）  [x]
- 做了什麼：
  - Unity 專案 `/Users/mark/Unity/Postrue tracking`（獨立 repo）：清掉 Get Started 範本；M1 glTFast 6.21.0 匯入人體 glb；M2 `ArmWaveTest`；M3 `PoseReceiver` + `PoseApplier` + EditMode 往返測試。
  - Python：`core/bridge.py`（封包 v1、`PoseSender`、Unity 轉換參考實作）、`arm/unity/`（`arm-unity stream`）、`config.bridge`、`tools/export_unity_fixture.py`；`LandmarkSmoother` 從 `tryon/app.py` 移到 `core/filters.py`（串流端不需 import 整個 tryon App）。
- 量測數字：Unity 往返測試 6 個姿勢 × 22 關節最大誤差 0.0005 mm；glTFast 匯入的靜止姿勢與 `Conv(rest)` 一致（< 0.01°、< 1e-5 m）。bench 影片 150 幀串流：30 fps、送出 150、丟 0、Unity 收到 150、解析錯誤 0。
- 問題與處理：`fixtures/real/` 還沒有真人影片（T-36 [HUMAN]），M3 驗收用 `make bench` 產生的 `reports/bench_input_1080x1920_600.mp4`（渲染的 rest / raise_r / raise_l 循環）。這支影片是垂直 FOV 40° 渲染再補邊，要加 `--set camera.hfov_deg=30.6`；MediaPipe 估的距離 3.9 m（實際 3.6 m）。Unity 視窗不在前景時 Editor 不推進 Play 模式，只能由人看動畫。
- 下一輪注意事項：M4 相機畫面走檔案型 mmap `/tmp/armirror.ring`，`seq` 跟姿勢封包相同。

## 2026-12-05  LOOP 總結（所有非 [HUMAN] 任務都是 [x] / [~] / [!]）

### 完成項
- M0–M1：專案、素材驗證、模型下載、授權檢查；glTF 解析、骨架、區域表、體型參數、快取與焊接。
- M2 碰撞：綁定預處理、碰撞推出（numpy 對照 + Taichi 空間雜湊）、疊穿檢查。
- M3 追蹤：相機與影片來源、MediaPipe 姿態（含主體鎖定）、分割與手部遮罩、One Euro 濾波、landmark 座標驗證。
- M4 Retarget 與體型：retarget、solvePnP 擺放、體型求解（部分）。
- M5 渲染合成：pygfx 離屏渲染、合成器、環境光估計、golden 候選。
- M6 App：headless 管線、多程序 ring buffer + watchdog、互動鏡子（鍵盤、手勢選單、站位引導、HUD）、縮圖。
- M7 布料：PBD 布料（著色 Gauss-Seidel、快取最近面碰撞）、接入 Taichi dresser。
- M8 效能與穩定：benchmark、Taichi 蒙皮與暖機、長時間運轉（重連、例外恢復、記憶體監控）、ROI 合成、分割效能。
- M9：拍照接口（預設關閉、同意畫面）。
- 最新 benchmark（M4 Pro，1080×1920）：vision p95 21.6 ms（預算 33 ✅）、render + composite p95 16.0 ms（預算 10 ❌）、main p95 15 ms（預算 5，見 D-17）、延遲估計 p95 67 ms（預算 100 ✅）。30 分鐘 soak 記憶體成長 1.2%，29.4 fps。
- `make check`：370 passed、2 xfailed（T-22.b 的回歸鎖定）。

### 待人工確認（[HUMAN]）
- T-13 區域上色圖；T-36 錄 3 段真人影片；T-50 golden 圖目視確認（之後 T-15.b 可以補測）。
- T-62 實際操作（`uv run arm-tryon --hud`）；T-82 實機 2 小時（`uv run python tools/soak.py --source webcam --minutes 120`，中途拔插相機一次）。

### BLOCKED / 待人工決定
- T-14.b 胸圍量測定義（需要原始檢測腳本的算法，或同意改定義）。
- T-22.b 手肘彎 120° 時外套內層穿出（接受容忍值，或等布料／素材修正）。
- T-42.b 體型求解的兩個缺口（胸圍定義、新增大腿剪影寬度量測）。
- T-83.b render + composite p95 16 ms > 10 ms（接受容忍值，或開 GPU 合成任務）。
- T-15.b 等 T-50 golden。
- T-34 rtmlib 後端擱置（D-17）。

### 素材待修清單
見上方「素材待修清單」A1–A15。

---

## 2026-12-05  T-90 PhotoClient 介面  [x]
- 做了什麼：
  - `tryon/photo.py`：`PhotoClient.try_on(person, garments)` 用 multipart POST（`person` + 多個 `garment` PNG）送到 `photo.endpoint`，回傳圖片。只用標準庫 urllib，不加依賴。
  - 送出前依序檢查 `photo.enabled`、`Consent.granted`、端點是 http(s)，任何一項不成立都在編碼影像、開連線之前丟例外（`PhotoDisabledError` / `ConsentRequiredError` / `ValueError`）。
  - 結果只留在記憶體；設了 `photo.save_dir` 才存檔，超過 `retention_h` 的檔案自動刪除（`purge_expired`）。
  - `draw_consent()` 告知同意畫面。`MirrorApp`：`photo.enabled` 時 P 拍照，同一位訪客第一次會出現同意畫面（Y 同意 / N 取消），推論在背景執行緒跑，結果顯示 8 s；畫面中沒人超過 5 s 就撤回同意。未開啟時 P/Y/N 不做任何事。
  - `PhotoConfig` 新增 `timeout_s`、`save_dir`、`retention_h`；`enabled` 預設維持 false。
- 測試：
  - `tests/test_photo.py`（8 個）：預設關閉；關閉時（即使已同意）攔截 socket 確認沒有任何連線嘗試；開啟但未同意也不送；非 http(s) 端點拒絕；本機假端點（`http.server`）收到 person + 2 張 garment 而且內容一致、回傳圖片；撤回同意後再擋；存檔與保存期限；同意畫面有畫出來。
  - `tests/test_window.py`（2 個）：關閉時按鍵無作用；同意 → 取消 → 同意 → 結果顯示 → 同一訪客不再問 → 結果過期。
- 量測數字：無。
- 問題與處理：無。
- 下一輪注意事項：實際端點（自架 FASHN VTON v1.5）的請求格式要等部署後對齊，`multipart()` 的欄位名稱目前是 `person` / `garment`。

---

## 2026-12-05  T-84 分割效能  [x]
- 做了什麼：
  - `Segmenter`：模型照樣吃完整相機畫面，只讀遮擋需要的三個通道（頭髮、臉部皮膚、身體皮膚，零複製 view），用 INTER_LINEAR 縮到短邊 256 後做 EMA（`cv2.accumulateWeighted`）。手部圓形、相加、clip 都在 256 做，最後只把遮罩放大一次。`work_size=None` 保留原本的全解析度行為當對照；`probabilities()` 仍回傳全解析度 6 通道（測試與工具用）。
  - 分割推論與姿態並行：`Segmenter.submit()` 在工作執行緒跑推論（MediaPipe 推論期間釋放 GIL），`core/vision.py` 的 `vision_step()` 先送分割、再跑姿態、最後組合遮罩。視覺程序和同步管線（`TryOnPipeline.step`）共用這個函式。
  - 記錄新的 `vision` 階段（兩者合起來的 wall time），也寫進 ring 的 meta（原本的 spare 欄位）。bench 的 vision 預算組有 `vision` 階段時用它，舊紀錄仍然相加。
- 測試：`test_segment.py` 新增：
  - 四張渲染圖（含手部，用真的姿態模型）兩幀含 EMA，跟全解析度版本的遮擋 IoU ≥ 0.95。
  - 低解析度時手部圓形涵蓋同樣的相機像素。
  - `vision_step` 確實並行（wall time < 0.8 × 兩者相加），而且遮罩跟依序執行的結果完全相同。
  - `test_bench.py`：vision 組改用 wall time；`test_shm.py`：meta 帶 `vision`。
- 量測數字（M4 Pro，1080×1920，`make bench`）：
  - segment p50 20 → 10 ms，p95 39 → 21 ms（模型每 2 幀跑一次；推論本身約 19 ms，推論之後的處理從約 16 ms 降到約 1.5 ms）。
  - vision（wall）p50 18.8 ms，p95 21.6 ms（預算 33，原本相加是 p95 34.5）。
  - 渲染圖遮擋 IoU 0.98–0.99。
- 問題與處理：
  - 先把畫面縮小再送進模型，會讓結果變動太大（256 px 時頭髮/臉 IoU 約 0.92；512 px 有兩張低於 0.95），因為模型內部縮成 256×256 的取樣方式不同。改成不動模型輸入。
  - INTER_AREA 在非整數倍縮小時比全解析度還慢（42 ms），改用 INTER_LINEAR；遮罩本身已經是從 256 放大的平滑圖，不會有鋸齒問題。
- 下一輪注意事項：main 組（dress 為主）p95 15 ms 仍超過 5 ms 預算，這屬於 T-81.b（D-17：單獨量測 ≤ 6 ms 可容忍），管線內是跟渲染共用 GPU 的結果。

---

## 2026-12-05  T-82 長時間運轉  [~]
- 做了什麼：
  - `core/capture.py`：`ReconnectingSource` 包住相機。讀取失敗就關掉，每 0.5 s 重開；斷線期間 `read()` 回傳 None（不是串流結束），frame id 和時間戳跨重連保持遞增。`open_source(reconnect=True)` 只包 webcam。
  - `core/vision.py`：視覺程序在相機斷線時持續送心跳並重試，watchdog 不會誤判成當掉。
  - `tryon/window.py`：App 端某幀出例外時，顯示純相機畫面並記錄；連續 30 幀出錯就重建管線（`AppStats.errors / rebuilds`）。
  - `core/monitor.py`：`ResourceMonitor` 每 10 s 取樣各程序記憶體，`growth()` 比較暖機後與最後一段時間的平均。macOS 用 physical footprint（`proc_pid_rusage`，ctypes，不加依賴），原始 RSS 另存成 `rss_<name>` 作參考。
  - `tryon/soak.py` + `tools/soak.py`：無視窗的 MirrorApp（即時、多程序）重複播放 720p 影片，輸出 `reports/soak.json`。
- 測試：`tests/test_longrun.py`（記憶體指標能看到 200 MB 配置與釋放、監控取樣、相機拔掉再插回會重連而且 id 與時間戳遞增、App 例外恢復與重建、短 soak）。
- 量測數字（30 分鐘，M4 Pro）：52,984 幀（29.4 fps），0 錯誤、0 重建；記憶體成長 app 4.1%、vision 1.3%、合計 1.2%（門檻 5%）。400 s 之後曲線平坦（app 632–634 MB，vision 229–232 MB）。
- 問題與處理：
  - 第一次用 RSS 量到 app / vision 各 +11%。查證：Python 堆積固定 7 MB，`leaks` 回報 0 個洩漏，physical footprint 216 MB 但 RSS 約 700 MB，差在 `MALLOC_MEDIUM` 已釋放但仍算進 RSS 的可回收頁（487 MB resident，只有 81 MB dirty）。所以 macOS 改用 footprint（活動監視器顯示的就是這個），RSS 只留作參考。
  - watchdog 在子程序一啟動就死掉時會狂重啟（2,516 次），已加 `min_interval_s`。
- 下一輪注意事項：`[HUMAN][M4]` 實機 2 小時測試：`uv run python tools/soak.py --source webcam --minutes 120`，中途拔插相機一次。

---

## 2026-12-05  T-83 合成效能（ROI）（已拆成 T-83.a / b）  [~]
- 做了什麼：
  - `Compositor.composite` 只在衣服 alpha 的 bounding box 加 margin 的範圍內計算，其餘像素直接是相機畫面（逐位元相同）。原本的全畫面實作保留成 `composite_reference`，當作測試的對照。
  - 前景 EMA 以未模糊的遮罩在全畫面維護（`cv2.accumulateWeighted`），羽化在 ROI 內、而且只在前景實際存在的範圍內做。模糊是線性的，所以兩種寫法結果相同，`foreground()` 跟 `composite` 共用同一個狀態。
  - 顏色項維持 uint8，權重 float32，三通道的乘加用 cv2 多執行緒運算；陰影在半解析度模糊；鏡像併入複製（一次全畫面處理）。
- 測試：`test_compositor.py` 新增 ROI 對照（2 種 seed × 鏡像與否，3 幀含 EMA，p99 ≤ 2、最大差 ≤ 8），以及遠處像素逐位元相同與空衣服圖層。
- 量測數字（M4 Pro，1080×1920，`make bench`）：composite p50 152 → 9.0 ms，p95 10.6 ms；render p95 6.1 ms；render + composite p95 16.0 ms（預算 10）；延遲估計 p95 67 ms（原本 225 ms）。
- 問題與處理：
  - 前景羽化改成半解析度會讓最大差到 14，所以維持全解析度。
  - 我在測試檔加的 `_scene` 跟原本的同名，蓋掉了舊測試用的場景，已改名 `_roi_scene`。
  - T-83.b 預算未達成，標 `[!]`，見「待人工決定」。
- 下一輪注意事項：若要繼續壓，得在 pygfx 裡做合成（相機當背景貼圖，shader 做羽化、遮擋、陰影）。

---

## 2026-12-05  T-72 布料接入管線  [x]
### T-72 布料接入管線 — [x]
- `TaichiDresser(cloth=True)`：衣物組裡 `sim.enabled` 而且有 `_SIM_WEIGHT > 0` 的 mesh 各配一個 `ClothSim`，共用 dresser 的衣物 collider。鞋子不做模擬。
- `ClothSim.step_device`：推出後直接從 collider 的 `gv` / `bestf` 讀目標和最近面，用快取最近面路徑模擬，結果寫進打包輸出，每幀仍只讀回一次。
- 重設：換裝、第一個實際幀、單幀關節旋轉跳動 > 60°（在 host 用前後幀的四元數比較，不需要讀回）。
- `Config.tryon`（`dress_backend = "taichi" | "numpy"`、`cloth = true`），可用 `--set tryon.cloth=false` 關閉。`TryOnPipeline` 依 packet 時間戳算 dt（夾在 1/120–1/15 s）傳給 `pose(dt=)`；`Dresser.pose` 也接受 `dt`，只是為了介面一致。
- 測試 `test_dress_ti.py`（新增 3 個，共 13 個通過）：
  - 開布料時，sim 衣服的固定頂點跟關布料時差 < 1e-5 m，自由頂點確實有變化（> 1 mm）；其他衣服和法向量完全不變；沒有 NaN。
  - 旋轉跳動會觸發重設。
  - 管線設定開關有效。
- **M4 實測**（metal，T 恤 + 黑色寬褲 + 球鞋，單獨量）：dresser p95 5.63 → 9.50 ms，2 件布料增加 3.87 ms，符合 ≤ 4 ms × 件數。

---

## 2026-12-05  T-71 布料效能  [x]
### T-71 布料效能 — [x]
- 單件布料一幀（metal f32，SPEC 預設：子步 1/120 s，每幀 4 子步，8 次迭代）：T 恤 p95 15.8 ms → **3.06 ms**、黑色寬褲 → **2.83 ms**（預算 4 ms）。
- 依序做的優化：
  1. **合併 kernel**：predict、迭代 × 顏色、attach 寫在同一個 kernel（top-level 迴圈會依序執行並自帶 barrier，用 `ti.static` 展開），每幀 launch 數從約 400 降到約 16。T 恤 15.8 → 8.9 ms。
  2. 布料 collider 改成 cell 3 cm × 2 rings（結果跟 2 cm × 3 相同）；前一幀的目標在裝置端交換，不再重新上傳。
  3. 只把自由粒子送進 collider（索引表）：沒有改善，因為成本在寬鬆褲管的自由粒子本身（離小腿 3–6 cm，要做遠距重掃，執行緒太少，GPU 等延遲）。保留，因為邏輯比較乾淨。
  4. **快取最近面**：dresser 推出目標時已經用精確搜尋找到每個頂點的最近面（`TaichiCollider.bestf` / `best_faces`）。布料每個子步只對那一面做推出（三角形最近點加面法向），每個粒子 O(1)，不必每個子步都查 grid。仍然符合 SPEC「每個子步之後推出」，只是查詢方式不同。`step(target, best_face=None)` 不給 best_face 時仍走完整搜尋。
  - 迭代次數幾乎不影響時間；子步數才是關鍵，但快取最近面之後 SPEC 預設值就已經在預算內，所以不改預設。
- 品質（600 幀驗收，用快取最近面路徑）：三件都無 NaN、陷入 > 2 mm 的頂點 = 0；布料額外伸長（D-17）T 恤 5.3%（原 4.1%）、帽 T 1.7%、寬褲 6.0%。
- **取捨（請留意）**：T 恤以靜止長度為基準的拉伸從 0.156 升到 0.182。這只是參考用的 regression lock，不是驗收條件（D-17 之後驗收量的是額外伸長），所以把 lock 從 0.17 調到 0.19，原因寫在測試註解；帽 T 的 lock 收緊到 0.07。
- `make bench` 的布料微基準改用快取最近面路徑。
- PLAN 新增 **T-72 布料接入管線**：目前布料還沒接進 `TaichiDresser` 和 app。

---

## 2026-12-05  T-70 PBD 布料（已拆成 T-70.a / b；拉伸量法見 D-17）  [x]
### D-17 落實：T-70.b、T-81.b 結案，T-34 擱置
- 使用者對三個待決事項回覆「you decide」，決定內容寫在 DECISIONS D-17。
- **T-70.b → [x]**：
  - 拉伸改量布料額外增加的伸長。實測最大 p95：T 恤 4.1%、帽 T 2.3%、黑色寬褲 6.0%，全部 < 10%。
  - 另外發現帽 T 帽子超過 10% 的真正原因：帽子頂點 `_SIM_WEIGHT` = 1.0，超出 ASSETS 規格的 0–0.6，等於完全沒有拉回力，會一路掉下去（不是單純被重力拉長）。現在載入時 clamp 到 0.6（`cloth.SIM_WEIGHT_MAX`）。
  - 也試過「重設後軟啟動」（速度上限漸增），沒有幫助，但留著：瞬移重設後的過渡會比較平順，測試不受影響。
  - 測試 `test_cloth.py`：12 個全部通過（不再有 xfail）；以靜止長度為基準的拉伸保留成 regression lock（T 恤 ≤ 0.17、帽 T ≤ 0.20、寬褲 ≤ 0.08）。
- **T-81.b → [x]**：依 D-17，單獨執行的 p95 5.66 ms ≤ 6 ms。
- **T-34**：維持 [!]，擱置。
- 素材待修清單不變：T 恤下擺綁大腿的權重、帽子的 `_SIM_WEIGHT` 超出規格、白色球鞋的縫隙。

---

## 2026-12-05  T-81 Taichi 蒙皮與暖機（已拆成 T-81.a / b，原驗收條件不變）  [~]
### T-81 Taichi 蒙皮與暖機 — [~]（T-81.a [x]，T-81.b [!]）
- `tryon/dress_ti.py` `TaichiDresser`：可以直接取代 `Dresser`（繼承 binding 與快取）。
  - 身體直接蒙皮進 collider 的 `bv`；衣服分成「衣物」（對全身推出）和「鞋」（只對腳部面推出）兩組，各用一個 kernel 蒙皮進 collider 的 `gv`，再用一次 launch 推出。
  - 所有輸出打包進同一個 field，每幀只讀回一次。grid 用固定原點在裝置端重建；容量檢查每 30 幀才讀回一次，溢位時 kernel 內會擋住。
  - collider 改用 cell 3 cm × 2 rings：跟 2 cm × 3 結果逐位元相同，推出快約 40%。
  - `warmup`：建構和換裝時各跑 3 次 rest 姿勢（Metal 在編譯後的頭幾次 launch 才完成 pipeline）；`offline_cache` 原本就開著。
- `collision_ti`：新增 `rebuild(origin, check)`，`set_body` 改成呼叫它；`_fill` 加溢位保護。原本的 parity 測試全部通過。
- `TryOnPipeline` 預設改用 `TaichiDresser`（`dress_backend="numpy"` 仍可切回）。
- 測試 `test_dress_ti.py`：4 個姿勢 × 有無碰撞，位置與 numpy 版差 < 1e-5 m、法向量差 < 1e-4；換裝（拿掉鞋那組）後仍一致；第一幀 < 3 倍平均（m4 標記）。
- **實測（M4 Pro，metal f32）**
  - 單獨量（GPU 上沒有渲染器）：`TaichiDresser.pose` p50 5.18 ms、p95 5.66 ms；第一幀 6.8 ms（約平均的 1.3 倍）；建構加暖機 0.76 s。
  - 改寫過程：逐件 numpy 往返約 18 ms → 改寫成兩組 8.6 ms → 裝置端身體、打包讀回 5.1 ms。
  - `make bench` 管線內：dress p50 11.3 ms、p95 18 ms（原本 473 ms），main 組 13.7 / 20.4 ms，延遲估計 689 → 225 ms（p50）。管線內比單獨量慢，是因為跟 pygfx 渲染共用 GPU。
- **BLOCKED（T-81.b）：p95 ≤ 5 ms**
  - 單獨量時 p95 5.66 ms，管線內 18 ms。剩下最大的是鞋的推出：2 ms，因為球鞋兩隻共 25,850 個高面數頂點，每個頂點都要做精確最近面搜尋。
  - 試過的做法：
    1. 合併 launch 並減少讀回（8.6 → 5.1 ms）；
    2. 衣物 collider 的 cell 大小（3 cm 最好）；
    3. 腳部 collider 的 cell 大小（2 或 3 cm 差不多，6 cm 更慢）；
    4. 減少 Python 端的複製。
  - 再往下的對策都會讓結果跟 numpy 參考版的差異超過 1e-5 m，跟同一條驗收（parity）衝突，需要人決定：
    - (a) 鞋用低面數碰撞代理，位移再轉回高面數網格；
    - (b) 鞋幾乎是剛體，只在姿勢變化大時才推出；
    - (c) 依 GPU 共用的實況調整預算，或改成量「單獨執行」的數字。

---

## 2026-12-05  T-80 Benchmark  [x]
### T-80 Benchmark — [x]（報告已產出，數字不符預算，瓶頸與對策如下，已拆出 T-83 / T-84）
- `tryon/bench.py`、`tools/bench.py`（`make bench`）：
  - 用 rendered fixtures 產生 600 幀 1080×1920 直式影片（`reports/bench_input_*.mp4`），跑 sync 管線，前 10 幀暖機不計。
  - 依 SPEC 1 預算分組統計 p50/p95：vision = pose + segment、main = filter + retarget + place + dress、render + composite、延遲估計 = 各階段相加再加一個 60 Hz 畫面更新。
  - 另外量 Taichi 微基準（還沒接進管線的路徑）：蒙皮加碰撞、布料一步。
  - 輸出 `reports/bench.json` 和 `reports/bench.md`，並記錄機器資訊。
- 測試 `test_bench.py`：統計與預算判斷（合成 log）、fixture 影片、極小規模的端到端執行、Taichi 微基準。
- **實測（Apple M4 Pro，1080×1920，600 幀，wall 408 s）**

| 組 | p50 | p95 | 預算 |
|---|---|---|---|
| vision（pose 13.5 + segment 20.4；p95 52） | 36.3 | 52.4 | 33 |
| main（dress 473 = numpy 蒙皮加碰撞） | 476 | 497 | 5 |
| render + composite（render 8.2、composite 152） | 160 | 176 | 10 |
| 延遲估計 | 689 | 728 | 100 |
| Taichi metal 蒙皮加碰撞（整套衣服，未接入） | 18.4 | 21.7 | 5 |
| Taichi 布料，T 恤一幀（未接入） | 15.8 | 16.8 | 4 |

- 瓶頸與對策：
  1. **dress（numpy）** 是主因：改走 Taichi collider（已有，18 ms）加 Taichi LBS，並在啟動時暖機（第一幀編譯 492 ms）。屬於 **T-81**。
  2. **composite 152 ms**：全幀 float32 加三次 Gaussian blur。改成只算 ROI、模糊降解析度做，拆出 **T-83**。
  3. **segment p95 39 ms**：every_n = 2，模型跑的那幀加上全解析度 6 通道 EMA。改在模型解析度平滑，拆出 **T-84**。
  4. **布料 16 ms**：T-71（子步、迭代次數、顏色數、kernel 合併）。
  5. 延遲估計是 sync 管線下各階段直接相加；多程序時視覺和主程序可以重疊，SPEC 的預測補償也還沒算進去。

---

## 2026-12-05  T-34 rtmlib 後端（選配）  [!]
### T-34 rtmlib 後端（選配）— [!] 待人工決定授權
- 沒有實作。rtmlib（Apache-2.0）和 onnxruntime（MIT）的套件本身可以商用，但 RTMPose/RTMW 權重的**訓練資料**授權沒有確認：body7 / wholebody 權重用到的資料集有 COCO（標註 CC BY 4.0，圖片版權分散）、AIC、CrowdPose、MPII、PoseTrack、Halpe 等，其中幾個可能有研究限定條款。DECISIONS 依賴表原本就註明「權重訓練資料授權需另行確認」。依 CLAUDE.md 的授權規則，這需要人來判斷。
- 需要的人工決定：確認可以採用的權重（例如只用 COCO 訓練的 RTMPose-m body），或決定不做這個選配後端。確認後才會安裝依賴並記錄授權。

---

## 2026-12-05  T-70 PBD 布料（已拆成 T-70.a / b，原驗收條件不變）  [~]
### T-70 PBD 布料 — [~]（T-70.a [x]，T-70.b [!]）
- `tryon/cloth.py`：
  - `ClothSim`（Taichi）、`mesh_edges`、`color_edges`、`edge_stretch`。
  - 子步固定 1/120 s，每幀 2–4 個子步，目標在子步間插值。
  - 依序做：重力、阻尼（每 1/120 s 乘 `sim.damping`）、速度上限 4 m/s、圖著色 Gauss-Seidel 距離約束、拉回目標、T-21.b collider 推出、回推速度。
  - 瞬移（目標跳動 > 0.25 m）時重設。決策見 D-16。
- 測試 `test_cloth.py`（ti.cpu f64，slow，約 2 分 15 秒）：
  - 懸掛布片：會下垂、固定點精確、拉伸 p95 < 10%；瞬移後貼回目標且不帶速度。
  - 三件衣服跑 600 幀（rest 與各 rom 姿勢之間 slerp、smoothstep 插值）：無 NaN、陷入 > 2 mm 的頂點 = 0（每 25 幀量一次）、固定頂點誤差 < 1e-5 m，全數通過。
  - 拉伸（每 5 幀量一次）：黑色寬褲最大 p95 6.7%，通過。
- **BLOCKED（T-70.b）：T 恤與帽 T 的拉伸 p95 < 10%**
  - T 恤：最大 15.6%（只出現在 half_squat 前後約 7/120 個取樣）。原因是素材：模擬頂點（下擺）的蒙皮權重有 84% 在 thigh_l/r，蒙皮目標本身在抬腿和深蹲時拉伸 p95 就有 49%；布料把它降到 15.6%，降不到 10% 以下。
  - 帽 T：最大 18.6%，出現在序列開頭約 1 秒（6/120 個取樣）。帽子的頂點 `_SIM_WEIGHT` = 1.0，完全沒有拉回力，只靠邊約束撐住，落到肩上時被重力拉長；站穩後就在 10% 以下。
  - 試過的做法：
    1. Jacobi 改成圖著色 Gauss-Seidel：T 恤深蹲那段從 0.26 降到 0.20，有效但不夠。
    2. 調 attach：0.3 → 0.1 時 T 恤最大值從 0.20 降到 0.156；調到 0.03 或 0.01 反而又變大。stiffness 強制設 1、迭代 20 次也是 0.12–0.23，表示是幾何限制，不是解算器收斂不夠。
    3. 載入時把上衣模擬頂點的腿部權重移到 pelvis（runtime 素材修正）：更差（0.39–0.65），因為相鄰的固定頂點也綁在大腿上，下擺被撕開。已還原。
  - 需要的人工決定（擇一）：
    - (a) 請美術修 T 恤下擺的權重（不要綁大腿）、調低帽子的 `_SIM_WEIGHT`（例如 ≤ 0.6），再重跑；
    - (b) 把拉伸改成「相對於蒙皮目標的額外拉伸」來量，因為蒙皮本身造成的拉伸不在布料能控制的範圍（目前布料在所有取樣都比目標小）；
    - (c) 依 D-11 的精神放寬到可容忍值。
  - 測試上，T 恤與帽 T 的拉伸列是 strict xfail，並加 regression lock（T 恤 ≤ 0.17、帽 T ≤ 0.20）。
- 尚未做：布料還沒接進 `Dresser` 和即時管線（效能屬於 T-71，目前每幀遠超 4 ms）。
- 素材待修（加入清單）：T 恤下擺蒙皮權重有 84% 綁在大腿；帽 T 帽子的 `_SIM_WEIGHT` = 1.0；白色球鞋鞋面與鞋底之間有縫隙（T-63 縮圖可見）。

---

## 2026-12-05  T-63 衣服縮圖產生  [x]
### T-63 衣服縮圖產生 — [x]
- `tryon/thumbnails.py`：衣服穿在 rest 姿勢的身體上（有碰撞），身體當深度遮擋，所以衣服內側看不到。`framing` 依包圍盒自動取景（hfov 30°，填滿 85%，轉 15°），背景透明（RGBA）。鞋子只拍左腳那隻，轉 −45° 拍外側 3/4 視角，因為一雙並排會太小、難以辨認。
- `tools/make_thumbnails.py` 輸出到 `reports/thumbnails/<id>.png`（不進 git）。`hud.load_thumbnails` 優先用這些縮圖，沒有才用素材的 preview；選單繪製改成依 alpha 混合。
- 測試 `test_thumbnails.py`：取景會把點雲完整放進畫面且填滿；8 件衣服都輸出 256×256 RGBA，覆蓋率介於 0.08 和 0.9 之間（實測 0.20–0.31），且有明暗變化（std > 4），表示有打光、不是剪影。
- 目視（scratchpad 拼圖）：8 張都清楚可辨。白色球鞋的鞋面和鞋底之間有一圈縫隙，看起來是素材問題，要請美術確認。

---

## 2026-12-05  T-62 視窗、鍵盤、手勢選單  [~]
### T-62 視窗、鍵盤、手勢選單 — [~]（剩 `[HUMAN]` 實機操作）
- `tryon/wardrobe.py` `Wardrobe`：每個 slot 一件，outer 可以不穿。提供 cycle、select（點正在穿的 outer 就脫掉）、toggle_outer，`outfit` 依 layer 由內而外排列。
- `tryon/gestures.py`：`Tile`、`column_tiles`；`facing_camera` 用 world landmarks 判斷（肩線方向正確、偏轉 ≤ 60°，跟畫面長寬比無關）；`hand_points` 取腕與食指根的中點，再轉成鏡像後的顯示座標；`DwellSelector` 停留 1 秒觸發一次，要離開格子才會再觸發，追蹤短暫中斷 150 ms 內不會重設。
- `tryon/guidance.py` `standing_hint`：no_person / too_close（腳或頭出框）/ too_far / move_left / move_right（以鏡像畫面的方向說明）。
- `tryon/hud.py`：選單縮圖（有 `reports/thumbnails/` 的渲染縮圖就用，T-63 會產生，否則用素材的 preview）、停留進度條、站位提示、「Reconnecting camera...」橫幅、HUD（各階段耗時、fps、延遲、信心值、校正狀態）。文字只用 ASCII，因為 cv2 沒有中文字型。
- `tryon/window.py`：`MirrorApp` 跑即時多程序管線（A 加 watchdog），影片來源會循環播放。按鍵依 SPEC 4.14（mac、Linux、Windows 的方向鍵代碼都有）。`CvDisplay` 是 OpenCV 視窗；Display 介面可以替換，測試用假顯示器加腳本按鍵。CLI 沒加 `--headless` 就開視窗，另有 `--hud`、`--windowed`。
- 換裝：`Dresser.set_garments`（binding 依衣服 id 快取，約 0.15 秒一件）、`TryOnPipeline.set_outfit`（renderer 只加減有變的 mesh）。
- Watchdog 修正：重啟最少間隔 1 秒。測試時發現子程序一啟動就死的情況下，watchdog 60 秒內重啟了 2516 次。
- 測試：
  - `test_gestures.py`（8 個）：停留 1 秒觸發且只觸發一次（時間誤差在一幀內）、經過不觸發、轉身 90°/180°/−75° 不觸發（30° 仍會觸發）、轉身打斷停留、離開再回來會再觸發、短暫中斷不重設。
  - `test_window.py`：wardrobe、按鍵對應、選單涵蓋所有衣服、站位提示、繪圖；另有假顯示器跑完整 app 迴圈（換上衣、穿外套、HUD、全螢幕、離開）。
- 未完成：
  - C 鍵目前只重設 `Calibrator` 並在 HUD 顯示狀態，量到的體型還沒套到 Dresser（T-42.b 仍 blocked，Dresser 也還沒接 shape）。
  - 即時模式下約 2 fps（dress 太慢），要等 T-21.b / T-81。
- 目視：舉起的袖子後方有一塊灰色殘影，T-60 的抽幀也看得到，待查（可能是袖子背面或 body occluder 的邊緣）。
- `[HUMAN]` 實機操作確認：`uv run arm-tryon --hud`（webcam）。用手在左右縮圖上停留 1 秒換裝，並試方向鍵、S、O、H、F、Q。

---

## 2026-12-05  T-61 多程序與 shared memory  [x]
### T-61 多程序與 shared memory — [x]
- `core/shm.py` `FrameRing`：單一 SharedMemory（header + N 個 slot：meta、33×7 landmarks、RGB 影格、uint8 遮擋遮罩）。用 slot 鎖加 header 鎖保證不撕裂，有即時（`read_latest`）和無損（`read_next`，writer 等 reader）兩種模式；另有 eos、heartbeat、`rewind_to_consumed`。決策見 D-15。
- `core/vision.py`：`vision_main`（程序 A：source → pose → segment → ring）、`VisionProcess`（spawn）、`Watchdog`（死掉或 heartbeat 過期 1 秒就重啟；無損模式從下一個沒讀的幀續跑）。
- `tryon/app.py`：`TryOnPipeline.apply / step_packet`（程序 B），`run_headless(sync=False)` 改走 ring 加 watchdog；CLI 不加 `--sync` 就是多程序；新增 `--landmarks-out`（每幀濾波後 landmarks，JSON lines）。
- 測試：
  - `test_shm.py`：往返、覆寫與讀最新、回傳是複本、無損等待與順序、rewind 與 eos、跨程序不撕裂（360×640 影格、2 個 slot、400 幀全速寫入）。
  - `test_vision_process.py`：kill -9 後由 watchdog 重啟，3 秒內恢復（實測整個測試 1.25 秒，含首次啟動）；writer 卡住也會重啟。
  - `test_app_headless.py::test_multiprocess_matches_sync`：同一影片下兩種模式的幀數相同、landmarks 一致（容差 atol 1e-5）。
- 現況：多程序總耗時跟 sync 差不多（20 幀約 11 秒），因為瓶頸在程序 B 的 dress（numpy，約 460 ms/幀），要等 T-21.b / T-81。
- 尚未做（屬於 T-62 視窗）：顯示「重新連線中」畫面。目前 `Watchdog.check()` 回傳 True，呼叫端據此顯示。

---

## 2026-12-05  T-60 Headless 端到端  [x]
### T-60 Headless 端到端 — [x]
- `src/arm/tryon/app.py`：`TryOnPipeline.step`（pose → One Euro → segment → retarget → place → Dresser → render + LightEstimator → Compositor 鏡像）與 `run_headless`（MP4 或 PNG 輸出 + `<out>.log.jsonl` 每幀各階段 ms）。無人幀直接輸出鏡像相機畫面並重置濾波。
- CLI：`--headless --source --out [--sync] [--outfit a,b,c] [--no-mirror] [--log] [--max-frames]`；非 headless（T-62）與多程序（T-61）尚未實作，會提示。
- 測試 `tests/test_app_headless.py`（gpu, slow）：由 rendered fixtures 組 8 幀 MP4 → 子程序跑 CLI → 幀數一致、log 欄位齊、≥7 幀偵測到人、輸出與輸入有衣服差異。
- 量測（540×720，M4，中位數 ms）：pose 12.6、segment 1.0、retarget 1.9、place 0.5、**dress 459**、render 3.5、composite 27.8、total 520。瓶頸是 numpy 參考版碰撞/蒙皮，待 T-21.b / T-81（Taichi）；composite 的 float32 全幀運算之後可改 ROI。
- 目視（scratchpad 抽幀）：衣服對位正確；鞋子略偏離腳（數公分），light estimate 在灰背景下偏藍；tee 長袖為已知素材問題。

---

## 2026-12-05  T-52 環境光估計  [x]
- 做了：
  - `src/arm/tryon/lighting.py`：`LightEstimator`。
    - 對人以外的區域（每 8 px 取樣）求線性光平均色。
    - 色度：最大通道 = 1，下限 0.55。
    - 亮度：除以 ref 0.18，夾在 [0.4, 1.8]。
    - EMA 平滑（每幀權重 0.1）。
    - `apply(renderer)` 設定環境光和方向光的顏色與強度。
  - `Renderer.set_lighting` 新增 `sun_rgb` 參數。
- 測試：`tests/test_lighting.py`，4 項。
  - 偏暖、偏冷的色偏偵測。
  - 排除人的區域。
  - 亮度步階：第一幀只走 ≤ 11%，60 幀內收斂。
  - [gpu] 衣服渲染的 R/B 比值：暖光 > 中性 × 1.05、冷光 < 中性 / 1.05。
- 下一輪注意事項：M5 完成（T-50 golden 待人工）。下一個是 M6 的 T-60 headless 端到端。

---

## 2026-12-05  T-51 合成器  [x]
- 做了：`src/arm/tryon/compositor.py` 的 `Compositor`。
  - 前景遮罩：高斯羽化（預設 4 px）+ EMA 時間平滑。
  - 衣服 alpha：1.5 px 邊緣羽化，並把顏色延伸到羽化外緣。
  - 接觸陰影：模糊後的 alpha 往下偏 3 px，讓相機畫面變暗 25%，前景下方不加陰影。
  - 支援 premultiplied alpha 輸入（pygfx 輸出）。
  - 沒碰到的像素與相機原圖逐位元相同。
  - 鏡像最後才做一次，接著可選擇縮放到輸出解析度。
- 測試：`tests/test_compositor.py`，7 項。
  - 前景遮罩內部（羽化範圍以外）= 相機原圖。
  - 衣服外（扣掉羽化與陰影的範圍 `margin_px`）= 相機原圖。
  - 對稱性：鏡像只翻一次；輸入全部翻轉後再鏡像，結果等於未鏡像的合成。
  - EMA、premultiplied、輸出縮放。
- 下一輪注意事項：下一個任務是 T-52 環境光估計。

---

## 2026-12-05  T-50 離屏渲染器  [~]
- 做了：
  - `src/arm/tryon/render.py`：
    - `IntrinsicsCamera`：用 pygfx PerspectiveCamera 子類別重現相機內參，含偏心主點；投影誤差 < 1 px（實測 0.17 px）。
    - `Renderer`：離屏 RenderCanvas、每個 mesh 一組可更新的位置／法線 buffer、`set_root(placement.matrix_gl)`。
    - 身體當遮擋體：透明、強制寫深度、render_queue 1500，比衣服先畫。
    - PBR 材質：baseColor 用 sRGB，ORM 和法線貼圖用 physical。
    - 方向光 + 環境光（`set_lighting` 給 T-52 用）。
    - 輸出 RGBA，背景 alpha = 0。
  - `src/arm/tryon/dress.py`：`Dresser` 綁定一次，每個姿勢做 LBS 和碰撞推出（numpy 參考版）。
- 測試：`tests/test_render.py`，4 項，標 gpu，3.6 秒。
  - 偏心主點的投影誤差。
  - rest 和 elbows_flex_120 的 golden 候選（衣服覆蓋率合理、T 恤亮、牛仔褲偏藍），存到 `reports/golden_candidates/`。
  - 背面遮擋：root 轉 180° 並挖掉 T 恤背片。沒有身體時正面（紅）露出一大片；有身體遮擋體時，露出區域內部漏光 < 0.2%（實測 0）。
- 狀態 [~]：golden 升級是 [HUMAN]，已加到待人工處理。
- 下一輪注意事項：下一個任務是 T-51 合成器。

---

## 2026-12-05  T-42 體型求解  [~]
- 做了：`src/arm/core/bodyshape.py`。
  - `ShapeModel`：basis 的 6 個量測，加上由 joint delta 推得、完全線性的 `hip_joint_width`。這個量可以從髖 landmark 量到，能把 BS_hip 和 BS_thigh_girth 分開。
  - `solve`：lsq_linear，bounds [-1, 1]，以 sigma 加權，加 L2 正則；身高縮放用固定點迭代 20 輪（4 輪不收斂，最差 0.41）。
  - `landmark_measures`、`landmark_height`、`silhouette_width`、`width_px_to_m`。
  - `calibration_pose_ok`：正面、站直、雙手張開、關鍵點可見。
  - `Calibrator`：WAITING → COLLECTING → DONE，取中位數。
- 數字：
  - 線性模型往返：100 組各參數 < 0.15；加 global scale 0.85–1.15 後，scale 誤差 < 0.01。
  - T-14 實際量測（10 組隨機形狀，不含胸圍）：shoulder、hip、leg_length 的誤差 ≤ 0.002；chest 0.86 和 waist 0.17 受缺胸圍影響。
  - 若補上胸圍值：除 thigh_girth（0.217）外都 < 0.06。
- 測試：`tests/test_bodyshape.py`，10 項。
- 狀態：T-42.a [x]，T-42.b [!]（見待人工決定）。
- 下一輪注意事項：M4 剩 T-42.b（BLOCKED）。下一個是 M5，先看 PLAN 的 T-50 渲染器。

---

## 2026-12-05  T-41 擺放（solvePnP）與座標轉換  [x]
- 做了：`src/arm/core/placement.py`。
  - 座標轉換：`CV_TO_GL = diag(1,-1,-1)`、`cv_to_gl`/`gl_to_cv`、`transform_cv_to_gl`。
  - `gl_projection(K)`：由內參建出 OpenGL 投影矩陣，投影結果跟 OpenCV 像素一致（誤差 < 1e-6 px），T-50 渲染器會用到。
  - `solve_translation`：給定旋轉時，平移的封閉解。
  - `Placer`：初始旋轉 = CV_TO_GL（retarget 已在相機軸向），用 solvePnP 精修，以 0.3 權重 slerp 融合，再用封閉解重算平移；平移可選用 One Euro 平滑。
  - `LandmarkModel` 從 synthetic.py 搬到 landmarks.py（runtime 需要），synthetic 仍可匯入。
- 數字（pelvis 位置誤差、重投影誤差，1080p）：

  | fixture | pelvis 平均 | pelvis 最大 | 重投影平均 |
  |---|---|---|---|
  | rom_poses | 0.0 mm | 0.1 mm | 0.01 px |
  | random_200 | 2.5 mm | 16.8 mm | 0.23 px |
  | random_200_noisy（5 mm / 0.002） | 13.5 mm | 60 mm | 4.5 px |
  | seq_00（同樣雜訊） | 13.6 mm | 50 mm | 4.6 px |

  門檻 < 3 cm、< 4 px 用乾淨 fixtures 驗。有雜訊的另外檢查：中位數 < 3 cm、最大 < 8 cm、< 8 px。
- 測試：`tests/test_placement.py`，9 項。
- 下一輪注意事項：下一個任務是 T-42 體型求解。

---

## 2026-12-05  T-40 Retarget 核心  [x]
- 做了：`src/arm/core/retarget.py` 的 `Retargeter`。
  - 從根往下走，計算每個關節的世界 delta 旋轉，最後換算成相對靜止姿勢的局部旋轉。
  - 方法：pelvis 用髖線加軀幹；spine 平分三節並做位置對齊；鎖骨 ≤ 15°；頸部朝頭部 frame 推得的頭關節；頭、手、腳用完整 frame；手肘、膝蓋是單軸鉸鏈 [0, 150°]，上臂、大腿的 twist 用封閉解。
  - visibility < 0.5 的骨頭沿用上一幀（精確複製，不會累積誤差）。NaN 或退化輸入不會產生 NaN。
  - 決策見 D-14。
- 數字：
  - 骨頭方向誤差（landmark 線段，D-14 的定義）：rom_poses 平均 0.00° / 最大 0.06°；random_200 平均 0.02° / 最大 2.55°（門檻 3°/8°）。
  - 加 1 cm 雜訊時平均 < 6°（5 mm 雜訊時 1.06°）。
  - rom_poses 關節位置誤差平均遠小於 2 cm（random_200 平均 0.28 cm）。
  - 每幀不到 10 ms，測試裡實測約 2 ms。
- 過程中的修正：
  - twist 淡出原本用彎曲角，改用條件數 r。靜止時手臂已經彎 17.4°，用彎曲角會讓「伸直」被當成病態。
  - 頸部原本瞄準耳中點，改成瞄準頭關節。
  - spine 加位置對齊。
  - 合成 fixture 的 spine 改成平滑彎曲並重新產生（D-14）。
- 測試：`tests/test_retarget.py`，10 項。
  - hug_chest_l 的手肘不是單軸，所以「旋轉精確還原」那項排除它，方向和位置仍然有檢查。
- 下一輪注意事項：下一個任務是 T-41（solvePnP 擺放）。

---

## 2026-12-05  T-36 [HUMAN] 真人錄影 fixtures  [~]
- 做了：
  - `tools/record_fixture.py`：錄影片（未鏡像），同時存每幀 MediaPipe 結果（主角和所有偵測）。來源可以是 webcam 或既有影片；有預覽視窗（鏡像），按 q 或 Esc 提前結束；相機或模型缺少時回報清楚錯誤。
  - `fixtures/real/README.md`：3 段要錄的內容和要記錄的拍攝條件。
- 測試：`tests/test_record_fixture.py`，2 項，用影片來源跑，不碰相機。
- 狀態 [~]：工具完成，錄影本身是 [HUMAN]，已加到「待人工處理」。
- 下一輪注意事項：下一個任務是 T-40 retarget。T-34（rtmlib，選配）先跳過。

---

## 2026-12-05  T-32 分割  [x]
- 做了：`src/arm/core/segment.py`。
  - 類別常數（0 背景、1 頭髮、2 身體皮膚、3 臉部皮膚、4 衣服、5 其他）。
  - `read_model_labels`：讀 tflite 內嵌的 labels.txt。
  - 手部區域遮罩：圓心是手腕和三個指根的平均，半徑 = 1.8 × 掌長，最小 12 px，只在圓的外框內計算。
  - `Segmenter`：MediaPipe ImageSegmenter VIDEO 模式、每 N 幀跑一次（預設 2）、機率用 EMA 時間平滑、輸出遮擋遮罩 = 頭髮 + 臉 + 手。
- 測試：`tests/test_segment.py`，6 項。
  - 常數與模型 metadata 一致。
  - 合成手臂類別圖：手部遮罩只在手腕附近，前臂和上臂的皮膚不算進去，也不包含非皮膚像素。
  - 手腕不可見時遮罩為空。
  - 降頻：6 幀只跑 3 次模型。
  - EMA 數值正確。
  - 遮擋遮罩能組合頭髮、臉、手。
  - 在渲染圖上實際跑模型：臉、牛仔褲、背景的類別正確。
- 觀察：渲染圖中沒有貼圖的白色上衣被分成「身體皮膚」。真實衣服應該不會這樣，等 T-36 真人錄影再確認。
- 下一輪注意事項：M3 剩 T-34（選配）和 T-36（[HUMAN]）。下一個任務是 M4 的 T-40 retarget。

---

## 2026-12-05  T-31 MediaPipe 姿態後端  [x]
- 做了：
  - `src/arm/core/pose.py`：`MediaPipePose`（Tasks PoseLandmarker，VIDEO 模式，num_poses=2，時間戳不遞增時自動 +1 ms，模型缺檔時提示 fetch_models）、`SubjectLock`（主角鎖定）。
  - `tools/render_pose_fixtures.py`：用我們自己的人體素材（商用授權）離屏渲染測試圖，存在 `fixtures/rendered/`（4 張 JPEG，共 240 KB）。
- 主角鎖定：
  - 分數 = 軀幹框面積 × 靠近畫面中央的程度。
  - MediaPipe 不給身份，所以逐幀用「軀幹中心等速預測 + 軀幹大小」配對已鎖定的人。配對半徑每幀 0.15，最多 0.2。
  - 換人條件：連續 15 幀配不到，或被別人以 1.5 倍分數超越連續 15 幀。
- world 軸向（已驗證，寫在 `landmarks.py`）：
  - 原點是髖中點。
  - +x 是畫面右邊，也就是人的左側。
  - +y 朝下：舉右手時，右腕 y 減少約 0.7 m。
  - +z 是遠離相機的方向。
  - 因此 `MP_WORLD_TO_GLTF = diag(1,-1,-1)` 成立。depth（z）比 x/y 不準。
- 測試：`tests/test_pose.py`，10 項，0.7 秒。
  - 渲染圖偵測到 33 點。
  - 軸向驗證：舉右手、舉左手。
  - 兩人畫面選到主角。
  - VIDEO 模式下時間戳不遞增也能處理。
  - 缺模型時有清楚的錯誤訊息。
  - 合成鎖定情境：較大的人從前面走過、兩個同樣大小的人交錯（5 種輸出順序）、被持續超越 15 幀後才換人、短暫消失時保持鎖定、離開 15 幀後換人。
  - 開發時修了一個 bug：主角消失期間配對半徑無限擴大，會把旁邊的人誤認成主角。
- 下一輪注意事項：真人影片的偵測驗收屬於 [HUMAN]（T-36）。下一個任務是 T-32 分割。

---

## 2026-12-05  T-35 合成 landmark fixtures  [x]
- 做了：
  - `src/arm/core/landmarks.py`：33 點名稱與索引、`Landmarks` 容器（to/from dict、`world_gltf`）、landmark ↔ 關節對應表（`JOINT_POINTS`、`OFFSET_POINTS`），以及**暫定的** MediaPipe world 軸向 `MP_WORLD_TO_GLTF = diag(1,-1,-1)`。軸向要在 T-31 用實際 MediaPipe 輸出驗證後改寫註解。
  - `src/arm/core/synthetic.py`：`LandmarkModel`（FK → 33 點，向量化）、`SyntheticCamera`、`observe`（雜訊、遮擋）、`random_rotations`（關節角度上限；手肘、膝蓋是單軸鉸鏈，軸取自 rom_poses）、`keyframe_sequence`、fixture 讀寫和 `regenerate`。
  - `tools/make_synthetic_fixtures.py`。
  - `fixtures/synthetic/`（13 個檔，共 5 MB）和 README（格式與對應方式說明）。
- 內容：
  - rom_poses 9 個。
  - 隨機 200 組，乾淨版和加雜訊版各一份。
  - 連續序列 10 段，每段 121 幀，加雜訊；其中 3 段有 30 幀遮擋。
- 測試：`tests/test_synthetic_fixtures.py`，19 項，0.4 秒。
  - 每個檔都從儲存的參數重算，結果一致（world/image < 2e-6）。
  - 靜止姿勢方向：未鏡像、Y 朝上、面向 +Z。
  - 隨機姿勢的剛體長度不變。
  - 雜訊 σ 約 5 mm；遮擋區段的 visibility = 0；序列平滑。
- 下一輪注意事項：
  - 臉、手、腳的偏移是從靜止網格量的近似值。真實 MediaPipe 點位跟關節的差距，要等 T-36 真人錄影再量。
  - 下一個任務是 T-31。world 軸向打算這樣驗證：渲染自己的人體素材（商用授權），交給 MediaPipe 偵測。

---

## 2026-12-05  T-33 濾波與預測  [x]
- 做了：
  - `src/arm/core/filters.py`：`OneEuroFilter`（向量化，每個點用自己的速度決定 cutoff）、`predict(ms)`（上限 60 ms）、低 visibility（< 0.5）沿用上一幀並把 cutoff 乘 0.3、`LatencyEstimator`（EMA）。
  - config 新增 `filter` 區段。
- 調參（30 fps 合成資料）：world min_cutoff 0.2 Hz、beta 6、d_cutoff 0.5 Hz；image 的 beta 是 13，因為正規化座標中 1 m 約等於 0.47。

  | 項目 | 結果 |
  |---|---|
  | 靜止 + 5 mm 雜訊 | 抖動降 76%（2 mm 雜訊 81%，10 mm 雜訊 70.5%） |
  | 等速 0.2 / 0.5 / 1.0 m/s 延遲 | 1.49 / 0.84 / 0.51 幀 |
  | 預測 33 ms、50 ms | 誤差小於不預測的 0.6 倍 |

- 測試：`tests/test_filters.py`，16 項。另外涵蓋不規則時間間隔、重複時間戳、遮擋時沿用上一幀、預測上限。
- 下一輪注意事項：實際 MediaPipe 的雜訊大小要等 T-36 真人錄影再確認，到時可能要重調 beta。下一個任務是 T-35 合成 fixtures（deps T-11，T-31 測試需要用）。

---

## 2026-12-05  T-30 FrameSource  [x]
- 做了：
  - `src/arm/core/capture.py`：`VideoSource`（loop、realtime）、`ImageSequenceSource`、`WebcamSource`、`open_source`（`webcam[:N]`、影片、資料夾）、`CameraIntrinsics`（from_hfov、K、scaled、save/load）、`CameraUnavailableError`。
  - `src/arm/core/calibration.py`：棋盤格校正。
  - `tools/calibrate_camera.py`。
  - config 新增 `camera.intrinsics_path`。
- 時間戳：影片用 `CAP_PROP_POS_MSEC`（PTS），沒有 PTS 時用幀號/fps。實測 mp4v、MJPG 都正好是 i×100 ms（10 fps）。loop 時幀號繼續累加，時間戳也單調遞增。
- 測試（`tests/test_capture.py`，15 項，<1 秒）：
  - OpenCV 寫出的測試影片讀回，幀數、時間戳、RGB 順序都正確，且沒有鏡像。
  - loop、realtime 節拍、壞檔與缺檔的錯誤訊息、圖片序列。
  - WebcamSource 用假的 capture 測「打不開」和「backend 丟例外」，兩者都回報 `CameraUnavailableError`，訊息提示權限和 `--source`。測試不碰真相機，避免無人值守時跳出權限詢問。
  - 用已知 K 合成 12 張棋盤格照片，校正回 fx、fy 誤差 < 2%，主點誤差 < 10 px，RMS < 0.5 px。
- 下一輪注意事項：真相機的實測屬於 [HUMAN]（之後 T-71 之類整合時再做）。下一個任務是 T-33 濾波。

---

## 2026-12-05  T-22 疊穿檢查  [~]
- 做了：
  - `layering.py`：`layer_pairs`、`inner_ease_extra`、`first_hits`、`poke_through_fraction`、`ray_origins`、`outward_face_sign`、`push_from_inner`、`EXCEPTIONS`。
  - `layering_eval.py` 和 `tools/layering_report.py`：14 個合法組合 × 9 個動作 = 126 列，12 核跑 17 秒。
  - 測試：`tests/test_layering_garments.py`。
- 方法：從身體頂點沿平滑法線發 10 cm 光線，只取兩件衣服共同覆蓋的區域。內層的第一個交點比外層遠，就算穿出。
- 數字（各組合最差的一列）：

  | 組合 | 只推身體 | + 內層 ease | + 衣服對衣服推出 |
  |---|---|---|---|
  | 帽 T / 外套 | 5.8% | 5.8% | 2.857%（排除 A5；排除前 3.462%） |
  | 黑褲 / 白 T | 2.7% | 2.7% | 0 |
  | 白 T / 外套 | 1.3% | 1.3% | 1.321% |
  | 靴 / 牛仔褲、靴 / 卡其褲 | 0.606% | 0.606% | 0 |

  剩下的只有 `elbows_flex_120` 的兩列（→ T-22.b [!]）。
- A5 例外：帽 T 穿外套時，neck 區域固定有 10 條光線穿出，靜止姿勢也一樣，屬於領口素材問題。這些光線在檢查中排除，報表的 `pct_raw` 保留排除前的數字。
- 試過但沒採用的作法：
  - 把內層拉到外層下方：變差。
  - 外套細分到 3 cm：沒改善。
  - 原因診斷（同 T-22.b）：外套頂點本身都在內層外面，問題出在手肘內側碰撞推出把袖子頂點推了最多 52 mm，三角形被拉長。
- 下一輪注意事項：T-22.b 等人工決定。接下來做 M3 的 T-30 FrameSource。

---

## 2026-12-05  T-21.b 碰撞推出（Taichi 版）  [x]
- 做了什麼：`tryon/collision_ti.py`：`TaichiCollider`。每幀把擺好姿勢的身體三角形依包圍盒放進空間雜湊格子（2 cm 格、2^18 桶）。前綴和是自己寫的兩層版本，因為 Taichi 內建的只支援 CUDA/Vulkan。每個衣服頂點先掃 3×3×3 格，最佳距離 > 格子大小時再掃 7×7×7 格。推出規則跟 numpy 版相同。`ensure_taichi()`：預設 Metal f32，可用 `ARM_TI_ARCH` / `ARM_TI_FP` 切換。`tryon/collision_parity.py`：兩版對照。
- 兩版共同定義（為了一致而補上）：(1) 平手規則：距離差 ≤ 1 µm（`geometry.TIE_EPS`）時取面編號最小的（`MeshProximity` 也改了）；(2) 離身體 > 6 cm（`collision.MAX_DIST`）的頂點不推出。原本 numpy 會把黑寬褲在膝蓋摺疊面附近、離身體 6.2 cm 的 2 個頂點推動 5.7 cm，那是瑕疵，現在兩版都不推。
- 測試：`tests/test_collision_ti.py`：CPU f64 與 numpy 最大差 **0**（< 1e-5）；Metal f32（子程序，標記 gpu）一致比例 ≥ 99.9%，穿模與位移條件照樣通過。`make check` 現在約 140 秒。
- 量測數字（這台 Mac，非正式 bench）：建格子 Metal 1.5 ms / CPU 2.5 ms；推出每 9k 頂點 Metal 9.7 ms / CPU 6.7 ms。Metal 比較慢，是因為每次呼叫都搬整個 65,536 頂點的 buffer 並同步。預算是「蒙皮 + 碰撞 ≤ 5 ms」，T-81 要把資料留在 GPU 上（蒙皮也用 Taichi，不經過 numpy）。
- 問題與處理：f32 和 f64 在幾乎等距的情況選面不同（1 個頂點、6.8 mm），見 D-12。
- 下一輪注意事項：T-22（疊穿）可以開始。T-14.c 的評估仍然用 numpy 版。

---

## 2026-12-05  T-14.c 套用體型後的穿模  [x]
- 做了什麼：體型穿模評估移到 `tryon/shape_eval.py`（可平行），加上 `push=True`：在套用體型後的身體上重新綁定、算 d_min，每個動作先做 T-21.a 的推出再量。`tools/shape_penetration_report.py --push`。測試 `test_shaped_penetration_after_push_within_limit`（標記 slow，約 70 秒）。
- 量測數字：17 個體型 × 9 個動作 × 8 件衣服 = 1,224 組，全部 ≤ 中性 × 1.5 + 0.5 個百分點。最差 0.10%（BS_shoulder_width=−1、半蹲、卡其褲）。BS_thigh_girth=+1 的黑寬褲從 0.91% 降到 0。
- 問題與處理：無。A11（大腿 morph 不夠寬）在 runtime 已經被碰撞推出蓋掉，但仍保留在素材待修清單。
- 下一輪注意事項：T-14 只剩 T-14.b（胸圍，BLOCKED）。

---

## 2026-12-05  T-21.a 碰撞推出（numpy 參考版）  [x]（T-21.b 待做）
- 做了什麼：`tryon/collision.py`（numpy 參考版）：每次迭代在擺好姿勢的身體上找**精確最近面**，用面法線判斷，若 `dot(v−p, n) < d_min` 就推到 `p + d_min·n`；最多 4 次迭代，只重查被推過的頂點；`d_min = clamp(0.5·d0, 2 mm, 8 mm) + extra`（`extra` 給疊穿時加內層 ease，T-22 用）。`BodyFrame` 每幀建一次。`tryon/collision_eval.py` + `tools/collision_report.py`：9 個動作 × 8 件衣服的報表（多程序）。
- 演算法的取捨（試過 6 種）：只用靜止綁定 → 手肘仍有 1.3–2.1%；靜止時的 K 個鄰近三角形當候選（K 最多 64、半徑 12 cm）→ 0.95–1.8%；每幀用最近 k 個身體頂點的相鄰面當候選 → 0.04–0.15%，但會漏掉被拉長的面；精確最近面 + 平滑法線 → 0.11%；**精確最近面 + 面法線 → 0.042%**（採用）。殘留的 2 個點夾在膝蓋前方被 LBS 摺疊的一對相反面之間（見 D-11）。
- 量測數字：最差穿模 0.042%（半蹲，牛仔褲/卡其褲，各 2 個頂點）；其他 70 組都是 0。最差平均位移 0.63 mm（外套，手肘彎曲）。報表 72 組 5.6 秒（12 核）。numpy 版很慢（每幀每件約 0.2–0.5 秒），只當參考與測試真值；即時版是 T-21.b（Taichi）。
- 問題與處理：原驗收「= 0」改依 D-11（人工決定 ≤ 0.1%）。T-21 拆出 T-21.b（Taichi 版、numpy 差異 < 1e-5）。
- 下一輪注意事項：T-14.c 現在可以做了（用 `push_out` 後再跑體型穿模報表）。T-22 疊穿要用 `d_min_from_d0(d0, extra=內層 ease)`。

---

## 2026-12-05  T-20 綁定預處理  [x]
- 做了什麼：`tryon/binding.py`：`bind()` 每個衣服頂點 → 身體最近三角形、重心座標、最近點、沿面法線的靜止間距 `d0`；可限定可碰撞的面（鞋子只綁腳與小腿區域，`FOOTWEAR_REGIONS`，靠 T-13 的對照表）。
- 測試：`tests/test_binding.py`（8 件衣服：用重心座標重建的點與 trimesh 最近點差 < 0.5 mm；預處理 < 2 秒/件；重心座標合法）。
- 量測數字：每件 < 0.5 秒（含載入）。
- 問題與處理：鞋子有 4 個頂點跟兩個表面等距（距離差 < 1 µm），我們和 trimesh 各選一邊，最近點相距 3 mm。兩個答案都正確，所以測試對「平手」的點改成比較距離。

---

## 2026-12-05  T-15.a 素材快取與焊接  [x]（T-15.b 待 T-50）
- 做了什麼：`tryon/asset_cache.py`：`load_glb_cached`（`~/.cache/armirror/<sha1>.v1.npz`，可用 `ARM_CACHE_DIR` 覆寫；貼圖另存成檔案並延遲載入；sha1 依（路徑、大小、mtime）記憶；快取壞掉時自動重建；npz 最後才寫入，所以它存在就代表貼圖已經完整）。`weld_mesh(mesh, normal_angle_deg=0)`：預設嚴格比對（全部屬性相同才合併）；設定夾角時，法線在容差內就合併，法線與 morph 法線取平均，硬邊保留。`Texture.data` 改成延遲載入的屬性。
- 測試：`tests/test_asset_cache.py`（第二次載入 > 5 倍快，三個檔案各測 7 次取最佳；快取與原始內容逐項相同；內容變了 key 也會變；快取壞掉會重建；焊接後每個面的角點位置、UV、權重、morph 不變，法線在 30° 內；嚴格焊接只合併完全重複的頂點）。
- 量測數字：快取加速：靴子 18.6→3.2 ms（5.9×）、T 恤 11.4→1.4 ms（8.3×）、人體 10.9→1.2 ms（8.8×）。焊接（30°）：靴子 14,465→4,187、球鞋 12,925→3,858、T 恤 7,265→6,080。
- 問題與處理：鞋子是平面著色，同一位置的頂點法線幾乎都不同（中位數夾角 4°），morph 法線差值也帶雜訊。所以照字面的「法線相同才合併」完全不會減少頂點，因此加入夾角容差。靴子的加速倍數 5.9 比門檻高不多，在負載重的機器上測試可能不穩，到時候可以把貼圖以外的陣列改存成單一 buffer。
- 下一輪注意事項：T-15 拆出 T-15.b（golden 比對，依賴 T-50）。M1 剩下 T-14.b（BLOCKED）和 T-14.c（等 T-21）。下一個任務是 T-20。

---

## 2026-12-05  T-14.a 體型參數套用與量測  [x]（T-14.b [!]、T-14.c 待 T-21）
- 做了什麼：`core/shape_basis.py`（讀 body_shape_basis.json、`joint_offsets`、線性量測模型）；`Rig.with_rest_positions`（依新的關節位置重算局部平移與 IBM，支援整體縮放）；`tryon/shape.py`（`apply_shape`：頂點與法線 morph、關節位移、縮放、範圍檢查）；`tryon/measure.py`（6 個量測；切面寬度取「包含中心線的那一圈輪廓」，全部向量化）；`tools/shape_penetration_report.py`（8 個參數 ±1 × 9 個動作 × 8 件衣服，多程序平行）。`MeshProximity` 改寫：三角形上撒格點取樣，覆蓋半徑有上界，兩階段（kNN 先取上限，再做球形範圍查詢），結果仍然精確。
- 量測定義（用 `raw` 擬合出來的，寫在 `measure.py` 常數）：腰線 = spine_02 − 2.75 cm、臀線 = pelvis − 8.25 cm，都相對於（套用體型後的）關節，所以 BS_leg_length 抬高軀幹時量測線會跟著移動。
- 量測數字：17 個狀態（基準 + 8 參數 ±1），shoulder/leg/arm 誤差 0，waist 最大 2.33 mm，hip 最大 1.06 mm。chest 照字面定義差 117 mm（→ T-14.b）。穿模報表 1,224 組量測 33 秒（12 核）；最差的是 BS_thigh_girth=+1（見待人工決定）。最近點查詢：外套 9k 點 0.2 秒，跟 trimesh 一致（差 < 5e-7 m，從不比 trimesh 遠）。
- 問題與處理：T-14 拆成 a/b/c（PLAN 已更新，原驗收條件保留不動）。chest 試了 5 種定義都沒過，標 BLOCKED。穿模條件對純 LBS 不成立，延到 T-21 之後。
- 下一輪注意事項：T-15、T-20 可以開始。T-20 用新版 `MeshProximity`，建立 0.02 秒、9k 點查詢 0.2 秒，遠低於 2 秒門檻。

---

## 2026-12-05  T-13 區域編號對照表  [~]
- 做了什麼：`tryon/regions.py`：每個區域依「關節群組」累加蒙皮權重佔比，再用匈牙利演算法做一對一指派（區域 14、15 的主要關節都是 head，單純取最大值會重複）；檢查 `_l` 區域在 +X。`tools/make_region_map.py` 輸出 `assets_meta/region_map.json` 和 `assets_meta/region_map.png`（正面 + 背面上色圖，附圖例）。
- 結果：0 torso_upper、1 torso_lower、2/3 upperarm_l/r、4/5 lowerarm_l/r、6/7 hand_l/r、8/9 thigh_l/r、10/11 calf_l/r、12/13 foot_l/r、14 neck、15 head。
- 測試：`tests/test_regions.py`（16 個編號名稱都不重複、commit 的 json 等於重新推斷的結果、8 件衣服的 coverage 名稱都查得到、左右側正確、PNG 不是空白）。
- 問題與處理：推論 → 帽 T `_SIM_WEIGHT` > 0.6 的頂點在 neck/head 區域，也就是帽子。
- 下一輪注意事項：**[HUMAN] 請看 `assets_meta/region_map.png`**，確認每個顏色落在對應的身體部位；確認後把 json 裡的 `human_verified` 改成 true。

---

## 2026-12-05  T-12 LBS 蒙皮（numpy 參考版）  [x]
- 做了什麼：`tryon/skinning.py`（numpy LBS，位置 + 法線，全部向量化）；`tryon/geometry.py`（精確的網格最近點查詢 `MeshProximity`：三角形重心建 KD-tree，搜尋半徑逐步擴大直到能證明是最近；Ericson 點到三角形；焊接對照表；頂點法線；重心座標插值）；`tryon/metrics.py`（`signed_distance_to_mesh`、`penetration_fraction`）。dev 依賴加 `rtree`（MIT，trimesh 的最近點查詢需要，只用在測試比對）。
- 測試：`tests/test_skinning.py`（靜止姿勢輸出 = 輸入、9 個動作 × 人體與全部衣服都沒有 NaN、arms_up_160 兩手腕高於頭頂、單一關節剛體變換、穿模數字跟 ASSETS 表一致）；`tests/test_geometry.py`（與 trimesh 比對、三角形各區域、焊接後 5,462 頂點）。
- 量測數字（純 LBS，>1 mm 陷入）：elbows_flex_120：T 恤 1.68%（表 1.5）、帽 T 1.77%（1.7）、外套 2.58%（2.4）；half_squat：牛仔褲 0.46%、卡其褲 0.48%、黑寬褲 0.52%（約 0.5）；rest：外套 0.24% = 22 個領子頂點（A1）。全部在 ±0.5 個百分點內。
- 問題與處理：**重要，影響 T-20/T-21**。能重現 ASSETS 數字的方法是「在擺好姿勢的身體上找精確最近點，用面法線判斷符號」。SPEC 4.10 的「靜止姿勢綁定 + 插值法線」在手肘彎曲時只量到約 0.4%（T 恤）/ 0.6%（外套），褲子半蹲時量到 0%，大幅低估。原因：手肘彎曲時，衣服頂點真正陷入的是另一段手臂，而靜止綁定還指向原本的位置。所以 T-21 只靠靜止綁定推出，很可能達不到「陷入 > 2 mm 比例 = 0」（驗收用的應該是方法 A）。T-21 需要再加一道：對「綁定法判斷沒陷入、但實際陷入」的頂點用擺姿勢後的最近點處理，或改成每幀局部重新綁定。trimesh（無 process）把人體判定為非封閉，原因是 UV 接縫有重複頂點；焊接後就是封閉網格。
- 下一輪注意事項：碰撞相關的驗收一律用 `arm.tryon.metrics.penetration_fraction`（方法 A）量測。

---

## 2026-12-05  T-11 Rig 與 FK  [x]
- 做了什麼：`src/arm/core/quat.py`（`[w,x,y,z]`，可廣播：mul/rotate/conjugate/to_matrix/from_matrix/axis-angle/slerp/shortest_arc(含反向)/swing_twist/twist_angle/angle_between/random）。`src/arm/core/rig.py`：`Rig`（從 `tryon/assets.py` 移過來，因為 core 的 retarget 也要用；core 不能 import tryon）、拓撲順序、名稱↔索引、`from_ordered`（把 rom_poses/joints_v1 的順序轉成 skin 順序）、`fk()`（支援 dict 或 `(...,J,4)` 批次輸入，可加 root 變換，節點旋轉 = rest_r·q）、`skin_matrices`、`load_joints_json`、`load_rom_poses`。
- 測試：`tests/test_quat.py`（與 scipy 對照、各種往返）、`tests/test_rig.py`（world@ibm=I、FK 與 joints_v1 一致、父關係、8 件衣服的 rig 與人體逐項完全相同（atol=0）、兩種關節順序、批次 FK、arms_up 時手腕高於頭、骨長不變）。
- 量測數字：FK 與 joints_v1.json 最大差 0.060 mm（門檻 1 mm）；|world@ibm − I| 最大 3.5e-7（門檻 1e-5）。
- 問題與處理：`angle_between` 原本用 arccos，小角度時誤差約 4e-8 rad，改成 atan2 的寫法。節點 scale 是 0.99999994，所以骨長比較的容差設 1e-6。
- 下一輪注意事項：T-12 LBS 用 `rig.skin_matrices(rig.fk(q))`。下一個可做的任務：T-12、T-13、T-15。

---

## 2026-12-05  T-10 glTF 解析器  [x]
- 做了什麼：`src/arm/tryon/assets.py`：`read_accessor`（處理沒有 bufferView 的情況、byteStride、normalized 整數、sparse 替換、MAT4 column-major 轉換、越界檢查）；`Rig`（skin 順序的名稱、父索引、靜止 TRS `[w,x,y,z]`、IBM、armature 根變換，以及 `differences()` 比對）；`SkinnedMesh`（positions/normals/uv/faces/joints/weights(重新正規化)/weights_raw/morph 位置與法線/region(四捨五入)/sim_weight/material）；`Material` + `Texture`（PNG 原始 bytes，`decode()` 用 cv2）；`load_glb / load_body / load_garment(body_rig=…) / load_garment_index`。
- 測試：`tests/test_assets_gltf.py`。實際素材：人體 6,183 頂點、10,920 面、8 個 morph 都非零；sparse 解出的非零列數 ≤ sparse.count；T 恤 morph 非零；人體與 8 件衣服的權重總和誤差 < 1e-4；`_REGION` 四捨五入後是整數，人體是 0–15；三角面數等於 garment.json 的 `tri_count`；4 張 PNG 貼圖可解成 1024×1024。合成 glTF：byteStride 交錯排列、normalized u8/i16、sparse（有 base 與沒有 base）、越界。
- 量測數字：71 passed。
- 問題與處理（ASSETS.md 描述跟實際不同）：
  1. **sparse 用在人體，不是衣服**：人體 8 個 morph 中有 7 個用 sparse 儲存；8 件衣服全部是 dense。驗收要求的「T 恤 morph 非零」仍然成立；sparse 改用人體檔和合成資料驗證。
  2. **帽 T 的 `_SIM_WEIGHT` 最大到 1.0**（ASSETS.md 寫 0–0.6）：1,251 個頂點 > 0.6，都在區域 14/15（推測是帽子）。T-70 要注意：權重 1.0 代表軟約束權重 = 0，完全不受蒙皮目標拉回。
  3. 素材裡沒有任何 byteStride 或 normalized accessor（都用合成資料測）。
- 下一輪注意事項：T-11（Rig 與 FK）。armature 節點 `TRYON_RIG` 是單位變換，但 `Rig.root_transform` 已經保留它，FK 要乘上。

---

## 2026-12-05  T-04 依賴授權表  [x]
- 做了什麼：加入核心 runtime 依賴（numpy、scipy、mediapipe、taichi、pygfx、wgpu、rendercanvas、pygltflib），trimesh 放 dev group。`tools/check_licenses.py`：檢查 `arm` 的 runtime 依賴樹（評估 marker），授權依序取自 License-Expression → classifier → License 欄位 → dist-info 內 LICENSE 檔的內文；GPL/AGPL/非商用/研究限定就失敗，判斷不出來的也失敗（要人工確認後加進 `OVERRIDES`）。`--all` 檢查所有已安裝套件，`--markdown` 輸出表格。已加入 `make check`。DECISIONS 依賴表補上版本，並附 45 個套件的完整明細；新增 D-10（不另裝 opencv-python）。
- 測試：`tests/test_check_licenses.py`（分類規則 15 例、依賴樹範圍、實際環境通過）。
- 量測數字：runtime 45 個套件、全部已安裝 50 個套件，都通過。
- 問題與處理：mediapipe 帶入 `opencv-contrib-python`，所以不另裝 `opencv-python`（見 D-10）。certifi 是 MPL-2.0，判定為可商用。
- 下一輪注意事項：M0 完成。下一個任務是 T-10（glTF 解析器）。新增依賴後跑 `make licenses` 確認，並更新 DECISIONS 的明細表。

---

## 2026-12-05  T-03 模型下載工具  [x]
- 做了什麼：`tools/fetch_models.py` 從 `storage.googleapis.com/mediapipe-models` 下載固定版本（`/1/`，不用 `latest`）：pose_landmarker lite/full/heavy、selfie_multiclass_256x256。檢查大小與 sha256，先寫到 `.part` 暫存檔，驗證通過才換名。預設下載 full + 分割模型，`--pose all` 會下載三種姿態模型。
- 測試：`tests/test_fetch_models.py` 用 `file://` 網址，不需要網路。涵蓋：重複執行不重新下載、hash 不符時報錯且不留下檔案、壞掉的舊檔會被換掉、網址都是固定版本。
- 量測數字：lite 5.8MB、full 9.4MB、heavy 30.7MB、selfie 16.4MB，已實際下載驗證。
- 問題與處理：授權（兩者都是 Apache-2.0）查自 Hugging Face litert-community 鏡像頁上的 model card 摘要，Google 原始 PDF 原文沒有逐字讀到。已記入 DECISIONS。
- 下一輪注意事項：model card 列出的 out-of-scope 用途是監控和身分辨識，跟本產品無衝突。

---

## 2026-12-05  T-02 素材就位與驗證  [x]
- 做了什麼：`src/arm/tryon/manifest.py`（`expected_files / missing_assets / check_assets`，清單 = ASSETS.md 列出的人體檔案 + `index.json` 裡每件衣服 + 預期的 8 件衣服）；`tests/test_assets_present.py`。
- 量測數字：無。
- 問題與處理：無。素材已在 `assets/`。
- 下一輪注意事項：缺檔時 `MissingAssetsError` 會逐行列出缺的相對路徑。

---

## 2026-12-05  T-01 建立專案  [x]
- 做了什麼：`git init`；`pyproject.toml`（uv、Python 3.11、hatchling、`src/arm`）、`.python-version`、`Makefile`（check / test-fast / bench）、ruff 與 pytest 設定（marker：slow、gpu、m4，`--strict-markers`）、`.gitignore`；`src/arm/config.py`（dataclass，優先序：預設 < `config.toml` < `--set key=value`，未知 key 報錯）；CLI `arm-tryon`（`--config/--set/--source/--headless/--out/--sync/--print-config`，管線尚未實作時回傳 1）；`tools/bench.py` 佔位（T-80 實作）。
- 測試：`tests/test_project.py`（`--help` 回傳 0）、`tests/test_config.py`、`tests/test_layering.py`（AST 掃描 `arm/core` 不 import `arm.tryon`，含相對 import）。`make check` 綠，7 passed。
- 量測數字：無。
- 問題與處理：專案在 iCloud 同步的 Desktop，iCloud 會把 `.venv` 裡的 `.pth` 標成 hidden，Python 就會跳過它們，導致 `import arm` 失敗。處理方式：venv 實體放在 Desktop 以外的 `~/.local/share/venvs/armirror`，`.venv` 是指向它的 symlink（改名 `.venv.nosync` 無效，試過了）。重建 venv 時要保留這個做法，或把整個專案移出 iCloud 同步的資料夾。runtime 依賴目前為空，各任務需要時再加（先查授權、記到 DECISIONS）。
- 下一輪注意事項：T-02 素材已就位，直接寫 `tests/test_assets_present.py`。之後 T-03、T-04 也可開始。

## 2026-12-05  初始化
- 建立文件：CLAUDE.md、SPEC、ASSETS、PLAN、DECISIONS、LOOP_PROMPT。
- 素材已檢測（結果見 ASSETS.md）。
- 下一輪注意事項：從 T-01 開始。
