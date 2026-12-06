using System;
using System.Collections.Generic;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>
    /// D-25: outfit switching on one skeleton per gender with the armirror-avatar wardrobe, the
    /// occluder body, accessories, and the gesture menu logic (DwellSelector parity with Python).
    /// </summary>
    public class DressingTests
    {
        const string Outfits = "Assets/Characters/Outfits/";
        const string GestureFixture = "Assets/ArmMirror/Tests/Editor/gesture_fixture.json";
        const string BodyPath = "Packages/com.armirror.tracking/Runtime/Models/Body/tryon_body_v1.glb";
        const string PoseFixture = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/pose_roundtrip.json";

        // ------------------------------------------------------------------ pure logic

        [Test]
        public void SlotsFromItemNames()
        {
            Assert.AreEqual(Dressing.Full, Dressing.SlotOf("male_casualsuit06"));
            Assert.AreEqual(Dressing.Full, Dressing.SlotOf("toigo_halter_dress_knee_length"));
            Assert.AreEqual(Dressing.Full, Dressing.SlotOf("female_sportsuit01"));
            Assert.AreEqual(Dressing.Top, Dressing.SlotOf("toigo_turtleneck_halter_top"));
            Assert.AreEqual(Dressing.Top, Dressing.SlotOf("namuhekam_male_polo_shirt"));
            Assert.AreEqual(Dressing.Bottom, Dressing.SlotOf("cortu_jeans_shorts"));
            Assert.AreEqual(Dressing.Bottom, Dressing.SlotOf("toigo_long_full_skirt"));
            Assert.AreEqual(Dressing.Footwear, Dressing.SlotOf("shoes05"));
        }

        [Test]
        public void SeparatesSwapIndependentlyAndFullPiecesReplaceBoth()
        {
            var d = new Dressing(new[] { "male_casualsuit06", "shoes06", "namuhekam_male_polo_shirt", "cortu_jeans_shorts",
                                         "toigo_fisherman_sweater", "cortu_cargo_pants", "shoes05" });
            d.WearOnly(new[] { "namuhekam_male_polo_shirt", "cortu_jeans_shorts", "shoes05" });
            Assert.AreEqual("toigo_fisherman_sweater", d.Cycle(Dressing.Top));  // only the top changes
            Assert.IsTrue(d.IsWorn("cortu_jeans_shorts"));
            Assert.AreEqual("cortu_cargo_pants", d.Cycle(Dressing.Bottom));
            Assert.IsTrue(d.IsWorn("toigo_fisherman_sweater"));
            Assert.AreEqual("male_casualsuit06", d.Cycle(Dressing.Top));  // tops, then one-piece suits
            Assert.IsNull(d.Worn[Dressing.Top]);
            Assert.IsNull(d.Worn[Dressing.Bottom]);
            Assert.AreEqual("cortu_jeans_shorts", d.Cycle(Dressing.Bottom));  // suit off, a top comes back
            Assert.IsNull(d.Worn[Dressing.Full]);
            Assert.AreEqual("namuhekam_male_polo_shirt", d.Worn[Dressing.Top]);
            CollectionAssert.AreEqual(new[] { "shoes05", "cortu_jeans_shorts", "namuhekam_male_polo_shirt" }, d.Outfit);
        }

        [Serializable] class JTile { public string id; public float x0, y0, x1, y1; }
        [Serializable] class JFrame { public double t; public float[] hands; public bool facing; public string trigger, progress_id; public float progress; }
        [Serializable] class GFixture { public double dwell_ms, grace_ms; public JTile[] tiles; public JFrame[] frames; }

        [Test]
        public void DwellSelectorMatchesPythonFrameByFrame()
        {
            var fx = JsonUtility.FromJson<GFixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(GestureFixture).text);
            var tiles = new List<Tile>();
            foreach (var t in fx.tiles) tiles.Add(new Tile(t.id, t.x0, t.y0, t.x1, t.y1));
            var sel = new DwellSelector(tiles, fx.dwell_ms, fx.grace_ms);
            var fired = new List<string>();
            for (int i = 0; i < fx.frames.Length; i++)
            {
                var f = fx.frames[i];
                var hit = sel.Update(f.hands, f.facing, true, f.t);
                Assert.AreEqual(string.IsNullOrEmpty(f.trigger) ? null : f.trigger, hit, $"trigger at frame {i}");
                Assert.AreEqual(string.IsNullOrEmpty(f.progress_id) ? null : f.progress_id, sel.ProgressId, $"progress tile at frame {i}");
                Assert.AreEqual(f.progress, sel.Progress, 1e-5f, $"progress at frame {i}");
                if (hit != null) fired.Add(hit);
            }
            CollectionAssert.AreEqual(new[] { "top_a", "bottom_a", "top_b" }, fired);
        }

        [Test]
        public void HintsSwapLeftRightOnlyWhenMirrored()
        {
            Assert.AreEqual("move_right", MirrorUI.MirrorHint("move_left", true));
            Assert.AreEqual("move_left", MirrorUI.MirrorHint("move_left", false));
            Assert.AreEqual("too_far", MirrorUI.MirrorHint("too_far", true));
            Assert.IsNull(MirrorUI.MirrorHint("", true));
            Assert.AreEqual("M05 polo shorts", MirrorUI.Pretty("m05_polo_shorts"));
        }

        // ------------------------------------------------------------------ with the assets

        GameObject _male, _female, _host;
        DressingRoom _room;

        void MakeRoom()
        {
            _male = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "m01_tee_jeans.fbx"));
            _female = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "f01_tee_jeans.fbx"));
            _host = new GameObject("room");
            _room = _host.AddComponent<DressingRoom>();
            _room.maleHost = _male;
            _room.femaleHost = _female;
            foreach (var g in AssetDatabase.FindAssets("t:Model", new[] { "Assets/Characters/Outfits" }))
                _room.outfitPrefabs.Add(AssetDatabase.LoadAssetAtPath<GameObject>(AssetDatabase.GUIDToAssetPath(g)));
            foreach (var g in AssetDatabase.FindAssets("t:Model", new[] { "Assets/Characters/Accessories" }))
                _room.accessoryPrefabs.Add(AssetDatabase.LoadAssetAtPath<GameObject>(AssetDatabase.GUIDToAssetPath(g)));
            foreach (var g in AssetDatabase.FindAssets("t:Texture2D", new[] { "Assets/Characters/Previews" }))
                _room.previews.Add(AssetDatabase.LoadAssetAtPath<Texture2D>(AssetDatabase.GUIDToAssetPath(g)));
            _room.index = AssetDatabase.LoadAssetAtPath<TextAsset>("Assets/Characters/wardrobe_index.json");
            _room.occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _room.Build();
        }

        [TearDown]
        public void TearDown()
        {
            foreach (var o in new Object[] { _host, _male, _female }) if (o != null) Object.DestroyImmediate(o);
        }

        static List<string> Active(GameObject host)
        {
            var r = new List<string>();
            foreach (var s in host.GetComponentsInChildren<SkinnedMeshRenderer>(false))
                if (s.enabled && !s.name.EndsWith("occluder body")) r.Add(s.name.Substring(s.name.IndexOf('.') + 1));
            return r;
        }

        [Test]
        public void BuildsTheWardrobeOnTwoSkeletons()
        {
            MakeRoom();
            Assert.AreEqual(15, _room.Looks.Count);
            Assert.AreEqual(8, _room.Looks.FindAll(l => l.gender == "m").Count);
            Assert.IsTrue(_room.Looks.TrueForAll(l => l.preview != null && l.test.Length > 0), "previews and tests");
            // every renderer on a host skins with that host's bones
            foreach (var host in new[] { _male, _female })
                foreach (var smr in host.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                    foreach (var b in smr.bones) Assert.IsTrue(b.IsChildOf(host.transform), $"{smr.name}: {b.name}");
            Assert.AreEqual("m01_tee_jeans", _room.CurrentLook.name);
            CollectionAssert.AreEquivalent(new[] { "male_casualsuit06", "shoes06", "low-poly" }, Active(_male));
            Assert.IsFalse(_female.activeSelf);
        }

        [Test]
        public void M05SeparatesSwapTopAndBottomIndependently()
        {
            MakeRoom();
            _room.WearLook(_room.Looks.Find(l => l.name == "m05_polo_shorts"));
            CollectionAssert.AreEquivalent(new[] { "namuhekam_male_polo_shirt", "cortu_jeans_shorts", "shoes05", "low-poly" }, Active(_male));
            _room.CyclePart(Dressing.Bottom);
            var after = Active(_male);
            Assert.Contains("namuhekam_male_polo_shirt", after, "top kept");
            Assert.IsFalse(after.Contains("cortu_jeans_shorts"), "bottom changed");
            _room.CyclePart(Dressing.Top);
            Assert.IsFalse(Active(_male).Contains("namuhekam_male_polo_shirt"), "top changed");
        }

        [Test]
        public void OccluderKeepsOnlySkinEverySourceKeptAndNoHands()
        {
            MakeRoom();
            _room.WearLook(_room.Looks.Find(l => l.name == "m05_polo_shorts"));  // bare legs: lots of skin
            int shorts = _room.OccluderTriangles;
            _room.WearLook(_room.Looks.Find(l => l.name == "m01_tee_jeans"));
            int jeans = _room.OccluderTriangles;
            Assert.Greater(shorts, jeans, "long trousers remove the leg skin");
            // mixing m05's polo with m01's suit removed? a mix keeps the intersection
            _room.WearLook(_room.Looks.Find(l => l.name == "m05_polo_shorts"));
            _room.CyclePart(Dressing.Bottom);  // a bottom from another file
            Assert.LessOrEqual(_room.OccluderTriangles, shorts);
            // no triangle of the occluder is entirely on hand bones
            var occ = _male.transform.Find(_male.name + " occluder body").GetComponent<SkinnedMeshRenderer>();
            var mesh = occ.sharedMesh;
            var bw = mesh.boneWeights;
            var t = mesh.triangles;
            int hand = 0;
            for (int i = 0; i < t.Length; i += 3)
                if (occ.bones[bw[t[i]].boneIndex0].name.Contains("Hand") && occ.bones[bw[t[i + 1]].boneIndex0].name.Contains("Hand") &&
                    occ.bones[bw[t[i + 2]].boneIndex0].name.Contains("Hand")) hand++;
            Assert.AreEqual(0, hand, "hand triangles must not occlude (camera mask does)");
            Assert.AreEqual(0.004f, occ.sharedMaterial.GetFloat("_Inset"), 1e-6f);
        }

        [Test]
        public void GenderSwitchAndAccessories()
        {
            MakeRoom();
            _room.ToggleGender();
            Assert.AreEqual("f", _room.Gender);
            Assert.IsTrue(_female.activeSelf);
            Assert.IsFalse(_male.activeSelf);
            Assert.IsTrue(_room.CurrentLook.name.StartsWith("f"));
            Assert.AreEqual(0, _room.AccessoryMode);
            _room.CycleAccessories();  // jewelry
            var on = Active(_female);
            Assert.IsTrue(on.Exists(n => n.Contains("necklace")) && on.Exists(n => n.Contains("watch")), string.Join(",", on));
            Assert.IsFalse(on.Exists(n => n.Contains("glasses")));
            foreach (var s in _female.GetComponentsInChildren<SkinnedMeshRenderer>(false))
                if (s.name.StartsWith("ACC_")) Assert.AreEqual(4001, s.sharedMaterial.renderQueue, s.name);
            while (DressingRoom.AccessoryModes[_room.AccessoryMode] != "all") _room.CycleAccessories();
            on = Active(_female);
            Assert.IsTrue(on.Exists(n => n.Contains("glasses")) && on.Exists(n => n.Contains("gloves")));
        }

        [Serializable] class Case { public PosePacket packet; public float[] expected; }
        [Serializable] class PFixture { public Case[] cases; }

        [Test]
        public void InactiveHostIsRestAlignedAtBuild()
        {
            // The female host starts inactive and is switched to while a pose is live: its driver
            // must have recorded the rest at Build, not at its first (late) Awake.
            var body = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(BodyPath));
            try
            {
                _male = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "m01_tee_jeans.fbx"));
                _female = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "f01_tee_jeans.fbx"));
                AvatarDriver drv = null;
                foreach (var h in new[] { _male, _female })
                {
                    drv = h.AddComponent<AvatarDriver>();
                    drv.source = body.transform;
                    drv.target = h.GetComponent<Animator>();
                }
                _female.SetActive(false);
                _host = new GameObject("room");
                _room = _host.AddComponent<DressingRoom>();
                _room.maleHost = _male;
                _room.femaleHost = _female;
                _room.occluderShader = Shader.Find("ArmMirror/DepthOnly");
                _room.Build();
                Assert.AreEqual(AvatarDriver.BoneMap.GetLength(0), drv.MappedCount, "female driver initialised at Build");

                var bones = PoseApplier.FindBones(body.transform);
                var fx = JsonUtility.FromJson<PFixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(PoseFixture).text);
                PoseApplier.Apply(fx.cases[3].packet, bones, PoseApplier.RestRotations(bones), body.transform);
                _female.SetActive(true);
                drv.Init();  // the late Awake: must not re-align against the live pose
                drv.Transfer();
                var a = drv.target.GetBoneTransform(HumanBodyBones.LeftUpperArm);
                var b = drv.target.GetBoneTransform(HumanBodyBones.LeftLowerArm);
                var src = bones["lowerarm_l"].position - bones["upperarm_l"].position;
                Assert.Less(Vector3.Angle(b.position - a.position, src), 10f, "upper arm follows the pose");
                // scaled to the CC0 rig's height: the head lands where the tracked head is
                Assert.Greater(drv.HeightScale, 1.02f, "f01 is shorter than the CC0 rig");
                var head = drv.target.GetBoneTransform(HumanBodyBones.Head).position;
                Assert.Less(Mathf.Abs(head.y - bones["head"].position.y), 0.04f, "head height (m)");
            }
            finally { Object.DestroyImmediate(body); }
        }

        [Test]
        public void ClothesFollowTheDrivenSkeleton()
        {
            MakeRoom();
            _room.WearLook(_room.Looks.Find(l => l.name == "m05_polo_shorts"));
            var body = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(BodyPath));
            var drvGo = new GameObject("driver");
            try
            {
                var drv = drvGo.AddComponent<AvatarDriver>();
                drv.source = body.transform;
                drv.target = _male.GetComponent<Animator>();
                drv.occluderMeshes = new List<string>();
                drv.Init();
                var bones = PoseApplier.FindBones(body.transform);
                var fx = JsonUtility.FromJson<PFixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(PoseFixture).text);
                PoseApplier.Apply(fx.cases[3].packet, bones, PoseApplier.RestRotations(bones), body.transform);
                drv.Transfer();
                // the polo's left sleeve sits around the driven left upper arm
                SkinnedMeshRenderer polo = null;
                foreach (var s in _male.GetComponentsInChildren<SkinnedMeshRenderer>(false)) if (s.name.EndsWith("polo_shirt")) polo = s;
                var m = new Mesh();
                polo.BakeMesh(m, true);
                var arm = drv.target.GetBoneTransform(HumanBodyBones.LeftUpperArm);
                var elbow = drv.target.GetBoneTransform(HumanBodyBones.LeftLowerArm);
                float best = float.MaxValue;
                var mid = (arm.position + elbow.position) / 2;
                foreach (var v in m.vertices) best = Mathf.Min(best, Vector3.Distance(polo.transform.TransformPoint(v), mid));
                Object.DestroyImmediate(m);
                Assert.Less(best, 0.08f, "sleeve should wrap the upper arm (m)");
            }
            finally { Object.DestroyImmediate(drvGo); Object.DestroyImmediate(body); }
        }
    }
}
