# 決策紀錄（DECISIONS）

已定案的決策不要推翻。要改的話在 PROGRESS「待人工決定」提出，由人工決定後在這裡追加新條目。

## 目前狀態（D-27 之後）
D-27 把專案改成 monorepo：`tracker/`（Python 追蹤服務）＋ `packages/com.armirror.tracking`（Unity 共用套件）＋ `apps/*`（Unity app）。Python 試穿渲染器 `arm.tryon` 已退役，以下條目依狀態分類：

| 狀態 | 條目 |
|---|---|
| 有效 | D-01、D-03、D-04、D-05、D-06、D-09、D-10、D-14、D-19（分工與傳輸；`tryon/` 的部分已退役）、D-20–D-26（現在是 `apps/dressing` 與共用套件的行為）、D-27 |
| 被取代 | D-02（全部用 Python → D-19）、D-07（Python 蒙皮與渲染 → D-19）|
| 隨 `arm.tryon` 退役，只留作歷史 | D-08（`assets/garments` 已移除；人體 glb 仍不改）、D-11、D-12、D-13、D-15、D-16（演算法仍是 Unity `ClothSolver` 的依據，fixture 已凍結）、D-17、D-18 |

## D-01 走即時 3D 路線，不用擴散模型做即時畫面
擴散模型（IDM-VTON、CatVTON、FASHN VTON 等）每張要好幾秒，無法即時跟動。即時畫面用「姿態追蹤 + 骨架驅動 3D 衣服 + 合成」，跟 ZERO10 的做法同一類。擴散模型只可能用在「拍照」功能（M9，預設關閉）。

## D-02 全部用 Python
runtime 不用 Unity/Godot/Unreal。重運算用 Taichi（Metal 後端）與 numpy，渲染用 pygfx（wgpu → Metal）。

## D-03 開發與目標平台
開發機：Mac M4 / 48GB。v1 目標也是 Apple Silicon Mac。不得在 runtime 引入只能跑 CUDA 的依賴。

## D-04 姿態與分割用 MediaPipe；rtmlib 為選配
MediaPipe 一套就有 33 點姿態、3D world 座標與人像分割，Mac 上 `pip install` 可用。MMPose 本體不用（mmcv 在 Apple Silicon 難裝、上游最後版本 v1.3.2 停在 2024 年），要用 RTMPose/RTMW 時走 rtmlib + onnxruntime。

## D-05 不用 SMPL 系列
SMPL/SMPL-X/MANO 非商用授權，且禁止用於訓練商用模型；輸出 SMPL 參數的 HMR 模型（HMR 2.0、TokenHMR、SMPLer-X、ROMP、HybrIK、WHAM 等）同樣不能用。本專案的人體與體型使用素材自帶的 `TRYON_BODY_v1`（CC0）與 `body_shape_basis.json`。需要更精細的人體模型時，候選是 Anny（Apache-2.0）或 MHR（Apache-2.0）。

## D-06 不用非商用授權的試穿模型
IDM-VTON、CatVTON、OOTDiffusion、StableVITON（CC BY-NC-SA）與基於 FLUX.1-dev 的模型都不得使用。拍照功能候選是 FASHN VTON v1.5（Apache-2.0），自架在雲端 GPU。

## D-07 蒙皮自己做，渲染器只畫靜態網格
pygfx 是否支援骨架蒙皮與 sparse morph target 不作為依賴。蒙皮、體型、碰撞、布料都在我們的程式中算好，每幀更新頂點緩衝。好處：渲染器可替換、所有變形都能 headless 測試。

## D-08 素材不改，問題在 runtime 修
`assets/` 為使用者提供的原始素材，程式不寫入。已知瑕疵（ASSETS.md A1–A10）用碰撞推出等 runtime 方法處理，同時記入素材待修清單交給美術。

## D-09 影像不出本機
相機影像與使用者照片只在本機處理。拍照功能（會上傳到自架端點）預設關閉，開啟需告知同意。

---

## D-10 不另外安裝 opencv-python
mediapipe 已依賴 `opencv-contrib-python`（Apache-2.0，功能是 opencv-python 的超集）。兩者都提供 `cv2` 模組，同時安裝會互相覆蓋，所以專案只用 mediapipe 帶入的這一套。

## D-11 碰撞後殘留穿模的容忍值（2026-12-05 人工決定）
T-21 原驗收是「陷入身體超過 2 mm 的頂點比例 = 0」。實作後只剩半蹲時兩條褲子各 2 個頂點（0.04%），位置在膝蓋前方：LBS 把身體三角形摺疊成法線相反的一對細長面，頂點夾在中間，沿哪個面的法線推都還在另一個面的內側。人工決定：**不追求歸零，容忍值定為 ≤ 0.1%**（陷入 > 2 mm 的頂點比例，每件衣服、每個動作分開算）。平均位移 < 3 mm 的條件不變。之後如果目視發現這類點造成明顯瑕疵，再處理摺疊面（例如偵測翻轉面時改用平滑法線）。

## D-12 Taichi 精度與 numpy 對照方式
Metal 只支援 float32。numpy 參考版是 float64。兩個不同的面幾乎等距（差約 1 µm）時，f32 和 f64 可能選到不同的面，推出方向就不同（實測 72 組裡只有 1 個頂點）。所以「numpy 與 Taichi 差異 < 1e-5 m」用 **Taichi CPU + float64** 驗證（必須完全一致）；Metal f32 另外驗證 ≥ 99.9% 的頂點一致，並且照樣通過 T-21 的穿模與位移條件。測試預設 `ARM_TI_ARCH=cpu`、`ARM_TI_FP=f64`（tests/conftest.py），正式執行預設 Metal f32。

## D-13 疊穿的處理順序與 A5 例外
每件衣服先各自對身體做碰撞推出（D-11）。外層的 d_min 加上內層在該區域的 ease。然後外層頂點再從姿勢後的內層表面推出，同樣的規則：gap 3 mm、只處理距內層 3 cm 以內的頂點、3 輪。內層面的朝外方向在靜止姿勢用「面中心到身體最近點」決定。推出套用在外層所有頂點，不限共同覆蓋區域：只限共同區域時，T 恤下襬綁在 torso_upper 會漏掉褲頭。試過、但沒採用的作法：
- 把內層頂點拉到外層下方：反而變差（1.3% → 2.7%）。
- 外套網格細分到 3 cm：沒有改善。
A5（帽 T 穿外套的領口）的檢查用例外表 `layering.EXCEPTIONS` 排除 neck 區域的光線。報表同時輸出排除前的 `pct_raw`。

