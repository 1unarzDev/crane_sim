using System;
using UnityEngine;
using Sim.Actuators.Motors;
using Sim.Physics.Water.Boat;
using Sim.Utils;
using UnityEngine.InputSystem;

namespace Sim.Controllers {
    public class OmniXController : MonoBehaviour, IControllerBase {
        [SerializeField] private InputActionReference linearAction, angularAction;
        private Vector2 linearInput;
        private float angularInput;
        public ThrusterConfig config; // Assumes all thrusters have this configuration
        public Thruster frontLeft, frontRight, rearLeft, rearRight;
        public bool movementOverride = false;     // the keys drive the thrusters here (ROS command adapters yield)

        // The window keys (Docs/Sim.md "Watching"). F2 toggles assist. With assist on they go through the robot's
        // own stack when the sim's stack declares a teleop entry and its state shows it took them (StackTeleop),
        // else through the player's velocity loop (ManualDriveAssist); assist off sends full thrust straight to
        // the thrusters, as before. Commands from ROS never pass through here (they call SetMotion directly).
        private const float ChipSeconds = 3f;
        private ManualDriveAssist assist;
        private StackTeleop teleop;
        private IPhysicsBody body;
        private bool assistOn, manualLogged, stackSending;
        private StackTeleop.Route route = StackTeleop.Route.Local;
        private float chipUntil, nextPublish;
        private string loggedWhy = "";
        private GUIStyle chipStyle;

        private void Awake() {
            string[] args = Environment.GetCommandLineArgs();
            assistOn = ManualDriveAssist.DefaultOn(args, Application.isBatchMode);
            teleop = StackTeleop.FromArgs(args);
            if (teleop.Configured) StackTeleopLink.Start(this, teleop);
        }

        public bool AssistOn => assistOn;

        private void OnEnable() {
            linearAction.action.performed += OnLinearPerformed;
            linearAction.action.canceled += OnLinearCanceled;

            angularAction.action.performed += OnAngularPerformed;
            angularAction.action.canceled += OnAngularCanceled;

            linearAction.action.Enable();
            angularAction.action.Enable();
        }

        private void OnDisable() {
            linearAction.action.performed -= OnLinearPerformed;
            linearAction.action.canceled -= OnLinearCanceled;

            angularAction.action.performed -= OnAngularPerformed;
            angularAction.action.canceled -= OnAngularCanceled;

            linearAction.action.Disable();
            angularAction.action.Disable();
        }

        private void OnLinearPerformed(InputAction.CallbackContext ctx) {
            linearInput = ctx.ReadValue<Vector2>();
            Move();
        }

        private void OnLinearCanceled(InputAction.CallbackContext ctx) {
            linearInput = Vector2.zero;
            Move();
        }

        private void OnAngularPerformed(InputAction.CallbackContext ctx) {
            angularInput = ctx.ReadValue<float>();
            Move();
        }

        private void OnAngularCanceled(InputAction.CallbackContext ctx) {
            angularInput = 0;
            Move();
        }

        private bool HasInput => linearInput.sqrMagnitude > 1e-6f || Mathf.Abs(angularInput) > 1e-3f;

        private void Move() {
            float now = Time.unscaledTime;
            if (HasInput && !manualLogged) {
                manualLogged = true;
                chipUntil = now + ChipSeconds;
                Debug.Log($"CRANE_MANUAL_DRIVE manual_assist={(assistOn ? "on" : "off")}" +
                    (teleop.Configured ? $" stack_teleop={teleop.Topic}" : "") + " (F2 toggles assist)");
            }
            if (HasInput) teleop.Press(now);
            else teleop.Release();
            Route(now);
        }

        /// <summary>Where the keys go now, and what that means for the thrusters.</summary>
        private void Route(float now) {
            StackTeleop.Route next = !assistOn ? StackTeleop.Route.Local : teleop.Decide(now);
            if (next == StackTeleop.Route.Local && teleop.Configured && assistOn && teleop.Why != loggedWhy) {
                loggedWhy = teleop.Why;
                Debug.Log($"CRANE_MANUAL_DRIVE the keys drive in the player: {teleop.Why}");
            }
            if (next != StackTeleop.Route.Stack && stackSending) StopStack();
            route = next;
            if (next != StackTeleop.Route.Local) {          // the stack drives (or holds): the player writes no thrust
                if (movementOverride) {
                    movementOverride = false;
                    assist?.Reset();
                    SetMotion(Vector3.zero, Vector3.zero);
                }
                if (next == StackTeleop.Route.Stack && HasInput) PublishStack(now, force: !stackSending);
                if (next == StackTeleop.Route.Stack && !HasInput && stackSending) StopStack();
                return;
            }
            movementOverride = HasInput;
            if (assistOn && ResolveAssist()) {
                if (!HasInput) {                  // released: thrust off as before, nothing held
                    assist.Reset();
                    SetMotion(Vector3.zero, Vector3.zero);
                }
                return;                           // FixedUpdate tracks the request while a key is held
            }
            SetMotion(new Vector3(linearInput.x, linearInput.y, 0), new Vector3(0, 0, angularInput));
        }

