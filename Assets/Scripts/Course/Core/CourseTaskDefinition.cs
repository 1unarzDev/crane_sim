using System.Collections.Generic;
using System.Linq;

namespace Sim.Course {
    /// <summary>Marker for a task's parameter class: one public <see cref="ParamRange"/> field per
    /// parameter. The ranges themselves come from the family's course config.</summary>
    public interface ITaskParams { }

    /// <summary>Everything one task needs (§1): its placement rule, its layout, and which rows
    /// of the shared constraint spec judge it. A new task is one subclass; the course config
    /// (config/courses/&lt;family&gt;.yaml) names it by <see cref="TaskType"/> and gives its ranges.</summary>
    public abstract class CourseTaskDefinition {
        string taskId = "";

        public string TaskId => string.IsNullOrEmpty(taskId) ? TaskType : taskId;
        public abstract string TaskType { get; }
        public abstract string Cite { get; }
        public abstract IReadOnlyList<ParamEntry> ParamEntries { get; }

        /// <summary>Takes the config's parameter ranges ({name: range}).</summary>
        public abstract void Configure(JObj ranges);

        /// <summary>Where this task's anchor goes, relative to the tasks placed before it.</summary>
        public abstract Pose2 Place(PlacementContext c);

        /// <summary>The task's objects, gates, bays, states and semantics in the course frame.</summary>
        public abstract TaskLayout Generate(TaskContext c);

        /// <summary>The spec rows that judge this task (task classes reference rows by task,
        /// never re-implement them, so both evaluators share one meaning).</summary>
        public virtual IEnumerable<ConstraintRow> Constraints(ConstraintSpec spec) =>
            spec.Rows.Where(r => r.Task == TaskType && r.Predicate != "path");

        public virtual IEnumerable<ConstraintRow> PathChecks(ConstraintSpec spec, TaskLayout layout) =>
            spec.Rows.Where(r => r.Task == TaskType && r.Predicate == "path");

        internal void SetTaskId(string id) => taskId = id;
    }

    public abstract class CourseTaskDefinition<TParams> : CourseTaskDefinition
        where TParams : class, ITaskParams, new() {
        TParams parameters;

        /// <summary>The configured ranges (unset until <see cref="Configure"/>).</summary>
        public TParams Params => parameters ?? throw new System.InvalidOperationException($"{TaskType}: no ranges yet (configure it from the course config)");

        public override void Configure(JObj ranges) {
            var p = new TParams();
            ParamReflection.Configure(p, ranges);
            parameters = p;
        }

        public override IReadOnlyList<ParamEntry> ParamEntries => ParamReflection.Entries(Params);
    }
}