## D-14 Retarget 的幾個定案
- **「有估計的骨頭」的定義**（T-40 驗收）：方向由 landmark 直接決定的線段，包括四肢、手（腕→食指根、小指根→食指根）、腳（腳跟→腳尖、腳跟→腳踝）、髖線、肩線、軀幹（髖中點→肩中點）、頸（肩中點→耳中點）、頭（耳線、耳中點→鼻）。軀幹彎曲怎麼分給 pelvis 和三節 spine、聳肩怎麼分給 clavicle 和胸腔，33 點看不出來，由 SPEC 4.5 的分配規則決定，不列入驗收。
- **手肘、膝蓋單軸**：鉸鏈軸取自 rom_poses（手肘局部 +X，膝蓋約 (−0.994, ±0.105, ±0.008)）。上臂、大腿的 twist 用封閉解：讓鉸鏈能剛好把子骨頭轉到目標方向（`hinge_twist`）。方程式病態時（r < 0.05–0.15）淡出：手臂改成不加 twist，腿改用腳尖方向當參考。
- **spine 位置對齊**：pelvis 依 SPEC 用髖線加軀幹向上方向，剩下的胸腔旋轉平均分成三節，再繞 spine_01 擺動，讓 spine_03 落在肩點推得的位置。頸部的基準點和鎖骨因此跟分配方式無關。
- **合成 fixture 的 spine 模型**改成「一個旋轉平均分到三節（世界座標）」，跟 retarget 的假設一致（rom_poses 的 twist_*_30 也是這樣做的）。三節各自獨立隨機的舊模型下，單根 spine 骨頭方向平均誤差 3.4°。這屬於看不出來的資訊，不是實作錯誤。

## D-15 程序間 ring buffer 與 watchdog（T-61）
- **同步方式用鎖，不用 seqlock**：`FrameRing` 每個 slot 一把鎖、header 一把鎖（`multiprocessing.Lock`，POSIX semaphore）。Apple Silicon 是 ARM 弱記憶體序，Python 沒有 memory fence，純 seqlock 不能保證另一個程序看到的寫入順序；semaphore 本身就是完整的 barrier。writer 永遠寫最舊的 slot，reader 讀最新的，slot ≥ 3 時兩者幾乎不會搶同一把鎖。
- **兩種模式**：即時（writer 不等待，`read_latest`，可以跳幀）、無損（headless 多程序；writer 等 reader，避免覆寫沒讀過的 slot，`read_next` 依序讀）。headless 多程序因此跟 `--sync` 幀幀一致。
- **watchdog**：程序 A 死掉，或 heartbeat 超過 1 秒沒更新（啟動期限 15 秒，涵蓋載入模型），就 kill 再重啟。無損模式重啟前先 `rewind_to_consumed`，丟掉已發布但還沒讀的幀，A 從下一個沒讀的幀重新開始（seq s 對應來源第 s−1 幀）。重啟後 pose tracker 從零開始，重啟點附近的姿態可能跟 sync 略有差異，這是可接受的。
- 濾波（One Euro）放在程序 B（SPEC 2），程序 A 只送原始 landmarks。

## D-16 PBD 布料解算（T-70）
- 粒子是衣服的全部頂點；`_SIM_WEIGHT = 0` 的頂點每個子步都直接放到「蒙皮加推出」後的目標位置（輸出也直接用目標值，不經浮點往返）；其餘頂點每子步以 `attach × (1 − w)` 拉回目標，`attach` 預設 0.1（0.3 時 T 恤拉伸較大，與目標的最大偏差 0.1 時約 27 mm）。
- 距離約束用**圖著色 Gauss-Seidel**：初始化時對邊做貪婪著色，同色的邊不共用頂點，所以同一色可以平行處理；一個子步依序跑完所有顏色。Jacobi 平均法每個頂點的修正要除以約 6 個鄰邊，加上每次迭代的 stiffness 公式，總修正量跟迭代次數無關，太軟。
- stiffness 依 Müller 2007 換算成每次迭代 `1 − (1 − k)^(1/iters)`，使「每個子步的有效 stiffness = `sim.stiffness`」，結果不受迭代次數影響。
- 碰撞直接沿用 T-21.b 的 `TaichiCollider`：粒子以 field 對 field 複製進 collider，不經 numpy；固定頂點的 d_min 設成 −1e9，永遠不會被推。
- 重力沿模型座標 −Y（人直立時就是世界的下方）；目標位置每幀跳動超過 0.25 m 就重設布料。

## D-17 使用者授權 Claude 決定的三件事（2026-12-05，使用者：「you decide」）
- **T-70.b 布料拉伸的量法**：拉伸改量「布料**額外增加**的伸長」：`max(0, |e| / max(rest, |e_target|) − 1)` 的 p95 < 10%。理由：
  - 素材的 LBS 本身就會把蒙皮目標拉長（T 恤下擺權重綁在大腿，抬腿和深蹲時目標拉伸 p95 49%），固定頂點依驗收又必須貼著目標，這部分布料無法負責；
  - 「相對於目標的絕對差」也不適用，因為布料往靜止長度回縮（這是我們要的行為）也會被算成誤差（21–42%）。
  - 原本以靜止長度為基準的拉伸仍保留成 regression lock，只作參考。
- **`_SIM_WEIGHT` 上限 0.6**（ASSETS 的規格範圍）：載入時 clamp。帽 T 的帽子是 1.0，完全沒有拉回力，會一路掉離衣服（10 幀內偏離目標 15→35 cm）；這是 runtime 素材修正，素材待修清單照列。
- **T-81.b**：「蒙皮 + 碰撞 p95 ≤ 5 ms」以**單獨執行**量測，6 ms 以內視為可容忍（比照 D-11 的「限縮到可容忍值」）。實測 p95 5.66 ms。剩下的主要是鞋的高面數頂點；鞋子碰撞代理之後如果需要再做。管線內跟渲染共用 GPU 造成的變慢，歸到整體延遲預算處理（T-83 / T-84 之後重新量）。
- **T-34 rtmlib 後端擱置**：MediaPipe（Apache-2.0）已經夠用；權重訓練資料的授權確認之前不引入。狀態維持 `[!]`，不影響 loop 結束條件。

