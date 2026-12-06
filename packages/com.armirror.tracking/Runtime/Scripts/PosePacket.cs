using System;

namespace ArmMirror
{
    /// <summary>
    /// One frame of pose from Python (arm.core.bridge, protocol v1). glTF conventions:
    /// metres, quaternions [w, x, y, z]; convert with <see cref="PoseConvert"/>.
    /// Flat arrays so JsonUtility can parse it.
    /// </summary>
    [Serializable]
    public class PosePacket
    {
        public const int ProtocolVersion = 1;

        public int v;
        public int seq;         // source frame id (pairs with camera frame / mask of the same frame)
        public double t;        // timestamp, seconds
        public bool person;     // false: nobody tracked, arrays below are empty
        public string[] names;  // joint names
        public float[] rot;     // names.Length * 4, local rotation relative to rest [w,x,y,z]
        public float[] root_p;  // 3, model -> camera translation
        public float[] root_q;  // 4, model -> camera rotation [w,x,y,z]
        public float[] cam;     // 6, [width, height, fx, fy, cx, cy] pixels
        public float[] light;   // optional 4, [r, g, b, intensity]: linear colour (max 1), D-23
        public float[] hands;   // optional 0/2/4, visible hand centres, unmirrored normalised image x,y (D-24)
        public bool facing;     // optional, person faces the camera (hands count only then)
        public string hint;     // optional, standing-guidance code for the unmirrored view ("" = fine)
        public float[] lm2d;    // optional 33*3, raw 2D landmarks [x, y, visibility], unmirrored (D-25)
        public float[] fit;     // optional 7, segment lengths (m, CC0 scale), BodyFit.Segments (D-26)
        public float[] girth;   // optional 7, silhouette widths (m, 0 = unknown), BodyFit.Widths (D-26)

        public bool HasPose =>
            person && names != null && rot != null && rot.Length == names.Length * 4
            && root_p != null && root_p.Length == 3 && root_q != null && root_q.Length == 4;

        public bool HasLight => light != null && light.Length == 4;

        public bool HasCamera => cam != null && cam.Length == 6 && cam[0] > 0 && cam[1] > 0;
    }
}
