using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace Sim.Course {
    /// <summary>
    /// <c>--crane-course-shots DIR</c>: once the course is built, photograph it to DIR (PNG): each task's area from
    /// above and a close look at one element of each kind worth checking by eye (the light buoy, a dock slip with
    /// its sign and indicator, each delivery boat, the moored boat, the light sign). <c>--crane-course-shots-quit</c>
    /// quits the player after the last picture. Logs <c>CRANE_COURSE_SHOTS dir= n=</c>. It moves no course object.
    /// </summary>
    public sealed class CourseShots : MonoBehaviour {
        const int Width = 1280, Height = 720;
        static readonly string[] CloseKinds = {
            "roboboat/light_buoy", "roboboat/dock_sign", "roboboat/hull_water_yellow", "roboboat/hull_water_orange",
            "roboboat/hull_ball_black", "roboboat/moored_boat", "roboboat/light_sign", "roboboat/taylor_red",
            "roboboat/a0_red"
        };

        string dir;
        bool quit;
        readonly List<(string name, Bounds bounds, Vector3 from)> shots = new List<(string, Bounds, Vector3)>();

        public static void Install(string[] args, JObj truth, Transform root) {
            int i = Array.IndexOf(args, "--crane-course-shots");
            if (i < 0 || i + 1 >= args.Length) return;
            var shots = new GameObject("Course Shots").AddComponent<CourseShots>();
            shots.dir = args[i + 1];
            shots.quit = Array.IndexOf(args, "--crane-course-shots-quit") >= 0;
            shots.Plan(truth, root);
        }

        /// <summary>No generated course (no --crane-course-family / replay): photograph the hand-placed course as the
        /// scene has it, group by group, with close looks at the same kinds of object, for side-by-side comparison.</summary>
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void InstallHand() {
            string[] args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, "--crane-course-shots");
            if (i < 0 || i + 1 >= args.Length || Array.IndexOf(args, "--crane-course-family") >= 0 ||
                Array.IndexOf(args, "--crane-course-replay") >= 0) return;
            bool done = false;
            UnityEngine.SceneManagement.SceneManager.sceneLoaded += (_, _) => {
                if (done || GameObject.Find("Marina") == null) return;
                done = true;
                var shots = new GameObject("Course Shots").AddComponent<CourseShots>();
                shots.dir = args[i + 1];
                shots.quit = Array.IndexOf(args, "--crane-course-shots-quit") >= 0;
                shots.PlanHand();
            };
        }

        static readonly (string group, string task)[] HandGroups = {
            ("GateTraversal", "entry_gates"), ("NavigationChannel", "debris_clearance"), ("SpeedChallenge", "speed_challenge"),
            ("DeliveryBoats", "supply_drop"), ("Marina", "marina")
        };
        static readonly (string obj, string kind)[] HandClose = {
            ("GreenLightStand", "light_buoy"), ("Dock0", "dock_sign"), ("YellowDeliveryBoat0", "hull_water_yellow"),
            ("BlackDeliveryBoat0", "hull_ball_black"), ("RedPoleBuoy0", "taylor_red"), ("RedBuoy0", "a0_red")
        };

        /// <summary><c>--crane-course-shots-objects A,B,C</c>: also photograph these scene objects (tents, the shore,
        /// the boat), each from two sides and from afar, in either mode.</summary>
        void PlanObjects() {
            string[] args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, "--crane-course-shots-objects");
            if (i < 0 || i + 1 >= args.Length) return;
            foreach (string name in args[i + 1].Split(',')) {
                GameObject o = GameObject.Find(name.Trim());
                if (o == null) { Debug.LogWarning($"CRANE_COURSE_SHOTS no object {name}"); continue; }
                Bounds b = CourseVisuals.WorldBounds(o);
                float size = Mathf.Max(b.size.magnitude, 0.6f);
                Vector3 front = o.transform.forward;
                string n = name.Trim().Replace(' ', '_');
                shots.Add(($"obj-{n}", b, (front * 1.2f + Vector3.up * 0.45f) * size));
                shots.Add(($"obj-{n}-back", b, (-front * 1.2f + Vector3.up * 0.45f) * size));
                shots.Add(($"obj-{n}-side", b, (o.transform.right * 1.2f + Vector3.up * 0.3f) * size));
                shots.Add(($"obj-{n}-far", b, (front * 3f + Vector3.up * 0.8f) * size));
            }
        }

        void PlanHand() {
            PlanObjects();
            foreach (var (group, task) in HandGroups) {
                GameObject g = GameObject.Find(group);
                if (g == null) continue;
                Bounds b = CourseVisuals.WorldBounds(g);
                float size = Mathf.Max(b.size.x, b.size.z, 4f);
                shots.Add(($"task-{task}", b, new Vector3(0.35f, 0.9f, -0.55f) * size));
            }
            foreach (var (obj, kind) in HandClose) {
                GameObject o = GameObject.Find(obj);
                if (o == null) continue;
                Bounds b = CourseVisuals.WorldBounds(o);
                float size = Mathf.Max(b.size.magnitude, 0.6f);
                Vector3 front = o.transform.forward;
                shots.Add(($"close-{kind}", b, (front * 1.6f + Vector3.up * 0.7f) * size));
                shots.Add(($"close-{kind}-back", b, (-front * 1.6f + Vector3.up * 0.7f) * size));
            }
        }

        void Plan(JObj truth, Transform root) {
            PlanObjects();
            var areas = new Dictionary<string, Bounds>();
            var firstOfKind = new Dictionary<string, Transform>();
            foreach (JObj e in truth.Arr("elements")) {
                Transform t = root.Find(e.Str("id"));
                if (t == null) continue;
                Bounds b = CourseVisuals.WorldBounds(t.gameObject);
                string task = e.Str("task") ?? "course";
                if (areas.TryGetValue(task, out Bounds a)) b.Encapsulate(a);
                areas[task] = b;
                string kind = e.Str("kind");
                if (!firstOfKind.ContainsKey(kind)) firstOfKind[kind] = t;
            }
            foreach (var area in areas) {
                float size = Mathf.Max(area.Value.size.x, area.Value.size.z, 4f);
                shots.Add(($"task-{area.Key}", area.Value, new Vector3(0.35f, 0.9f, -0.55f) * size));
            }
            foreach (string kind in CloseKinds) {
                if (!firstOfKind.TryGetValue(kind, out Transform t)) continue;
                Bounds b = CourseVisuals.WorldBounds(t.gameObject);
                if (kind == "roboboat/dock_sign") b.Expand(new Vector3(2.5f, 0.5f, 2.5f));   // the slip around it
                float size = Mathf.Max(b.size.magnitude, 0.6f);
                // from the side the element faces (its +z), a little above: signs and panels show their front
                Vector3 front = t.forward;
                string name = kind.Substring(kind.IndexOf('/') + 1);
                shots.Add(($"close-{name}", b, (front * 1.6f + Vector3.up * 0.7f) * size));
                shots.Add(($"close-{name}-back", b, (-front * 1.6f + Vector3.up * 0.7f) * size));   // the other light
                if (kind == "roboboat/dock_sign") {                                               // the slip in plan
                    Bounds sign = CourseVisuals.WorldBounds(t.gameObject);
                    sign.Expand(new Vector3(1.2f, 0f, 1.2f));
                    shots.Add(($"close-{name}-top", sign, Vector3.up * 3.2f + front * 0.05f));
                }
            }
        }

        IEnumerator Start() {
            // --crane-course-shots-hide A,B: hide these scene objects first (to see what draws what)
            string[] args = Environment.GetCommandLineArgs();
            int hi = Array.IndexOf(args, "--crane-course-shots-hide");
            if (hi >= 0 && hi + 1 < args.Length)
                foreach (string name in args[hi + 1].Split(',')) {
                    var o = GameObject.Find(name.Trim());
                    if (o != null) o.SetActive(false); else Debug.LogWarning($"CRANE_COURSE_SHOTS no object {name} to hide");
                }
            for (int k = 0; k < 90; k++) yield return null;     // let the water, lights and exposure settle
            Directory.CreateDirectory(dir);
            var cam = new GameObject("Course Shots Camera").AddComponent<Camera>();
            Camera main = Camera.main;
            if (main != null) cam.CopyFrom(main);
            cam.fieldOfView = 50f;
            cam.nearClipPlane = 0.05f;
            cam.farClipPlane = 2000f;
            var rt = new RenderTexture(Width, Height, 24, RenderTextureFormat.ARGB32);
            cam.targetTexture = rt;
            var tex = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            int n = 0;
            foreach (var (name, bounds, from) in shots) {
                cam.transform.position = bounds.center + from;
                cam.transform.LookAt(bounds.center);
                for (int k = 0; k < 4; k++) {                  // a few frames: temporal effects converge
                    yield return new WaitForEndOfFrame();
                    cam.Render();
                }
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
                tex.Apply();
                RenderTexture.active = null;
                File.WriteAllBytes(Path.Combine(dir, name + ".png"), tex.EncodeToPNG());
                n++;
            }
            Debug.Log($"CRANE_COURSE_SHOTS dir={dir} n={n}");
            cam.targetTexture = null;
            Destroy(cam.gameObject);
            rt.Release();
            if (quit) Application.Quit(0);
        }
    }
}
