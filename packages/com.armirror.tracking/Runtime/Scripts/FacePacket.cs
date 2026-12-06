using System;

namespace ArmMirror
{
    /// <summary>
    /// One frame of face landmarks from Python (arm.core.face, protocol v1, kind "face", D-28),
    /// sent on its own port when the tracker runs with <c>--face</c>. <see cref="lm"/> holds
    /// 478 points as flat [x, y] in normalised UNMIRRORED image coordinates (x right, y down,
    /// 0..1), MediaPipe Face Mesh order. <see cref="seq"/> pairs with the pose packet and the
    /// camera frame of the same frame.
    /// </summary>
    [Serializable]
    public class FacePacket
    {
        public const int ProtocolVersion = 1;
        public const string Kind = "face";
        public const int PointCount = 478;

        public int v;
        public string kind;
        public int seq;
        public double t;      // seconds
        public bool face;     // false: no face, lm is empty
        public float[] lm;    // PointCount * 2

        public bool HasFace => face && lm != null && lm.Length == PointCount * 2;

        public bool IsValid => v == ProtocolVersion && kind == Kind;

        /// <summary>Point <paramref name="i"/> as unmirrored normalised (x, y), y down.</summary>
        public UnityEngine.Vector2 Point(int i) => new UnityEngine.Vector2(lm[2 * i], lm[2 * i + 1]);
    }
}
