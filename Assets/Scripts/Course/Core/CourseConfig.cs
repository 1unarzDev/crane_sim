using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;

namespace Sim.Course {
    /// <summary>A course family's generation config (config/courses/&lt;family&gt;.yaml): the tasks in
    /// order with their parameter ranges, the boundary, side S, the vessel, the footprint margin,
    /// sampling (mode, seeds, retries) and constraint toggles. The tiers and world blocks are read by
    /// crane's Python side (crane/course.py); this loader only checks their shape. Family-agnostic:
    /// a task is found by its <see cref="CourseTaskDefinition.TaskType"/> among the loaded classes.</summary>
    public sealed class CourseConfig {
        public sealed class TaskEntry {
            public string Id, Type;
            public JObj Params;
        }

        static readonly string[] Keys = {
            "name", "handbook", "world", "boundary", "side", "vessel", "footprint_margin", "sampling", "constraints", "tasks", "tiers"
        };

        public string Name, HandbookId = "", HandbookSha256 = "", Side = "either", Sha256;
        public CourseBoundary Boundary;
        public VesselProfile Vessel;
        public double FootprintMargin;
        public SampleMode Mode = SampleMode.Iid;
        public int TaskRetries, LayoutRetries;
        public readonly List<TaskEntry> Tasks = new List<TaskEntry>();
        public readonly List<string> ConstraintsOff = new List<string>();
        public JObj ConstraintLimits = new JObj();
        public JObj Root;

        public static CourseConfig Load(string path) {
            byte[] bytes = File.ReadAllBytes(path);
            try { return Parse(new UTF8Encoding(false).GetString(bytes), Hex(bytes)); }
            catch (FormatException e) { throw new FormatException($"{path}: {e.Message}"); }
        }

        public static CourseConfig Parse(string text) => Parse(text, Hex(Encoding.UTF8.GetBytes(text)));

        static CourseConfig Parse(string text, string sha) {
            if (!(Yaml.Parse(text) is JObj root)) throw new FormatException("a course config is a mapping");
            foreach (var kv in root)
                if (Array.IndexOf(Keys, kv.Key) < 0) throw new FormatException($"unknown key '{kv.Key}' (keys: {string.Join(", ", Keys)})");
            var c = new CourseConfig { Root = root, Sha256 = sha };
            c.Name = Need<string>(root, "name", "");
            string kind = root.Obj("world")?.Str("kind") ?? "course";
            if (kind != "course") throw new FormatException($"world kind '{kind}' has no generated course (only kind: course does)");
            var handbook = root.Obj("handbook");
            if (handbook != null) { c.HandbookId = handbook.Str("id") ?? ""; c.HandbookSha256 = handbook.Str("sha256") ?? ""; }
            var b = Need<JObj>(root, "boundary", "");
            c.Boundary = new CourseBoundary { Back = Num(b, "back", "boundary"), Length = Num(b, "length", "boundary"), HalfWidth = Num(b, "half_width", "boundary") };
            c.Side = root.Str("side") ?? "either";
            if (c.Side != "either" && c.Side != "port" && c.Side != "starboard")
                throw new FormatException($"side '{c.Side}': port, starboard or either");
            var v = Need<JObj>(root, "vessel", "");
            c.Vessel = new VesselProfile {
                Beam = Num(v, "beam", "vessel"), Length = Num(v, "length", "vessel"), TurnRadius = Num(v, "turn_radius", "vessel"),
                Source = v.Str("source") ?? ""
            };
            c.FootprintMargin = Num(root, "footprint_margin", "");
            var s = Need<JObj>(root, "sampling", "");
            c.Mode = CourseRequest.ParseMode(s.Str("mode") ?? "iid");
            c.TaskRetries = (int)Num(s, "task_retries", "sampling");
            c.LayoutRetries = (int)Num(s, "layout_retries", "sampling");
            var k = root.Obj("constraints");
            if (k != null) {
                foreach (object id in k.Arr("off")) c.ConstraintsOff.Add(Convert.ToString(id, CultureInfo.InvariantCulture));
                c.ConstraintLimits = k.Obj("limits") ?? new JObj();
            }
            foreach (object item in Need<List<object>>(root, "tasks", "")) {
                if (!(item is JObj t)) throw new FormatException("each of tasks is {type: T, id: ID?, params: {...}}");
                string type = Need<string>(t, "type", "tasks[]");
                var entry = new TaskEntry { Type = type, Id = t.Str("id") ?? type, Params = t.Obj("params") ?? new JObj() };
                if (c.Tasks.Any(x => x.Id == entry.Id)) throw new FormatException($"task id '{entry.Id}' twice (give one an id:)");
                c.Tasks.Add(entry);
            }
            return c;
        }

