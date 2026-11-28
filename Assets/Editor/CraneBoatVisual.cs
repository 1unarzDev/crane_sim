#if UNITY_EDITOR
using UnityEditor;
using UnityEngine;

/// <summary><c>-executeMethod CraneBoatVisual.Apply</c>: Blastoise's look from the team CAD render asset
/// (Robot Descriptions/blastoise/visual/blastoise_visual.obj, built by Tools/Art/build_boat.py: carbon hulls,
/// aluminium frame, T200s, guards, the head; own camera and lidar look-alikes, no vendor CAD) as a child of base_link,
/// and the URDF link meshes (every Visuals child's renderers) off. Links, colliders, sensors and physics are untouched.
/// The model's origin is the static waterline under base_link (base_link sits 0.134 m above it); its OBJ +X is the
/// bow, which lands on base_link's forward with no turn (checked in screenshots against the URDF meshes). Materials
/// are made here from the MTL (HDRP Lit: Kd as the base colour, Ns as smoothness, metals metallic, map_Kd as the base
/// map), because the importer gave the model plain white ones.</summary>
public static class CraneBoatVisual {
    const string Prefab = "Assets/Robot Descriptions/blastoise/Blastoise.prefab";
    const string Model = "Assets/Robot Descriptions/blastoise/visual/blastoise_visual.obj";
    const string Child = "Blastoise Visual";

    public static void Apply() {
        var root = PrefabUtility.LoadPrefabContents(Prefab);
        try {
            Transform baseLink = FindDeep(root.transform, "base_link");
            var old = baseLink.Find(Child);
            if (old != null) Object.DestroyImmediate(old.gameObject);
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(Model);
            var visual = (GameObject)PrefabUtility.InstantiatePrefab(model, baseLink);
            visual.name = Child;
            visual.transform.localPosition = new Vector3(0f, -0.134f, 0f);
            visual.transform.localRotation = Quaternion.identity;
            visual.transform.localScale = Vector3.one;
            foreach (var c in visual.GetComponentsInChildren<Collider>(true)) Object.DestroyImmediate(c);
            var mats = Materials();
            foreach (var r in visual.GetComponentsInChildren<Renderer>(true)) {
                var shared = r.sharedMaterials;
                for (int i = 0; i < shared.Length; i++)
                    if (shared[i] != null && mats.TryGetValue(shared[i].name, out var m)) shared[i] = m;
                r.sharedMaterials = shared;
            }
            AddEStop(visual.transform);
            int off = 0;
            foreach (Transform t in root.GetComponentsInChildren<Transform>(true)) {
                if (t.name != "Visuals") continue;
                foreach (var r in t.GetComponentsInChildren<Renderer>(true)) { r.enabled = false; off++; }
            }
            PrefabUtility.SaveAsPrefabAsset(root, Prefab);
            Debug.Log($"CRANE_BOAT_VISUAL applied old_renderers_off={off}");
        }
        finally { PrefabUtility.UnloadPrefabContents(root); }
    }

    /// <summary>The red e-stop mushroom on its yellow ring, on the enclosure lid's forward starboard corner (the pool
    /// photo's most recognisable feature; the CAD has no switch).</summary>
    static void AddEStop(Transform visual) {
        // the OBJ imports as one mesh, so the enclosure is its EBox material slot
        Bounds b = default; bool found = false;
        foreach (var r in visual.GetComponentsInChildren<Renderer>(true)) {
            var mats = r.sharedMaterials;
            var mesh = r.GetComponent<MeshFilter>()?.sharedMesh;
            for (int i = 0; i < mats.Length && mesh != null && i < mesh.subMeshCount; i++) {
                if (mats[i] == null || !mats[i].name.Contains("EBox")) continue;
                Bounds local = mesh.GetSubMesh(i).bounds;
                b = new Bounds(r.transform.TransformPoint(local.center), Vector3.zero);
                for (int k = 0; k < 8; k++)
                    b.Encapsulate(r.transform.TransformPoint(local.center + Vector3.Scale(local.extents,
                        new Vector3((k & 1) == 0 ? -1 : 1, (k & 2) == 0 ? -1 : 1, (k & 4) == 0 ? -1 : 1))));
                found = true;
            }
        }
        if (!found) { Debug.LogWarning("CRANE_BOAT_VISUAL no enclosure slot for the e-stop"); return; }
        Vector3 fwd = visual.parent.forward, starboard = visual.parent.right;
        Vector3 at = new Vector3(b.center.x, b.max.y, b.center.z) + fwd * (b.extents.magnitude * 0.25f) + starboard * 0.08f;
        var stop = new GameObject("estop");
        stop.transform.SetParent(visual, true);
        stop.transform.position = at;
        Part(stop.transform, new Vector3(0f, 0.006f, 0f), new Vector3(0.07f, 0.006f, 0.07f), new Color(0.95f, 0.78f, 0.05f), "EStopRing");
        Part(stop.transform, new Vector3(0f, 0.02f, 0f), new Vector3(0.022f, 0.012f, 0.022f), new Color(0.15f, 0.15f, 0.15f), "EStopStem");
        Part(stop.transform, new Vector3(0f, 0.036f, 0f), new Vector3(0.042f, 0.007f, 0.042f), new Color(0.8f, 0.05f, 0.04f), "EStopButton");
    }

