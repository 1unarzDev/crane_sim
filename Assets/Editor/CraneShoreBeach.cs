#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>The Roboboat Course shore as a beach. Batch mode:
/// <c>-executeMethod CraneShoreBeach.Inspect -crane-out DIR</c> writes DIR/shore.json (size, resolution, layers, water
/// level, height range) and DIR/shore_height.png (the heightmap, water level as the mid grey, land white);
/// <c>-executeMethod CraneShoreBeach.Reshape</c> rebuilds the shore's rim as a gentle beach (see Reshape).</summary>
public static class CraneShoreBeach {
    const string Scene = "Assets/Scenes/Roboboat Course.unity";

    static string Arg(string key, string fallback) {
        string[] a = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(a, key);
        return i >= 0 && i + 1 < a.Length ? a[i + 1] : fallback;
    }

    static float WaterLevel() {
        var ocean = GameObject.Find("Ocean");
        return ocean != null ? ocean.transform.position.y : 0f;
    }

    public static void Inspect() {
        EditorSceneManager.OpenScene(Scene);
        string dir = Arg("-crane-out", "/tmp/shore");
        Directory.CreateDirectory(dir);
        float water = WaterLevel();
        var lines = new System.Collections.Generic.List<string>();
        foreach (var terrain in UnityEngine.Object.FindObjectsByType<Terrain>(FindObjectsInactive.Include, FindObjectsSortMode.None)) {
            var d = terrain.terrainData;
            int r = d.heightmapResolution;
            var h = d.GetHeights(0, 0, r, r);
            float min = h.Cast<float>().Min() * d.size.y + terrain.transform.position.y;
            float max = h.Cast<float>().Max() * d.size.y + terrain.transform.position.y;
            string layers = string.Join(",", d.terrainLayers.Select(l => l == null ? "null" :
                $"{l.name}({AssetDatabase.GetAssetPath(l)}; tile {l.tileSize.x}x{l.tileSize.y}; diffuse {(l.diffuseTexture ? l.diffuseTexture.name : "-")})"));
            lines.Add($"terrain {terrain.name} active={terrain.gameObject.activeInHierarchy} drawHeightmap={terrain.drawHeightmap} " +
                      $"asset={AssetDatabase.GetAssetPath(d)} pos={terrain.transform.position} size={d.size} heightRes={r} " +
                      $"alphaRes={d.alphamapResolution} world_y=[{min:F2},{max:F2}] water={water:F2} " +
                      $"material={AssetDatabase.GetAssetPath(terrain.materialTemplate)} layers={layers}");
            var tex = new Texture2D(r, r, TextureFormat.RGB24, false);
            for (int z = 0; z < r; z++)
                for (int x = 0; x < r; x++) {
                    float y = h[z, x] * d.size.y + terrain.transform.position.y - water;   // metres over the water
                    float g = Mathf.Clamp01(0.5f + y / 6f);
                    tex.SetPixel(x, z, y >= 0 ? new Color(g, g, 0.6f * g) : new Color(0.1f, 0.2f, g));
                }
            tex.Apply();
            File.WriteAllBytes(Path.Combine(dir, $"height_{terrain.name.Replace(' ', '_')}.png"), tex.EncodeToPNG());
            // shaded relief (sun from the west, 30 deg up) shows steps and ridges a colour ramp hides
            var relief = new Texture2D(r, r, TextureFormat.RGB24, false);
            float sx = d.size.x / (r - 1), sz = d.size.z / (r - 1);
            Vector3 sun = new Vector3(-0.85f, 0.5f, 0.2f).normalized;
            for (int z = 1; z < r - 1; z++)
                for (int x = 1; x < r - 1; x++) {
                    float gx = (h[z, x + 1] - h[z, x - 1]) * d.size.y / (2 * sx), gz = (h[z + 1, x] - h[z - 1, x]) * d.size.y / (2 * sz);
                    float l = Mathf.Clamp01(Vector3.Dot(new Vector3(-gx, 1f, -gz).normalized, sun));
                    relief.SetPixel(x, z, new Color(l, l, l));
                }
            relief.Apply();
            File.WriteAllBytes(Path.Combine(dir, $"relief_{terrain.name.Replace(' ', '_')}.png"), relief.EncodeToPNG());
        }
        File.WriteAllLines(Path.Combine(dir, "shore.txt"), lines);
        Debug.Log("CRANE_SHORE_BEACH_INSPECT " + dir);
    }

