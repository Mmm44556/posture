using NUnit.Framework;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>D-23: the light estimate in the pose packet sets the sun and the flat ambient.</summary>
    public class CameraLightTests
    {
        AmbientMode _mode;
        Color _ambient;

        [SetUp] public void Save() { _mode = RenderSettings.ambientMode; _ambient = RenderSettings.ambientLight; }
        [TearDown] public void Load() { RenderSettings.ambientMode = _mode; RenderSettings.ambientLight = _ambient; }

        [Test]
        public void PacketLightIsOptional()
        {
            var with = JsonUtility.FromJson<PosePacket>("{\"v\":1,\"seq\":1,\"light\":[1,0.8,0.6,1.2]}");
            var without = JsonUtility.FromJson<PosePacket>("{\"v\":1,\"seq\":1}");
            Assert.IsTrue(with.HasLight);
            Assert.AreEqual(0.8f, with.light[1], 1e-6f);
            Assert.IsFalse(without.HasLight);
        }

        [Test]
        public void ApplySetsSunAndAmbientInLinearLight()
        {
            var go = new GameObject("sun");
            try
            {
                var sun = go.AddComponent<Light>();
                sun.type = LightType.Directional;
                CameraLight.Apply(new[] { 1f, 0.8f, 0.6f, 1.5f }, sun, 2f, 0.4f);
                Assert.AreEqual(3f, sun.intensity, 1e-5f);
                var c = sun.color.linear;
                Assert.AreEqual(1f, c.r, 1e-3f);
                Assert.AreEqual(0.8f, c.g, 1e-3f);
                Assert.AreEqual(0.6f, c.b, 1e-3f);
                Assert.AreEqual(AmbientMode.Flat, RenderSettings.ambientMode);
                var a = RenderSettings.ambientLight.linear;
                Assert.AreEqual(0.4f * 1.5f, a.r, 1e-3f);
                Assert.AreEqual(0.4f * 1.5f * 0.6f, a.b, 1e-3f);
                Assert.Greater(c.r / c.b, 1.5f, "a warm room gives a warm light");
            }
            finally { Object.DestroyImmediate(go); }
        }
    }
}