## D-18 分割在工作解析度平滑、合成只算衣服範圍（T-83 / T-84）
- **分割**：模型照樣吃完整相機畫面。先縮小再送進模型會改變結果（256 px 時頭髮/臉 IoU 只有約 0.92），因為模型內部自己縮成 256×256 的取樣方式不同。改成只讀需要的三個通道（頭髮、臉、身體皮膚，零複製 view），用 INTER_LINEAR 縮到短邊 256（INTER_AREA 在非整數倍時反而更慢）後做 EMA、畫手部圓形、相加，最後只把遮擋遮罩放大一次。`Segmenter(work_size=None)` 保留舊的全解析度行為當作對照。
- **合成**：只在衣服 alpha 的 bounding box 加 margin 內運算；前景 EMA 以未模糊的遮罩在全畫面維護（`cv2.accumulateWeighted`），羽化在 ROI 內做。因為模糊是線性的，「EMA 後再模糊」等於「模糊後再 EMA」，`composite` 和 `composite_reference` 共用同一個狀態。陰影用半解析度模糊；前景羽化維持全解析度（半解析度會讓最大差到 14）。
- **拍照（T-90）**：`PhotoClient` 只用標準庫 urllib（不新增依賴）。送出前依序檢查：`photo.enabled`、本次訪客已同意、端點必須是 http(s)；任何一項不成立都在編碼影像和開連線之前就丟例外。結果只留在記憶體；設了 `save_dir` 才存檔，超過 `retention_h` 自動刪除。畫面上 P 拍照，第一次會出現同意畫面（Y / N）；畫面中沒人超過 5 秒就撤回同意，下一位要重新同意。

## D-19 改走「做法 A」：Python 核心 + Unity 前端（2026-12-05 使用者決定，取代 D-02 與 D-07 的渲染部分）
- **分工**：
  - Python（`src/arm/core/`）保留相機、姿態（MediaPipe）、分割、濾波、retarget、體型求解、ring buffer、監控。`core/` 維持純 Python，不 import `tryon/`，也不依賴任何 Unity 套件。
  - Unity（Unity 6 + URP）取代 `src/arm/tryon/` 的蒙皮、碰撞、布料、渲染、shader 合成、HUD/UI。`tryon/` 的 Python 實作保留作為 headless 參考與測試對照，不再是正式顯示路徑。
- **相機只由 Python 開啟**。畫面、姿勢、遮罩都帶同一個 ring buffer 的 `seq` 與時間戳，Unity 依 `seq` 配對，確保三者是同一幀。
- **傳輸格式**（細節在 M3/M4 實作時寫進 SPEC）：
  - 姿勢：localhost UDP，每幀一個 JSON 封包：`seq`、`t`（秒）、根節點位置、各關節局部旋轉。旋轉沿用專案慣例 `[w,x,y,z]`，位置單位公尺，都是 glTF 座標（右手、Y 上、面向 +Z、左側 +X）。Unity 端統一轉換：旋轉 `new Quaternion(x, -y, -z, w)`，位置 `(-x, y, z)`（glTFast 匯入時把 x 軸取反），並以往返測試驗證。
  - 畫面與遮罩：**檔案型 mmap** `/tmp/armirror.ring`（Python `np.memmap` 寫、C# `MemoryMappedFile.CreateFromFile` 讀）。不用 `multiprocessing.SharedMemory`：它在 macOS 底層是 POSIX `shm_open`，C# 的 `MemoryMappedFile` 在非 Windows 平台不能用名稱開啟。既有的 `FrameRing`（D-15）保留給 Python 行程之間使用。
- **鏡像**：仍只在最後顯示時套用一次（Unity 背景用 UV 翻轉、場景相機同步翻轉），追蹤與 retarget 一律在未鏡像的相機座標進行。
- **其他限制不變**：授權必須可商用、不用 SMPL 系列、影像只在本機處理（mmap 檔放 `/tmp`，不上傳）、`core/` 不 import `tryon/`、Python 新程式要有測試並通過 `make check`。
- **授權**：Unity Editor/Runtime 依 Unity 服務條款可商用（Personal 版有營收門檻，商用前確認方案）；glTFast（`com.unity.cloud.gltfast`）Apache-2.0。之後新增的 Unity 套件同樣列入下面的依賴表。

## D-20 Unity 前端的渲染設定（M5，2026-12-06）
- **人體只當遮擋體**：人體網格改用只寫深度的材質（ColorMask 0），不畫顏色。畫面上的人是相機畫面裡的使用者本人；人體只負責擋住衣服在身體後面或內部的部分（衣服背面、穿進身體的頂點）。這在載入時做（`OutfitBinder`），glb 不改（D-08）。
- **衣服共用人體骨架**：衣服的 SkinnedMeshRenderer 依骨頭名稱改指到人體的骨頭，一個姿勢驅動全部（ASSETS：所有 glb 的骨架、靜止姿勢、inverse bind matrix 完全相同）。
- **關掉 URP 的 SSAO**：範本帶的 ScreenSpaceAmbientOcclusion 會把看不見的人體深度算進去，在衣服邊緣產生暗邊，實測疑似也是畫面條紋的來源；AR 疊加不需要它，成本也省下。
- **Run In Background 開啟**：試衣鏡要在視窗失去焦點時繼續跑（也讓 Editor 的 Play 模式在背景更新，方便驗證）。
- **光源**暫時固定：平行光從相機這一側斜上方照向人。依相機畫面估計環境光（Python `LightEstimator` 的做法）之後再移植。

