using System;
using System.Globalization;
using System.Text.RegularExpressions;
using UnityEngine;

namespace Sim.Controllers {
    /// <summary>
    /// The window keys through the robot's own stack, when the sim's stack declares a teleop entry (crane passes
    /// it: --crane-teleop-topic, --crane-teleop-kind velocity|effort, --crane-teleop-state, --crane-teleop-field,
    /// --crane-teleop-driving, --crane-teleop-held). The keys go to that topic as a Twist (FLU: linear.x forward,
    /// linear.y left, angular.z counter-clockwise), SI body velocity or normalized effort, and the stack's own
    /// controller and arbitration drive the boat; the player writes no thrust. Whether the stack took the keys
    /// comes from its state topic (a JSON string whose field names the lane that drives): no state, or a state
    /// that never shows the driving lane, falls back to the player's own loop (one log line says why, and it
    /// tries the stack again later); a held lane (a chosen stop, a person on the remote) is respected.
    /// Nothing here knows any team's topic names: the stack file supplies them all.
    /// </summary>
    internal sealed class StackTeleop {
        internal enum Route { Stack, Local, Held }

        internal const float StateStaleSeconds = 3f;     // the stack's state repeats at least this often
        internal const float TakeSeconds = 0.6f;         // the driving lane must show within this of a press
        internal const float RetrySeconds = 30f;         // after a fallback, try the stack again this much later
        internal const float PublishHz = 20f;

        internal readonly string Topic, Kind, StateTopic, Driving;
        internal readonly string[] Held;
        private readonly Regex field;
        private float stateAt = float.NegativeInfinity, pressAt, localUntil = float.NegativeInfinity;
        private bool pressed, tookOnce;
        internal string Input { get; private set; }
        internal string Why { get; private set; } = "";

        internal bool Configured => !string.IsNullOrEmpty(Topic);
        internal bool Velocity => Kind != "effort";

        internal StackTeleop(string topic, string kind, string stateTopic, string fieldName, string driving,
            string held) {
            Topic = topic;
            Kind = string.IsNullOrEmpty(kind) ? "velocity" : kind;
            StateTopic = stateTopic;
            Driving = string.IsNullOrEmpty(driving) ? "manual" : driving;
            Held = (held ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries);
            field = new Regex("\"" + Regex.Escape(string.IsNullOrEmpty(fieldName) ? "input" : fieldName) +
                "\"\\s*:\\s*\"([^\"]*)\"");
        }

        internal static StackTeleop FromArgs(string[] args) => new(Read(args, "--crane-teleop-topic"),
            Read(args, "--crane-teleop-kind"), Read(args, "--crane-teleop-state"), Read(args, "--crane-teleop-field"),
            Read(args, "--crane-teleop-driving"), Read(args, "--crane-teleop-held"));

        internal void OnState(string json, float now) {
            Match m = field.Match(json ?? "");
            if (!m.Success) return;               // another schema: not a state we can read
            Input = m.Groups[1].Value;
            stateAt = now;
            if (pressed && Input == Driving) tookOnce = true;
        }

        internal void Press(float now) {
            if (pressed) return;
            pressed = true;
            pressAt = now;
            tookOnce = false;
        }

        internal void Release() => pressed = false;

        /// <summary>Where a held key goes now; Why says why the last fallback happened.</summary>
        internal Route Decide(float now) {
            if (!Configured) return Route.Local;
            if (now < localUntil) return Route.Local;
            if (string.IsNullOrEmpty(StateTopic)) return Route.Stack;     // no state declared: trust the stack
            if (now - stateAt > StateStaleSeconds)
                return Fallback(now, $"no state on {StateTopic} (the stack's drive is not up)");
            if (Array.IndexOf(Held, Input) >= 0) return Route.Held;
            if (pressed && !tookOnce && Input != Driving && now - pressAt > TakeSeconds)
                return Fallback(now, $"{StateTopic} shows {Input}, not {Driving}, {TakeSeconds:0.0} s after a key " +
                    "(nothing in the stack took the keys)");
            return Route.Stack;
        }

        private Route Fallback(float now, string why) {
            localUntil = now + RetrySeconds;
            Why = why;
            return Route.Local;
        }

        private static string Read(string[] args, string key) {
            int i = Array.IndexOf(args, key);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }

        internal static string Describe(Vector3 flu) => string.Format(CultureInfo.InvariantCulture,
            "{0:F2},{1:F2},{2:F2}", flu.x, flu.y, flu.z);
    }
}
