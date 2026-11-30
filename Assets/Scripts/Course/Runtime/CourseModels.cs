using System.Collections.Generic;
using System.Linq;
using Sim.Physics.Misc;
using UnityEngine;
using UnityEngine.Rendering.HighDefinition;

namespace Sim.Course {
    /// <summary>What the builder does to a course model beyond placing it (catalog entry options): seat it in the
    /// water, keep only its top (the dock indicator is the light buoy's own top), tile it over a pier, and find the
    /// parts a state recolours.</summary>
    internal static class CourseModels {
        /// <summary>Seat GO: with DRAFT >= 0 its lowest point DRAFT below BASE (world y); else with ABOVE >= 0 (a buoy)
        /// its top ABOVE over BASE; else where its template had it. A SimpleFloat it carries (the hand-placed floaters')
        /// then holds that height over the moving surface (verticalOffset from the rest LEVEL); a model standing on
        /// something (STATIC: a pier deck) loses it.</summary>
        internal static void Seat(GameObject go, WaterSurface surface, float level, float baseY, float draft, float above,
            bool standing) {
            Bounds b = CourseVisuals.WorldBounds(go);
            if (b.size != Vector3.zero) {
                if (draft >= 0f) go.transform.position += Vector3.up * (baseY - draft - b.min.y);
                else if (above >= 0f) go.transform.position += Vector3.up * (baseY + above - b.max.y);
            }
            var floater = go.GetComponent<SimpleFloat>();
            if (floater == null) return;
            if (standing || surface == null) { Object.DestroyImmediate(floater); return; }
            floater.targetSurface = surface;
            floater.verticalOffset = go.transform.position.y - level;
            // follow the waves closely: at the hand scene's 5/s a buoy trails the surface and hangs over troughs
            floater.positionLerpSpeed = Mathf.Max(floater.positionLerpSpeed, 20f);
            floater.rotationLerpSpeed = Mathf.Max(floater.rotationLerpSpeed, 8f);
        }

        public const string LedScreen = "LED_Screen";

        /// <summary>The slots of a model's LED screen (material LED_Screen): the state lights them.</summary>
        internal static Part[] LedSlots(GameObject go) {
            var parts = new List<Part>();
            foreach (var r in go.GetComponentsInChildren<Renderer>(true)) {
                Material[] mats = r.sharedMaterials;
                for (int i = 0; i < mats.Length; i++)
                    if (mats[i] != null && mats[i].name.Contains(LedScreen)) parts.Add(new Part(r, i));
            }
            return parts.ToArray();
        }

        /// <summary>Give a model's LED screen slots the LED dot texture.</summary>
        internal static void LightLedScreens(GameObject go) {
            // the model's screen slot gives the place and size; a thin LED cube of our own goes there, through both
            // faces of the housing (one renderer, tinted whole, as the anchor's state slot), and the slot goes dark
            foreach (var r in go.GetComponentsInChildren<Renderer>(true)) {
                Material[] mats = r.sharedMaterials;
                var mesh = r.GetComponent<MeshFilter>()?.sharedMesh;
                for (int i = 0; i < mats.Length && mesh != null && i < mesh.subMeshCount; i++) {
                    if (mats[i] == null || !mats[i].name.Contains(LedScreen)) continue;
                    Bounds local = mesh.GetSubMesh(i).bounds;
                    var screen = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    Object.DestroyImmediate(screen.GetComponent<Collider>());
                    screen.name = "led_screen";
                    screen.transform.SetParent(r.transform, false);
                    screen.transform.localPosition = local.center;
                    float depth = Mathf.Max(local.size.z, 0.08f) + 0.03f;      // proud of the housing and bezel faces
                    screen.transform.localScale = new Vector3(local.size.x * 0.98f, local.size.y * 0.98f, depth);
                    var sr = screen.GetComponent<Renderer>();
                    Material lit = null;
                    try { lit = new Material(CourseVisuals.TemplateMaterial()); } catch (System.InvalidOperationException) { }
                    if (lit != null) sr.sharedMaterial = lit;
                    sr.material.SetTexture("_BaseColorMap", CourseVisuals.LedDots());
                    sr.material.SetColor("_BaseColor", new Color(0.12f, 0.12f, 0.12f));
                    if (!go.TryGetComponent(out CourseObjectAnchor anchor)) anchor = go.AddComponent<CourseObjectAnchor>();
                    anchor.StateSlot = sr;
                    var dark = new Material(mats[i]) { name = "LED_Housing (sign)" };
                    dark.SetColor("_BaseColor", new Color(0.04f, 0.04f, 0.045f));
                    mats[i] = dark;
                    r.sharedMaterials = mats;
                    return;
                }
            }
        }

