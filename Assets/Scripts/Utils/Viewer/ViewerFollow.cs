using UnityEngine;

namespace Sim.Utils.Viewer {
    /// <summary>
    /// Where the viewer thinks the robot is: a damped position and heading, plus a fraction of
    /// the robot's roll and pitch as a world-space tilt. Shots are composed in this frame.
    /// </summary>
    public readonly struct ViewerFrame {
        public readonly Vector3 Position;
        /// <summary>Heading [deg] about world up; 0 faces world +Z.</summary>
        public readonly float Yaw;
        /// <summary>World-space rotation that rocks a shot with the robot (identity = level).</summary>
        public readonly Quaternion Tilt;

        /// <summary>The frame's own velocity [m/s] and heading rate [deg/s]: the follow is a spring, so it carries
        /// momentum instead of snapping its rate to the robot's.</summary>
        public readonly Vector3 Velocity;
        public readonly float YawRate;

        public ViewerFrame(Vector3 position, float yaw, Quaternion tilt) : this(position, yaw, tilt, Vector3.zero, 0f) { }

        public ViewerFrame(Vector3 position, float yaw, Quaternion tilt, Vector3 velocity, float yawRate) {
            Position = position;
            Yaw = yaw;
            Tilt = tilt;
            Velocity = velocity;
            YawRate = yawRate;
        }

        public Quaternion Heading => Quaternion.Euler(0f, Yaw, 0f);
    }

    /// <summary>
    /// Follow math. Every damper is first-order exponential with a time constant, so it never
    /// overshoots a step, converges to 1/e of the error per time constant, and gives the same
    /// result for one long step as for many short ones (frame-rate independent).
    /// </summary>
    public static class ViewerFollow {
        /// <summary>Fraction of the remaining error removed over <paramref name="dt"/>.</summary>
        public static float Alpha(float timeConstant, float dt) =>
            timeConstant <= 0f ? 1f : 1f - Mathf.Exp(-Mathf.Max(0f, dt) / timeConstant);

        public static float Damp(float current, float target, float timeConstant, float dt) =>
            current + (target - current) * Alpha(timeConstant, dt);

        public static Vector3 Damp(Vector3 current, Vector3 target, float timeConstant, float dt) =>
            current + (target - current) * Alpha(timeConstant, dt);

        /// <summary>Damps along the shortest arc, so 350° → 10° passes through 0°.</summary>
        public static float DampAngle(float current, float target, float timeConstant, float dt) =>
            current + Mathf.DeltaAngle(current, target) * Alpha(timeConstant, dt);

        public static Quaternion Damp(Quaternion current, Quaternion target, float timeConstant, float dt) =>
            Quaternion.Slerp(current, target, Alpha(timeConstant, dt));

        /// <summary>
        /// Splits a robot attitude (+Z = its forward, +Y = its up) into heading [deg] and the
        /// world-space tilt scaled by <paramref name="fraction"/>: 0 keeps the shot level,
        /// 1 rocks it exactly with the robot.
        /// </summary>
        public static Quaternion PartialTilt(Quaternion attitude, float fraction, out float yaw) {
            Vector3 forward = attitude * Vector3.forward;
            Vector3 flat = new Vector3(forward.x, 0f, forward.z);
            // Pointing straight up or down has no heading; keep the attitude's own yaw.
            yaw = flat.sqrMagnitude > 1e-8f ? Quaternion.LookRotation(flat).eulerAngles.y : attitude.eulerAngles.y;
            Quaternion heading = Quaternion.Euler(0f, yaw, 0f);
            Quaternion local = Quaternion.Inverse(heading) * attitude;
            return heading * Scale(local, Mathf.Clamp01(fraction)) * Quaternion.Inverse(heading);
        }

        /// <summary>The rotation about the same axis by <paramref name="fraction"/> of the angle
        /// (exact; Quaternion.Slerp from identity is off by about 0.3 % at small angles).</summary>
        public static Quaternion Scale(Quaternion rotation, float fraction) {
            if (rotation.w < 0f) rotation = new Quaternion(-rotation.x, -rotation.y, -rotation.z, -rotation.w);
            Vector3 axis = new Vector3(rotation.x, rotation.y, rotation.z);
            float sinHalf = axis.magnitude;
            if (sinHalf < 1e-9f) return Quaternion.identity;
            float half = Mathf.Atan2(sinHalf, rotation.w) * fraction;
            axis *= Mathf.Sin(half) / sinHalf;
            return new Quaternion(axis.x, axis.y, axis.z, Mathf.Cos(half));
        }

