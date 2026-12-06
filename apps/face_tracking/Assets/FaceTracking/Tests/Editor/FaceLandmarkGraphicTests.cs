using NUnit.Framework;
using UnityEngine;

namespace ArmMirror.FaceTracking.Tests
{
    /// <summary>D-28: landmark coordinates (unmirrored, y down) land where the mirrored image shows them.</summary>
    public class FaceLandmarkGraphicTests
    {
        static readonly Rect R = new Rect(-50, -100, 100, 200);  // centred rect, 100 x 200

        [Test]
        public void CornersMapToTheRectCorners()
        {
            Assert.AreEqual(new Vector2(-50, 100), FaceLandmarkGraphic.MapPoint(0, 0, R, false));   // top left
            Assert.AreEqual(new Vector2(50, -100), FaceLandmarkGraphic.MapPoint(1, 1, R, false));   // bottom right
        }

        [Test]
        public void MirrorSwapsLeftAndRightOnly()
        {
            var plain = FaceLandmarkGraphic.MapPoint(0.2f, 0.3f, R, false);
            var mirrored = FaceLandmarkGraphic.MapPoint(0.2f, 0.3f, R, true);
            Assert.AreEqual(-plain.x, mirrored.x, 1e-5f);
            Assert.AreEqual(plain.y, mirrored.y, 1e-5f);
            Assert.AreEqual(30f, mirrored.x, 1e-4f);
            Assert.AreEqual(40f, mirrored.y, 1e-4f);
        }
    }
}
