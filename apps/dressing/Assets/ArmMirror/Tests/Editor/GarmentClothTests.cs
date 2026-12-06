using System;
using System.Collections.Generic;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>
    /// PBD cloth on the MakeHuman suit driven through AvatarDriver: weights from openings, and
    /// the Python T-70 acceptance over interpolated fixture poses (no NaN, pinned exactly on the
    /// skinned target, added stretch p95 &lt; 10 % per D-17).
    /// </summary>
    public class GarmentClothTests
    {
        const string BodyPath = "Packages/com.armirror.tracking/Runtime/Models/Body/tryon_body_v1.glb";
        const string AvatarPath = "Assets/Characters/Outfits/m01_tee_jeans.fbx";
        const string FixturePath = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/pose_roundtrip.json";
        const string Suit = "m01_tee_jeans.male_casualsuit06";

        [Serializable] class Case { public PosePacket packet; public float[] expected; }
        [Serializable] class Fixture { public Case[] cases; }

        GameObject _body, _avatar, _host;
        AvatarDriver _driver;
        GarmentCloth _cloth;
        Dictionary<string, Transform> _bones;

        [SetUp]
        public void SetUp()
        {
            _body = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(BodyPath));
            _avatar = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(AvatarPath));
            _bones = PoseApplier.FindBones(_body.transform);
            _host = new GameObject("host");
            _driver = _host.AddComponent<AvatarDriver>();
            _driver.source = _body.transform;
            _driver.target = _avatar.GetComponent<Animator>();
            _driver.occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _driver.Init();
            _cloth = _host.AddComponent<GarmentCloth>();
            foreach (var s in _avatar.GetComponentsInChildren<SkinnedMeshRenderer>())
                if (s.name == Suit) _cloth.garment = s;
            _cloth.up = _avatar.transform;
            _cloth.Init();
        }

        [TearDown]
        public void TearDown()
        {
            _cloth.Release();
            Object.DestroyImmediate(_host);
            Object.DestroyImmediate(_body);
            Object.DestroyImmediate(_avatar);
        }

        [Test]
        public void WeightsFreeTheOpeningsButNotTheNeck()
        {
            var w = _cloth.Weights;
            var mesh = _cloth.garment.sharedMesh;
            Assert.Less(w.Length, mesh.vertexCount, "UV seams should be welded");
            int free = 0, max = 0;
            foreach (var x in w) { if (x > 0f) free++; if (Mathf.Approximately(x, 0.6f)) max++; }
            Assert.Greater(max, 0, "openings get the maximum weight");
            Assert.Greater(free, max);
            Assert.Less(free, w.Length / 2, "most of the suit stays pinned");
            // the highest particle (collar) is pinned
            var up = _cloth.garment.transform.InverseTransformDirection(_avatar.transform.up);
            var v = mesh.vertices;
            int top = 0;
            for (int i = 0; i < v.Length; i++) if (Vector3.Dot(v[i], up) > Vector3.Dot(v[top], up)) top = i;
            Assert.AreEqual(0f, w[_cloth.Weld[top]], "collar must be pinned");
        }

        [Test]
        public void FollowsInterpolatedPosesStably()
        {
            var fx = JsonUtility.FromJson<Fixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath).text);
            var rest = PoseApplier.RestRotations(_bones);
            var w = _cloth.Weights;
            var tris = _cloth.garment.sharedMesh.triangles;
            for (int i = 0; i < tris.Length; i++) tris[i] = _cloth.Weld[tris[i]];
            var edges = ClothSolver.MeshEdges(tris);
            var restV = _cloth.garment.sharedMesh.vertices;
            var restP = new Vector3[w.Length];
            for (int i = 0; i < restV.Length; i++) restP[_cloth.Weld[i]] = restV[i];

            var pkt = JsonUtility.FromJson<PosePacket>(JsonUtility.ToJson(fx.cases[0].packet));
            var stretch = new List<float>();
            float worstPin = 0f, worstDev = 0f;
            var x = new List<Vector3>();
            const int steps = 20;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            int ticks = 0;
            for (int c = 1; c < fx.cases.Length; c++)
            {
                float[] a = fx.cases[c - 1].packet.rot, b = fx.cases[c].packet.rot;
                for (int s = 1; s <= steps; s++)
                {
                    float u = s / (float)steps;
                    for (int j = 0; j < a.Length; j += 4)
                    {
                        float dot = a[j] * b[j] + a[j + 1] * b[j + 1] + a[j + 2] * b[j + 2] + a[j + 3] * b[j + 3];
                        float sg = dot < 0f ? -1f : 1f, len = 0f;
                        for (int k = 0; k < 4; k++) { pkt.rot[j + k] = a[j + k] * (1f - u) + sg * b[j + k] * u; len += pkt.rot[j + k] * pkt.rot[j + k]; }
                        len = Mathf.Sqrt(len);
                        for (int k = 0; k < 4; k++) pkt.rot[j + k] /= len;
                    }
                    PoseApplier.Apply(pkt, _bones, rest, _body.transform);
                    _driver.Transfer();
                    _cloth.Tick(1f / 30f);
                    ticks++;
                    _cloth.Solver.CopyPositions(x);
                    var t = _cloth.Target;
                    for (int i = 0; i < x.Count; i++)
                    {
                        Assert.IsFalse(float.IsNaN(x[i].x) || float.IsNaN(x[i].y) || float.IsNaN(x[i].z), "NaN");
                        float d = Vector3.Distance(x[i], t[i]);
                        if (w[i] <= 0f) worstPin = Mathf.Max(worstPin, d);
                        else worstDev = Mathf.Max(worstDev, d);
                    }
                    if (s == steps)  // settled pose: D-17 added stretch on edges touching free particles
                        foreach (var e in edges)
                        {
                            if (w[e.x] <= 0f && w[e.y] <= 0f) continue;
                            float len = Vector3.Distance(x[e.x], x[e.y]);
                            float r = Mathf.Max(Vector3.Distance(restP[e.x], restP[e.y]), Vector3.Distance(t[e.x], t[e.y]));
                            stretch.Add(Mathf.Max(0f, len / Mathf.Max(r, 1e-9f) - 1f));
                        }
                }
            }
            double ms = sw.Elapsed.TotalMilliseconds / ticks;
            stretch.Sort();
            float p95 = stretch[(int)(0.95f * (stretch.Count - 1))];
            Debug.Log($"[GarmentClothTests] {ticks} frames, {ms:F2} ms/frame (bake+sim+mesh, editor), " +
                      $"resets {_cloth.Solver.Resets}, pinned max {worstPin * 1000f:F4} mm, free max dev " +
                      $"{worstDev * 1000f:F1} mm, added stretch p95 {p95 * 100f:F2} %");
            Assert.Less(worstPin, 1e-5f, "pinned particles must sit on the skinned target");
            Assert.Less(worstDev, 0.10f, "free particles drifted too far from the target (m)");
            Assert.Less(p95, 0.10f, "added stretch p95 (D-17)");
            Assert.LessOrEqual(_cloth.Solver.Resets, 2, "smooth motion should not teleport-reset");
        }
    }
}