        private void PublishStack(float now, bool force = false) {
            if (!force && now < nextPublish) return;
            nextPublish = now + 1f / StackTeleop.PublishHz;
            Vector3 envelope = ResolveAssist() ? assist.Envelope : Vector3.one;
            Vector3 request = teleop.Velocity ? ManualDriveAssist.KeyRequest(linearInput, angularInput, envelope) :
                ManualDriveAssist.KeyRequest(linearInput, angularInput, Vector3.one);
            StackTeleopLink.Publish(teleop.Topic, request);
            stackSending = true;
        }

        private void StopStack() {
            StackTeleopLink.Publish(teleop.Topic, Vector3.zero);       // one zero: the lane then goes stale
            stackSending = false;
        }

        internal void OnStackState(string json) {
            teleop.OnState(json, Time.unscaledTime);
        }

        /// <summary>The body and the card's envelope, found the first time the keys need them.</summary>
        private bool ResolveAssist() {
            if (assist != null) return true;
            var articulation = GetComponent<ArticulationBody>() ?? GetComponentInParent<ArticulationBody>();
            var rigidbody = GetComponent<Rigidbody>() ?? GetComponentInParent<Rigidbody>();
            body = articulation != null ? new ArticulationBodyAdapter(articulation) :
                rigidbody != null ? new RigidbodyAdapter(rigidbody) : null;
            MarineSurfacePlant plant = GetComponentInParent<MarineSurfacePlant>();
            if (plant == null) plant = FindAnyObjectByType<MarineSurfacePlant>();
            ProfileEnvelope envelope = plant != null && plant.Parameters != null ? plant.Parameters.envelope :
                new MarineSurfaceParameters().envelope;     // the card default when no plant is configured
            assist = new ManualDriveAssist(new Vector3(envelope.surge, envelope.sway, envelope.yaw));
            if (body == null) Debug.LogWarning("CRANE_MANUAL_DRIVE no physics body: the player's loop cannot run");
            return true;
        }

        private void FixedUpdate() {
            if (!assistOn || !HasInput || route != StackTeleop.Route.Local || assist == null || body == null) return;
            Vector3 linear = RoboBoatRosFrame.ToRosLocalUnity(body.transform.InverseTransformDirection(body.linearVelocity));
            Vector3 angular = RoboBoatRosFrame.ToRosLocalUnity(body.transform.InverseTransformDirection(body.angularVelocity));
            Vector3 effort = assist.Effort(assist.Request(linearInput, angularInput),
                new Vector3(linear.z, -linear.x, -angular.y), Time.fixedDeltaTime);
            ROSOmniXCommand.ToControllerMotion(effort.x, effort.y, effort.z, out Vector3 motion, out Vector3 turn);
            SetMotion(motion, turn);
        }

        private void Update() {
            float now = Time.unscaledTime;
            if (Keyboard.current != null && Keyboard.current.f2Key.wasPressedThisFrame) {
                assistOn = !assistOn;
                assist?.Reset();
                chipUntil = now + ChipSeconds;
                Debug.Log($"CRANE_MANUAL_DRIVE manual_assist={(assistOn ? "on" : "off")}");
                Route(now);
                return;
            }
            if (!HasInput || !teleop.Configured || !assistOn) return;
            Route(now);                                     // the stack's state may change while a key is held
            if (route == StackTeleop.Route.Stack) PublishStack(now);
        }

        private string ChipText() => !assistOn ? "assist off  (F2)" :
            route == StackTeleop.Route.Stack ? "assist: robot stack  (F2)" :
            route == StackTeleop.Route.Held ? $"held by the stack ({teleop.Input})" : "assist on  (F2)";

        private void OnGUI() {
            if (Application.isBatchMode || (Time.unscaledTime > chipUntil && !HasInput)) return;
            chipStyle ??= new GUIStyle(GUI.skin.box) { fontSize = 13, alignment = TextAnchor.MiddleCenter };
            GUI.Box(new Rect(12, Screen.height - 34, 210, 24), ChipText(), chipStyle);
        }

        // TODO: More accurately model desired linear and angular velocity (not just full forward throttle/backward/angular)
        public void SetMotion(Vector3 linear, Vector3 angular) {
            float maximum = config.GetMaxCommand();
            float x = linear.x;
            float y = linear.y;
            float yaw = angular.z;

            // Combine translation and yaw before saturation. The previous mutually exclusive
            // branches discarded Nav2 forward velocity whenever angular.z was non-zero, making
            // curved paths impossible.
            float fl = -x - y - yaw;
            float fr = x - y + yaw;
            float rl = -x + y + yaw;
            float rr = x + y - yaw;
            float peak = Mathf.Max(1f, Mathf.Abs(fl), Mathf.Abs(fr), Mathf.Abs(rl),
                Mathf.Abs(rr));
            float scale = maximum / peak;

            frontLeft.SetCommand(fl * scale);
            frontRight.SetCommand(fr * scale);
            rearLeft.SetCommand(rl * scale);
            rearRight.SetCommand(rr * scale);
        }
    }
}