        /// <summary>One material slot of one renderer: an imported model carries several materials per mesh object,
        /// so a state colours a slot, never a whole renderer.</summary>
        internal readonly struct Part {
            public readonly Renderer Renderer;
            public readonly int Index;
            public Part(Renderer renderer, int index) { Renderer = renderer; Index = index; }
        }

        /// <summary>The slots a red/green state recolours: materials whose own colour is a saturated red or green (the
        /// light buoy's printed fins); the white frame, black panels and purple floats are not.</summary>
        internal static Part[] Coloured(GameObject go) {
            var parts = new List<Part>();
            foreach (var r in go.GetComponentsInChildren<Renderer>(true)) {
                Material[] mats = r.sharedMaterials;
                for (int i = 0; i < mats.Length; i++)
                    if (mats[i] != null && IsStateColour(BaseColour(mats[i]))) parts.Add(new Part(r, i));
            }
            return parts.ToArray();
        }

        static Color BaseColour(Material m) {
            if (m.HasProperty("_BaseColor")) return m.GetColor("_BaseColor");
            return m.HasProperty("_Color") ? m.GetColor("_Color") : Color.white;
        }

        internal static bool IsStateColour(Color c) {
            Color.RGBToHSV(c, out float h, out float s, out float v);
            bool red = h < 0.05f || h > 0.95f, green = h > 0.22f && h < 0.45f;
            return s > 0.45f && v > 0.15f && (red || green);
        }

        /// <summary>World bounds of one material slot (its submesh), else the renderer's.</summary>
        static Bounds SlotBounds(Renderer r, int index) {
            var filter = r.GetComponent<MeshFilter>();
            Mesh mesh = filter != null ? filter.sharedMesh : null;
            if (mesh == null || index >= mesh.subMeshCount) return r.bounds;
            Bounds local = mesh.GetSubMesh(index).bounds;
            var world = new Bounds(r.transform.TransformPoint(local.center), Vector3.zero);
            for (int k = 0; k < 8; k++)
                world.Encapsulate(r.transform.TransformPoint(local.center + Vector3.Scale(local.extents,
                    new Vector3((k & 1) == 0 ? -1 : 1, (k & 2) == 0 ? -1 : 1, (k & 4) == 0 ? -1 : 1))));
            return world;
        }

        /// <summary>Keep the top of GO from its coloured band up (the light buoy's indicator: caps, coloured cylinder,
        /// antenna) and drop every material slot that reaches lower, mesh included, so its bounds and colliders are
        /// the top's alone. False when GO has no coloured slot, so the caller keeps it whole.</summary>
        internal static bool KeepTop(GameObject go) {
            Part[] coloured = Coloured(go);
            if (coloured.Length == 0) return false;
            Bounds band = SlotBounds(coloured[0].Renderer, coloured[0].Index);
            foreach (var p in coloured) band.Encapsulate(SlotBounds(p.Renderer, p.Index));
            float floor = band.min.y - 0.1f * band.size.y - 0.01f;   // the bottom cap sits just under the band
            foreach (var r in go.GetComponentsInChildren<Renderer>(true)) {
                var filter = r.GetComponent<MeshFilter>();
                Mesh mesh = filter != null ? filter.sharedMesh : null;
                Material[] mats = r.sharedMaterials;
                var keep = new List<int>();
                for (int i = 0; i < mats.Length && (mesh == null || i < mesh.subMeshCount); i++)
                    if (SlotBounds(r, i).min.y >= floor) keep.Add(i);
                if (keep.Count == mats.Length) continue;
                if (keep.Count == 0 || mesh == null || !mesh.isReadable) {
                    // gone now, not at the frame's end: the bounds and colliders made next must not see it
                    if (filter != null) Object.DestroyImmediate(filter);
                    Object.DestroyImmediate(r);
                    continue;
                }
                filter.sharedMesh = Compact(mesh, keep);
                r.sharedMaterials = keep.Select(i => mats[i]).ToArray();
            }
            return true;
        }

