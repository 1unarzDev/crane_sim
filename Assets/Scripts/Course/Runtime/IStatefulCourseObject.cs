using System;
using UnityEngine;

namespace Sim.Course {
    /// <summary>A course object whose state the registry drives from its program (§5): a
    /// light's colour, a sign's face, the horn. The state is a string ("red", "2", "on:800").</summary>
    public interface IStatefulCourseObject {
        string Id { get; }
        string Kind { get; }
        string State { get; }
        event Action<IStatefulCourseObject> Changed;
        void Apply(string value);
    }

    /// <summary>Shared plumbing: Apply sets the state, renders it and raises Changed.</summary>
    public abstract class StatefulCourseObject : MonoBehaviour, IStatefulCourseObject {
        [SerializeField] string id = "";
        [SerializeField] string state = "";
        public string Id { get => id; set => id = value; }
        public abstract string Kind { get; }
        public string State => state;
        public event Action<IStatefulCourseObject> Changed;

        public void Apply(string value) {
            if (value == state) return;
            state = value;
            Render(value);
            Changed?.Invoke(this);
        }

        protected abstract void Render(string value);

        CourseModels.Part[] stateParts;

        /// <summary>The material slots that show the state: the anchor's slot renderer; else a model's own red or green
        /// slots (the light buoy's printed fins, so the white frame and caps stay white); else the first renderer.</summary>
        internal CourseModels.Part[] StateParts() {
            if (stateParts != null) return stateParts;
            var anchor = GetComponent<CourseObjectAnchor>();
            if (anchor != null && anchor.StateSlot != null) return stateParts = new[] { new CourseModels.Part(anchor.StateSlot, -1) };
            CourseModels.Part[] coloured = CourseModels.Coloured(gameObject);
            if (coloured.Length > 0) return stateParts = coloured;
            Renderer first = GetComponentInChildren<Renderer>();
            return stateParts = first != null ? new[] { new CourseModels.Part(first, -1) } : new CourseModels.Part[0];
        }

        /// <summary>Tint one slot (Index -1: the whole renderer).</summary>
        private protected static void Tint(CourseModels.Part part, Color color, bool emissive) {
            Renderer r = part.Renderer;
            if (r == null) return;
            var block = new MaterialPropertyBlock();
            if (part.Index < 0) r.GetPropertyBlock(block); else r.GetPropertyBlock(block, part.Index);
            block.SetColor("_BaseColor", color);
            block.SetColor("_Color", color);
            if (emissive) block.SetColor("_EmissiveColor", color * 2.5f);
            if (part.Index < 0) r.SetPropertyBlock(block); else r.SetPropertyBlock(block, part.Index);
        }

        /// <summary>The renderer that shows the state: the anchor's slot, else the first one.</summary>
        protected Renderer Slot() {
            var anchor = GetComponent<CourseObjectAnchor>();
            return anchor != null && anchor.StateSlot != null ? anchor.StateSlot : GetComponentInChildren<Renderer>();
        }

        protected static void Tint(Renderer r, Color color, bool emissive) {
            if (r == null) return;
            var block = new MaterialPropertyBlock();
            r.GetPropertyBlock(block);
            block.SetColor("_BaseColor", color);
            block.SetColor("_Color", color);
            if (emissive) block.SetColor("_EmissiveColor", color * 4f);
            r.SetPropertyBlock(block);
        }
    }
}
