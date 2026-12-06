using System;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;

namespace ArmMirror.Tests
{
    /// <summary>
    /// D-28: face packets exactly as the tracker sends them (tracker/tools/export_protocol_fixtures.py,
    /// face_packet.json) parse with JsonUtility into the points Python encoded.
    /// </summary>
    public class FacePacketTests
    {
        const string FixturePath = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/face_packet.json";

        [Serializable] class Fixture { public string[] packets; public float[] expected_lm; }

        Fixture Load()
        {
            var text = AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath);
            Assert.IsNotNull(text, "fixture missing: " + FixturePath);
            return JsonUtility.FromJson<Fixture>(text.text);
        }

        [Test]
        public void FacePacketParsesToThePythonPoints()
        {
            var fx = Load();
            var p = JsonUtility.FromJson<FacePacket>(fx.packets[0]);
            Assert.IsTrue(p.IsValid);
            Assert.IsTrue(p.HasFace);
            Assert.AreEqual(41, p.seq);
            Assert.AreEqual(1.3666, p.t, 1e-9);
            Assert.AreEqual(FacePacket.PointCount * 2, fx.expected_lm.Length);
            for (int i = 0; i < fx.expected_lm.Length; i++)
                Assert.AreEqual(fx.expected_lm[i], p.lm[i], 1e-6f, "lm[" + i + "]");
            Assert.AreEqual(new Vector2(fx.expected_lm[6], fx.expected_lm[7]), p.Point(3));
        }

        [Test]
        public void NoFacePacketHasNoPoints()
        {
            var p = JsonUtility.FromJson<FacePacket>(Load().packets[1]);
            Assert.IsTrue(p.IsValid);
            Assert.IsFalse(p.HasFace);
            Assert.AreEqual(42, p.seq);
        }

        [Test]
        public void PosePacketIsNotAFacePacket()
        {
            var p = JsonUtility.FromJson<FacePacket>("{\"v\":1,\"seq\":3,\"t\":0.1,\"person\":false}");
            Assert.IsFalse(p.IsValid);
        }
    }
}
