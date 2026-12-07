using System;
using System.IO;
using UnityEngine;

namespace ArmMirror
{
    /// <summary>
    /// Default frame-ring path shared with Python <c>arm.core.frame_mmap.default_ring_path</c> (D-29).
    /// macOS stays on <c>/tmp/armirror.ring</c>. Windows uses
    /// <c>%LOCALAPPDATA%\armirror\armirror.ring</c> (same folder as
    /// <see cref="Environment.SpecialFolder.LocalApplicationData"/>).
    /// An empty path or the macOS default is rewritten on Windows; any other path is used as set,
    /// and must match <c>bridge.ring_path</c>.
    /// </summary>
    public static class RingPaths
    {
        public const string MacDefault = "/tmp/armirror.ring";

        public static string PlatformDefault()
        {
            return For(Application.platform,
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Path.GetTempPath());
        }

        /// <summary>Path to open. Scenes keep <see cref="MacDefault"/>; Windows swaps it at runtime.</summary>
        public static string Resolve(string configured)
        {
            return Resolve(configured, Application.platform,
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Path.GetTempPath());
        }

        public static string For(RuntimePlatform platform, string localAppData, string tempDir)
        {
            if (platform != RuntimePlatform.WindowsEditor && platform != RuntimePlatform.WindowsPlayer)
                return MacDefault;
            var baseDir = string.IsNullOrEmpty(localAppData) ? tempDir : localAppData;
            if (string.IsNullOrEmpty(baseDir)) baseDir = ".";
            return Path.Combine(baseDir, "armirror", "armirror.ring");
        }

        public static string Resolve(string configured, RuntimePlatform platform,
                                     string localAppData, string tempDir)
        {
            if (string.IsNullOrEmpty(configured) || configured == MacDefault)
                return For(platform, localAppData, tempDir);
            return configured;
        }
    }
}
