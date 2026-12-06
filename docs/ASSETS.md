# 素材規格

三類素材：
1. tracker 用的**追蹤骨架**；
2. app 用的 **Unity 角色**；
3. dressing 的**衣櫃**。

原始檔不改；問題在載入時修，或記到 `docs/PROGRESS.md`。

## 1. 追蹤骨架 `TRYON_RIG_v1`（`tracker/assets/body/`）

這是 tracker 與所有 app 之間的中介骨架：封包裡的旋轉都是這副骨架的。app 要驅動別的角色時，用 `AvatarDriver` 轉過去（D-21）。

| 檔案 | 內容 |
|---|---|
| `tryon_body_v1.glb` | 人體與骨架。tracker 只讀骨架（`core/rig_gltf.py`）；Unity 的同一份在 `packages/com.armirror.tracking/Runtime/Models/Body/`（`PoseApplier` 用，畫成看不見） |
| `joints_v1.json` | 22 個關節的定義 |
| `rom_poses.json` | 9 個測試動作（每個關節相對自己靜止姿勢的局部旋轉 `[w,x,y,z]`） |
| `LICENSE_NOTE.md` | 來源與授權 |

- 來源：Blender Studio「Human Base Meshes」v1.4.1 的 `GEO-body_male_realistic`，**CC0**。
- 身高 1.75 m，A-pose（手臂下垂約 45°），腳底 y = 0。glTF 慣例：Y 上、公尺、面向 +Z、左側在 +X。
- glb 和 Unity 套件裡的那份必須相同。要換骨架時兩邊一起換，並重新產生協定 fixture。

skin 的關節順序（`JOINTS_0` 用這個順序）：
```
0 pelvis  1 spine_01  2 spine_02  3 spine_03
4 clavicle_l  5 upperarm_l  6 lowerarm_l  7 hand_l
8 clavicle_r  9 upperarm_r  10 lowerarm_r  11 hand_r
12 neck_01  13 head
14 thigh_l  15 calf_l  16 foot_l  17 ball_l
18 thigh_r  19 calf_r  20 foot_r  21 ball_r
```
`joints_v1.json` 與 `rom_poses.json` 用的是**另一種順序**；封包也帶 `names`。一律用**名稱**對應，不要用索引。

階層：`pelvis → spine_01 → spine_02 → spine_03 → {neck_01 → head, clavicle_* → upperarm_* → lowerarm_* → hand_*}`，`pelvis → thigh_* → calf_* → foot_* → ball_*`。

靜止姿勢的關節世界座標（公尺）：
| 關節 | 位置 |
|---|---|
| pelvis | (0, 0.9146, 0) |
| spine_03 | (0, 1.294, −0.038) |
| head | (0, 1.574, −0.023) |
| upperarm_l | (0.198, 1.414, −0.014) |
| lowerarm_l | (0.368, 1.223, −0.016) |
| hand_l | (0.521, 1.078, 0.046) |
| thigh_l | (0.129, 0.885, 0) |
| calf_l | (0.135, 0.499, −0.045) |
| foot_l | (0.179, 0.080, −0.076) |
| ball_l | (0.236, 0.020, 0.063) |

`ball_*` 的 z 大於 `foot_*`，所以角色面向 +Z。**沒有**前臂/上臂扭轉骨、手指骨，所以 tracker 不估前臂 roll，也不送手指。

## 2. Unity 角色（所有 app）

要給 `AvatarDriver` 驅動的角色：
- 匯入成 **Humanoid**（Avatar 有 Hips、Spine、Chest、UpperChest 或其中一部分、Neck、Head、Shoulder、UpperArm、LowerArm、Hand、UpperLeg、LowerLeg、Foot、Toes）。22 根追蹤骨頭依 HumanBodyBones 1:1 對應；角色缺的骨頭會略過。
- 靜止姿勢是 A-pose 或 T-pose 都可以：初始化時會逐骨對齊追蹤骨架的靜止方向。
- 手指、臉、twist 骨不會被驅動。
- 授權必須可商用，記在 `docs/DECISIONS.md` 的素材表。
- 只當遮擋體的身體網格改用 `ArmMirror/DepthOnly`（只寫深度）。

## 3. dressing 衣櫃（`apps/dressing/Assets/Characters/`）

由 `../armirror-avatar/`（MakeHuman MPFB，在 Blender 裡執行）產生。**那個資料夾不改**；要重新生成在那裡執行 `python3 make_wardrobe.py`，再把 `out/` 的檔案匯入。

| 路徑 | 內容 |
|---|---|
| `Outfits/*.fbx` | 15 套造型：男 m01–m08、女 f01–f07。每個檔有完整骨架（mixamorig）、body（被衣服蓋住的部分已刪）、低模、衣服、鞋 |
| `Accessories/acc_male.fbx`、`acc_female.fbx` | 配件：飾品（項鍊、手錶、手環、戒指、耳環）、眼鏡、帽子、手套 |
| `Materials/`、`Textures/` | URP Lit 材質與貼圖；對應寫在 `material_textures.json` |
| `Previews/` | 造型縮圖 |
| `wardrobe_index.json` | 每套的名稱、種類、測試重點（`test`）、物件、身高、網格面數 |

- 同性別的骨架與靜止姿勢逐點相同（m01、f01 是 host，D-25）。
- FBX 與 png 走 Git LFS（`apps/dressing/.gitattributes`）。
- 授權：MakeHuman system assets 與 asset packs 為 CC0；配件是程式建模（自有）。見 `docs/DECISIONS.md` 素材表。

已知限制：
- suit 是一整件網格，不能拆上下。
- 衣服沒有作者給的布料權重：`GarmentCloth` 從開口推權重。
- MPFB 刪掉了衣服底下的皮膚，所以布料不開碰撞（D-22）。
- 配件只貼合預設體型。
- m01 的前臂長度比例在體型貼合時常被夾到下限（MakeHuman 前臂比 CC0 長，D-26）。