## D-21 換角色時的 retarget 放在 Unity：隱藏的 CC0 骨架逐骨轉移（2026-12-06）
- **背景**：新的測試角色是 MakeHuman 產生的 `avatar.fbx`（mixamorig 骨架，64 關節，A-pose）。Python 端的 retarget 輸出的是 CC0 骨架（TRYON_RIG_v1，22 關節）相對靜止姿勢的旋轉。
- **比較過的做法**：
  - (A) Unity 保留一副隱藏的 CC0 骨架接收 Python 的旋轉，再把姿勢轉到角色身上。Python 不變；換角色只動 Unity。
  - (B) Python 內建 CC0→mixamorig 對照表，直接輸出 mixamorig 旋轉。前端角色的靜止姿勢會漏進 `core/`，每換一個角色都要改 Python 和封包格式。
- **選 A**。轉移方法原本用 Unity 的 `HumanPoseHandler`（muscle space）：替 CC0 骨架在 runtime 建 Humanoid Avatar，然後 GetHumanPose → SetHumanPose。實測靜止姿勢的上臂方向就差 60.8°；把 root 轉 90°、180° 後誤差分別變成 97.9°、144.3°，隨機姿勢的中位數誤差 100–155°。原因是 runtime 建出的 Humanoid 參考姿勢和 A-pose 的 FBX 對不上，難以除錯，**所以放棄 muscle space**。
- **實際做法**（`AvatarDriver`）：22 個 CC0 關節 1:1 對應到 Unity HumanBodyBones。
  - 初始化時兩副骨架都在靜止姿勢。先把角色逐骨轉到和 CC0 同方向（以骨頭→子關節的方向為準），消掉 A-pose 和 CC0 靜止姿勢的差異。
  - 每幀對每根骨頭（root 相對的世界旋轉）：`target = (source · source_rest⁻¹) · target_aligned_rest`。
  - Root 位置和旋轉跟著 CC0。Hips 的高度用角色自己的值，兩者只差 1 cm。
- **精度**：EditMode 測試用 `pose_roundtrip.json` 的 6 個姿勢比對 10 條骨段的方向。手臂、腿、頸的誤差都是 0.0°。只有 pelvis→neck 跨過比例不同的整條脊椎，最大 4.3°。結果和 root 的 yaw 無關。
- **限制**：手指、臉沒有驅動，CC0 也沒有這些關節。角色手臂的扭轉分布跟 CC0 一樣集中在 upperarm／lowerarm，mixamorig 的 twist 骨不動。

## D-22 Unity 端的 PBD 布料（2026-12-06，使用者：「先沿用 PBD 做布料」）
- **沿用 D-16 的演算法**，用 Burst 在 CPU 上**單執行緒**跑（`ClothSolver`），不用 compute shader。理由：
  - 衣服只有數千個粒子，Burst 一幀約 1–1.5 ms（Play、M4、蒙皮 + 解算 + 寫 mesh）。
  - 蒙皮目標用 `BakeMesh` 在 CPU 上就拿得到，不用從 GPU 讀回。
  - 單執行緒依著色順序跑 Gauss-Seidel，結果和 Python 的「同色平行」完全相同，可以拿 Python 結果逐幀做 parity 測試：C# 和 Python 最大差 0.0005 mm。
  - 粒子數大很多時再改 compute shader。
- **粒子 = 依位置焊接的頂點**：glb、fbx 在 UV 接縫處會拆頂點，不焊接的話自由區的接縫會裂開。
- **沒有 `_SIM_WEIGHT` 的衣服從開口推權重**：除了最高的開口（領口），每個開口往內 `freeRings`（預設 4）圈的權重從 0.6 線性降到 0。適用於 MakeHuman 這類沒有布料權重的素材；有作者權重的衣服之後改讀權重（尚未接上）。
- **MakeHuman 角色不開碰撞**：MPFB 會刪掉衣服底下的皮膚，衣服內側沒有身體可以碰。碰撞功能保留（人體綁定在靜止姿勢時最近的三角形，`d_min = clamp(0.5·d0, 2, 8 mm)`，同 Python），只給衣服底下人體完整的情況用。這是對 Python 的簡化：Python 每幀重找最近三角形。
- **限制**：法線沿用蒙皮後的法線（同 Python），布料大幅擺動時光影會跟形狀有些不一致。

## D-23 Unity 的環境光由 Python 估計、放在姿勢封包裡（2026-12-06）
- **估計留在 Python**：`LightEstimator`（T-52）從 `tryon/lighting.py` 移到 `core/lighting.py`（純 numpy），tryon 只保留套用到 pygfx 的 `apply`。理由：
  - Python 本來就有完整的相機畫面；
  - Unity 不必再對整張貼圖做一次縮減（GPU 讀回或 compute）；
  - 之後其他產品也能共用。
- **傳輸**：姿勢封包多一個可選欄位 `light = [r, g, b, intensity]`（線性色、最亮通道為 1；強度相對 `ref_luma`，範圍 0.4–1.8；已經過 EMA 平滑）。協定版本仍是 1：舊的讀取端會忽略它，沒有這個欄位的封包也能解碼。`--no-light` 或 `bridge.light=false` 關閉。
- **套用**（`CameraLight`）：
  - 平行光顏色 = 估計色，強度 = `baseSun × intensity`（`baseSun` 預設取場景原本的強度）。
  - 環境光改成 Flat，值 = `baseAmbient × 色 × intensity`（`baseAmbient` 0.25，約等於原本 skybox 環境光的亮度）。
  - 顏色在線性空間算好後轉成 sRGB 再設定，因為 Unity 的 Light.color 是 sRGB。
  - 收到第一個估計之前場景維持原樣；L 鍵切換，關掉時還原。
- **和 Python 一樣用整張畫面**（`LightEstimator.update(rgb)`，不扣掉人），所以穿白衣服的人會讓估計偏亮。之後要扣掉人的話，分割結果已經在 `vision_step` 裡。

## D-24 Unity 的手勢選單、站位引導與 HUD（T-62，2026-12-06）
- **分工**：Unity 只收到旋轉，沒有 2D landmark。
  - Python 在封包放三個可選欄位，算法和 Python App 相同，都用未平滑的 landmark：
    - `hands`：可見手部中心，未鏡像的正規化畫面座標；
    - `facing`：是否面向鏡頭；
    - `hint`：站位提示代碼，以未鏡像畫面為準。
  - Unity 負責版面、停留確認、衣櫃、繪製。
  - **鏡像仍只在顯示端做一次**：Unity 依 `MirrorDisplay.mirror` 翻轉手的 x 座標，鏡像時也把 `move_left` 和 `move_right` 對調。
  - 協定版本仍是 1。
