using System.Collections.Generic;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>D-26: the host follows the person's segment lengths and the worn garments
    /// widen to the person's silhouette widths, through joint offsets and bind poses.</summary>
    public class BodyFitTests
    {
        const string Outfits = "Assets/Characters/Outfits/";
        GameObject _male, _female, _host;
        DressingRoom _room;
        BodyFit.HostFit _fit;

        [SetUp]
        public void SetUp()
        {
            _male = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "m01_tee_jeans.fbx"));
            _female = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(Outfits + "f01_tee_jeans.fbx"));
            _host = new GameObject("room");
            _room = _host.AddComponent<DressingRoom>();
            _room.maleHost = _male;
            _room.femaleHost = _female;
            foreach (var g in AssetDatabase.FindAssets("t:Model", new[] { "Assets/Characters/Outfits" }))
                _room.outfitPrefabs.Add(AssetDatabase.LoadAssetAtPath<GameObject>(AssetDatabase.GUIDToAssetPath(g)));
            _room.occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _room.Build();
            _room.WearLook(_room.Looks.Find(l => l.name == "m01_tee_jeans"));
            _fit = new BodyFit.HostFit(_male.GetComponent<Animator>());
        }

        [TearDown]
        public void TearDown()
        {
            _fit.Dispose();
            foreach (var o in new Object[] { _host, _male, _female }) if (o != null) Object.DestroyImmediate(o);
        }

        Vector3 RootLocal(Transform t) =>
            Quaternion.Inverse(_male.transform.rotation) * (t.position - _male.transform.position);

        [Test]
        public void LengthsReachTheTargets()
        {
            var factor = new Dictionary<string, float> {
                { "shoulder", 1.1f }, { "upper_arm", 1.1f }, { "forearm", 0.95f }, { "hip", 1.1f },
                { "thigh", 1.08f }, { "shin", 0.93f }, { "torso", 1.05f } };
            var fit = new float[BodyFit.Segments.Length];
            for (int i = 0; i < fit.Length; i++) fit[i] = _fit.HostLengths[BodyFit.Segments[i]] * factor[BodyFit.Segments[i]];
            _fit.SetTargets(fit, null, 1f);
            _fit.Apply();
            var got = new Dictionary<string, float>();
            _fit.Measure(got, RootLocal);
            for (int i = 0; i < fit.Length; i++)
            {
                string s = BodyFit.Segments[i];
                float tol = s == "torso" ? 0.01f * fit[i] : 0.002f;  // torso: the hip joints sit below the hips bone
                Assert.AreEqual(fit[i], got[s], tol, s);
            }
            // back to 1: the rest comes back exactly
            for (int i = 0; i < fit.Length; i++) fit[i] = _fit.HostLengths[BodyFit.Segments[i]];
            _fit.SetTargets(fit, null, 1f);
            _fit.Apply();
            _fit.Measure(got, RootLocal);
            foreach (var s in BodyFit.Segments) Assert.AreEqual(_fit.HostLengths[s], got[s], 1e-4f, s);
        }

        [Test]
        public void WornGarmentsWidenToThePersonAndBareRegionsDoNot()
        {
            _room.WearLook(_room.Looks.Find(l => l.name == "m05_polo_shorts"));
            _fit.MeasureVirtual();
            Assert.IsFalse(_fit.Covered.Contains("calf"), "shorts: bare calves");
            Assert.IsTrue(_fit.Covered.Contains("chest"), string.Join(",", _fit.Covered));
            var bare = _fit.MeasureVirtual();
            var g0 = new float[BodyFit.Widths.Length];
            g0[System.Array.IndexOf(BodyFit.Widths, "calf")] = 1.3f * bare["calf"];
            _fit.WornChanged();
            _fit.SetTargets(null, g0, 1f);
            Assert.AreEqual(1f, _fit.G[_male.GetComponent<Animator>().GetBoneTransform(HumanBodyBones.LeftLowerLeg)], 1e-6f, "bare calves are not widened");

            _room.WearLook(_room.Looks.Find(l => l.name == "m01_tee_jeans"));
            var before = _fit.MeasureVirtual();
            Assert.IsTrue(_fit.Covered.IsSupersetOf(new[] { "chest", "waist", "thigh", "calf" }), string.Join(",", _fit.Covered));
            var girth = new float[BodyFit.Widths.Length];
            for (int i = 0; i < girth.Length; i++)
                girth[i] = before.TryGetValue(BodyFit.Widths[i], out var w) ? 1.2f * w : 0f;
            _fit.WornChanged();
            _fit.SetTargets(null, girth, 1f);
            _fit.Apply();
            var after = _fit.MeasureVirtual(current: true);
            foreach (var s in new[] { "chest", "waist", "thigh", "calf", "upper_arm" })
                Assert.AreEqual(1.2f, after[s] / before[s], 0.04f, s);
        }

        [Test]
        public void ArmWideningIsCappedAndTheTorsoIsNot()
        {
            var vw = _fit.MeasureVirtual();
            var girth = new float[BodyFit.Widths.Length];
            for (int i = 0; i < girth.Length; i++)
                girth[i] = vw.TryGetValue(BodyFit.Widths[i], out var w) ? 1.3f * w : 0f;
            var anim = _male.GetComponent<Animator>();
            _fit.armGirthMax = 1.1f;
            _fit.SetTargets(null, girth, 1f);
            Assert.AreEqual(1.1f, _fit.G[anim.GetBoneTransform(HumanBodyBones.LeftUpperArm)], 1e-5f, "upper arm capped");
            float forearm = _fit.Covered.Contains("forearm") ? 1.1f : 1f;  // m01: short sleeves, bare forearm
            Assert.AreEqual(forearm, _fit.G[anim.GetBoneTransform(HumanBodyBones.RightLowerArm)], 1e-5f, "forearm");
            Assert.AreEqual(1.3f, _fit.G[anim.GetBoneTransform(HumanBodyBones.UpperChest)], 1e-4f, "chest not capped");
            _fit.armGirthMax = 1.5f;  // limit off (W)
            _fit.SetTargets(null, girth, 1f);
            Assert.AreEqual(1.3f, _fit.G[anim.GetBoneTransform(HumanBodyBones.LeftUpperArm)], 1e-4f, "limit off");
        }

        [Test]
        public void FitsCopiesNotTheImportedMeshes()
        {
            SkinnedMeshRenderer polo = null;
            foreach (var s in _male.GetComponentsInChildren<SkinnedMeshRenderer>(false))
                if (polo == null && !s.name.EndsWith("occluder body") && !s.name.EndsWith("low-poly")) polo = s;  // a worn garment
            var asset = polo.sharedMesh;
            var bp = asset.bindposes;
            var girth = new float[BodyFit.Widths.Length];
            var vw = _fit.MeasureVirtual();
            girth[0] = 1.3f * vw["chest"];
            _fit.SetTargets(null, girth, 1f);
            _fit.Apply();
            Assert.AreNotSame(asset, polo.sharedMesh);
            Assert.AreEqual(bp[3], asset.bindposes[3], "imported mesh untouched");
            Assert.AreNotEqual(asset.bindposes, polo.sharedMesh.bindposes);
        }
    }
}
