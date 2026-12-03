using NUnit.Framework;
using Sim.Controllers;
using UnityEngine;

namespace Sim.Tests.Editor {
    /// <summary>Manual drive assist: the key mapping, when it is on, and that it takes a twin-like asymmetry
    /// (unequal thruster gains, surge-to-yaw coupling, a sway bias) out of a held key on a toy plant; and that the
    /// ROS loop, which now shares its tracker, is unchanged.</summary>
    public sealed class ManualDriveAssistTests {
        private static readonly Vector3 Envelope = new(0.8587f, 0.46f, 1.264f);   // blastoise-twin

        [Test]
        public void KeysBecomeAnFluVelocityRequestScaledByTheEnvelope() {
            var assist = new ManualDriveAssist(Envelope);
            Assert.AreEqual(new Vector3(Envelope.x, 0f, 0f), assist.Request(new Vector2(0f, 1f), 0f));   // W
            Assert.AreEqual(new Vector3(0f, -Envelope.y, 0f), assist.Request(new Vector2(1f, 0f), 0f));  // D: right
            Assert.AreEqual(new Vector3(0f, 0f, -Envelope.z), assist.Request(Vector2.zero, 1f));          // angular z = -yaw
            Assert.AreEqual(new Vector3(-Envelope.x, 0f, 0f), assist.Request(new Vector2(0f, -3f), 0f));  // clamped
        }

        [TestCase(new string[0], false, true)]
        [TestCase(new string[0], true, false)]
        [TestCase(new[] { "--crane-worker" }, false, false)]
        [TestCase(new[] { "--crane-benchmark" }, false, false)]
        [TestCase(new[] { "--crane-manual-assist", "off" }, false, false)]
        [TestCase(new[] { "--crane-manual-assist", "on" }, true, true)]
        public void OnForAPersonAtTheWindowOnly(string[] args, bool batch, bool on) =>
            Assert.AreEqual(on, ManualDriveAssist.DefaultOn(args, batch));

        /// <summary>A first-order plant per axis with the twin's kinds of asymmetry: forward effort turns and
        /// sways the boat. Open loop (full forward, as the keys did) it yaws and crabs; with the assist,
        /// yaw rate and sway settle near zero while surge tracks the request.</summary>
        [Test]
        public void HoldingForwardTracksStraightWhereOpenLoopCrabsAndYaws() {
            const float dt = 0.02f, seconds = 20f;
            Vector3 Run(bool assisted) {
                var assist = new ManualDriveAssist(Envelope);
                Vector3 v = Vector3.zero;
                for (float t = 0f; t < seconds; t += dt) {
                    Vector3 request = assist.Request(new Vector2(0f, 1f), 0f);
                    Vector3 effort = assisted ? assist.Effort(request, v, dt) : new Vector3(1f, 0f, 0f);
                    v = Step(v, effort, dt);
                }
                return v;
            }
            Vector3 open = Run(false), held = Run(true);
            Assert.Greater(Mathf.Abs(open.z), 0.05f, "the toy plant must yaw open loop");
            Assert.Greater(Mathf.Abs(open.y), 0.03f, "the toy plant must crab open loop");
            Assert.Less(Mathf.Abs(held.z), 0.01f, $"yaw rate with assist {held.z}");
            Assert.Less(Mathf.Abs(held.y), 0.01f, $"sway with assist {held.y}");
            Assert.AreEqual(Envelope.x, held.x, 0.05f * Envelope.x, "surge tracks the request");
        }

        [Test]
        public void ReleasingResetsTheIntegrals() {
            var assist = new ManualDriveAssist(Envelope);
            Vector3 request = assist.Request(new Vector2(0f, 1f), 0f);
            for (int i = 0; i < 200; i++) assist.Effort(request, new Vector3(0.2f, 0.1f, 0.1f), 0.02f);
            assist.Reset();
            Assert.AreEqual(Vector3.zero, assist.Effort(Vector3.zero, Vector3.zero, 0.02f));
        }

        /// <summary>ROS cmd_vel drives through the same tracker; with the ROS gains (no yaw integral, idle axes
        /// reset) it gives exactly what ROSOmniXCommand computed inline before.</summary>
        [Test]
        public void TheRosConfigurationIsTheFormerRosLoopExactly() {
            const float scale = 1f, yawScale = 1f, ff = 0.21f, yff = 0.24f, kp = 0.1f, ykp = 0.05f, ki = 0.1f, lim = 0.2f;
            var tracker = new BodyVelocityTracker(new Vector3(scale, scale, yawScale), new BodyVelocityTracker.Gains {
                LinearFeedForward = ff, YawFeedForward = yff, LinearKp = kp, YawKp = ykp, LinearKi = ki, IntegralLimit = lim
            });
            float fI = 0f, lI = 0f, pF = 0f, pL = 0f;
            var random = new System.Random(7);
            float R() => (float)(random.NextDouble() * 2.4 - 1.2);
            for (int i = 0; i < 2000; i++) {
                var desired = i % 97 == 0 ? Vector3.zero : new Vector3(R(), R(), R());
                var measured = new Vector3(R(), R(), R());
                ROSOmniXCommand.UpdateNormalizedLinearIntegral(desired.x, measured.x, scale, ki, lim, 0.02f, ref fI, ref pF);
                ROSOmniXCommand.UpdateNormalizedLinearIntegral(desired.y, measured.y, scale, ki, lim, 0.02f, ref lI, ref pL);
                var before = new Vector3(
                    Mathf.Clamp(ROSOmniXCommand.CalculateNormalizedLinearEffort(desired.x, measured.x, scale, ff, kp) + fI, -1f, 1f),
                    Mathf.Clamp(ROSOmniXCommand.CalculateNormalizedLinearEffort(desired.y, measured.y, scale, ff, kp) + lI, -1f, 1f),
                    ROSOmniXCommand.CalculateNormalizedYawEffort(desired.z, measured.z, yawScale, yff, ykp));
                Assert.AreEqual(before, tracker.Effort(desired, measured, 0.02f), $"step {i}");
            }
        }

        private static Vector3 Step(Vector3 v, Vector3 effort, float dt) {
            // Thruster gain imbalance appears as forward effort leaking into yaw and sway; full effort reaches a
            // bit over the envelope, as a real boat's top speed sits at its validity edge.
            var gain = new Vector3(1.05f * Envelope.x, 1.0f * Envelope.y, 1.0f * Envelope.z);
            var target = new Vector3(gain.x * effort.x, gain.y * effort.y + 0.12f * effort.x,
                gain.z * effort.z + 0.15f * effort.x);
            var tau = new Vector3(1.5f, 1.0f, 0.6f);
            return v + Vector3.Scale(target - v, new Vector3(dt / tau.x, dt / tau.y, dt / tau.z));
        }
    }
}