- **停留確認是 Python `DwellSelector` 的 C# 移植**（1 秒、150 ms 容忍斷訊、離開才能再觸發）。用 Python 產生的 `gesture_fixture.json`（停留、劃過、轉身、短暫斷訊、從一格換到另一格）逐幀比對觸發與進度，結果完全相同。
- **衣櫃用 CC0 的 8 件衣服**：Python 的衣櫃規則照搬，MakeHuman 角色當成另一種模式。
  - 選任何一件衣服就切到衣櫃模式：CC0 身體當深度遮擋體，衣服綁在它的骨架上（同 M5）。
  - A 鍵切回角色模式。
  - 初始服裝是白 T、牛仔褲、白球鞋；預設是角色模式。
- **按鍵依 SPEC 4.14**：←/→ 上衣、↑/↓ 褲子、S 鞋、O 外套、H HUD、F 全螢幕、Q 離開，另加 A 切換模式。**遮擋開關從 O 改成 X**（O 依 SPEC 是外套）；M 鏡像、L 光線不變。C（重新校正體型）在 Unity 端沒有體型功能，暫不提供。
- **提示文字沿用 Python 的英文**（`MESSAGES`）。
- **限制**：
  - CC0 衣服在 Unity 沒有布料，也沒有疊穿推出：外套套在帽 T 外面可能穿模。
  - 衣服縮圖是複製進 Unity 的 `reports/thumbnails`（T-63 產物）。

## D-25 新版衣櫃：單一骨架換裝、身體遮擋體、配件、新 UI（2026-12-06）
- **素材換新**：`armirror-avatar/out/` 的 15 套服裝（`outfits/*.fbx`）與 2 個配件檔（`accessories/acc_male.fbx`、`acc_female.fbx`）取代 Unity 裡舊的 CC0 衣服（`Models/Garments`、縮圖）和 D-21 的 `avatar.fbx`。
  - 那個資料夾不改；要重新生成就在那裡跑 `python3 make_wardrobe.py`。
  - FBX 匯入成 Humanoid。同性別的骨架與靜止姿勢逐點相同（實測 bind pose 差 0）。
  - `CopyFromOther` 會因為根節點名稱不同而失敗。改成每個檔各自 `CreateFromThisModel`：humanDescription 從 m01（男）或 f01（女）複製，只把骨架根節點名稱和內部的 `parentName` 換成該檔的名字。
  - 材質抽成 `.mat`（URP Lit）。貼圖對應從 `.glb` 的 JSON 解析（`Assets/Characters/material_textures.json`）。
- **每個性別一副骨架（host）**：場景裡 m01、f01 各一個實例，各帶一個 `AvatarDriver`（D-21），一次只啟用一個。
  - `DressingRoom` 在啟動時實例化全部 15 套，把每個 SMR 依骨頭名稱重綁到 host 的骨架上，刪掉檔案自己的骨架。
  - 衣服以（性別, 物件名）去重。依名稱分槽：上衣、下身、連身（suit/dress/overall）、鞋子（`Dressing.SlotOf`）。
  - 穿連身會清掉上衣和下身；穿上衣或下身會清掉連身，另一半自動補上。
- **兩個 host 在 Build 時就做 rest 對齊**：女性 host 一開始是停用的，`Awake` 要等第一次切性別才會跑，那時 CC0 骨架已經擺著即時姿勢，對齊會算錯（Play 時看到手臂垂下不跟）。
- **AvatarDriver 依身高等比例縮放角色**（`matchHeight`，預設開）：比例 = CC0 骨架與角色各自「頭到兩腳中點」的高度比。
  - CC0 骨架是 Python 追蹤用的尺寸；不縮放的話，較矮的角色（f01，比例 1.08）頭、手和配件會落在人的下方。
  - m01 的比例是 0.99。
  - 只縮放高度比例，肩寬等體型差異不處理（之後如有需要再做體型）。
- **身體遮擋體**：每套衣服的檔案裡都有 body，而 body 是被衣服遮住的部分刪掉後留下的。
  - 遮擋體只保留「所有穿著件的 body 都還留著」的三角形（以 bind pose 三角形重心在 0.5 mm 格子上當 key 取交集）。
  - 再去掉手部權重為主的三角形，畫成只寫深度（`ArmMirror/DepthOnly`）。
  - 頂點沿法線往內縮 `_Inset` = 4 mm，緩解緊身衣（f07）和身體的 z-fighting。
- **黑色手影的原因與修正**：舊版的身體遮擋體包含手。手在身體前方時，追蹤誤差會讓遮擋體的手在衣服上切出手形的洞，露出使用者自己的深色衣服。
  - 真的手本來就由相機前景遮罩（M5，頭髮 + 臉 + 手）處理，所以遮擋體不需要手。
- **配件**：重綁到同一個 host，材質複製一份並設 renderQueue 4001，畫在相機前景層（4000）之後。
  - 不這樣做，戴在臉上的眼鏡會被臉部前景遮罩蓋掉。
  - 模式循環：無 → 飾品（項鍊、手錶、手環、戒指、耳環）→ 眼鏡 → 帽子 → 手套 → 全部。
- **2D landmark 疊圖**：封包加可選欄位 `lm2d`（33 × [x, y, visibility]，未鏡像的正規化畫面座標，4 位小數）。Unity 的 P 鍵切換：
  - MediaPipe 的點與骨架線：藍色，visibility < 0.5 時紅色；
  - host 骨架投影：橙色。
  - 協定版本仍是 1。
- **新 UI（`MirrorUI`，取代 D-24 的 `OutfitMenu`、`Wardrobe`）**：
  - 頂部顯示造型名稱和這套的測試重點（`wardrobe_index.json` 的 `test`）。
  - 左欄是造型縮圖（每頁 4 個，上下翻頁）。
  - 右欄是性別、上衣、下身、鞋子、配件，每格顯示目前的值。
  - 全部用 `DwellSelector` 停留觸發，手部游標沿用 D-24。
  - 左下角一直顯示白色按鍵說明。