        /// <summary>A new mesh of MESH's KEEP submeshes holding only the vertices they use, so its bounds (and anything
        /// seated by them) are the kept part's, not the whole model's.</summary>
        static Mesh Compact(Mesh mesh, List<int> keep) {
            Vector3[] v = mesh.vertices, n = mesh.normals;
            Vector2[] uv = mesh.uv;
            var map = new Dictionary<int, int>();
            var verts = new List<Vector3>(); var norms = new List<Vector3>(); var uvs = new List<Vector2>();
            var tris = new List<int[]>();
            foreach (int s in keep) {
                int[] t = mesh.GetTriangles(s);
                for (int i = 0; i < t.Length; i++) {
                    if (!map.TryGetValue(t[i], out int m)) {
                        m = verts.Count; map[t[i]] = m;
                        verts.Add(v[t[i]]);
                        if (n.Length == v.Length) norms.Add(n[t[i]]);
                        if (uv.Length == v.Length) uvs.Add(uv[t[i]]);
                    }
                    t[i] = m;
                }
                tris.Add(t);
            }
            var top = new Mesh { name = mesh.name + " top", indexFormat = verts.Count > 65535 ?
                UnityEngine.Rendering.IndexFormat.UInt32 : UnityEngine.Rendering.IndexFormat.UInt16 };
            top.SetVertices(verts);
            if (norms.Count == verts.Count) top.SetNormals(norms);
            if (uvs.Count == verts.Count) top.SetUVs(0, uvs);
            top.subMeshCount = tris.Count;
            for (int k = 0; k < tris.Count; k++) top.SetTriangles(tris[k], k);
            top.RecalculateBounds();
            return top;
        }

        /// <summary>Tile copies of MODEL (one dock cube) over a LENGTH x WIDTH box centred on PARENT's origin, length
        /// along PARENT's forward, each cube scaled to fill its cell exactly; bottoms at the parent's origin.</summary>
        internal static void Tile(GameObject model, Transform parent, float length, float width, float height) {
            var probe = Object.Instantiate(model);
            probe.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            probe.transform.localScale = model.transform.lossyScale;
            Vector3 s0 = probe.transform.localScale;
            Bounds b = CourseVisuals.WorldBounds(probe);
            Object.DestroyImmediate(probe);
            if (b.size.x < 1e-4f || b.size.z < 1e-4f || b.size.y < 1e-4f) return;
            float cube = Mathf.Max(b.size.x, b.size.z);
            int nAlong = Mathf.Max(1, Mathf.RoundToInt(length / cube));
            int nAcross = Mathf.Max(1, Mathf.RoundToInt(width / cube));
            float cellAlong = length / nAlong, cellAcross = width / nAcross;
            var k = new Vector3(cellAcross / b.size.x, height / b.size.y, cellAlong / b.size.z);   // on top of s0
            Vector3 centreOffset = Vector3.Scale(b.center, k), half = Vector3.Scale(b.extents, k);
            for (int i = 0; i < nAlong; i++)
                for (int j = 0; j < nAcross; j++) {
                    var piece = Object.Instantiate(model, parent, false);
                    piece.name = $"cube{i}_{j}";
                    piece.transform.localRotation = Quaternion.identity;
                    piece.transform.localScale = Vector3.Scale(s0, k);
                    foreach (var f in piece.GetComponentsInChildren<SimpleFloat>(true)) Object.DestroyImmediate(f);
                    var cell = new Vector3(-width / 2 + (j + 0.5f) * cellAcross, 0f, -length / 2 + (i + 0.5f) * cellAlong);
                    // the cube's bounds centred on its cell, its bottom on the element's base
                    piece.transform.localPosition = new Vector3(cell.x - centreOffset.x, half.y - centreOffset.y,
                        cell.z - centreOffset.z);
                }
        }
    }
}