    // ---- reshape ---------------------------------------------------------------------------------------------------
    const float Berm = 0.9f;          // m over the water the beach rises to
    const float BeachLength = 5f;     // m: e-folding length of the rise from the waterline to the berm
    const float UnderSlope = 1f / 9f; // underwater slope (rise over run)
    const float Floor = -0.78f;       // m: the collider terrain's lowest point (its own base is at -0.8)
    const float Inland = 14f;         // m from the waterline where the original ground takes over (blend 8..Inland)

    /// <summary>Rebuild the shore as a beach: a smoothed coastline (the land mask blurred about 2 m, so the jagged
    /// 1.2 cm-step rim goes), heights from the signed distance to it: underwater at 1:9 down to the collider's floor,
    /// up to a 0.9 m berm over ~5 m, blending into the original (smoothed) ground inland; both terrains get it (the
    /// collider and the drawn depth-faded copy) at 10 m / 30 m height scales (sub-mm steps). Terrain layers: dry
    /// rippled sand, darker wet sand at the waterline, dark sand underwater. The tents are set back on the ground.</summary>
    public static void Reshape() {
        var scene = EditorSceneManager.OpenScene(Scene);
        float water = WaterLevel();
        Terrain shore = GameObject.Find("Shore").GetComponent<Terrain>();
        Terrain visual = shore.transform.Find("Shore Fade Visual").GetComponent<Terrain>();
        TerrainData data = shore.terrainData;
        int r = data.heightmapResolution;
        Vector3 size = data.size;
        float dx = size.x / (r - 1), dz = size.z / (r - 1), baseY = shore.transform.position.y;
        float[,] h0 = data.GetHeights(0, 0, r, r);
        // the ground under each tent before, so a tent moves by exactly the ground's change (its pivot is not its foot)
        var tents = GameObject.Find("Tents");
        var tentGround = new System.Collections.Generic.Dictionary<Transform, float>();
        if (tents != null) foreach (Transform t in tents.transform) tentGround[t] = shore.SampleHeight(t.position);
        var world = new float[r, r];
        for (int z = 0; z < r; z++) for (int x = 0; x < r; x++) world[z, x] = h0[z, x] * size.y + baseY;

        // smoothed land mask and its signed distance (metres, + inland)
        var mask = new float[r, r];
        for (int z = 0; z < r; z++) for (int x = 0; x < r; x++) mask[z, x] = world[z, x] > water + 0.02f ? 1f : 0f;
        mask = Blur(Blur(mask, Mathf.RoundToInt(1.2f / dx), Mathf.RoundToInt(1.2f / dz)), Mathf.RoundToInt(1.2f / dx), Mathf.RoundToInt(1.2f / dz));
        var inside = new bool[r, r];
        for (int z = 0; z < r; z++) for (int x = 0; x < r; x++) inside[z, x] = mask[z, x] >= 0.5f;
        float[,] dIn = Distance(inside, true, dx, dz), dOut = Distance(inside, false, dx, dz);
        var smooth = Blur(Blur(world, Mathf.RoundToInt(4f / dx), Mathf.RoundToInt(4f / dz)), Mathf.RoundToInt(4f / dx), Mathf.RoundToInt(4f / dz));

        var target = new float[r, r];
        for (int z = 0; z < r; z++)
            for (int x = 0; x < r; x++) {
                float d = inside[z, x] ? dIn[z, x] : -dOut[z, x];
                float y;
                if (d >= 0f) {
                    float beach = water + Berm * (1f - Mathf.Exp(-d / BeachLength));
                    // inland: a smooth, gently rising ground with broad, low swells (the original ground's ridges
                    // read as stripes across the beach, so it is not reused)
                    // broad swells plus small hummocks: a beach is never flat (0.45 m and 0.12 m peak to peak)
                    // low dunes, hummocks and footprint-scale lumps: a beach is never flat (about 0.9, 0.3 and 0.06 m
                    // peak to peak)
                    float swell = 0.9f * (Mathf.PerlinNoise(x * dx / 14f + 3.1f, z * dz / 14f + 7.7f) - 0.5f)
                                + 0.3f * (Mathf.PerlinNoise(x * dx / 5f + 11.3f, z * dz / 5f + 2.9f) - 0.5f)
                                + 0.06f * (Mathf.PerlinNoise(x * dx / 1.3f + 5.5f, z * dz / 1.3f + 9.1f) - 0.5f);
                    float rise = Mathf.Min(0.9f, 0.045f * Mathf.Max(0f, d - 3f * BeachLength));
                    y = beach + rise + swell * Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(2.5f, 10f, d));
                }
                else y = Mathf.Max(Floor, water + d * UnderSlope);
                target[z, x] = y;
            }

