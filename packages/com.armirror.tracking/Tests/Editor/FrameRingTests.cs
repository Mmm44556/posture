using System.IO;
using NUnit.Framework;
using Unity.Collections;
using UnityEditor;
using UnityEngine;

namespace ArmMirror.Tests
{
    /// <summary>
    /// M4: the C# reader against a ring written by Python (tracker/tools/export_protocol_fixtures.py:
    /// 8x4 RGBA, 3 slots, seq 0..3 written so seq 0 was overwritten; ring_pixel gives values).
    /// </summary>
    public class FrameRingTests
    {
        const string FixturePath = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/ring_fixture.bytes";
        const int W = 8, H = 4;

        static string Full => Path.GetFullPath(FileUtil.GetPhysicalPath(FixturePath));

        // tracker/tools/export_protocol_fixtures.py ring_pixel
        static byte[] Expected(int seq)
        {
            var px = new byte[W * H * 4];
            for (int y = 0; y < H; y++)
            for (int x = 0; x < W; x++)
            {
                int i = (y * W + x) * 4;
                px[i] = (byte)((x * 16 + seq) % 256);
                px[i + 1] = (byte)(y * 32);
                px[i + 2] = (byte)(seq * 10);
                px[i + 3] = seq % 2 == 1 ? (byte)((x * 30 + y) % 256) : (byte)255;
            }
            return px;
        }

        [Test]
        public void ReadsHeaderAndFramesWrittenByPython()
        {
            using var ring = FrameRingReader.TryOpen(Full);
            Assert.IsNotNull(ring, "cannot open " + Full);
            Assert.AreEqual(W, ring.Width);
            Assert.AreEqual(H, ring.Height);
            Assert.AreEqual(3, ring.Slots);
            using var buf = new NativeArray<byte>((int)ring.FrameBytes, Allocator.Temp);

            Assert.IsTrue(ring.TryRead(-1, buf, out long seq, out double t, out uint flags, out _));
            Assert.AreEqual(3, seq, "newest");
            Assert.AreEqual(1.099, t, 1e-9);
            Assert.AreEqual(FrameRingReader.FlagMask | FrameRingReader.FlagLabels, flags, "odd seq carries a mask and labels");
            CollectionAssert.AreEqual(Expected(3), buf.ToArray());

            Assert.IsTrue(ring.TryRead(2, buf, out seq, out _, out flags, out bool matched));
            Assert.IsTrue(matched);
            Assert.AreEqual(2, seq);
            Assert.AreEqual(0u, flags);
            CollectionAssert.AreEqual(Expected(2), buf.ToArray());

            Assert.IsTrue(ring.TryRead(0, buf, out seq, out _, out _, out matched));
            Assert.IsFalse(matched, "seq 0 was overwritten: falls back to newest");
            Assert.AreEqual(3, seq);
            Assert.IsFalse(ring.IsStale());
        }

        // tracker/tools/export_protocol_fixtures.py ring_label (person, clothes), 3 x 2
        static byte[] ExpectedLabels(int seq)
        {
            var l = new byte[3 * 2 * 2];
            for (int y = 0; y < 2; y++)
            for (int x = 0; x < 3; x++)
            {
                int i = (y * 3 + x) * 2;
                l[i] = (byte)((seq * 7 + y * 3 + x) % 256);
                l[i + 1] = (byte)((seq * 7 + y * 3 + x + 50) % 256);
            }
            return l;
        }

        [Test]
        public void ReadsTheLabelPlane()
        {
            using var ring = FrameRingReader.TryOpen(Full);
            Assert.AreEqual(3, ring.LabelWidth);
            Assert.AreEqual(2, ring.LabelHeight);
            using var buf = new NativeArray<byte>((int)ring.FrameBytes, Allocator.Temp);
            using var lab = new NativeArray<byte>((int)ring.LabelBytes, Allocator.Temp);
            Assert.IsTrue(ring.TryRead(3, buf, lab, out long seq, out _, out uint flags, out _));
            Assert.AreEqual(3, seq);
            Assert.AreNotEqual(0u, flags & FrameRingReader.FlagLabels);
            CollectionAssert.AreEqual(ExpectedLabels(3), lab.ToArray());
            CollectionAssert.AreEqual(Expected(3), buf.ToArray(), "pixels unchanged by the plane");
        }