- **新按鍵（取代 D-24 / SPEC 4.14 在 Unity 端的按鍵）**：←/→ 造型、T 上衣、B 下身、S 鞋、G 性別、A 配件、P 姿態疊圖、H HUD、M 鏡像、X 遮擋、L 光線、F 全螢幕、Q 離開。
- **限制**：
  - 這些衣服沒有布料模擬（f03、f05 留給之後）。
  - suit 是一整件 mesh，不能拆上下。
  - 配件只貼合預設體型。

## D-26 體型貼合與露邊處理（2026-12-06，使用者：「先做體型貼合和露邊處理」）
- **目的**：角色比例固定時，使用者比角色寬、長或短的地方會露出自己的衣服（對照 ZERO10）。分兩部分處理：體型貼合讓虛擬衣服蓋住真人輪廓；露邊處理把剩下露出的真衣服換成背景。
- **長度在 Python 估計（`core/bodyfit.py`）**：
  - 用 MediaPipe 3D world landmark 量七段：半肩寬、上臂、前臂、半髖寬、大腿、小腿、軀幹（髖中點到肩中點）。左右取平均。
  - 只用面向鏡頭的幀，取最近 150 個樣本的中位數；人離開超過 2 秒就重置（換人）。
  - 單眼相機有尺度不確定性（placement 用骨架大小決定深度），所以只保留比例：`target = person / k`，`k = (軀幹 + 大腿 + 小腿)_person / (同)_rig`。每段比例限制在 0.8–1.25。
  - **MediaPipe 的點不是骨架的關節中心**：肩點偏內、腕點偏外，量 CC0 身體自己會得到 0.88 / 1.12 這種比例。所以先除以 `MP_BIAS[model]`：用 CC0 身體的渲染量出來的比例；"full" 取 600 幀 bench 影片的中位數，lite / heavy 取三張渲染圖的中位數。修正後 bench 影片每段都是 1.00。
  - Python 的 placement 骨架也換成這個比例（`fit_rig`，骨盆位置不動）。臉、手指、腳跟、腳尖的 landmark 偏移沿用原骨架（`fitted_model`），因為 `LandmarkModel` 是用 CC0 靜止姿勢的固定世界座標算這些偏移，關節移動後會錯。
- **寬度在 Python 量**：
  - 在 person 遮罩（1 − 背景機率，分割的工作解析度）上，量通過某點、垂直於軀幹或肢體軸的連續人像長度，用 placement 的深度換成公尺。
  - 軀幹寬（胸、腰、臀）只有在兩手都離開那段時才算；肢體寬（上臂、前臂、大腿、小腿）只有在長度小於該段 0.5 倍時才算，否則代表肢體貼著身體或另一條腿。
  - 寬度刻意包含真人的衣服，因為目標是讓虛擬衣服蓋住它。
  - 封包加可選欄位 `fit`（7 段長度）和 `girth`（7 個寬度，0 = 未量到），協定版本仍是 1。`--no-body-fit` 可關閉。
- **Unity 套用（`BodyFit`）**：
  - **長度**：子關節的 `localPosition` 沿父骨頭軸向縮放，父骨頭的 bindpose 也沿同一軸縮放，兩段之間的網格會跟著伸縮。
  - **寬度**：bindpose 在骨頭自己的座標系做垂直軸向的縮放，不會傳給子骨頭：`bindpose' = M·bindpose`，`M = G·I + (L−G)·a·aᵀ`。
  - host 上所有 SMR（衣服、遮擋身體、眼睛、配件）用同一個 M，所以層次不變。
  - 只改每個 SMR 自己的 mesh 複本，不動匯入的素材。
  - 寬度比例 = 真人寬 / 「目前穿著的虛擬衣服」在 bind pose 的正面寬，限制在 0.9–1.5。沒有衣服蓋住的部位（例如穿短褲時的小腿）不縮放。
  - 肩寬靠鎖骨長度調整，髖寬靠大腿根的側向偏移。
  - 軀幹的 L 會先除以實測的「脊椎鏈占軀幹長度的比例」，因為骨盆到大腿根、鎖骨到肩的偏移不在脊椎鏈上。
  - `HostFit` 必須在靜止姿勢下建立：BodyFit.Start 時兩個 host 都建好。
  - `AvatarDriver.anchorHips`：host 的 Hips 每幀放到 CC0 的 pelvis，也就是 Python 放置擬合骨架骨盆的位置。
- **手臂加寬上限（2026-12-06 追加）**：手臂寬度量到的是包含真人袖子的寬度，寬鬆的 MakeHuman 袖子再加寬 20–26% 後，舉手時看起來像翅膀。`BodyFit.armGirthMax` 預設 1.1，只限制上臂和前臂，軀幹和腿不受影響；W 鍵在這個上限和 `girthRange.y`（1.5）之間切換，HUD 顯示目前倍率。依據：比對影片中被以為是「袖子跟不上舉手」的畫面，量測後是仙人掌姿勢、袖子方向正確（Python retarget 對渲染真值 5–12°、Unity 轉移 0°、袖子對上臂 ≤ 2.5°、真人手肘重投影 18–40 px / 2700 px），問題是袖子寬度和肩膀變形。
- **露邊處理**：
  - ring 每格在 RGBA 之後加一個可選的 label 平面（分割工作解析度，channel 0 = person、1 = clothes，×255），標頭 64/68 是 label_w / label_h，slot flag 2 = 有 label。舊的讀取端只用 `slot_bytes` 當步距，不受影響，版本仍是 1。`bridge.labels` 可關閉。
  - Unity 的 `CameraBackground` 用 `Hidden/ArmMirror/PlateUpdate`，從沒有人的像素累積背景 plate（person 機率在 3×3 label texel 內最大值 ≤ 0.1；第一次看到時直接複製，之後以 rate 0.1 做指數平均；alpha = 看過空場景）。
  - `ArmMirror/LeakFill` 用和背景同一個四邊形，放在 Transparent−1，ZTest LEqual：只有虛擬角色（衣服加只寫深度的身體）前面沒有東西的像素才會通過。這些像素裡，相機看到衣服（clothes ≥ 0.35）、附近 40 px 內的深度貼圖有角色（16 個取樣點）、而且 plate 有值時，畫 plate。
  - 不需要另外畫角色遮罩，也不會有一幀延遲。離角色遠的地方不動，避免追蹤誤差把人擦掉。K 鍵切換。
  - `Graphics.Blit` 不在相機渲染流程裡，URP 的 view-projection 沒設定，所以 PlateUpdate 的頂點直接輸出 clip 座標（有測試檢查上下方向）。
