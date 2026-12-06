using System;
using System.Collections.Generic;
using NUnit.Framework;
using Unity.Mathematics;
using UnityEditor;
using UnityEngine;

namespace ArmMirror.Tests
{
    /// <summary>
    /// The C# PBD port against Python <c>ClothSim</c> (cloth_fixture.json, frozen: written by the retired
    /// Python ClothSim with ti.cpu f64), plus body collision.
    /// </summary>
    public class ClothSolverTests
    {
        const string FixturePath = "Assets/ArmMirror/Tests/Editor/cloth_fixture.json";

        [Serializable]
        class Fixture
        {
            public float[] rest, weights, targets, expected;
            public int[] faces, edges, colors;
            public float stiffness, damping, attach, frame_dt;
            public int iterations, resets;
        }

        static Fixture Load() =>
            JsonUtility.FromJson<Fixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath).text);

        static List<Vector3> Vecs(float[] a, int offset, int n)
        {
            var v = new List<Vector3>(n);
            for (int i = 0; i < n; i++)
                v.Add(new Vector3(a[offset + 3 * i], a[offset + 3 * i + 1], a[offset + 3 * i + 2]));
            return v;
        }

        static ClothParams Params(Fixture fx)
        {
            var p = ClothParams.Default;
            p.stiffness = fx.stiffness; p.damping = fx.damping; p.attach = fx.attach;
            p.iterations = fx.iterations;
            return p;
        }

        [Test]
        public void EdgeOrderAndColoursMatchPython()
        {
            var fx = Load();
            int n = fx.rest.Length / 3;
            var edges = ClothSolver.MeshEdges(fx.faces);
            var colors = ClothSolver.ColorEdges(edges, n);
            var order = new List<int>();
            for (int i = 0; i < edges.Length; i++) order.Add(i);
            order.Sort((a, b) => colors[a] != colors[b] ? colors[a].CompareTo(colors[b]) : a.CompareTo(b));
            Assert.AreEqual(fx.edges.Length / 2, edges.Length);
            for (int k = 0; k < order.Count; k++)
            {
                var e = edges[order[k]];
                Assert.AreEqual(fx.edges[2 * k], e.x, $"edge {k}");
                Assert.AreEqual(fx.edges[2 * k + 1], e.y, $"edge {k}");
                Assert.AreEqual(fx.colors[k], colors[order[k]], $"colour {k}");
            }
        }

        [Test]
        public void MatchesPythonClothSimFrameByFrame()
        {
            var fx = Load();
            int n = fx.rest.Length / 3, frames = fx.targets.Length / (3 * n);
            using var sim = new ClothSolver(Vecs(fx.rest, 0, n), fx.faces, fx.weights, null, Params(fx));
            var got = new List<Vector3>();
            float worst = 0f;
            int worstFrame = -1;
            for (int f = 0; f < frames; f++)
            {
                sim.Step(Vecs(fx.targets, 3 * n * f, n), fx.frame_dt);
                sim.CopyPositions(got);
                var exp = Vecs(fx.expected, 3 * n * f, n);
                for (int i = 0; i < n; i++)
                {
                    float d = Vector3.Distance(got[i], exp[i]);
                    if (d > worst) { worst = d; worstFrame = f; }
                }
            }
            Debug.Log($"[ClothSolverTests] max |C# - Python| = {worst * 1000f:F4} mm (frame {worstFrame})");
            Assert.AreEqual(fx.resets, sim.Resets, "resets (first frame + 0.3 m jump)");
            Assert.Less(worst, 1e-4f, "max position difference vs Python (m)");
        }

        [Test]
        public void SheetSagsUnderGravityAndPinsStayExact()
        {
            var fx = Load();
            int n = fx.rest.Length / 3;
            var rest = Vecs(fx.rest, 0, n);
            using var sim = new ClothSolver(rest, fx.faces, fx.weights, null, Params(fx));
            for (int f = 0; f < 60; f++) sim.Step(rest, 1f / 30f);
            var got = new List<Vector3>();
            sim.CopyPositions(got);
            float sag = 0f;
            for (int i = 0; i < n; i++)
            {
                if (fx.weights[i] <= 0f) Assert.AreEqual(rest[i], got[i], "pinned vertex moved");
                else sag = Mathf.Max(sag, rest[i].y - got[i].y);
                Assert.IsFalse(float.IsNaN(got[i].x));
            }
            Assert.Greater(sag, 0.001f, "free vertices should hang below the target");
            Assert.Less(sag, 0.1f);
        }

        [Test]
        public void FreeParticlesStayOutsideTheBody()
        {
            // body: a 1 m quad at y = 0 facing +y; cloth: a free horizontal sheet 1 cm above it,
            // pulled down by gravity, held by a weak attach
            var body = new List<Vector3> { new Vector3(-1, 0, -1), new Vector3(1, 0, -1), new Vector3(1, 0, 1), new Vector3(-1, 0, 1) };
            var bodyTris = new[] { 0, 2, 1, 0, 3, 2 };
            const int n = 6;
            var rest = new List<Vector3>();
            for (int r = 0; r < n; r++)
                for (int c = 0; c < n; c++)
                    rest.Add(new Vector3(-0.25f + 0.1f * c, 0.01f, -0.25f + 0.1f * r));
            var tris = new List<int>();
            for (int r = 0; r < n - 1; r++)
                for (int c = 0; c < n - 1; c++)
                {
                    int a = r * n + c, b = a + 1, d = a + n, e = d + 1;
                    tris.AddRange(new[] { a, d, b, b, d, e });
                }
            var w = new float[n * n];
            var dMin = new float[n * n];
            var face = new int[n * n];
            for (int i = 0; i < w.Length; i++)
            {
                w[i] = 0.6f; dMin[i] = 0.005f;
                var p = rest[i];
                face[i] = p.x >= p.z ? 1 : 0;  // which quad half (either works for a plane)
            }
            var prm = ClothParams.Default;
            prm.attach = 0.01f;
            using var sim = new ClothSolver(rest, tris.ToArray(), w, dMin, prm);
            // cross(b-a, c-a) of (0,2,1) is -y here: the sign flips it to +y (out of the body)
            float3 nrm = math.cross((float3)body[2] - (float3)body[0], (float3)body[1] - (float3)body[0]);
            sim.SetCollider(bodyTris, face, nrm.y > 0 ? 1f : -1f);
            var got = new List<Vector3>();
            for (int f = 0; f < 60; f++) sim.Step(rest, 1f / 30f, body);
            sim.CopyPositions(got);
            float lowest = float.MaxValue;
            foreach (var p in got) lowest = Mathf.Min(lowest, p.y);
            Assert.GreaterOrEqual(lowest, 0.005f - 1e-5f, "a particle went closer than d_min");
            Assert.Less(lowest, 0.0099f, "gravity should have pulled the sheet onto the body");
        }
    }
}