        target = Blur(target, Mathf.Max(1, Mathf.RoundToInt(0.5f / dx)), Mathf.Max(1, Mathf.RoundToInt(0.5f / dz)));   // ~1 m

        // collider terrain: base stays at baseY, 10 m of height
        const float colliderSpan = 10f;
        var hc = new float[r, r];
        for (int z = 0; z < r; z++) for (int x = 0; x < r; x++) hc[z, x] = Mathf.Clamp01((target[z, x] - baseY) / colliderSpan);
        data.size = new Vector3(size.x, colliderSpan, size.z);
        data.SetHeights(0, 0, hc);

        // drawn terrain: the same ground, the underwater rim near the terrain's edge faded down to its base (as
        // CraneShoreVisualInspection.ApplyDepthFade did), 30 m of height
        TerrainData vd = visual.terrainData;
        float vBase = visual.transform.position.y, vSpan = 30f, depth = baseY - vBase, width = 14f;
        var hv = new float[r, r];
        for (int z = 0; z < r; z++)
            for (int x = 0; x < r; x++) {
                float px = x * dx, pz = z * dz;
                float edge = Mathf.Min(Mathf.Min(px, size.x - px), Mathf.Min(pz, size.z - pz));
                float edgeFade = 1f - Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(edge / width));
                float under = Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(water - 0.15f, water - 0.65f, target[z, x]));
                float y = target[z, x] - depth * edgeFade * under;
                hv[z, x] = Mathf.Clamp01((y - vBase) / vSpan);
            }
        vd.size = new Vector3(size.x, vSpan, size.z);
        vd.SetHeights(0, 0, hv);

        // layers
        // dry sand matte and grainy (the pitted 03 normal at a small tile, not the 01 ripples); wet sand only a little
        // glossier
        TerrainLayer[] layers = { Layer("ShoreDrySand", "T_YFSM_01_s", "T_YFSM_03_n", 1.6f, new Color(1f, 0.97f, 0.9f), 0f),
                                  Layer("ShoreWetSand", "T_YFSM_01_s", "T_YFSM_03_n", 1.6f, new Color(0.62f, 0.56f, 0.48f), 0.22f),
                                  Layer("ShoreSeabed", "T_YFSM_01_s", "T_YFSM_02_n", 5f, new Color(0.42f, 0.4f, 0.34f), 0.2f) };
        foreach (var td in new[] { data, vd }) {
            td.terrainLayers = layers;
            int ar = td.alphamapResolution;
            var maps = new float[ar, ar, 3];
            for (int z = 0; z < ar; z++)
                for (int x = 0; x < ar; x++) {
                    int hx = Mathf.RoundToInt(x * (r - 1f) / (ar - 1f)), hz = Mathf.RoundToInt(z * (r - 1f) / (ar - 1f));
                    float above = target[hz, hx] - water;
                    float n = (Mathf.PerlinNoise(x * 0.09f, z * 0.21f) - 0.5f) * 0.12f;   // a ragged wet line
                    float wet = 1f - Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(0.18f, 0.42f, above + n));
                    float sea = 1f - Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(-0.35f, -0.05f, above + n));
                    maps[z, x, 2] = sea;
                    maps[z, x, 1] = Mathf.Max(0f, wet - sea);
                    maps[z, x, 0] = Mathf.Max(0f, 1f - wet);
                }
            td.SetAlphamaps(0, 0, maps);
            EditorUtility.SetDirty(td);
        }

        // tents follow the ground's change under them
        foreach (var kv in tentGround) {
            float change = shore.SampleHeight(kv.Key.position) - kv.Value;
            kv.Key.position += Vector3.up * change;
            Debug.Log($"CRANE_SHORE_BEACH_TENT {kv.Key.name} ground_change={change:F3}");
        }
        AssetDatabase.SaveAssets();
        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene);
        Debug.Log($"CRANE_SHORE_BEACH_RESHAPED water={water:F2} res={r}");
    }

    /// <summary><c>-executeMethod CraneShoreBeach.Layers</c>: only the sand layers (no reshaping): the generated
    /// grainy beach sand (Assets/Terrain/Textures: seamless, no ripples, which tiled into long stripes), dry matte,
    /// wet a little darker and glossier, seabed dark.</summary>
    public static void Layers() {
        const string t = "Assets/Terrain/Textures/";
        var normalPath = t + "beach_sand_normal.png";
        if (AssetImporter.GetAtPath(normalPath) is TextureImporter ti && ti.textureType != TextureImporterType.NormalMap) {
            ti.textureType = TextureImporterType.NormalMap;
            ti.SaveAndReimport();
        }
        var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(t + "beach_sand_albedo.png");
        var normal = AssetDatabase.LoadAssetAtPath<Texture2D>(normalPath);
        foreach (var (name, tile, tint, smooth) in new[] { ("ShoreDrySand", 2f, new Color(1f, 1f, 1f), 0f),
                     ("ShoreWetSand", 2f, new Color(0.62f, 0.57f, 0.5f), 0.2f), ("ShoreSeabed", 3f, new Color(0.45f, 0.43f, 0.38f), 0.1f) }) {
            var layer = AssetDatabase.LoadAssetAtPath<TerrainLayer>($"Assets/Terrain/Layers/{name}.terrainlayer");
            layer.diffuseTexture = albedo;
            layer.normalMapTexture = normal;
            layer.tileSize = new Vector2(tile, tile);
            layer.diffuseRemapMax = new Vector4(tint.r, tint.g, tint.b, 1f);
            layer.smoothness = smooth;
            layer.maskMapRemapMax = new Vector4(0f, 1f, 1f, smooth);
            layer.normalScale = 1f;
            EditorUtility.SetDirty(layer);
        }
        // the terrains drew with a plain HDRP/Lit material (M_YFSM_Sand02), which ignores terrain layers: its own
        // rippled normal map was the stripes on the beach. A TerrainLit material draws the layers.
        const string matPath = "Assets/Terrain/ShoreTerrainLit.mat";
        var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
        if (mat == null) { mat = new Material(Shader.Find("HDRP/TerrainLit")); AssetDatabase.CreateAsset(mat, matPath); }
        var scene = EditorSceneManager.OpenScene(Scene);
        foreach (var terrain in UnityEngine.Object.FindObjectsByType<Terrain>(FindObjectsInactive.Include, FindObjectsSortMode.None)) {
            terrain.materialTemplate = mat;
            EditorUtility.SetDirty(terrain);
        }
        AssetDatabase.SaveAssets();
        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene);
        Debug.Log("CRANE_SHORE_BEACH_LAYERS beach_sand terrain_lit");
    }

    static TerrainLayer Layer(string name, string diffuse, string normal, float tile, Color tint, float smoothness) {
        const string dir = "Assets/Terrain/Layers";
        Directory.CreateDirectory(dir);
        string path = $"{dir}/{name}.terrainlayer";
        var layer = AssetDatabase.LoadAssetAtPath<TerrainLayer>(path);
        if (layer == null) { layer = new TerrainLayer(); AssetDatabase.CreateAsset(layer, path); }
        layer.diffuseTexture = AssetDatabase.LoadAssetAtPath<Texture2D>($"Assets/Materials/Sand/Textures/{diffuse}.tga");
        layer.normalMapTexture = AssetDatabase.LoadAssetAtPath<Texture2D>($"Assets/Materials/Sand/Textures/{normal}.tga");
        layer.tileSize = new Vector2(tile, tile);
        layer.diffuseRemapMax = new Vector4(tint.r, tint.g, tint.b, 1f);
        layer.smoothness = smoothness;
        layer.metallic = 0f;
        layer.maskMapRemapMax = new Vector4(0f, 1f, 1f, smoothness);   // no mask map: keep it matte
        layer.normalScale = 0.8f;                       // grain, at a 1.6 m tile
        EditorUtility.SetDirty(layer);
        return layer;
    }

    static float[,] Blur(float[,] a, int rx, int rz) {
        int n = a.GetLength(0), m = a.GetLength(1);
        var t = new float[n, m];
        var o = new float[n, m];
        for (int z = 0; z < n; z++) {
            float sum = 0; int cnt = 0;
            for (int x = -rx; x <= rx; x++) if (x >= 0 && x < m) { sum += a[z, x]; cnt++; }
            for (int x = 0; x < m; x++) {
                t[z, x] = sum / cnt;
                int add = x + rx + 1, rem = x - rx;
                if (add < m) { sum += a[z, add]; cnt++; }
                if (rem >= 0) { sum -= a[z, rem]; cnt--; }
            }
        }
        for (int x = 0; x < m; x++) {
            float sum = 0; int cnt = 0;
            for (int z = -rz; z <= rz; z++) if (z >= 0 && z < n) { sum += t[z, x]; cnt++; }
            for (int z = 0; z < n; z++) {
                o[z, x] = sum / cnt;
                int add = z + rz + 1, rem = z - rz;
                if (add < n) { sum += t[add, x]; cnt++; }
                if (rem >= 0) { sum -= t[rem, x]; cnt--; }
            }
        }
        return o;
    }

    /// <summary>Exact Euclidean distance (metres) from each cell with inside == WHICH to the nearest cell without
    /// (Felzenszwalb-Huttenlocher squared EDT, one pass per axis with the real cell spacings). A chamfer distance on
    /// this anisotropic grid (0.23 x 0.10 m cells) streaked the heights in lines that read as stripes on the beach.</summary>
    static float[,] Distance(bool[,] inside, bool which, float dx, float dz) {
        int n = inside.GetLength(0), m = inside.GetLength(1);
        const float big = 1e12f;
        var f = new float[n, m];
        for (int z = 0; z < n; z++) for (int x = 0; x < m; x++) f[z, x] = inside[z, x] == which ? big : 0f;
        var row = new float[Mathf.Max(n, m)];
        for (int z = 0; z < n; z++) {                       // along x
            for (int x = 0; x < m; x++) row[x] = f[z, x];
            var o = Edt1(row, m, dx);
            for (int x = 0; x < m; x++) f[z, x] = o[x];
        }
        for (int x = 0; x < m; x++) {                       // along z
            for (int z = 0; z < n; z++) row[z] = f[z, x];
            var o = Edt1(row, n, dz);
            for (int z = 0; z < n; z++) f[z, x] = Mathf.Sqrt(o[z]);
        }
        return f;
    }

    /// <summary>1-D squared distance transform of F[0..N) with sample spacing H (lower envelope of parabolas).</summary>
    static float[] Edt1(float[] f, int n, float h) {
        var d = new float[n];
        var v = new int[n];
        var zb = new float[n + 1];
        int k = 0;
        v[0] = 0; zb[0] = float.NegativeInfinity; zb[1] = float.PositiveInfinity;
        float P(int q) => q * h;
        for (int q = 1; q < n; q++) {
            float s;
            while (true) {
                int p = v[k];
                s = ((f[q] + P(q) * P(q)) - (f[p] + P(p) * P(p))) / (2f * (P(q) - P(p)));
                if (s <= zb[k] && k > 0) { k--; continue; }
                break;
            }
            k++; v[k] = q; zb[k] = s; zb[k + 1] = float.PositiveInfinity;
        }
        k = 0;
        for (int q = 0; q < n; q++) {
            while (zb[k + 1] < P(q)) k++;
            float t = P(q) - P(v[k]);
            d[q] = t * t + f[v[k]];
        }
        return d;
    }
}
#endif
