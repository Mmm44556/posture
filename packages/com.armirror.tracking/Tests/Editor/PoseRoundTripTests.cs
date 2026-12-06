using System;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>
    /// M3 round trip (D-19): pose packets made by Python (tracker/tools/export_protocol_fixtures.py) applied
    /// the runtime way must land every joint at (-x, y, z) of Python's FK position.
    /// </summary>
    public class PoseRoundTripTests
    {
        const string FixturePath = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/pose_roundtrip.json";
        const string BodyPath = "Packages/com.armirror.tracking/Runtime/Models/Body/tryon_body_v1.glb";

        [Serializable] class Case { public PosePacket packet; public float[] expected; }

        [Serializable]
        class Fixture
        {
            public string[] names;
            public float[] rest_t;
            public float[] rest_r;
            public Case[] cases;
        }

        Fixture _fx;
        GameObject _body;

        [SetUp]
        public void SetUp()
        {
            var text = AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath);
            Assert.IsNotNull(text, "fixture missing: " + FixturePath);
            _fx = JsonUtility.FromJson<Fixture>(text.text);
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(BodyPath);
            Assert.IsNotNull(prefab, "body glb missing: " + BodyPath);
            _body = Object.Instantiate(prefab);
        }

        [TearDown]
        public void TearDown()
        {
            if (_body != null) Object.DestroyImmediate(_body);
        }

        [Test]
        public void ImportedRestPoseEqualsConvertedGltfRest()
        {
            var bones = PoseApplier.FindBones(_body.transform);
            for (int j = 0; j < _fx.names.Length; j++)
            {
                var b = bones[_fx.names[j]];
                var q = PoseConvert.RotationWxyz(_fx.rest_r, 4 * j);
                Assert.Less(Quaternion.Angle(b.localRotation, q), 0.01f, _fx.names[j] + " rotation");
                var p = PoseConvert.Position(_fx.rest_t, 3 * j);
                Assert.Less(Vector3.Distance(b.localPosition, p), 1e-5f, _fx.names[j] + " position");
            }
        }

        [Test]
        public void PacketsLandJointsAtMirroredPythonFk()
        {
            var bones = PoseApplier.FindBones(_body.transform);
            var rest = PoseApplier.RestRotations(bones);
            float worst = 0f;
            foreach (var c in _fx.cases)
            {
                Assert.IsTrue(c.packet.HasPose);
                PoseApplier.Apply(c.packet, bones, rest, _body.transform);
                for (int j = 0; j < _fx.names.Length; j++)
                {
                    var want = PoseConvert.Position(c.expected, 3 * j);
                    float d = Vector3.Distance(bones[_fx.names[j]].position, want);
                    worst = Mathf.Max(worst, d);
                    Assert.Less(d, 1e-4f, $"case {c.packet.seq} joint {_fx.names[j]}");
                }
            }
            Debug.Log($"[PoseRoundTripTests] worst joint error {worst * 1000f:F4} mm");
        }

        [Test]
        public void ProjectionMatchesPinhole()
        {
            var go = new GameObject("cam");
            try
            {
                var cam = go.AddComponent<Camera>();
                var c = _fx.cases[0].packet;
                PoseApplier.SetupCamera(cam, c.cam, 0.05f, 20f);
                float w = c.cam[0], h = c.cam[1], fx = c.cam[2], fy = c.cam[3], cx = c.cam[4], cy = c.cam[5];
                foreach (var gl in new[] { new Vector3(0.3f, -0.4f, -2.5f), new Vector3(-0.2f, 0.5f, -3.1f) })
                {
                    Vector3 world = PoseConvert.Position(gl.x, gl.y, gl.z);
                    Vector4 clip = cam.projectionMatrix * cam.worldToCameraMatrix * new Vector4(world.x, world.y, world.z, 1f);
                    float u = (clip.x / clip.w + 1f) / 2f * w;
                    float v = (1f - clip.y / clip.w) / 2f * h;       // pixel rows go down
                    // OpenCV camera coords of the same point: (x, -y, -z) of renderer space
                    float uCv = fx * gl.x / -gl.z + cx, vCv = fy * -gl.y / -gl.z + cy;
                    Assert.AreEqual(uCv, u, 0.01f, "u");
                    Assert.AreEqual(vCv, v, 0.01f, "v");
                }
            }
            finally { Object.DestroyImmediate(go); }
        }
    }
}
