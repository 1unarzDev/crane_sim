using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using UnityEngine;

namespace Sim.Course {
    /// <summary>A course family: its Unity side (this asset: the object catalog, the constraint
    /// spec and the hand-placed scene groups a generated course replaces) joined with its course
    /// config (config/courses/&lt;family&gt;.yaml: tasks, ranges, boundary, vessel, sampling). No
    /// layout logic. <see cref="WithConfig"/> gives the generator a configured copy.</summary>
    [CreateAssetMenu(menuName = "Course/Family")]
    public sealed class CourseFamilyDefinition : ScriptableObject {
        [SerializeField] string familyName = "";
        [SerializeField] CourseObjectCatalog catalog;
        [SerializeField, Tooltip("The family's constraint spec (Tools/RoboBoat/constraints/<family>.json links to it).")]
        TextAsset constraintSpec;
        [SerializeField, Tooltip("Hand-placed scene groups a generated course replaces.")]
        List<string> hideSceneGroups = new List<string>();

        [NonSerialized] string specText;
        [NonSerialized] CourseConfig config;
        [NonSerialized] List<CourseTaskDefinition> tasks = new List<CourseTaskDefinition>();

        public IReadOnlyList<string> HideSceneGroups => hideSceneGroups ?? new List<string>();

        public string Name => familyName;
        public CourseConfig Config => config ?? throw new InvalidOperationException($"course family '{familyName}' has no course config (config/courses/{familyName}.yaml)");
        public IReadOnlyList<CourseTaskDefinition> Tasks => tasks;
        public CourseObjectCatalog Catalog => catalog;
        public string HandbookId => Config.HandbookId;
        public string HandbookSha256 => Config.HandbookSha256;
        public CourseBoundary Boundary => Config.Boundary;
        /// <summary>The spec with the config's toggles and limits applied (the raw spec without a config).</summary>
        public string ConstraintSpecText => specText ?? (constraintSpec != null ? constraintSpec.text : null);

        /// <summary>A copy of this family configured from <paramref name="courseConfig"/> (whose name
        /// must be this family's), so the asset itself is never changed.</summary>
        public CourseFamilyDefinition WithConfig(CourseConfig courseConfig) {
            if (courseConfig.Name != familyName)
                throw new ArgumentException($"course config '{courseConfig.Name}' is not for family '{familyName}'");
            var copy = Instantiate(this);
            copy.Apply(courseConfig, ConstraintSpecText);
            return copy;
        }

        /// <summary>Fills a family outside the asset pipeline (the headless CLI).</summary>
        public void Configure(string name, CourseObjectCatalog objectCatalog, string spec, CourseConfig courseConfig) {
            familyName = name;
            catalog = objectCatalog;
            Apply(courseConfig, spec);
        }

        void Apply(CourseConfig courseConfig, string spec) {
            config = courseConfig;
            specText = courseConfig.ApplyConstraints(spec);
            tasks = courseConfig.BuildTasks();
        }

        /// <summary>sha256 of everything that sets the rules: tasks with their parameter ranges,
        /// boundary, catalog radii and labels, handbook and the constraint spec text.</summary>
        public string Sha256() {
            var taskList = new List<object>();
            foreach (var t in tasks) {
                var ranges = new JObj();
                foreach (var e in t.ParamEntries) ranges[e.Path] = e.Range.Describe().Set("tag", e.Range.tag);
                taskList.Add(new JObj().Set("id", t.TaskId).Set("type", t.TaskType).Set("params", ranges));
            }
            var b = Boundary;
            var doc = new JObj().Set("name", familyName).Set("tasks", taskList)
                .Set("boundary", new List<object> { b.Back, b.Length, b.HalfWidth })
                .Set("catalog", catalog.Describe())
                .Set("handbook", new JObj().Set("id", HandbookId).Set("sha256", HandbookSha256))
                .Set("constraints", ConstraintSpecText ?? "");
            return Hex(Json.Write(doc));
        }

        public static string Hex(string text) {
            using (var sha = SHA256.Create()) {
                var sb = new StringBuilder();
                foreach (byte x in sha.ComputeHash(Encoding.UTF8.GetBytes(text))) sb.Append(x.ToString("x2"));
                return sb.ToString();
            }
        }
    }
}
