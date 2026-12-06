using UnityEditor;
using UnityEditor.SceneManagement;

namespace ArmMirror.FaceTracking.EditorTools
{
    /// <summary>
    /// When the project opens on an empty, unsaved scene (Unity's "Untitled"), open
    /// FaceTracking.unity instead, so pressing Play right away runs the app.
    /// </summary>
    [InitializeOnLoad]
    static class OpenSceneOnLoad
    {
        static OpenSceneOnLoad()
        {
            if (SessionState.GetBool("ArmMirror.FaceTracking.Opened", false)) return;
            SessionState.SetBool("ArmMirror.FaceTracking.Opened", true);
            EditorApplication.delayCall += () =>
            {
                if (UnityEngine.Application.isBatchMode || EditorApplication.isPlayingOrWillChangePlaymode) return;
                var active = EditorSceneManager.GetActiveScene();
                if (!string.IsNullOrEmpty(active.path) || active.isDirty || EditorSceneManager.sceneCount > 1) return;
                if (AssetDatabase.LoadAssetAtPath<SceneAsset>(FaceSceneBuilder.ScenePath) == null) return;
                EditorSceneManager.OpenScene(FaceSceneBuilder.ScenePath);
            };
        }
    }
}