        [Test]
        public void SkipsSlotBeingWritten()
        {
            string tmp = Path.Combine(Path.GetTempPath(), "armirror_ring_test.bytes");
            var bytes = File.ReadAllBytes(Full);
            // find seq 3's slot and make its generation odd (writer mid-frame)
            long slotBytes = System.BitConverter.ToInt64(bytes, 32);
            for (int i = 0; i < 3; i++)
            {
                int b = (int)(FrameRingReader.HeaderBytes + i * slotBytes);
                if (System.BitConverter.ToInt64(bytes, b + 8) == 3) bytes[b] |= 1;
            }
            File.WriteAllBytes(tmp, bytes);
            try
            {
                using var ring = FrameRingReader.TryOpen(tmp);
                using var buf = new NativeArray<byte>((int)ring.FrameBytes, Allocator.Temp);
                Assert.IsTrue(ring.TryRead(3, buf, out long seq, out _, out _, out bool matched));
                Assert.IsFalse(matched);
                Assert.AreEqual(2, seq);
                CollectionAssert.AreEqual(Expected(2), buf.ToArray());
            }
            finally { File.Delete(tmp); }
        }

        [Test]
        public void WriterRestartOnSameSizeFileIsStale()
        {
            // tracker restarted with another layout: the reader may have opened the resized file
            // before the new header was written, so the length alone does not reveal it
            string tmp = Path.Combine(Path.GetTempPath(), "armirror_ring_restart.bytes");
            File.WriteAllBytes(tmp, File.ReadAllBytes(Full));
            try
            {
                using var ring = FrameRingReader.TryOpen(tmp);
                Assert.IsFalse(ring.IsStale());
                using (var fs = new FileStream(tmp, FileMode.Open, FileAccess.Write, FileShare.ReadWrite))
                {
                    fs.Position = 60;  // writer_pid
                    fs.Write(System.BitConverter.GetBytes(123456u), 0, 4);
                }
                Assert.IsTrue(ring.IsStale());
            }
            finally { File.Delete(tmp); }
        }

        [Test]
        public void MissingOrForeignFileIsNotARing()
        {
            Assert.IsNull(FrameRingReader.TryOpen("/nonexistent/armirror.ring"));
            string tmp = Path.Combine(Path.GetTempPath(), "armirror_not_a_ring.bytes");
            File.WriteAllBytes(tmp, new byte[4096]);
            try { Assert.IsNull(FrameRingReader.TryOpen(tmp)); }
            finally { File.Delete(tmp); }
        }

        [Test]
        public void BackgroundQuadCornersProjectToImageCorners()
        {
            var cam = new float[] { 1080, 1920, 1450f, 1460f, 530f, 975f };  // off-centre
            var go = new GameObject("cam");
            try
            {
                var c = go.AddComponent<Camera>();
                PoseApplier.SetupCamera(c, cam, 0.05f, 20f);
                var corners = CameraBackground.QuadCorners(cam, 18f);
                var want = new[] { new Vector2(0, 1920), new Vector2(1080, 1920), new Vector2(1080, 0), new Vector2(0, 0) };
                for (int k = 0; k < 4; k++)
                {
                    Vector3 world = c.transform.TransformPoint(corners[k]);
                    Vector4 clip = c.projectionMatrix * c.worldToCameraMatrix * new Vector4(world.x, world.y, world.z, 1f);
                    float u = (clip.x / clip.w + 1f) / 2f * cam[0];
                    float v = (1f - clip.y / clip.w) / 2f * cam[1];
                    Assert.AreEqual(want[k].x, u, 0.05f, $"corner {k} u");
                    Assert.AreEqual(want[k].y, v, 0.05f, $"corner {k} v");
                    Assert.Less(Mathf.Abs(clip.z / clip.w), 1f, "inside depth range");
                }
            }
            finally { Object.DestroyImmediate(go); }
        }
    }
}