    static void Part(Transform parent, Vector3 local, Vector3 scale, Color color, string mat) {
        var go = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        Object.DestroyImmediate(go.GetComponent<Collider>());
        go.name = mat;
        go.transform.SetParent(parent, false);
        go.transform.localPosition = local;
        go.transform.localScale = scale;
        string path = $"{MatDir}/{mat}.mat";
        var m = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (m == null) { m = new Material(Shader.Find("HDRP/Lit")); AssetDatabase.CreateAsset(m, path); }
        m.SetColor("_BaseColor", color);
        m.SetFloat("_Smoothness", 0.55f);
        go.GetComponent<Renderer>().sharedMaterial = m;
    }

    const string Mtl = "Assets/Robot Descriptions/blastoise/visual/blastoise_visual.mtl";
    const string MatDir = "Assets/Robot Descriptions/blastoise/visual/Materials";

    static System.Collections.Generic.Dictionary<string, Material> Materials() {
        var result = new System.Collections.Generic.Dictionary<string, Material>();
        if (!AssetDatabase.IsValidFolder(MatDir)) AssetDatabase.CreateFolder("Assets/Robot Descriptions/blastoise/visual", "Materials");
        Shader lit = Shader.Find("HDRP/Lit");
        string name = null; Color kd = Color.white; float ns = 100f; string map = null;
        void Flush() {
            if (name == null) return;
            string path = $"{MatDir}/{name}.mat";
            var m = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (m == null) { m = new Material(lit); AssetDatabase.CreateAsset(m, path); }
            m.shader = lit;
            m.SetColor("_BaseColor", kd);
            bool metal = name.Contains("Al") || name.Contains("Stainless");
            m.SetFloat("_Metallic", metal ? 1f : 0f);
            if (name.Contains("EBox")) {                          // satin gunmetal, to sit with the carbon
                m.SetColor("_BaseColor", new Color(0.2f, 0.21f, 0.23f));
                m.SetFloat("_Smoothness", 0.5f);
                m.SetFloat("_Metallic", 0.35f);
            }
            m.SetFloat("_Smoothness", Mathf.Clamp(Mathf.Log10(Mathf.Max(ns, 1f)) / 3f, 0.15f, 0.92f));
            if (map != null) {                                   // the carbon hull: 2x2 twill albedo + normal, clear coat
                m.SetColor("_BaseColor", new Color(0.55f, 0.55f, 0.56f));   // dark carbon
                m.SetFloat("_Smoothness", 0.62f);                           // satin clear coat, less sky mirrored
                const string normalPath = "Assets/Robot Descriptions/blastoise/visual/carbon_twill_normal.png";
                if (AssetImporter.GetAtPath(normalPath) is TextureImporter ti && ti.textureType != TextureImporterType.NormalMap) {
                    ti.textureType = TextureImporterType.NormalMap;
                    ti.SaveAndReimport();
                }
                m.SetTexture("_NormalMap", AssetDatabase.LoadAssetAtPath<Texture2D>(normalPath));
                m.SetFloat("_NormalScale", 1.3f);
                var tex = AssetDatabase.LoadAssetAtPath<Texture2D>($"Assets/Robot Descriptions/blastoise/visual/{map}");
                m.SetTexture("_BaseColorMap", tex);
            }
            UnityEngine.Rendering.HighDefinition.HDMaterial.ValidateMaterial(m);   // keywords for the maps set above
            EditorUtility.SetDirty(m);
            result[name] = m;
        }
        foreach (string raw in System.IO.File.ReadAllLines(Mtl)) {
            string line = raw.Trim();
            string[] f = line.Split(new[] { ' ' }, System.StringSplitOptions.RemoveEmptyEntries);
            if (f.Length == 0) continue;
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            if (f[0] == "newmtl") { Flush(); name = f[1]; kd = Color.white; ns = 100f; map = null; }
            else if (f[0] == "Kd" && f.Length >= 4) kd = new Color(float.Parse(f[1], inv), float.Parse(f[2], inv), float.Parse(f[3], inv));
            else if (f[0] == "Ns") ns = float.Parse(f[1], inv);
            else if (f[0] == "map_Kd") map = f[f.Length - 1];
        }
        Flush();
        AssetDatabase.SaveAssets();
        return result;
    }

    static Transform FindDeep(Transform t, string name) {
        if (t.name == name) return t;
        foreach (Transform c in t) { var f = FindDeep(c, name); if (f != null) return f; }
        return null;
    }
}
#endif
