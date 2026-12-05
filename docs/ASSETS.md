# 素材規格（Asset Contract）

使用者提供的素材放在 `assets/`（原始壓縮檔 `封存.zip` 解開後的內容）。本文件描述其格式，以及 2026-12-05 檢測時發現的瑕疵。**不要修改原始檔**；問題用 runtime 處理或記入「素材待修清單」。

## 目錄
```
assets/
  body/
    tryon_body_v1.glb        人體（碰撞體 / 遮擋體，不顯示顏色）
    joints_v1.json           骨架關節定義（22 個）
    rom_poses.json           9 個測試動作（關節旋轉）
    body_shape_basis.json    8 個體型參數的量測基準與變化量
    LICENSE_NOTE.md          人體來源與授權
  garments/
    index.json               衣服清單（id、slot、layer、預覽圖、glb 路徑）
    <garment_id>/
      garment.glb            衣服模型（已綁骨架）
      garment.json           衣服描述（寬鬆度、覆蓋區域、布料模擬參數…）
      preview.png            256×256 剪影預覽
```

## 人體 `tryon_body_v1.glb`
- 來源：Blender Studio「Human Base Meshes」v1.4.1 的 `GEO-body_male_realistic`，**CC0**（官方頁面已確認），可商用。
- 6,183 頂點 / 10,920 三角面；身高 1.75 m；A-pose（手臂下垂約 45°）；腳底 y = 0。
- **封閉網格（watertight）**，可直接做 inside/outside 判斷，適合當碰撞體。
- 無材質（只用於碰撞與深度遮擋，不繪製顏色）。
- 屬性：`POSITION, NORMAL, TEXCOORD_0, JOINTS_0, WEIGHTS_0, _REGION`。
- 每頂點最多 4 根骨頭影響，權重總和皆為 1。
- 8 個 morph target（體型參數），名稱在 `mesh.extras.targetNames`。

## 骨架 `TRYON_RIG_v1`（22 關節）
所有 glb（人體與每件衣服）共用**完全相同**的骨架：關節順序、靜止姿勢、inverse bind matrix 逐一比對差異為 0。所以 runtime 只需計算一次骨架矩陣，所有網格共用。

skin 內的關節順序（`JOINTS_0` 的索引依此順序）：
```
0 pelvis  1 spine_01  2 spine_02  3 spine_03
4 clavicle_l  5 upperarm_l  6 lowerarm_l  7 hand_l
8 clavicle_r  9 upperarm_r  10 lowerarm_r  11 hand_r
12 neck_01  13 head
14 thigh_l  15 calf_l  16 foot_l  17 ball_l
18 thigh_r  19 calf_r  20 foot_r  21 ball_r
```
注意：`joints_v1.json` 與 `rom_poses.json` 使用**另一種順序**（pelvis, spine_01..03, neck_01, head, clavicle_l, …）。一律用**名稱**對應，不要用索引。

階層：`pelvis → spine_01 → spine_02 → spine_03 → {neck_01 → head, clavicle_l → upperarm_l → lowerarm_l → hand_l, clavicle_r → …}`，`pelvis → thigh_* → calf_* → foot_* → ball_*`。

關節世界座標（靜止姿勢，glTF 座標，公尺）重點值：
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

`ball_*` 的 z 大於 `foot_*`，代表**角色面向 +Z**；`*_l` 在 +X。
**沒有**前臂/上臂扭轉骨、沒有手指骨。

## `rom_poses.json`
- `format` 欄位說明：`q` 是每個關節**相對於自身靜止姿勢、在自身局部座標**的旋轉，`[w,x,y,z]`；glTF 節點旋轉 = `rest_node_rotation * q`。
- 動作：`rest, arms_up_160, arms_forward_90, elbows_flex_120, leg_l_forward_45, half_squat, twist_l_30, twist_r_30, hug_chest_l`。
- 用途：蒙皮、碰撞、布料的回歸測試。

## `body_shape_basis.json`
- 8 個體型參數，範圍 [−1, 1]：`BS_shoulder_width, BS_chest, BS_waist, BS_hip, BS_belly, BS_arm_girth, BS_thigh_girth, BS_leg_length`。
- `measures`：6 個量測值（公尺）：`shoulder_width, chest_width, waist_width, hip_width, leg_length, arm_length`，定義在 `measure_definitions`。
- `base`：參數全 0 時的量測值。`delta[BS_x][measure]`：參數 +1 時該量測的變化量（近似線性）。`raw`：±1 實測值。
- `joint_delta_gltf[BS_x][joint]`：參數 +1 時關節靜止位置的位移（例如肩寬會把手臂關節往外移 2 cm、腿長會移動膝蓋與腳踝）。**套用體型參數時必須同時移動關節**，不然擺姿勢時衣服和身體會錯位。
- `BS_belly` 對 6 個正面量測的變化量都是 0（肚子是前後方向），單一正面相機估不出來 → runtime 固定為 0，或保留給手動調整。
- 正面量測無法區分 `BS_arm_girth`（delta 全 0）→ 同上處理。