- **限制**：
  - plate 只能從看過空場景的像素學到。使用者一直站著不動的位置要靠開機或換人時的空場景。
  - 分割是 256 寬的解析度：人離得遠時，細的部位（小腿）分不出來，就不會補。
  - 寬度只量正面，前後厚度用同一個比例。
  - 長度只依 MediaPipe 3D landmark，深度方向誤差較大，所以取長時間的中位數。

---

## D-27 Monorepo：追蹤服務 + 共用 Unity 套件 + 多個 app（2026-12-06，使用者決定）
- **使用者原話**：「把這 python 端的追蹤架構作為延伸，這專案會是一個 monorepo……我只要運行 python 端傳遞追蹤資料就好，app 部分就透過 unity 啟動，這樣就共用同個架構」；「不保留歷史，退役 tryon，一次一個 app，沿用 posture」；「app 可以先有 dressing 就好，其他 app 可以先留空資料夾」；「目前整個專案都可以重構，包含文件也能移除重構」。
- **結構**：
  - `tracker/`：Python uv 專案（套件名 `arm-tracker`）。`arm.core`（相機、姿態、分割、濾波、retarget、placement、體型貼合、光線、手勢、站位、封包、ring）與 `arm.service`（CLI `arm-tracker stream`）。`assets/body/`（追蹤骨架 glb、joints、rom_poses）、`fixtures/`、`models/`、`tools/`、`tests/` 都在裡面。
  - `packages/com.armirror.tracking/`：Unity 套件（asmdef `ArmMirror.Tracking`，namespace `ArmMirror`）。接收端與共用顯示：`PosePacket`、`PoseReceiver`、`PoseConvert`、`PoseApplier`、`FrameRingReader`、`CameraBackground`、`CameraLight`、`MirrorDisplay`、`AvatarDriver`、`DwellSelector`，shader `CameraBackground`、`CameraForeground`、`DepthOnly`、`PlateUpdate`、`LeakFill`，以及追蹤骨架 `Runtime/Models/Body/tryon_body_v1.glb`。測試 `ArmMirror.Tracking.Tests`。
  - `apps/<name>/`：各自獨立的 Unity 專案，用 `Packages/manifest.json` 的 `"com.armirror.tracking": "file:../../../packages/com.armirror.tracking"` 引用套件，並列在 `testables`。目前 `apps/dressing`（原 `/Users/mark/Unity/Postrue tracking`，asmdef 改名 `ArmMirror.Dressing`），`apps/face_tracking`、`apps/avatar_tracking` 是空資料夾。
- **一次只跑一個 app**：tracker 送到固定的 `127.0.0.1:50555` 與同一個 ring 檔（macOS 為 `/tmp/armirror.ring`，Windows 見 D-29），同時開兩個 app 會搶同一個 port。
- **協定 fixture 的正本在套件裡**：`packages/com.armirror.tracking/Tests/Editor/Fixtures/`（`pose_roundtrip.json`、`ring_fixture.bytes`），由 `tracker/tools/export_protocol_fixtures.py` 產生，Python 測試檢查是否過期，Unity 測試直接讀。`apps/dressing` 的 `cloth_fixture.json`、`gesture_fixture.json` 是凍結的（產生它們的 Python `ClothSim` 與手勢 fixture 程式已隨 tryon 移除）。
- **退役**：`arm.tryon`（Python 渲染、蒙皮、碰撞、布料、合成、視窗 App、拍照接口）、`core/bodyshape.py`、`core/shape_basis.py`、`core/monitor.py`、`core/shm.py`（行程間 ring 與 watchdog）、`assets/garments/`、`assets_meta/`、`body_shape_basis.json`、bench 與相關工具和測試。追蹤骨架改由新的 `core/rig_gltf.py` 讀取（只讀關節與 inverse bind matrix）。
- **移除的依賴**：taichi、pygfx、wgpu、rendercanvas、trimesh、rtree。runtime 依賴剩 mediapipe、numpy、pygltflib、scipy（`check_licenses.py` 28 個套件全部可商用）。
- **Git**：Unity 專案的歷史不搬進來（原 repo 留在 `/Users/mark/Unity/Postrue tracking`，驗證完可刪），posture 原本的歷史保留。`apps/dressing/.gitignore` 排除 Library、Temp、UserSettings；`apps/dressing/.gitattributes` 讓 `Assets/Characters/**` 的 fbx、png 走 Git LFS。
- **新增 app 的方法**：見 `docs/SPEC.md` §5。

## D-28 face_tracking 的基礎架構：臉部 landmark 另走一個 UDP port（2026-12-06，使用者：「face_tracking 先幫我擴充好基礎的架構，unity 運行就先有基礎的 2d landmark 功能」）
- **模型**：MediaPipe FaceLandmarker（`face_landmarker.task` float16/1：BlazeFace 短距離偵測 + Face Mesh V2 478 點 + Blendshape V2）。基礎版只用 2D 點，blendshape 不輸出。
- **只在 `--face` 時載入**：T-105 之後每幀只剩約 0.5 ms 餘裕，臉部模型的時間不能讓其他 app 一起付（沒有臉的畫面量到 1.7 ms；有臉時的耗時要用真相機量，bench 的 `face` 階段會記錄）。face_tracking 建議加 `--no-mask`，省下分割的時間。
- **另一個封包、另一個 port（50556）**：478 × 2 個座標放進姿勢封包會超過 8192 bytes；分開後姿勢封包格式完全不變，dressing 不受影響。`kind: "face"` 讓收錯 port 的封包被拒收。同一幀用 `seq` 對應。
- **Unity**：`FacePacket`、`FaceReceiver` 放共用套件（avatar_tracking 之後也可能要臉）；畫面顯示與點的繪製放 `apps/face_tracking`。app 專案從 dressing 複製 ProjectSettings 和 URP 設定，套件只留需要的（沒有 Burst、AI 套件、glTFast 由共用套件帶入）。
- **測試**：CC0 人體沒有五官、repo 裡沒有可用的真人臉部影像，所以實際偵測是 `[HUMAN]`（相機前看點是否貼在臉上）。自動測試涵蓋封包、串流接線（假的臉部模型）、模型載入、Unity 解析與座標對應。