        /// <summary>The family's task objects, in config order, each with its ranges from the config.</summary>
        public List<CourseTaskDefinition> BuildTasks() {
            var types = TaskTypes();
            var tasks = new List<CourseTaskDefinition>();
            foreach (var e in Tasks) {
                if (!types.TryGetValue(e.Type, out Type type))
                    throw new FormatException($"task type '{e.Type}': no task class has it (known: {string.Join(", ", types.Keys.OrderBy(x => x, StringComparer.Ordinal))})");
                var task = (CourseTaskDefinition)Activator.CreateInstance(type);
                task.SetTaskId(e.Id);
                try { task.Configure(e.Params); }
                catch (FormatException error) { throw new FormatException($"tasks.{e.Id}: {error.Message}"); }
                tasks.Add(task);
            }
            return tasks;
        }

        /// <summary>The constraint spec with this config's toggles and limits applied; the spec text
        /// unchanged when there are none (so its hash stays the family's).</summary>
        public string ApplyConstraints(string specText) {
            if (specText == null || (ConstraintsOff.Count == 0 && ConstraintLimits.Count == 0)) return specText;
            var doc = (JObj)Json.Parse(specText);
            var ids = new HashSet<string>(doc.Arr("rows").Cast<JObj>().Select(r => r.Str("id")));
            foreach (string id in ConstraintsOff.Concat(ConstraintLimits.Select(kv => kv.Key)))
                if (!ids.Contains(id)) throw new FormatException($"constraints: no row '{id}' in the family's spec");
            var rows = new List<object>();
            foreach (JObj r in doc.Arr("rows")) {
                if (ConstraintsOff.Contains(r.Str("id"))) continue;
                if (ConstraintLimits[r.Str("id")] is JObj limit) r.Set("limit", limit);
                rows.Add(r);
            }
            doc.Set("rows", rows);
            return Json.Write(doc, true) + "\n";
        }

        static Dictionary<string, Type> taskTypes;

        /// <summary>Every concrete task class in the loaded assemblies, by its TaskType.</summary>
        static Dictionary<string, Type> TaskTypes() {
            if (taskTypes != null) return taskTypes;
            var found = new Dictionary<string, Type>(StringComparer.Ordinal);
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies()) {
                Type[] all;
                try { all = asm.GetTypes(); }
                catch (ReflectionTypeLoadException e) { all = e.Types.Where(t => t != null).ToArray(); }
                foreach (var t in all) {
                    if (t.IsAbstract || !typeof(CourseTaskDefinition).IsAssignableFrom(t) || t.GetConstructor(Type.EmptyTypes) == null) continue;
                    string name = ((CourseTaskDefinition)Activator.CreateInstance(t)).TaskType;
                    if (found.TryGetValue(name, out var other) && other != t)
                        throw new InvalidOperationException($"task type '{name}' is both {other.FullName} and {t.FullName}");
                    found[name] = t;
                }
            }
            return taskTypes = found;
        }

        static T Need<T>(JObj o, string key, string where) where T : class =>
            o[key] as T ?? throw new FormatException($"{(where.Length > 0 ? where + "." : "")}{key}: missing or not a {Kind(typeof(T))}");

        static double Num(JObj o, string key, string where) =>
            o[key] is double d ? d : throw new FormatException($"{(where.Length > 0 ? where + "." : "")}{key}: missing or not a number");

        static string Kind(Type t) => t == typeof(JObj) ? "mapping" : t == typeof(List<object>) ? "list" : "string";

        static string Hex(byte[] bytes) {
            using (var sha = SHA256.Create()) {
                var sb = new StringBuilder();
                foreach (byte x in sha.ComputeHash(bytes)) sb.Append(x.ToString("x2"));
                return sb.ToString();
            }
        }
    }
}
