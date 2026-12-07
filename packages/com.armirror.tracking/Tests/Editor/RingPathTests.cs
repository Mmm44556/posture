using System.IO;
using NUnit.Framework;
using UnityEngine;

namespace ArmMirror.Tests
{
    public class RingPathTests
    {
        const string Local = @"C:\Users\a\AppData\Local";
        const string Temp = @"C:\Users\a\AppData\Local\Temp";

        [Test]
        public void MacKeepsTmpAndCustomPaths()
        {
            Assert.AreEqual(RingPaths.MacDefault, RingPaths.For(RuntimePlatform.OSXEditor, Local, Temp));
            Assert.AreEqual(RingPaths.MacDefault,
                RingPaths.Resolve(RingPaths.MacDefault, RuntimePlatform.OSXEditor, "", ""));
            Assert.AreEqual(RingPaths.MacDefault,
                RingPaths.Resolve("", RuntimePlatform.OSXPlayer, Local, Temp));
            Assert.AreEqual("/custom/ring",
                RingPaths.Resolve("/custom/ring", RuntimePlatform.OSXEditor, Local, Temp));
        }

        [Test]
        public void WindowsRewritesTheMacDefault()
        {
            string expected = Path.Combine(Local, "armirror", "armirror.ring");
            Assert.AreEqual(expected, RingPaths.For(RuntimePlatform.WindowsEditor, Local, Temp));
            Assert.AreEqual(expected,
                RingPaths.Resolve(RingPaths.MacDefault, RuntimePlatform.WindowsPlayer, Local, Temp));
            Assert.AreEqual(expected,
                RingPaths.Resolve(null, RuntimePlatform.WindowsEditor, Local, Temp));
            Assert.AreEqual(Path.Combine(Temp, "armirror", "armirror.ring"),
                RingPaths.Resolve(RingPaths.MacDefault, RuntimePlatform.WindowsEditor, "", Temp));
            Assert.AreEqual(@"D:\mirror\a.ring",
                RingPaths.Resolve(@"D:\mirror\a.ring", RuntimePlatform.WindowsEditor, Local, Temp));
        }
    }
}