## D-29 Windows 與 macOS 共用畫面 ring 的預設路徑規則（2026-12-07）
- macOS 維持 D-19 的 `/tmp/armirror.ring`，檔案模式 0600。
- Windows 沒有 `/tmp`。預設改為 `%LOCALAPPDATA%\armirror\armirror.ring`，和 .NET `Environment.SpecialFolder.LocalApplicationData` 是同一個目錄。Writer 會建立父目錄。`os.open` 的 0600 在 Windows 無效，檔案放在該使用者目錄。
- Unity 場景裡已經存的 `/tmp/armirror.ring`（或空字串）在開啟 ring 時換成該平台的預設，場景檔不用分平台。Inspector 裡其他路徑照用，而且必須和 `bridge.ring_path` 相同。
- 沒有新增依賴。協定版本不變。

## 依賴授權表
新增任何依賴前先確認授權可商用，記在這裡。Python runtime 的完整明細由 `cd tracker && uv run python tools/check_licenses.py --markdown` 產生。

### Python（`tracker/`）
| 套件 | 版本 | 用途 | 授權 | 備註 |
|---|---|---|---|---|
| mediapipe | 1.3.0 | 姿態、分割 | Apache-2.0 | 模型檔另記於下 |
| opencv-contrib-python | 5.1.0.95 | 相機、影像、solvePnP | Apache-2.0 | 由 mediapipe 帶入。**不另裝 opencv-python**（D-10） |
| numpy | 2.4.6 | 數值 | BSD-3-Clause（含 0BSD/MIT/Zlib/CC0 子元件） | |
| scipy | 1.17.1 | 數值、旋轉 | BSD-3-Clause | |
| pygltflib | 1.16.5 | 讀追蹤骨架 glb | MIT | |
| pytest, ruff | 9.2.0, 0.17.6 | 開發/測試 | MIT | dev group |
| hatchling | — | 建置後端 | MIT | 僅建置 |
| rtmlib、onnxruntime（選配） | 未安裝 | RTMPose/RTMW | Apache-2.0、MIT | 安裝時重新檢查權重的訓練資料授權 |

### Unity（`packages/`、`apps/`）
| 套件 | 版本 | 用途 | 授權 | 備註 |
|---|---|---|---|---|
| Unity 6（6000.6.12f1）+ URP 17.6.0 | — | app 渲染、合成、UI（D-19） | Unity 服務條款（可商用） | Personal 版有營收門檻，商用前確認方案 |
| glTFast（com.unity.cloud.gltfast） | 6.21.0 | 匯入追蹤骨架 glb | Apache-2.0 | 共用套件的依賴 |
| Input System | 1.20.1 | 鍵盤 | Unity Companion License | 共用套件的依賴 |
| Burst / Mathematics / Collections（com.unity.burst、mathematics、collections） | 2.0.0、1.4.0、6.6.0（packages-lock，2026-12-06） | dressing 的布料解算（D-22） | Unity Companion License（可商用，限 Unity 內使用） | 只在 `apps/dressing` |

| 模型/素材 | 授權 | 備註 |
|---|---|---|
| MediaPipe pose_landmarker lite/full/heavy（float16/1） | Apache-2.0 | 官方 model card「BlazePose GHUM 3D」（2021-04）。授權欄位查自 huggingface.co/litert-community/MediaPipe-PoseLandmarker-*（與 Google 檔案相同的鏡像）；Google 原始 PDF 原文未逐字核對。model card 的 out-of-scope：監控、身分辨識、攸關生命的決策；單人、4 m 內。sha256 寫在 `tools/fetch_models.py` |
| MediaPipe selfie_multiclass_256x256（float32/1） | Apache-2.0 | 官方 model card「Multiclass Segmentation」（2023-05），查證方式同上。類別：0 背景、1 頭髮、2 身體皮膚、3 臉部皮膚、4 衣服、5 其他（T-32 仍要從 metadata 驗證） |
| MediaPipe face_landmarker（float16/1，D-28） | Apache-2.0 | 標示查自 huggingface.co/litert-community/MediaPipe-FaceLandmarker（模型卡寫明與 Google GCS 檔案相同；授權引述其中附的 Google 模型卡 PDF：BlazeFace Short Range、Face Mesh V2、Blendshape V2）。Google 原始 PDF 原文未逐字核對，與 pose 模型同等級的查證。sha256 寫在 `tools/fetch_models.py` |
| TRYON_BODY_v1 | CC0 | Blender Studio Human Base Meshes v1.4.1 |
| MakeHuman system assets（`avatar.fbx` 的人體、衣服、鞋、眼睛、貼圖） | CC0 | 官方說明 system assets 為 CC0：https://static.makehumancommunity.org/about/license.html 、https://static.makehumancommunity.org/assets/assetpacks/index.html 。下載的 zip 裡沒有 LICENSE 檔，素材檔頭也沒寫授權。社群的部分眼睛材質包是 CC-BY，**未使用**。測試用素材，之後會換掉 |
| MPFB（MakeHuman Blender 外掛） | GPLv3 | 只是生成工具，在 `armirror-avatar/` 裡由 Blender 執行。GPL 不涵蓋它產生的輸出，也不進 runtime 或任何發佈物 |
| MakeHuman asset packs（`armirror-avatar/` 的 15 套服裝與配件用到的：system_assets、shirts01、pants01、skirts01、dress01、glasses01、hats01、gloves01） | CC0 | 各 pack 頁面標示 CC0（https://static.makehumancommunity.org/assets/assetpacks/index.html），zip 在 `armirror-avatar/downloads/`。D-25 起取代舊的 CC0 衣服和 `avatar.fbx` |
| `ACC_*` 配件（項鍊、手錶、手環、戒指、耳環） | 自有 | `armirror-avatar/` 的生成腳本以程式建模，無第三方素材 |