        /// <summary>The frame sitting exactly on the robot.</summary>
        public static ViewerFrame Snap(Vector3 position, Quaternion attitude, float rollFraction) {
            Quaternion tilt = PartialTilt(attitude, rollFraction, out float yaw);
            return new ViewerFrame(position, yaw, tilt);
        }

        /// <summary>Exact step of a critically damped spring (natural frequency 2/<paramref name="timeConstant"/>):
        /// eases in and out with no overshoot of a step, lags a constant-speed target by speed x time constant (as the
        /// first-order damper did), and gives the same result for one long step as for many short ones.</summary>
        public static float Spring(float current, ref float velocity, float target, float timeConstant, float dt) {
            if (timeConstant <= 0f) { velocity = 0f; return target; }
            float w = 2f / timeConstant, e = current - target, decay = Mathf.Exp(-w * dt);
            float c = velocity + w * e;
            float next = (e + c * dt) * decay;
            velocity = (c - w * (e + c * dt)) * decay;
            return target + next;
        }

        public static Vector3 Spring(Vector3 current, ref Vector3 velocity, Vector3 target, float timeConstant, float dt) {
            float vx = velocity.x, vy = velocity.y, vz = velocity.z;
            var result = new Vector3(Spring(current.x, ref vx, target.x, timeConstant, dt),
                Spring(current.y, ref vy, target.y, timeConstant, dt), Spring(current.z, ref vz, target.z, timeConstant, dt));
            velocity = new Vector3(vx, vy, vz);
            return result;
        }

        /// <summary>Speed [m/s] above which the shot turns toward the robot's course over ground rather than its bow.</summary>
        public const float CourseSpeed = 0.4f;
        /// <summary>Heading error [deg] the shot ignores (a boat's yaw wobble and drift corrections).</summary>
        public const float YawDeadband = 4f;

        /// <summary>One step of <paramref name="frame"/> toward the robot, decoupled from it: the position on a
        /// critically damped spring, the heading on a slower one toward the robot's course over ground (its bow when
        /// slow) with a small deadband, and only a fraction of its roll and pitch.</summary>
        public static ViewerFrame Step(in ViewerFrame frame, Vector3 position, Quaternion attitude,
            IViewerFollowSettings settings, float dt) {
            Quaternion tilt = PartialTilt(attitude, settings.RollFraction, out float bow);
            Vector3 velocity = frame.Velocity;
            Vector3 next = Spring(frame.Position, ref velocity, position, settings.PositionTime, dt);
            Vector3 flat = new Vector3(velocity.x, 0f, velocity.z);
            float want = bow;
            float speed = flat.magnitude;
            if (speed > CourseSpeed) {
                float course = Quaternion.LookRotation(flat).eulerAngles.y;
                if (Mathf.Abs(Mathf.DeltaAngle(bow, course)) < 100f)        // going ahead: follow where it goes
                    want = bow + Mathf.DeltaAngle(bow, course) * Mathf.Clamp01((speed - CourseSpeed) / CourseSpeed);
            }
            float error = Mathf.DeltaAngle(frame.Yaw, want);
            float soft = Mathf.Sign(error) * Mathf.Max(0f, Mathf.Abs(error) - YawDeadband);
            float yawRate = frame.YawRate;
            float yaw = frame.Yaw + Spring(0f, ref yawRate, soft, settings.YawTime, dt);
            return new ViewerFrame(next, yaw, Damp(frame.Tilt, tilt, settings.TiltTime, dt), velocity, yawRate);
        }

        /// <summary>Zero velocity at both ends and monotonic in between: a transition never
        /// passes its endpoints.</summary>
        public static float Ease(float t) {
            t = Mathf.Clamp01(t);
            return t * t * (3f - 2f * t);
        }
    }

    /// <summary>The follow settings <see cref="ViewerFollow.Step"/> needs.</summary>
    public interface IViewerFollowSettings {
        /// <summary>Position time constant [s]; 0 is rigid.</summary>
        float PositionTime { get; }
        /// <summary>Heading time constant [s]; 0 is rigid.</summary>
        float YawTime { get; }
        /// <summary>Roll/pitch time constant [s]; 0 is rigid.</summary>
        float TiltTime { get; }
        /// <summary>Fraction [0, 1] of the robot's roll and pitch the shot inherits.</summary>
        float RollFraction { get; }
    }
}
