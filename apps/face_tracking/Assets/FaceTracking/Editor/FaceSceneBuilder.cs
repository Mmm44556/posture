using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace ArmMirror.FaceTracking.EditorTools
{
    /// <summary>
    /// Creates Assets/Scenes/FaceTracking.unity: a camera and a "Tracker" object with
    /// FaceReceiver + FaceTrackingView (the view builds its UI at runtime). Menu
    /// ArmMirror/Build Face Tracking Scene, or batch mode:
    /// <c>Unity -batchmode -projectPath apps/face_tracking -executeMethod
    /// ArmMirror.FaceTracking.EditorTools.FaceSceneBuilder.Build -quit</c>.
    /// </summary>
    public static class FaceSceneBuilder
    {
        public const string ScenePath = "Assets/Scenes/FaceTracking.unity";

        [MenuItem("ArmMirror/Build Face Tracking Scene")]
        public static void Build()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var camGo = new GameObject("Main Camera", typeof(Camera), typeof(AudioListener));
            camGo.tag = "MainCamera";
            var cam = camGo.GetComponent<Camera>();
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Color.black;
            cam.orthographic = true;

            var tracker = new GameObject("Tracker", typeof(FaceReceiver), typeof(FaceTrackingView));
            tracker.GetComponent<FaceTrackingView>().face = tracker.GetComponent<FaceReceiver>();

            System.IO.Directory.CreateDirectory("Assets/Scenes");
            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
            AssetDatabase.SaveAssets();
            Debug.Log("[FaceSceneBuilder] wrote " + ScenePath);
        }
    }
}
