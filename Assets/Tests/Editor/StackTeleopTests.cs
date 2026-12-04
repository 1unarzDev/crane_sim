using NUnit.Framework;
using Sim.Controllers;

namespace Sim.Tests.Editor {
    /// <summary>Where the window keys go when the sim's stack declares a teleop entry: to the stack while its
    /// state shows the driving lane, to the player's own loop when the stack is not up or never takes them
    /// (retried later), and nowhere while the stack holds.</summary>
    public sealed class StackTeleopTests {
        private static StackTeleop Teleop() => new("/teleop", "velocity", "/state", "input", "manual", "hold,rc");
        private static string State(string input) => $"{{\"schema\": \"x/1\", \"input\": \"{input}\", \"n\": 3}}";

        [Test]
        public void WithNoTeleopEntryTheKeysDriveInThePlayer() =>
            Assert.AreEqual(StackTeleop.Route.Local, new StackTeleop(null, null, null, null, null, null).Decide(0f));

        [Test]
        public void WithNoStateTheStackIsNotUp() {
            StackTeleop t = Teleop();
            t.Press(0f);
            Assert.AreEqual(StackTeleop.Route.Local, t.Decide(0.1f));
            StringAssert.Contains("no state on /state", t.Why);
        }

        [Test]
        public void AStackThatTakesTheKeysKeepsThem() {
            StackTeleop t = Teleop();
            t.OnState(State("auto"), 0f);
            t.Press(0f);
            Assert.AreEqual(StackTeleop.Route.Stack, t.Decide(0.1f));
            t.OnState(State("manual"), 0.2f);
            Assert.AreEqual(StackTeleop.Route.Stack, t.Decide(2f));
        }

        [Test]
        public void AStackThatNeverTakesThemFallsBackThenRetries() {
            StackTeleop t = Teleop();
            t.OnState(State("auto"), 0f);
            t.Press(0f);
            Assert.AreEqual(StackTeleop.Route.Stack, t.Decide(StackTeleop.TakeSeconds - 0.1f));
            Assert.AreEqual(StackTeleop.Route.Local, t.Decide(StackTeleop.TakeSeconds + 0.1f));
            StringAssert.Contains("shows auto, not manual", t.Why);
            t.Release();
            float later = StackTeleop.TakeSeconds + StackTeleop.RetrySeconds + 1f;
            t.OnState(State("idle"), later);
            t.Press(later);
            Assert.AreEqual(StackTeleop.Route.Stack, t.Decide(later + 0.1f));
        }

        [Test]
        public void AHoldIsRespectedAndAnUnreadableStateIgnored() {
            StackTeleop t = Teleop();
            t.OnState(State("hold"), 0f);
            t.Press(0f);
            Assert.AreEqual(StackTeleop.Route.Held, t.Decide(1f));
            t.OnState("{\"schema\": \"other/2\"}", 1f);
            Assert.AreEqual("hold", t.Input);
        }

        [Test]
        public void CraneArgsNameEverything() {
            StackTeleop t = StackTeleop.FromArgs(new[] { "x", "--crane-teleop-topic", "/a", "--crane-teleop-kind",
                "effort", "--crane-teleop-state", "/s", "--crane-teleop-driving", "keys" });
            Assert.AreEqual("/a", t.Topic);
            Assert.IsFalse(t.Velocity);
            Assert.AreEqual("/s", t.StateTopic);
            Assert.AreEqual("keys", t.Driving);
        }
    }
}
