using UnityEngine;

namespace ArmMirror
{
    /// <summary>
    /// glTF (Python side, D-19) -> Unity conversions. glTFast imports glTF by negating X, so the
    /// whole project uses this one rule: point (x, y, z) -> (-x, y, z); rotation [w, x, y, z] ->
    /// new Quaternion(x, -y, -z, w). Python reference: arm.core.bridge.to_unity_pos / to_unity_quat.
    /// </summary>
    public static class PoseConvert
    {
        public static Vector3 Position(float x, float y, float z) => new Vector3(-x, y, z);

        public static Quaternion Rotation(float w, float x, float y, float z) =>
            new Quaternion(x, -y, -z, w);

        /// <summary>Point at a[i..i+2] (glTF x, y, z).</summary>
        public static Vector3 Position(float[] a, int i) => Position(a[i], a[i + 1], a[i + 2]);

        /// <summary>Rotation at a[i..i+3] (glTF w, x, y, z).</summary>
        public static Quaternion RotationWxyz(float[] a, int i) =>
            Rotation(a[i], a[i + 1], a[i + 2], a[i + 3]);

        /// <summary>
        /// OpenGL-style projection reproducing pinhole intrinsics cam = [w, h, fx, fy, cx, cy]
        /// (pixels, v down), same as arm.core.placement.gl_projection. Valid for a camera at the
        /// origin with rotation (0, 180, 0): its view space then equals Python's renderer camera
        /// space (looking along -Z, Y up, X right).
        /// </summary>
        public static Matrix4x4 Projection(float[] cam, float near, float far)
        {
            float w = cam[0], h = cam[1], fx = cam[2], fy = cam[3], cx = cam[4], cy = cam[5];
            var m = Matrix4x4.zero;
            m[0, 0] = 2f * fx / w;
            m[0, 2] = 1f - 2f * cx / w;
            m[1, 1] = 2f * fy / h;
            m[1, 2] = 2f * cy / h - 1f;
            m[2, 2] = -(far + near) / (far - near);
            m[2, 3] = -2f * far * near / (far - near);
            m[3, 2] = -1f;
            return m;
        }

        /// <summary>Rotation that makes a camera at the origin look along -Z (Python camera).</summary>
        public static readonly Quaternion CameraRotation = Quaternion.Euler(0f, 180f, 0f);
    }
}
