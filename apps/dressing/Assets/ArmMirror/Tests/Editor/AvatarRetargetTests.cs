using System;
using System.Collections.Generic;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>
    /// D-21: CC0 rig -> Humanoid character through HumanPoseHandler. The rigs have different
    /// proportions, so segment directions (not joint positions) are compared.
    /// </summary>
    public class AvatarRetargetTests
    {
        const string BodyPath = "Packages/com.armirror.tracking/Runtime/Models/Body/tryon_body_v1.glb";
        const string AvatarPath = "Assets/Characters/Outfits/m01_tee_jeans.fbx";
        const string FixturePath = "Packages/com.armirror.tracking/Tests/Editor/Fixtures/pose_roundtrip.json";

        [Serializable] class Case { public PosePacket packet; public float[] expected; }
        [Serializable] class Fixture { public Case[] cases; }

        // (CC0 from, CC0 to, human from, human to)
        static readonly (string, string, HumanBodyBones, HumanBodyBones)[] Segments =
        {
            ("upperarm_l", "lowerarm_l", HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm),
            ("lowerarm_l", "hand_l", HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand),
            ("upperarm_r", "lowerarm_r", HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm),
            ("lowerarm_r", "hand_r", HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand),
            ("thigh_l", "calf_l", HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg),
            ("calf_l", "foot_l", HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot),
            ("thigh_r", "calf_r", HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg),
            ("calf_r", "foot_r", HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot),
            ("pelvis", "neck_01", HumanBodyBones.Hips, HumanBodyBones.Neck),
            ("neck_01", "head", HumanBodyBones.Neck, HumanBodyBones.Head),
        };

        GameObject _body, _avatar;
        AvatarDriver _driver;
        Dictionary<string, Transform> _bones;

        [SetUp]
        public void SetUp()
        {
            _body = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(BodyPath));
            _avatar = Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(AvatarPath));
            _bones = PoseApplier.FindBones(_body.transform);
            var host = new GameObject("driver");
            _driver = host.AddComponent<AvatarDriver>();
            _driver.source = _body.transform;
            _driver.target = _avatar.GetComponent<Animator>();
            _driver.occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _driver.Init();
        }

        [TearDown]
        public void TearDown()
        {
            Object.DestroyImmediate(_driver.gameObject);
            Object.DestroyImmediate(_body);
            Object.DestroyImmediate(_avatar);
        }

        float[] SegmentErrors()
        {
            var anim = _driver.target;
            var e = new float[Segments.Length];
            for (int i = 0; i < Segments.Length; i++)
            {
                var (a, b, ha, hb) = Segments[i];
                var d0 = _bones[b].position - _bones[a].position;
                var d1 = anim.GetBoneTransform(hb).position - anim.GetBoneTransform(ha).position;
                e[i] = Vector3.Angle(d0, d1);
            }
            return e;
        }

        [Test]
        public void AllCc0JointsMapToTargetBones()
        {
            Assert.IsTrue(_driver.target.avatar.isHuman, "FBX must be imported as Humanoid");
            Assert.AreEqual(AvatarDriver.BoneMap.GetLength(0), _driver.MappedCount);
        }

        [Test]
        public void TransferIsIndependentOfRootYaw()
        {
            var fx = JsonUtility.FromJson<Fixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath).text);
            var rest = PoseApplier.RestRotations(_bones);
            PoseApplier.Apply(fx.cases[3].packet, _bones, rest, _body.transform);
            _driver.Transfer();
            var e0 = SegmentErrors();
            _body.transform.rotation = Quaternion.Euler(0, 90, 0) * _body.transform.rotation;
            _driver.Transfer();
            var e1 = SegmentErrors();
            for (int i = 0; i < e0.Length; i++) Assert.AreEqual(e0[i], e1[i], 0.5f, $"segment {i}");
        }

        [Test]
        public void TransferredPoseFollowsSourceDirections()
        {
            var fx = JsonUtility.FromJson<Fixture>(AssetDatabase.LoadAssetAtPath<TextAsset>(FixturePath).text);
            var rest = PoseApplier.RestRotations(_bones);
            var log = new System.Text.StringBuilder();
            float worstRest = 0f, worstMedian = 0f;
            foreach (var c in fx.cases)
            {
                PoseApplier.Apply(c.packet, _bones, rest, _body.transform);
                _driver.Transfer();
                var e = SegmentErrors();
                var sorted = (float[])e.Clone();
                Array.Sort(sorted);
                float median = sorted[sorted.Length / 2];
                log.AppendLine($"case {c.packet.seq}: median {median:F1} max {sorted[^1]:F1} deg  [" +
                               string.Join(", ", Array.ConvertAll(e, x => x.ToString("F1"))) + "]");
                if (c.packet.seq == 0) worstRest = sorted[^1];
                worstMedian = Mathf.Max(worstMedian, median);
                // the root follows the CC0 placement
                Assert.Less(Vector3.Distance(_driver.target.transform.position, _body.transform.position), 1e-5f);
            }
            Debug.Log("[AvatarRetargetTests]\n" + log);
            // per-bone chains match exactly; only pelvis->neck spans a spine of other proportions
            Assert.Less(worstRest, 1f, "rest pose: segment direction error (deg)\n" + log);
            Assert.Less(worstMedian, 1f, "median segment direction error per pose (deg)\n" + log);
        }
    }
}