## 衣服 `garment.glb`
- 每件一個或兩個 mesh（鞋子分左右兩個 mesh）。
- 屬性：`POSITION, NORMAL, TEXCOORD_0, JOINTS_0, WEIGHTS_0, _REGION, _SIM_WEIGHT`。
- 與人體相同的 8 個 morph target（名稱相同），體型變了衣服跟著變。
- **morph target 使用 sparse accessor 儲存**（accessor 沒有 bufferView，只有 `sparse`）。載入器必須支援，否則體型變形會讀成 0。
- 材質：PBR，`baseColor`、`metallicRoughness`（ORM：R=AO、G=roughness、B=metallic，B 通道實測為 0）、`normal`、`occlusion` 貼圖，皆 1024×1024 PNG；`metallicFactor=1.0` 但貼圖 B=0，最終金屬度為 0；`doubleSided=true`；`alphaMode=OPAQUE`。
- `_REGION`：float scalar，值為區域編號（實測人體有 0–15）。**編號與名稱的對照表沒有提供**，見下方 T-13 任務。值可能有浮點誤差（例如 3.0000002），使用前四捨五入成整數。
- `_SIM_WEIGHT`：0–0.6 的 float，0 = 完全跟骨架、越大越交給布料模擬。例如 T 恤約 17% 頂點 > 0，最大 0.4。

### `garment.json` 欄位
| 欄位 | 說明 |
|---|---|
| `id`, `version`, `rig` | `rig` 必須是 `TRYON_RIG_v1` |
| `slot` | `top` / `bottom` / `outer` / `footwear` |
| `layer` | 疊穿順序：footwear 0、bottom 1、top 2、outer 3（數字越大越外層） |
| `ease_m` | 標示的平均寬鬆度（公尺）；實測與網格相符 |
| `coverage` | 覆蓋的身體區域名稱（例如 `torso_upper`, `upperarm_l`） |
| `sim` | `{enabled, stiffness, damping}`；`enabled=false` 的衣服不做布料模擬 |
| `fabric`, `color` | 布料類型、主色（hex） |
| `tri_count` | 三角面數 |
| `license`, `author`, `template`, `params` | 素材資訊；目前 `license="internal"`、`author="blender-mcp"` |

### 衣服清單與檢測數字
| id | slot | 三角面 | 檔案 | 實測間距中位數 | sim |
|---|---|---|---|---|---|
| top_tee_white_01（長袖） | top | 9,384 | 4.2 MB | 19 mm | ✅ |
| top_hoodie_grey_01（帽子是戴起來的） | top | 11,422 | 4.9 MB | 34 mm | ✅ |
| outer_jacket_navy_01 | outer | 9,986 | 4.5 MB | 53 mm | ❌ |
| bottom_jeans_blue_01 | bottom | 6,392 | 3.0 MB | 14 mm | ❌ |
| bottom_trousers_beige_01 | bottom | 6,144 | 3.1 MB | 14 mm | ❌ |
| bottom_trousers_black_01（寬褲） | bottom | 6,144 | 2.9 MB | 32 mm | ✅ |
| shoe_sneaker_white_01 | footwear | 12,718（兩隻） | 8.5 MB | 9 mm | ❌ |
| shoe_boot_brown_01 | footwear | 14,246（兩隻） | 8.9 MB | 9 mm | ❌ |

## 已知瑕疵（2026-12-05 檢測，純線性混合蒙皮、未做碰撞修正）
「穿模」= 衣服頂點在身體表面內側超過 1 mm。

| # | 問題 | 數據 | runtime 對策 | 素材端修正（記入待修清單） |
|---|---|---|---|---|
| A1 | 外套立領 22 個頂點綁在 `head` | 所有動作都陷入脖子約 10 mm | 碰撞推出（T-21）可以蓋掉 | 改綁 `neck_01` / `spine_03` |
| A2 | 手肘彎 120° 袖子塌陷 | 陷入比例：T 恤 1.5%、帽 T 1.7%、外套 2.4%；最深 51 mm | 碰撞推出 | 手肘加密網格、調權重 |
| A3 | 半蹲時膝蓋 | 三條褲子約 0.5% 頂點，約 30 mm，寬褲最深 57 mm | 碰撞推出 | 膝蓋加密、調權重 |
| A4 | 球鞋鞋口卡腳踝 | 所有動作約 12 mm | 碰撞推出 | 鞋口幾何外推 |
| A5 | 外套疊帽 T 的領口 | 靜止姿勢 0.2% 光線檢測點內層穿出外層 | 疊穿時內層領口區域縮小或隱藏 | 外套領口加大 |
| A6 | 鞋子頂點未焊接 | 頂點數 ≈ 三角面數 × 2；左右腳各存一套貼圖 | 載入時可選擇焊接頂點（UV 相同才合併） | 焊接、左右共用材質 |
| A7 | 整包 40 MB、貼圖全 PNG | — | 載入時快取成 `.npz` + 降階貼圖（可選） | 底色改 JPEG/WebP |
| A8 | 鞋底低於腳底 3 cm（y = −0.03） | — | 擺放到地面時加偏移 | — |
| A9 | 無前臂扭轉骨 | 手腕翻轉會糖果紙扭曲 | 不估前臂 roll（固定 0） | 之後可加 twist bone |
| A10 | 預覽圖是無打光剪影 | — | 用自己的渲染器產生選單縮圖（T-63） | — |

在套用 ±1 的單一體型參數時，靜止姿勢穿模都 < 1%（最差：黑色寬褲 `BS_thigh_girth=+1` 0.91%）。
靜止姿勢下 T 恤/牛仔褲、帽 T/卡其褲、外套/黑褲的疊穿沒有內層穿出外層。
